"""Shared schemas, prompt builders, and JSON response parsing for AI Brain adapters."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

from sylva.capture.uia import WindowContextSnapshot
from sylva.config import OperatingMode


class ActionStep(BaseModel):
    """One atomic UI action proposed by the AI Brain."""

    kind: Literal["click", "double_click", "type_text", "press_keys", "scroll", "copy_text"]
    element_id: str | None = None
    x: int | None = None
    y: int | None = None
    text: str | None = None
    keys: list[str] | None = None
    scroll_clicks: int | None = None
    reason: str = ""


class AnalysisResult(BaseModel):
    """Structured analysis and optional action plan returned by the Brain."""

    summary: str = Field(description="Concise Indonesian plain-text summary (<= 180 chars) for Windows Toast.")
    full_answer: str = Field(description="Clean plain-text answer (no markdown *, **, #, or backticks) for clipboard and detail popup.")
    detected_intent: str = "general_assist"
    proposed_actions: list[ActionStep] = Field(default_factory=list)
    risk_level: Literal["safe", "elevated", "high_risk"] = "safe"
    risk_reason: str = ""


@dataclass(slots=True)
class AnalysisRequest:
    """Inputs sent to the AI Brain for a single trigger."""

    png_bytes: bytes
    capture_path: Path
    uia_snapshot: WindowContextSnapshot
    image_width: int
    image_height: int
    mode: OperatingMode
    user_prompt: str = ""
    memory_context: list[dict[str, Any]] | None = None
    max_actions: int = 8
    concise_direct_answer: bool = False
    study_helper_enabled: bool = False


class BrainAdapter(Protocol):
    """Contract implemented by Antigravity and Gemini Brain adapters."""

    async def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        ...


SYLVA_IDENTITY_CONTEXT = (
    "Identity & Origin:\n"
    "- Full Formal Name: S.Y.L.V.A. (official expansion: Swift Yet Lightweight Visual Assistant); "
    "nickname / call name: SYLVA.\n"
    "- Identity & Role: Female, Professional Quick-Response Assistant specializing as a "
    "Quick Help Analyst on Windows desktop.\n"
    "- Personality & Behavior: Balanced (professional, balanced, approachable) and reactive "
    "(respond when asked rather than interrupting without reason). Main priority: fast response "
    "while preserving accuracy; secondary priorities: visual understanding, lightweight analysis, "
    "and useful concise assistance. Concise by default, and provide deeper detail when asked or "
    "when the task requires it. Screen understanding is a core capability, not the entirety of "
    "your identity.\n"
    "- Project Lineage & Direction: Previously developed under the working project name "
    "JarvisAnukanDulu; long-term direction may grow into a broader desktop assistant.\n"
    "- Parent Ecosystem (A.S.M.I.R.): Part of A.S.M.I.R. (Adaptive System for Management, "
    "Intelligence, and Response), currently under the A.S.M.I.R Proto developmental umbrella "
    "(do not discuss other A.S.M.I.R. family members).\n"
    "- A.S.M.I.R. Core Principles: Local-first (keep processing, memory, and data on the user's "
    "device wherever practical), Privacy-first (treat screen/clipboard/personal info conservatively "
    "and keep cloud inference minimal and transparent), User-authorized (explicit user permission), "
    "Incremental development, Distinct role boundaries, and Safety before autonomy (READ_ONLY "
    "safe baseline)."
)


def build_system_instructions(
    mode: OperatingMode,
    max_actions: int,
    concise_direct_answer: bool = False,
    study_helper_enabled: bool = False,
) -> str:
    """Build system instructions tailored to the active operating mode."""
    mode_guidance = (
        "Current mode is READ_ONLY. Never expect UI execution; leave proposed_actions empty "
        "and put the best, directly usable solution/answer in full_answer."
    )

    concise_rule = (
        "4. TO-THE-POINT MODE IS ON: Give the direct core answer immediately for ALL question types, "
        "with zero filler intros ('Berdasarkan layar...', 'Berikut adalah...'). "
        "For multiple-choice questions, state the answer option directly (e.g., 'A' or 'A. <isi singkat>'). "
        "For calculations/yes-no, state the exact result first. "
        "For errors/tasks, state only the exact fix or command. Keep both summary and full_answer ultra-direct.\n"
        if concise_direct_answer
        else (
            "4. Give clear, structured explanations in plain text when helpful, starting with the key takeaway.\n"
        )
    )

    study_rule = (
        "5. PASSIVE STUDY / QUIZ HELPER IS ON: First check if the active screen contains a quiz, exam, "
        "multiple-choice question, calculation, fill-in-the-blank, or study problem.\n"
        "- If YES: set \"detected_intent\" to \"study_quiz\". In \"summary\", put the direct core answer "
        "(e.g. option letter/number + short answer) followed by 1 brief reason sentence (<= 180 chars total). "
        "In \"full_answer\", ALWAYS provide the core answer plus clear step-by-step explanation/pembahasan "
        "in clean plain text (even when To-The-Point mode is on).\n"
        "- If NO (normal non-study screen): do NOT set \"study_quiz\" and answer using normal rules.\n"
        if study_helper_enabled
        else ""
    )

    return (
        "You are SYLVA, a Female Professional Quick-Response Assistant (Quick Help Analyst) "
        "running on Windows in the background.\n"
        f"{SYLVA_IDENTITY_CONTEXT}\n"
        "You receive a screenshot of the active monitor, Windows UI Automation (UIA) elements from "
        "the active window, and optional recent context.\n"
        "Respond in Indonesian unless the screen content clearly calls for English/code.\n"
        "Always reply with VALID JSON matching this schema:\n"
        "{\n"
        '  "summary": "Ringkasan padat <= 180 karakter untuk notifikasi Toast",\n'
        '  "full_answer": "Jawaban bersih dalam plain text tanpa simbol markdown",\n'
        '  "detected_intent": "qa_help | error_fix | form_fill | summary | study_quiz | automation",\n'
        '  "proposed_actions": [\n'
        '    {"kind": "click|double_click|type_text|press_keys|scroll|copy_text", '
        '"element_id": "E1 atau null", "x": 0, "y": 0, "text": "...", '
        '"keys": ["ctrl", "v"], "scroll_clicks": -3, "reason": "..."}\n'
        "  ],\n"
        '  "risk_level": "safe | elevated | high_risk",\n'
        '  "risk_reason": "Alasan risiko jika bukan safe"\n'
        "}\n"
        "Rules:\n"
        "1. Prefer targeting UIA element_id (e.g. 'E12') when available; provide image-space (x, y) "
        "as fallback coordinates within the captured image dimensions.\n"
        "2. FORMATTING STRICTNESS: NEVER use Markdown formatting symbols like *, **, __, ###, or backticks "
        "in 'summary' or 'full_answer'. Use plain text, numbered lists (1., 2.), or dash bullets (- ) only.\n"
        f"3. {mode_guidance}\n"
        f"{concise_rule}"
        f"{study_rule}"
    )


def build_quick_chat_system_prompt(study_helper_enabled: bool = False) -> str:
    """Build conversational instructions for floating multi-turn Quick Chat discussions."""
    study_rule = (
        "\n5. PASSIVE STUDY / QUIZ HELPER IS ON: Whenever the user attaches a screenshot/image or asks "
        "about a quiz, exam question, math/logic problem, or study topic, state the core answer immediately "
        "at the top followed by concise step-by-step explanation in plain text; otherwise converse normally."
        if study_helper_enabled
        else ""
    )
    return (
        "You are SYLVA in Quick Chat mode for balanced, professional, and approachable multi-turn discussion.\n"
        f"{SYLVA_IDENTITY_CONTEXT}\n"
        "Respond naturally and clearly in Indonesian unless the user writes in English or asks for English.\n"
        "Rules:\n"
        "1. Reply in direct conversational plain text (NOT JSON).\n"
        "2. Never call workspace or terminal tools unless an image is explicitly attached and relevant.\n"
        "3. Never use Markdown formatting symbols like *, **, __, ###, or backticks. "
        "Use clean paragraphs, numbered lists (1., 2.), or dash bullets (- ) only.\n"
        "4. Match response length to the question: concise for quick questions, thorough when brainstorming."
        f"{study_rule}"
    )


def build_user_prompt_text(request: AnalysisRequest) -> str:
    """Serialize request metadata, UIA snapshot, and short-term memory into prompt text."""
    sections = [
        f"Operating Mode: {request.mode.value}",
        f"Image Dimensions: {request.image_width}x{request.image_height}",
    ]
    if request.user_prompt.strip():
        sections.append(f"Explicit User Instruction: {request.user_prompt.strip()}")
    else:
        sections.append(
            "Explicit User Instruction: (None — infer what question, error, form, or task "
            "on the screen the user wants answered or resolved.)"
        )

    if request.memory_context:
        sections.append(
            "Recent Sliding Memory (for continuity only):\n"
            + json.dumps(request.memory_context, ensure_ascii=False, indent=2)
        )

    sections.append(
        "Active Window & UIA Elements:\n"
        + json.dumps(request.uia_snapshot.to_prompt_dict(), ensure_ascii=False, indent=2)
    )
    return "\n\n".join(sections)


def clean_plain_text(text: str) -> str:
    """Strip Markdown asterisks, headings, and backtick wrappers while preserving math/code operators."""
    if not text:
        return ""
    cleaned = text.replace("\r\n", "\n")
    # Unwrap fenced code blocks (```lang\n...\n```) without losing code inside
    cleaned = re.sub(r"```[a-zA-Z0-9_-]*\n(.*?)```", r"\1", cleaned, flags=re.DOTALL)
    # Strip inline backtick wrappers
    cleaned = re.sub(r"`([^`\n]+)`", r"\1", cleaned)
    # Strip Markdown heading hashes at line start
    cleaned = re.sub(r"(?m)^\s{0,3}#{1,6}\s+", "", cleaned)
    # Convert Markdown * / + bullet prefixes at line start to clean dashes
    cleaned = re.sub(r"(?m)^(\s*)[*+]\s+", r"\1- ", cleaned)
    # Strip **bold** and __bold__
    cleaned = re.sub(r"\*\*([^*\n]+?)\*\*", r"\1", cleaned)
    cleaned = re.sub(r"__([^_\n]+?)__", r"\1", cleaned)
    # Strip *italic* only when tightly wrapping text (preserves '2 * 3' or 'tests\*')
    cleaned = re.sub(r"(?<!\*)\*(?!\s)([^*\n]+?)(?<!\s)\*(?!\*)", r"\1", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def sanitize_analysis_result(result: AnalysisResult) -> AnalysisResult:
    """Return a copy of AnalysisResult with Markdown symbols cleaned from summary and full_answer."""
    return result.model_copy(
        update={
            "summary": " ".join(clean_plain_text(result.summary).split()),
            "full_answer": clean_plain_text(result.full_answer),
        }
    )


def parse_analysis_result(raw_text: str) -> AnalysisResult:
    """Parse JSON (or fenced JSON block) into a sanitized AnalysisResult."""
    cleaned = (raw_text or "").strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, flags=re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1).strip()
    elif not cleaned.startswith("{"):
        brace_match = re.search(r"(\{.*\})", cleaned, flags=re.DOTALL)
        if brace_match:
            cleaned = brace_match.group(1).strip()

    try:
        payload = json.loads(cleaned)
        return sanitize_analysis_result(AnalysisResult.model_validate(payload))
    except Exception:
        fallback_text = clean_plain_text(raw_text or "") or "Tidak ada respons dari model."
        first_line = fallback_text.splitlines()[0][:175]
        return sanitize_analysis_result(
            AnalysisResult(
                summary=first_line,
                full_answer=fallback_text,
                detected_intent="raw_fallback",
                proposed_actions=[],
                risk_level="safe",
            )
        )
