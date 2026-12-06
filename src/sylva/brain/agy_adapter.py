"""Primary AI Brain adapter using persistent Antigravity ACP server (`agy acp --stdio`)."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import shutil
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from sylva.brain.base import (
    AnalysisRequest,
    AnalysisResult,
    BrainAdapter,
    build_quick_chat_system_prompt,
    build_system_instructions,
    build_user_prompt_text,
    clean_plain_text,
    parse_analysis_result,
    sanitize_analysis_result,
)

logger = logging.getLogger("sylva.brain.agy")


@dataclass(frozen=True)
class QuotaBucket:
    """Single quota window bucket (5h or weekly) reported by `agy usage --json`."""

    id: str
    label: str
    window: str
    remaining_pct: int
    remaining_fraction: float
    reset_time: str = ""
    reset_summary: str = ""


@dataclass(frozen=True)
class QuotaGroup:
    """Model quota group returned by `agy usage --json`."""

    name: str
    raw_name: str
    buckets: tuple[QuotaBucket, ...]


@dataclass(frozen=True)
class QuotaSnapshot:
    """Parsed account quota snapshot from `agy usage --json`."""

    ok: bool
    groups: tuple[QuotaGroup, ...] = ()
    error: str = ""
    fetched_at: str = ""


def _extract_json_payload(stdout_text: str) -> dict[str, Any]:
    for line in reversed(stdout_text.splitlines()):
        clean = line.strip()
        if clean.startswith("{") and clean.endswith("}"):
            return json.loads(clean)
    return json.loads(stdout_text)


def _format_quota_reset_summary(
    reset_time: str,
    remaining_pct: int,
    now_utc: datetime | None = None,
) -> str:
    clean = (reset_time or "").strip()
    if remaining_pct >= 100 or clean.startswith("1970-01-01"):
        return "Penuh"
    if not clean:
        return ""
    try:
        iso_str = clean[:-1] + "+00:00" if clean.endswith("Z") else clean
        target = datetime.fromisoformat(iso_str)
        if target.tzinfo is None:
            target = target.replace(tzinfo=timezone.utc)
    except ValueError:
        return ""

    ref_now = now_utc or datetime.now(timezone.utc)
    delta_secs = int((target - ref_now).total_seconds())
    if delta_secs <= 0:
        return "Segera reset"

    total_mins = delta_secs // 60
    days, rem_mins = divmod(total_mins, 24 * 60)
    hours, mins = divmod(rem_mins, 60)
    if days >= 1:
        return f"Reset {days} hari {hours} jam" if hours else f"Reset {days} hari"
    if hours >= 1:
        return f"Reset {hours} jam {mins} mnt" if mins else f"Reset {hours} jam"
    if mins >= 1:
        return f"Reset {mins} mnt"
    return "Reset < 1 mnt"


def _normalize_group_name(raw_name: str) -> str:
    clean = (raw_name or "").strip()
    if clean.lower() == "claude and gpt models":
        return "Claude & GPT"
    return clean or "Model"


def _normalize_bucket_label(window: str, raw_name: str) -> str:
    win = (window or "").strip().lower()
    if win == "5h":
        return "5 Jam"
    if win == "weekly":
        return "Mingguan"
    return (raw_name or window or "Kuota").strip()


def model_matches_quota_group(model_id: str, group_name: str) -> bool:
    """Return True if the selected model ID consumes quota from `group_name`."""
    m = (model_id or "").strip().lower()
    g = (group_name or "").strip().lower()
    if "gemini" in g:
        return "gemini" in m or "orchestrator" in m
    if "claude" in g or "gpt" in g:
        return "claude" in m or "gpt" in m
    return False


def parse_agy_usage_json(raw_stdout: str, now_utc: datetime | None = None) -> QuotaSnapshot:
    """Parse stdout from `agy usage --json` into a clean QuotaSnapshot."""
    text = (raw_stdout or "").strip()
    if not text:
        return QuotaSnapshot(ok=False, error="Output kuota agy kosong.")
    try:
        payload = _extract_json_payload(text)
    except Exception as exc:
        return QuotaSnapshot(ok=False, error=f"Format kuota tidak valid ({exc}).")

    status = str(payload.get("status", "") or "").strip().upper()
    if status and status != "SUCCESS":
        err_msg = str(payload.get("error") or payload.get("response") or status).strip()
        return QuotaSnapshot(ok=False, error=err_msg[:140])

    raw_groups = ((payload.get("command") or {}).get("data") or {}).get("groups") or []
    groups: list[QuotaGroup] = []
    for raw_grp in raw_groups:
        if not isinstance(raw_grp, dict):
            continue
        raw_name = str(raw_grp.get("name", "") or "").strip()
        buckets: list[QuotaBucket] = []
        for raw_bkt in raw_grp.get("buckets") or []:
            if not isinstance(raw_bkt, dict):
                continue
            try:
                frac = float(raw_bkt.get("remaining_fraction", 0.0))
            except (TypeError, ValueError):
                frac = 0.0
            frac = max(0.0, min(1.0, frac))
            pct = max(0, min(100, int(round(frac * 100.0))))
            window = str(raw_bkt.get("window", "") or "").strip()
            reset_time = str(raw_bkt.get("reset_time", "") or "").strip()
            buckets.append(
                QuotaBucket(
                    id=str(raw_bkt.get("id", "") or window),
                    label=_normalize_bucket_label(window, str(raw_bkt.get("name", "") or "")),
                    window=window,
                    remaining_pct=pct,
                    remaining_fraction=frac,
                    reset_time=reset_time,
                    reset_summary=_format_quota_reset_summary(reset_time, pct, now_utc=now_utc),
                )
            )
        if buckets:
            groups.append(
                QuotaGroup(
                    name=_normalize_group_name(raw_name),
                    raw_name=raw_name,
                    buckets=tuple(buckets),
                )
            )

    if not groups:
        return QuotaSnapshot(ok=False, error="Data grup kuota tidak ditemukan.")

    local_now = now_utc.astimezone() if now_utc is not None else datetime.now()
    return QuotaSnapshot(
        ok=True,
        groups=tuple(groups),
        fetched_at=local_now.strftime("%H:%M"),
    )


def fetch_agy_usage_quota(agy_path: str = "", timeout_seconds: float = 12.0) -> QuotaSnapshot:
    """Query `agy usage --json` synchronously (safe to call from a background worker thread)."""
    try:
        exe_path = find_agy_executable(agy_path)
    except FileNotFoundError:
        return QuotaSnapshot(ok=False, error="agy CLI belum terpasang atau belum login.")

    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            [exe_path, "usage", "--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=max(2.0, float(timeout_seconds)),
            creationflags=creationflags,
        )
    except subprocess.TimeoutExpired:
        return QuotaSnapshot(ok=False, error="Permintaan kuota agy melewati batas waktu.")
    except Exception as exc:
        return QuotaSnapshot(ok=False, error=f"Gagal mengecek kuota agy ({exc}).")

    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
        return QuotaSnapshot(ok=False, error=detail[:140])

    return parse_agy_usage_json(proc.stdout)


def find_agy_executable(configured_path: str = "") -> str:
    """Locate `agy.exe` from config, PATH, or default Windows install location."""
    if configured_path and Path(configured_path).exists():
        return configured_path
    from_path = shutil.which("agy")
    if from_path:
        return from_path
    default_win = Path(os.path.expandvars(r"%LOCALAPPDATA%\agy\bin\agy.exe"))
    if default_win.exists():
        return str(default_win)
    raise FileNotFoundError(
        "agy CLI tidak ditemukan. Pasang lewat PowerShell: "
        "irm https://antigravity.google/cli/install.ps1 | iex"
    )


class AgyCliBrain:
    """Keeps a warm `agy acp --stdio` daemon for fast 1-turn inline-image analysis."""

    def __init__(
        self,
        root_dir: Path,
        model: str = "gemini-4-hydrogen-high",
        agy_path: str = "",
        effort: str = "",
        reuse_session: bool = False,
        timeout_seconds: int = 120,
        fallback: BrainAdapter | None = None,
    ) -> None:
        self.root_dir = root_dir
        self.model = model
        self.agy_path = agy_path
        self.effort = effort
        self.reuse_session = reuse_session
        self.timeout_seconds = max(15, timeout_seconds)
        self.fallback = fallback
        self.session_file = self.root_dir / "data" / "memory" / "agy_session.json"
        self.schema_file = self.root_dir / "data" / "memory" / "analysis_schema.json"

        self._proc: asyncio.subprocess.Process | None = None
        self._rpc_id = 0
        self._session_id = ""
        self._chat_session_id = ""
        self._lock = asyncio.Lock()

    def _next_id(self) -> int:
        self._rpc_id += 1
        return self._rpc_id

    def _ensure_schema_file(self) -> Path:
        self.schema_file.parent.mkdir(parents=True, exist_ok=True)
        schema_json = json.dumps(AnalysisResult.model_json_schema(), ensure_ascii=False)
        self.schema_file.write_text(schema_json, encoding="utf-8")
        return self.schema_file

    def get_saved_conversation_id(self) -> str:
        """Return persisted session/conversation_id if reuse_session is enabled."""
        if not self.reuse_session or not self.session_file.exists():
            return ""
        try:
            data = json.loads(self.session_file.read_text(encoding="utf-8"))
            return str(data.get("conversation_id", "") or "").strip()
        except Exception:
            return ""

    def save_conversation_id(self, conversation_id: str) -> None:
        """Persist session/conversation_id when reuse_session is enabled."""
        if not self.reuse_session or not conversation_id:
            return
        self.session_file.parent.mkdir(parents=True, exist_ok=True)
        self.session_file.write_text(
            json.dumps({"conversation_id": conversation_id}, indent=2),
            encoding="utf-8",
        )

    def reset_session(self) -> None:
        """Clear saved session state so the next trigger starts a clean ACP session."""
        self._session_id = ""
        if self.session_file.exists():
            self.session_file.unlink()

    def reset_chat_session(self) -> None:
        """Reset only the Quick Chat ACP session without touching screen-analysis sessions."""
        self._chat_session_id = ""

    def build_acp_prompt_text(self, request: AnalysisRequest) -> str:
        """Build 1-turn prompt text paired with the inline PNG image block."""
        system_rules = build_system_instructions(
            request.mode,
            request.max_actions,
            concise_direct_answer=request.concise_direct_answer,
            study_helper_enabled=request.study_helper_enabled,
        )
        user_context = build_user_prompt_text(request)
        return (
            f"{system_rules}\n\n"
            "FAST-PATH INSTRUCTION: The screenshot is already attached inline as an image. "
            "Do NOT call any tools (do not call view_file/read_file/run_command). "
            "Reply directly in 1 turn with VALID JSON only.\n\n"
            f"{user_context}"
        )

    def build_prompt(self, request: AnalysisRequest) -> str:
        """Build prompt for one-shot `agy -p` fallback (reads workspace capture PNG)."""
        try:
            rel_capture = request.capture_path.relative_to(self.root_dir).as_posix()
        except ValueError:
            rel_capture = str(request.capture_path)

        system_rules = build_system_instructions(
            request.mode,
            request.max_actions,
            concise_direct_answer=request.concise_direct_answer,
            study_helper_enabled=request.study_helper_enabled,
        )
        user_context = build_user_prompt_text(request)
        return (
            f"{system_rules}\n\n"
            f"IMPORTANT TOOL STEP: First call `read_file` on `{rel_capture}` to inspect the "
            "active monitor screenshot. Do NOT edit or create any files and do NOT run shell commands.\n\n"
            f"{user_context}"
        )

    def build_command(self, exe_path: str, prompt: str, conversation_id: str = "") -> list[str]:
        """Construct headless one-shot `agy -p` command arguments (fallback path)."""
        schema_path = self._ensure_schema_file()
        cmd = [
            exe_path,
            "-p",
            prompt,
            "--output-format",
            "json",
            "--disable-slash-commands",
            "--mode",
            "plan",
            "--model",
            self.model,
            "--json-schema",
            str(schema_path),
        ]
        has_effort_suffix = self.model.endswith(("-low", "-medium", "-high", "-xhigh", "-max"))
        if self.effort and not has_effort_suffix:
            cmd.extend(["--effort", self.effort])
        if conversation_id:
            cmd.extend(["--conversation", conversation_id])
        return cmd

    async def warmup(self) -> None:
        """Pre-start the warm `agy acp --stdio` process so triggers have 0 cold-start."""
        async with self._lock:
            try:
                await self._ensure_acp_started()
            except Exception as exc:
                logger.warning("ACP warmup deferred (%s)", exc)

    async def close(self) -> None:
        """Terminate the persistent ACP subprocess cleanly."""
        proc = self._proc
        self._proc = None
        self._session_id = ""
        self._chat_session_id = ""
        if proc is not None and proc.returncode is None:
            try:
                proc.terminate()
                await asyncio.wait_for(proc.wait(), timeout=2.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    async def _ensure_acp_started(self) -> None:
        if self._proc is not None and self._proc.returncode is None:
            return

        exe_path = find_agy_executable(self.agy_path)
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self._proc = await asyncio.create_subprocess_exec(
            exe_path,
            "acp",
            "--stdio",
            "--include-default-customizations=false",
            cwd=str(self.root_dir),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            creationflags=creationflags,
            limit=16 * 1024 * 1024,
        )
        self._rpc_id = 0
        self._session_id = ""

        init_id = self._next_id()
        await self._send_rpc(
            {
                "jsonrpc": "2.0",
                "id": init_id,
                "method": "initialize",
                "params": {"protocolVersion": 1, "clientCapabilities": {}},
            }
        )
        await self._read_until_id(init_id, timeout=20.0)
        logger.info("Warm Antigravity ACP server initialized.")

    async def _send_rpc(self, payload: dict[str, Any]) -> None:
        if self._proc is None or self._proc.stdin is None:
            raise RuntimeError("ACP process stdin unavailable")
        line = json.dumps(payload, ensure_ascii=False) + "\n"
        self._proc.stdin.write(line.encode("utf-8"))
        await self._proc.stdin.drain()

    async def _read_until_id(
        self,
        target_id: int,
        timeout: float,
        collect_chunks: bool = False,
        on_chunk: Callable[[str], None] | None = None,
    ) -> tuple[dict[str, Any], str]:
        if self._proc is None or self._proc.stdout is None:
            raise RuntimeError("ACP process stdout unavailable")

        chunks: list[str] = []

        async def _pump() -> dict[str, Any]:
            assert self._proc is not None and self._proc.stdout is not None
            while True:
                raw = await self._proc.stdout.readline()
                if not raw:
                    raise RuntimeError("ACP server closed stdout unexpectedly")
                text_line = raw.decode("utf-8", errors="replace").strip()
                if not text_line:
                    continue
                msg = json.loads(text_line)

                if collect_chunks and msg.get("method") == "session/update":
                    update = (msg.get("params") or {}).get("update") or {}
                    if update.get("sessionUpdate") == "agent_message_chunk":
                        content = update.get("content") or {}
                        if content.get("type") == "text" and content.get("text"):
                            delta = str(content["text"])
                            chunks.append(delta)
                            if on_chunk is not None:
                                try:
                                    on_chunk(delta)
                                except Exception:
                                    pass

                if msg.get("id") == target_id:
                    if "error" in msg and msg["error"] is not None:
                        raise RuntimeError(f"ACP error: {msg['error']}")
                    return msg

        result_msg = await asyncio.wait_for(_pump(), timeout=timeout)
        return result_msg, "".join(chunks)

    async def _create_acp_session(self) -> str:
        """Create and configure a fresh ACP session pinned to self.model."""
        new_id = self._next_id()
        await self._send_rpc(
            {
                "jsonrpc": "2.0",
                "id": new_id,
                "method": "session/new",
                "params": {"cwd": str(self.root_dir), "mcpServers": []},
            }
        )
        new_resp, _ = await self._read_until_id(new_id, timeout=20.0)
        session_id = str((new_resp.get("result") or {}).get("sessionId", "")).strip()
        if not session_id:
            raise RuntimeError("ACP session/new did not return sessionId")

        model_id = self._next_id()
        await self._send_rpc(
            {
                "jsonrpc": "2.0",
                "id": model_id,
                "method": "session/set_model",
                "params": {"sessionId": session_id, "modelId": self.model},
            }
        )
        await self._read_until_id(model_id, timeout=15.0)
        return session_id

    async def _get_or_create_session(self) -> str:
        if self.reuse_session and self._session_id:
            return self._session_id

        session_id = await self._create_acp_session()
        if self.reuse_session:
            self._session_id = session_id
            self.save_conversation_id(session_id)
        return session_id

    async def _get_or_create_chat_session(self) -> tuple[str, bool]:
        """Return (chat_session_id, is_fresh) for persistent Quick Chat discussions."""
        if self._chat_session_id:
            return self._chat_session_id, False
        self._chat_session_id = await self._create_acp_session()
        return self._chat_session_id, True

    def _build_chat_prompt_text(
        self,
        message: str,
        is_fresh_session: bool,
        history: list[dict[str, str]] | None = None,
        has_image: bool = False,
        study_helper_enabled: bool = False,
    ) -> str:
        """Compose a conversational prompt, seeding system instructions & prior turns on fresh sessions."""
        msg = message.strip()
        screen_note = (
            "\n\n[User melampirkan tangkapan layar saat ini untuk bahan diskusi.]"
            if has_image
            else ""
        )
        if not is_fresh_session:
            return f"{msg}{screen_note}"

        parts = [build_quick_chat_system_prompt(study_helper_enabled=study_helper_enabled)]
        if history:
            transcript_lines = []
            for item in history[-12:]:
                role = "User" if item.get("role") == "user" else "SYLVA"
                text = str(item.get("text", "")).strip()
                if text:
                    transcript_lines.append(f"{role}: {text}")
            if transcript_lines:
                parts.append("Riwayat diskusi sebelumnya:\n" + "\n".join(transcript_lines))
        parts.append(f"Pesan User terbaru:\n{msg}{screen_note}")
        return "\n\n".join(parts)

    async def stream_chat(
        self,
        message: str,
        history: list[dict[str, str]] | None = None,
        png_bytes: bytes = b"",
        on_chunk: Callable[[str], None] | None = None,
        study_helper_enabled: bool = False,
    ) -> str:
        """Send a Quick Chat message on a dedicated ACP session and stream incremental text deltas."""
        clean_msg = message.strip()
        if not clean_msg:
            return ""

        async def _send_once(force_fresh: bool = False) -> str:
            async with self._lock:
                if force_fresh:
                    self._chat_session_id = ""
                await self._ensure_acp_started()
                chat_sid, is_fresh = await self._get_or_create_chat_session()
                prompt_text = self._build_chat_prompt_text(
                    clean_msg,
                    is_fresh_session=is_fresh,
                    history=history,
                    has_image=bool(png_bytes),
                    study_helper_enabled=study_helper_enabled,
                )
                prompt_blocks: list[dict[str, Any]] = [{"type": "text", "text": prompt_text}]
                if png_bytes:
                    b64_png = base64.b64encode(png_bytes).decode("ascii")
                    prompt_blocks.append({"type": "image", "data": b64_png, "mimeType": "image/png"})

                prompt_id = self._next_id()
                await self._send_rpc(
                    {
                        "jsonrpc": "2.0",
                        "id": prompt_id,
                        "method": "session/prompt",
                        "params": {
                            "sessionId": chat_sid,
                            "prompt": prompt_blocks,
                        },
                    }
                )
                _, response_text = await self._read_until_id(
                    prompt_id,
                    timeout=float(self.timeout_seconds),
                    collect_chunks=True,
                    on_chunk=on_chunk,
                )
                return clean_plain_text(response_text)

        try:
            return await _send_once(force_fresh=False)
        except Exception as exc:
            logger.warning("Quick Chat ACP turn failed (%s); resetting ACP session and retrying.", exc)
            await self.close()
            return await _send_once(force_fresh=True)

    async def _analyze_via_acp(self, request: AnalysisRequest) -> AnalysisResult:
        async with self._lock:
            await self._ensure_acp_started()
            session_id = await self._get_or_create_session()
            prompt_text = self.build_acp_prompt_text(request)
            prompt_blocks: list[dict[str, Any]] = [{"type": "text", "text": prompt_text}]
            if request.png_bytes:
                b64_png = base64.b64encode(request.png_bytes).decode("ascii")
                prompt_blocks.append({"type": "image", "data": b64_png, "mimeType": "image/png"})

            prompt_id = self._next_id()
            await self._send_rpc(
                {
                    "jsonrpc": "2.0",
                    "id": prompt_id,
                    "method": "session/prompt",
                    "params": {
                        "sessionId": session_id,
                        "prompt": prompt_blocks,
                    },
                }
            )
            _, response_text = await self._read_until_id(
                prompt_id,
                timeout=float(self.timeout_seconds),
                collect_chunks=True,
            )
            return parse_analysis_result(response_text)

    async def _invoke_cli(self, cmd: list[str]) -> dict:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=str(self.root_dir),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            creationflags=creationflags,
        )
        try:
            stdout_b, stderr_b = await asyncio.wait_for(
                proc.communicate(),
                timeout=float(self.timeout_seconds),
            )
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            raise TimeoutError(f"agy CLI melewati batas waktu {self.timeout_seconds}s")

        stdout_text = stdout_b.decode("utf-8", errors="replace").strip()
        stderr_text = stderr_b.decode("utf-8", errors="replace").strip()

        if proc.returncode != 0:
            raise RuntimeError(f"agy CLI exit {proc.returncode}: {stderr_text or stdout_text}")

        return self._extract_cli_json(stdout_text)

    @staticmethod
    def _extract_cli_json(stdout_text: str) -> dict:
        return _extract_json_payload(stdout_text)

    async def _analyze_via_oneshot_cli(self, request: AnalysisRequest) -> AnalysisResult:
        exe_path = find_agy_executable(self.agy_path)
        prompt = self.build_prompt(request)
        conv_id = self.get_saved_conversation_id()

        try:
            payload = await self._invoke_cli(self.build_command(exe_path, prompt, conv_id))
        except Exception as exc:
            if conv_id:
                logger.warning("Resuming agy session %s failed (%s); starting fresh session.", conv_id, exc)
                self.reset_session()
                payload = await self._invoke_cli(self.build_command(exe_path, prompt, ""))
            else:
                raise

        new_conv_id = str(payload.get("conversation_id", "") or "").strip()
        if new_conv_id:
            self.save_conversation_id(new_conv_id)

        structured = payload.get("structured_output")
        if isinstance(structured, dict):
            return sanitize_analysis_result(AnalysisResult.model_validate(structured))

        raw_response = str(payload.get("response", "") or "")
        return parse_analysis_result(raw_response)

    async def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        """Analyze screen via warm ACP server (1-turn inline image), falling back to one-shot CLI."""
        try:
            try:
                return await self._analyze_via_acp(request)
            except Exception as acp_exc:
                logger.warning("ACP fast-path failed (%s); resetting ACP and trying fallback.", acp_exc)
                await self.close()
                return await self._analyze_via_oneshot_cli(request)
        except Exception as exc:
            logger.warning("agy CLI failed (%s); checking fallback.", exc)
            if self.fallback is not None:
                return await self.fallback.analyze(request)
            raise
