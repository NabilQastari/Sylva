"""Short-term sliding memory for continuity across consecutive triggers."""

from __future__ import annotations

import json
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


class MemoryTurn(BaseModel):
    """Single compact interaction stored in short-term memory."""

    timestamp: float = Field(default_factory=time.time)
    window_title: str = ""
    process_name: str = ""
    user_prompt: str = ""
    summary: str = ""
    actions_taken: list[str] = Field(default_factory=list)


class SlidingMemory:
    """Thread-safe sliding memory with TTL eviction and optional app-switch reset."""

    def __init__(
        self,
        memory_file: Path | None = None,
        max_turns: int = 5,
        ttl_seconds: int = 600,
        reset_on_app_switch: bool = False,
    ) -> None:
        self.memory_file = memory_file
        self.max_turns = max(0, max_turns)
        self.ttl_seconds = max(1, ttl_seconds)
        self.reset_on_app_switch = reset_on_app_switch
        self._lock = threading.Lock()
        self._turns: deque[MemoryTurn] = deque(maxlen=max(1, self.max_turns) if self.max_turns else 1)
        self._load()

    def _load(self) -> None:
        if not self.memory_file or not self.memory_file.exists():
            return
        try:
            raw = json.loads(self.memory_file.read_text(encoding="utf-8"))
            for item in raw:
                self._turns.append(MemoryTurn.model_validate(item))
            self._prune_expired_locked(now=time.time())
        except Exception:
            self._turns.clear()

    def _save_locked(self) -> None:
        if not self.memory_file:
            return
        self.memory_file.parent.mkdir(parents=True, exist_ok=True)
        payload = [turn.model_dump() for turn in self._turns]
        self.memory_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def _prune_expired_locked(self, now: float) -> None:
        cutoff = now - self.ttl_seconds
        while self._turns and self._turns[0].timestamp < cutoff:
            self._turns.popleft()

    def get_context(self, current_process: str = "", now: float | None = None) -> list[dict[str, Any]]:
        """Return active memory turns, resetting if TTL expired or app switched (when enabled)."""
        if self.max_turns == 0:
            return []
        ts = now if now is not None else time.time()
        with self._lock:
            self._prune_expired_locked(ts)
            if (
                self.reset_on_app_switch
                and current_process
                and self._turns
                and self._turns[-1].process_name
                and self._turns[-1].process_name.lower() != current_process.lower()
            ):
                self._turns.clear()
                self._save_locked()
                return []
            return [
                {
                    "window_title": t.window_title,
                    "process_name": t.process_name,
                    "user_prompt": t.user_prompt,
                    "summary": t.summary,
                    "actions_taken": t.actions_taken,
                }
                for t in self._turns
            ]

    def record_turn(self, turn: MemoryTurn) -> None:
        """Append a new turn and persist to disk."""
        if self.max_turns == 0:
            return
        with self._lock:
            self._prune_expired_locked(turn.timestamp)
            self._turns.append(turn)
            self._save_locked()

    def clear(self) -> None:
        """Clear all stored short-term turns."""
        with self._lock:
            self._turns.clear()
            self._save_locked()
