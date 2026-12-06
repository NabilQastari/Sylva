"""Tests for AgyCliBrain adapter, session reuse, and fallback retry."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sylva.app import build_brain
from sylva.brain.agy_adapter import AgyCliBrain
from sylva.brain.base import AnalysisRequest
from sylva.capture.uia import WindowContextSnapshot
from sylva.config import OperatingMode, load_config


def _make_request(root: Path) -> AnalysisRequest:
    cap_path = root / "data" / "captures" / "capture_test.png"
    cap_path.parent.mkdir(parents=True, exist_ok=True)
    cap_path.write_bytes(b"\x89PNG\r\n\x1a\n")
    return AnalysisRequest(
        png_bytes=b"\x89PNG\r\n\x1a\n",
        capture_path=cap_path,
        uia_snapshot=WindowContextSnapshot(window_title="Test", process_name="code.exe"),
        image_width=1920,
        image_height=1080,
        mode=OperatingMode.READ_ONLY,
        user_prompt="cek error ini",
    )


def test_default_config_builds_agy_cli_without_api_key(tmp_path: Path) -> None:
    cfg = load_config(root_dir=tmp_path)
    assert cfg.ai_provider == "agy_cli"
    assert cfg.gemini_api_key == ""
    brain = build_brain(cfg)
    assert isinstance(brain, AgyCliBrain)


@pytest.mark.asyncio
async def test_agy_cli_parses_structured_output_and_reuses_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_exe = tmp_path / "agy.exe"
    fake_exe.write_text("stub", encoding="utf-8")

    brain = AgyCliBrain(root_dir=tmp_path, agy_path=str(fake_exe), reuse_session=True)
    req = _make_request(tmp_path)

    seen_cmds: list[list[str]] = []

    async def fake_invoke(cmd: list[str]) -> dict:
        seen_cmds.append(cmd)
        return {
            "conversation_id": "conv-123",
            "status": "SUCCESS",
            "structured_output": {
                "summary": "Ringkasan tes agy",
                "full_answer": "Penjelasan lengkap dari agy",
                "detected_intent": "error_fix",
                "proposed_actions": [],
                "risk_level": "safe",
                "risk_reason": "",
            },
        }

    monkeypatch.setattr(brain, "_invoke_cli", fake_invoke)

    res1 = await brain._analyze_via_oneshot_cli(req)
    assert res1.summary == "Ringkasan tes agy"
    assert brain.get_saved_conversation_id() == "conv-123"
    assert "--conversation" not in seen_cmds[0]
    assert "data/captures/capture_test.png" in seen_cmds[0][2]

    await brain._analyze_via_oneshot_cli(req)
    idx = seen_cmds[1].index("--conversation")
    assert seen_cmds[1][idx + 1] == "conv-123"


@pytest.mark.asyncio
async def test_agy_cli_retries_fresh_if_resume_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_exe = tmp_path / "agy.exe"
    fake_exe.write_text("stub", encoding="utf-8")

    brain = AgyCliBrain(root_dir=tmp_path, agy_path=str(fake_exe), reuse_session=True)
    brain.save_conversation_id("stale-conv")
    req = _make_request(tmp_path)

    attempts = 0

    async def fake_invoke(cmd: list[str]) -> dict:
        nonlocal attempts
        attempts += 1
        if "--conversation" in cmd:
            raise RuntimeError("conversation not found")
        return {
            "conversation_id": "fresh-conv-999",
            "status": "SUCCESS",
            "response": json.dumps(
                {
                    "summary": "Sesi baru berhasil",
                    "full_answer": "Detail sesi baru",
                    "detected_intent": "qa_help",
                    "proposed_actions": [],
                    "risk_level": "safe",
                    "risk_reason": "",
                }
            ),
        }

    monkeypatch.setattr(brain, "_invoke_cli", fake_invoke)

    res = await brain._analyze_via_oneshot_cli(req)
    assert attempts == 2
    assert res.summary == "Sesi baru berhasil"
    assert brain.get_saved_conversation_id() == "fresh-conv-999"

    brain.reset_session()
    assert brain.get_saved_conversation_id() == ""


@pytest.mark.asyncio
async def test_agy_acp_fast_path_and_fallback_to_oneshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    brain = AgyCliBrain(root_dir=tmp_path, reuse_session=False)
    req = _make_request(tmp_path)

    async def fake_acp(_req: AnalysisRequest):
        raise RuntimeError("acp unavailable")

    async def fake_oneshot(_req: AnalysisRequest):
        from sylva.brain.base import AnalysisResult

        return AnalysisResult(summary="Fallback CLI ok", full_answer="Detail fallback")

    monkeypatch.setattr(brain, "_analyze_via_acp", fake_acp)
    monkeypatch.setattr(brain, "_analyze_via_oneshot_cli", fake_oneshot)

    res = await brain.analyze(req)
    assert res.summary == "Fallback CLI ok"


def test_agy_cli_skips_conflicting_effort_flag(tmp_path: Path) -> None:
    brain = AgyCliBrain(root_dir=tmp_path, model="gemini-4-hydrogen-high", effort="low")
    cmd = brain.build_command("agy.exe", "hello")
    assert "--effort" not in cmd

    brain_base = AgyCliBrain(root_dir=tmp_path, model="gemini-4-hydrogen", effort="low")
    cmd_base = brain_base.build_command("agy.exe", "hello")
    assert "--effort" in cmd_base
