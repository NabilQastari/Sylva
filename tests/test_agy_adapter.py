"""Tests for AgyCliBrain adapter, session reuse, and fallback retry."""

from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from sylva.app import build_brain
from sylva.brain.agy_adapter import (
    AgyCliBrain,
    fetch_agy_usage_quota,
    model_matches_quota_group,
    parse_agy_usage_json,
)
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


def test_parse_agy_usage_json_and_model_matching() -> None:
    sample_json = json.dumps(
        {
            "status": "SUCCESS",
            "command": {
                "name": "usage",
                "data": {
                    "groups": [
                        {
                            "name": "Gemini Models",
                            "buckets": [
                                {
                                    "id": "gemini-weekly",
                                    "name": "Weekly Limit Remaining",
                                    "window": "weekly",
                                    "remaining_fraction": 0.9073,
                                    "reset_time": "2026-12-13T05:24:43Z",
                                },
                                {
                                    "id": "gemini-5h",
                                    "name": "Five Hour Limit Remaining",
                                    "window": "5h",
                                    "remaining_fraction": 0.6501,
                                    "reset_time": "2026-12-06T10:24:43Z",
                                },
                            ],
                        },
                        {
                            "name": "Claude and GPT models",
                            "buckets": [
                                {
                                    "id": "3p-weekly",
                                    "name": "Weekly Limit Remaining",
                                    "window": "weekly",
                                    "remaining_fraction": 0.15,
                                    "reset_time": "2026-12-12T04:46:16Z",
                                },
                                {
                                    "id": "3p-5h",
                                    "name": "Five Hour Limit Remaining",
                                    "window": "5h",
                                    "remaining_fraction": 1.0,
                                    "reset_time": "1970-01-01T00:00:00Z",
                                },
                            ],
                        },
                    ]
                },
            },
        }
    )

    now = datetime(2026, 12, 6, 8, 25, 0, tzinfo=timezone.utc)
    snap = parse_agy_usage_json(sample_json, now_utc=now)
    assert snap.ok is True
    assert len(snap.groups) == 2

    gemini_grp, claude_grp = snap.groups
    assert gemini_grp.name == "Gemini Models"
    assert gemini_grp.buckets[0].label == "Mingguan"
    assert gemini_grp.buckets[0].remaining_pct == 91
    assert gemini_grp.buckets[0].reset_summary == "Reset 6 hari 20 jam"
    assert gemini_grp.buckets[1].label == "5 Jam"
    assert gemini_grp.buckets[1].remaining_pct == 65
    assert gemini_grp.buckets[1].reset_summary == "Reset 1 jam 59 mnt"

    assert claude_grp.name == "Claude & GPT"
    assert claude_grp.buckets[0].remaining_pct == 15
    assert claude_grp.buckets[1].remaining_pct == 100
    assert claude_grp.buckets[1].reset_summary == "Penuh"

    assert model_matches_quota_group("gemini-4-hydrogen-high", gemini_grp.raw_name) is True
    assert model_matches_quota_group("gemini-4-hydrogen-high", claude_grp.raw_name) is False
    assert model_matches_quota_group("claude-sonnet-5-5-medium", claude_grp.raw_name) is True

    bad = parse_agy_usage_json("not-json")
    assert bad.ok is False


def test_fetch_agy_usage_quota_handles_subprocess_and_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_exe = tmp_path / "agy.exe"
    fake_exe.write_text("stub", encoding="utf-8")

    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *_a, **_kw: SimpleNamespace(
            returncode=0,
            stdout=json.dumps(
                {
                    "status": "SUCCESS",
                    "command": {
                        "data": {
                            "groups": [
                                {
                                    "name": "Gemini Models",
                                    "buckets": [
                                        {
                                            "id": "gemini-5h",
                                            "window": "5h",
                                            "remaining_fraction": 0.8,
                                            "reset_time": "2026-12-06T10:00:00Z",
                                        }
                                    ],
                                }
                            ]
                        }
                    },
                }
            ),
            stderr="",
        ),
    )
    ok_snap = fetch_agy_usage_quota(agy_path=str(fake_exe))
    assert ok_snap.ok is True
    assert ok_snap.groups[0].buckets[0].remaining_pct == 80

    def _raise_timeout(*_a, **_kw):
        raise subprocess.TimeoutExpired(cmd="agy usage --json", timeout=10)

    monkeypatch.setattr(subprocess, "run", _raise_timeout)
    timeout_snap = fetch_agy_usage_quota(agy_path=str(fake_exe))
    assert timeout_snap.ok is False
    assert "batas waktu" in timeout_snap.error.lower()
