"""Tests for plain-text output sanitization and to-the-point prompt rules."""

from __future__ import annotations

import json

from sylva.brain.base import (
    build_quick_chat_system_prompt,
    build_system_instructions,
    clean_plain_text,
    parse_analysis_result,
)
from sylva.config import OperatingMode


def test_clean_plain_text_strips_markdown_preserves_math() -> None:
    raw = (
        "### Solusi Cepat\n"
        "**Langkah 1:** Jalankan `netstat -ano` dan cek *proses* ini.\n"
        "* Item pertama\n"
        "* Item kedua dengan perkalian 2 * 3 = 6\n"
        "```powershell\n"
        "Stop-Process -Id 1234\n"
        "```"
    )
    cleaned = clean_plain_text(raw)
    assert "###" not in cleaned
    assert "**" not in cleaned
    assert "`" not in cleaned
    assert "* Item" not in cleaned
    assert "*proses*" not in cleaned
    assert "Langkah 1: Jalankan netstat -ano dan cek proses ini." in cleaned
    assert "- Item pertama" in cleaned
    assert "2 * 3 = 6" in cleaned
    assert "Stop-Process -Id 1234" in cleaned


def test_parse_analysis_result_sanitizes_summary_and_full_answer() -> None:
    payload = json.dumps(
        {
            "summary": "**Jawaban:** Pilih `A` *sekarang*",
            "full_answer": "### Hasil\n* **Opsi A** benar\n* Nilai `2 * 4 = 8`",
            "detected_intent": "qa_help",
            "proposed_actions": [],
            "risk_level": "safe",
            "risk_reason": "",
        }
    )
    res = parse_analysis_result(payload)
    assert res.summary == "Jawaban: Pilih A sekarang"
    assert res.full_answer == "Hasil\n- Opsi A benar\n- Nilai 2 * 4 = 8"


def test_build_system_instructions_includes_concise_and_no_markdown_rules() -> None:
    prompt_concise = build_system_instructions(OperatingMode.READ_ONLY, 8, concise_direct_answer=True)
    assert "TO-THE-POINT MODE IS ON" in prompt_concise
    assert "NEVER use Markdown formatting symbols" in prompt_concise

    prompt_normal = build_system_instructions(OperatingMode.READ_ONLY, 8, concise_direct_answer=False)
    assert "TO-THE-POINT MODE IS ON" not in prompt_normal
    assert "NEVER use Markdown formatting symbols" in prompt_normal


def test_prompts_include_complete_sylva_and_asmir_identity_without_family_members() -> None:
    system_prompt = build_system_instructions(OperatingMode.READ_ONLY, 8)
    chat_prompt = build_quick_chat_system_prompt()

    for prompt in (system_prompt, chat_prompt):
        assert "S.Y.L.V.A." in prompt
        assert "SYLVA" in prompt
        assert "Swift Yet Lightweight Visual Assistant" in prompt
        assert "Female" in prompt
        assert "Professional Quick-Response Assistant" in prompt
        assert "Quick Help Analyst" in prompt
        assert "JarvisAnukanDulu" in prompt
        assert "Adaptive System for Management, Intelligence, and Response" in prompt
        assert "A.S.M.I.R Proto" in prompt
        assert "Local-first" in prompt
        assert "Privacy-first" in prompt
        assert "AMIE" not in prompt
        assert "FAUZIH" not in prompt
        assert "F.A.U.Z.I.H" not in prompt


def test_passive_study_helper_prompts_for_screen_and_quick_chat() -> None:
    off_prompt = build_system_instructions(OperatingMode.READ_ONLY, 8, study_helper_enabled=False)
    on_prompt = build_system_instructions(
        OperatingMode.READ_ONLY, 8, concise_direct_answer=True, study_helper_enabled=True
    )
    assert "PASSIVE STUDY / QUIZ HELPER IS ON" not in off_prompt
    assert "PASSIVE STUDY / QUIZ HELPER IS ON" in on_prompt
    assert "study_quiz" in on_prompt

    chat_off = build_quick_chat_system_prompt(study_helper_enabled=False)
    chat_on = build_quick_chat_system_prompt(study_helper_enabled=True)
    assert "PASSIVE STUDY / QUIZ HELPER IS ON" not in chat_off
    assert "PASSIVE STUDY / QUIZ HELPER IS ON" in chat_on
