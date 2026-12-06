"""Persistent conversation history store for the Quick Chat Bot."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field


class ChatMessage(BaseModel):
    """Single message entry in a Quick Chat discussion thread."""

    role: Literal["user", "assistant"]
    text: str
    timestamp: float = Field(default_factory=time.time)
    had_screenshot: bool = False


class QuickChatStore:
    """Thread-safe JSON-backed chat history store with bounded capacity."""

    def __init__(self, chat_file: Path | None = None, max_turns: int = 30) -> None:
        self.chat_file = chat_file
        self.max_turns = max(2, int(max_turns))
        self._lock = threading.Lock()
        self._messages: list[ChatMessage] = []
        self._load()

    def _load(self) -> None:
        if not self.chat_file or not self.chat_file.exists():
            return
        try:
            raw = json.loads(self.chat_file.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                self._messages = [ChatMessage.model_validate(item) for item in raw]
                self._trim_locked()
        except Exception:
            self._messages = []

    def _trim_locked(self) -> None:
        max_messages = self.max_turns * 2
        if len(self._messages) > max_messages:
            self._messages = self._messages[-max_messages:]

    def _save_locked(self) -> None:
        if not self.chat_file:
            return
        self.chat_file.parent.mkdir(parents=True, exist_ok=True)
        payload = [msg.model_dump() for msg in self._messages]
        self.chat_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def list_messages(self) -> list[ChatMessage]:
        """Return a shallow copy of stored messages in chronological order."""
        with self._lock:
            return [msg.model_copy() for msg in self._messages]

    def append(
        self,
        role: Literal["user", "assistant"],
        text: str,
        had_screenshot: bool = False,
    ) -> ChatMessage:
        """Append a chat message, trim to max_turns*2, and persist."""
        msg = ChatMessage(
            role=role,
            text=text.strip(),
            timestamp=time.time(),
            had_screenshot=had_screenshot,
        )
        with self._lock:
            self._messages.append(msg)
            self._trim_locked()
            self._save_locked()
        return msg

    def set_max_turns(self, max_turns: int) -> None:
        """Update bounded capacity cleanly."""
        with self._lock:
            self.max_turns = max(2, int(max_turns))
            self._trim_locked()
            self._save_locked()

    def clear(self) -> None:
        """Erase all stored discussion messages."""
        with self._lock:
            self._messages.clear()
            self._save_locked()
