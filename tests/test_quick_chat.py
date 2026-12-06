"""Tests for QuickChatStore persistence, ACP multi-turn streaming chat, and QuickChatWindow UI."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

from sylva.brain.agy_adapter import AgyCliBrain
from sylva.brain.chat_store import QuickChatStore
from sylva.config import OperatingMode, load_config
from sylva.ui.quick_chat import QuickChatWindow, _ChatBubble


def _get_qapp() -> QApplication:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    return QApplication.instance() or QApplication([])


def test_quick_chat_store_persists_trims_and_clears(tmp_path: Path) -> None:
    chat_file = tmp_path / "quick_chat.json"
    store = QuickChatStore(chat_file=chat_file, max_turns=2)

    store.append("user", "Halo SYLVA")
    store.append("assistant", "Halo! Ada yang ingin didiskusikan?")
    store.append("user", "Bahas ide arsitektur")
    store.append("assistant", "Silakan ceritakan idenya.")
    store.append("user", "Pesan kelima")

    msgs = store.list_messages()
    # max_turns=2 keeps last 4 messages
    assert len(msgs) == 4
    assert msgs[0].text == "Halo! Ada yang ingin didiskusikan?"
    assert msgs[-1].text == "Pesan kelima"

    reloaded = QuickChatStore(chat_file=chat_file, max_turns=2)
    assert [m.text for m in reloaded.list_messages()] == [m.text for m in msgs]

    reloaded.clear()
    assert reloaded.list_messages() == []


@pytest.mark.asyncio
async def test_agy_stream_chat_isolates_session_and_streams_chunks(tmp_path: Path) -> None:
    brain = AgyCliBrain(root_dir=tmp_path, model="gemini-4-hydrogen-high", reuse_session=True)
    brain._session_id = "screen-analysis-sid"

    sent_rpcs: list[dict[str, Any]] = []
    session_counter = 0

    class FakeStdin:
        def write(self, data: bytes) -> None:
            sent_rpcs.append(json.loads(data.decode("utf-8")))

        async def drain(self) -> None:
            return None

    class FakeStdout:
        def __init__(self) -> None:
            self._lines: list[bytes] = []

        def feed_reply(self, req_id: int, chunks: list[str]) -> None:
            for ch in chunks:
                event = {
                    "jsonrpc": "2.0",
                    "method": "session/update",
                    "params": {
                        "update": {
                            "sessionUpdate": "agent_message_chunk",
                            "content": {"type": "text", "text": ch},
                        }
                    },
                }
                self._lines.append((json.dumps(event) + "\n").encode("utf-8"))
            self._lines.append((json.dumps({"jsonrpc": "2.0", "id": req_id, "result": {}}) + "\n").encode("utf-8"))

        async def readline(self) -> bytes:
            if not self._lines:
                return b""
            return self._lines.pop(0)

    fake_stdout = FakeStdout()

    class FakeProc:
        returncode = None
        stdin = FakeStdin()
        stdout = fake_stdout

    brain._proc = FakeProc()  # type: ignore[assignment]

    async def fake_send_rpc(payload: dict[str, Any]) -> None:
        nonlocal session_counter
        sent_rpcs.append(payload)
        method = payload.get("method")
        req_id = int(payload["id"])
        if method == "session/new":
            session_counter += 1
            fake_stdout._lines.append(
                (
                    json.dumps({"jsonrpc": "2.0", "id": req_id, "result": {"sessionId": f"chat-sid-{session_counter}"}})
                    + "\n"
                ).encode("utf-8")
            )
        elif method == "session/set_model":
            fake_stdout._lines.append((json.dumps({"jsonrpc": "2.0", "id": req_id, "result": {}}) + "\n").encode("utf-8"))
        elif method == "session/prompt":
            if session_counter == 1 and len([r for r in sent_rpcs if r.get("method") == "session/prompt"]) == 1:
                fake_stdout.feed_reply(req_id, ["Tentu, ", "**mari** ", "diskusikan!"])
            else:
                fake_stdout.feed_reply(req_id, ["Lanjut langkah ", "berikutnya."])

    brain._send_rpc = fake_send_rpc  # type: ignore[method-assign]

    streamed: list[str] = []
    reply1 = await brain.stream_chat(
        message="Bantu brainstorming UI",
        history=[{"role": "user", "text": "Halo"}, {"role": "assistant", "text": "Hai"}],
        on_chunk=streamed.append,
    )
    assert streamed == ["Tentu, ", "**mari** ", "diskusikan!"]
    assert reply1 == "Tentu, mari diskusikan!"
    assert brain._chat_session_id == "chat-sid-1"
    assert brain._session_id == "screen-analysis-sid"

    # Second turn reuses chat-sid-1 without creating another session or resending system instructions
    reply2 = await brain.stream_chat(message="Terus bagaimana layoutnya?")
    assert reply2 == "Lanjut langkah berikutnya."
    assert len([r for r in sent_rpcs if r.get("method") == "session/new"]) == 1
    second_prompt_text = [r for r in sent_rpcs if r.get("method") == "session/prompt"][1]["params"]["prompt"][0]["text"]
    assert second_prompt_text == "Terus bagaimana layoutnya?"

    brain.reset_chat_session()
    assert brain._chat_session_id == ""
    assert brain._session_id == "screen-analysis-sid"


def test_quick_chat_window_streaming_shortcuts_and_reset(tmp_path: Path) -> None:
    app = _get_qapp()
    cfg = load_config(root_dir=Path(__file__).resolve().parents[1])
    assert cfg.hotkeys.quick_chat == "Ctrl+Alt+D"
    assert cfg.quick_chat.include_screen_by_default is False

    store = QuickChatStore(chat_file=tmp_path / "chat.json", max_turns=10)
    store.append("user", "Pesan lama")
    store.append("assistant", "Balasan lama")

    sent: list[tuple[str, bool, bytes]] = []
    reset_calls: list[bool] = []

    win = QuickChatWindow(
        mode=OperatingMode.READ_ONLY,
        model_name=cfg.model,
        include_screen_default=False,
        initial_messages=store.list_messages(),
        on_send=lambda text, inc, png: sent.append((text, inc, png)),
        on_reset=lambda: reset_calls.append(True),
    )

    bubbles = win.findChildren(_ChatBubble)
    assert len(bubbles) == 2

    # Shift+Enter inserts newline without sending
    win.input_box.setPlainText("Baris 1")
    shift_enter = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    win.input_box.keyPressEvent(shift_enter)
    assert sent == []

    # Plain Enter submits current text and creates streaming assistant bubble
    enter_ev = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier)
    win.input_box.keyPressEvent(enter_ev)
    assert sent == [("Baris 1", False, b"")]
    assert len(win.findChildren(_ChatBubble)) == 4

    win.chunk_received.emit("Halo ")
    win.chunk_received.emit("**dunia**")
    win.reply_finished.emit("Halo dunia")
    app.processEvents()

    assistant_bubbles = [b for b in win.findChildren(_ChatBubble) if b._copy_btn is not None]
    last_bubble = assistant_bubbles[-1]
    assert last_bubble.body_label.text() == "Halo dunia"
    assert last_bubble._copy_pill is not None
    assert last_bubble._copy_pill.isHidden() is True
    last_bubble._hovered = True
    last_bubble._sync_copy_visibility()
    assert last_bubble._copy_pill.isHidden() is False
    last_bubble._hovered = False
    last_bubble._sync_copy_visibility()
    assert last_bubble._copy_pill.isHidden() is True

    # Toggle visibility keeps bubbles, Reset clears them
    win.show()
    win.toggle_visibility()
    assert win.isVisible() is False
    win.toggle_visibility()
    assert win.isVisible() is True

    win.reset_btn.click()
    app.processEvents()
    assert reset_calls == [True]
    assert len(win.findChildren(_ChatBubble)) == 0
    win.close()


def test_quick_chat_clipboard_image_paste_and_collapse(tmp_path: Path) -> None:
    from PySide6.QtCore import QMimeData
    from PySide6.QtGui import QImage

    app = _get_qapp()
    sent: list[tuple[str, bool, bytes]] = []

    win = QuickChatWindow(
        mode=OperatingMode.READ_ONLY,
        model_name="gemini-4-hydrogen-low",
        include_screen_default=False,
        initial_messages=[],
        on_send=lambda text, inc, png: sent.append((text, inc, png)),
        on_reset=lambda: None,
    )
    win.show()
    app.processEvents()

    # Collapse / minimize-in-place keeps bottom edge anchored (collapses downward)
    expanded_h = win.height()
    expanded_top = win.y()
    expanded_bottom = win.y() + win.height()
    assert win.is_collapsed() is False
    win.collapse_btn.click()
    app.processEvents()
    assert win.isVisible() is True
    assert win.is_collapsed() is True
    assert win.well.isVisible() is False
    assert win.composer_well.isVisible() is False
    assert win.height() < expanded_h
    assert win.esc_cap.height() <= 24
    assert win.y() > expanded_top
    assert abs((win.y() + win.height()) - expanded_bottom) <= 2

    # Expand back restores full height and upward from bottom edge
    win.collapse_btn.click()
    app.processEvents()
    assert win.is_collapsed() is False
    assert win.well.isVisible() is True
    assert win.composer_well.isVisible() is True
    assert win.height() == expanded_h
    assert abs((win.y() + win.height()) - expanded_bottom) <= 2

    # Paste image from QMimeData (simulates Ctrl+V with copied image)
    img = QImage(32, 24, QImage.Format.Format_RGBA8888)
    img.fill(0xFF336699)
    mime = QMimeData()
    mime.setImageData(img)
    win.input_box.insertFromMimeData(mime)
    app.processEvents()

    assert win.attachment_bar.isVisible() is True
    assert len(win._pasted_png_bytes) > 0

    # Sending with pasted image and empty text uses default prompt and clears attachment
    win.send_btn.click()
    app.processEvents()
    assert len(sent) == 1
    assert sent[0][0] == "Jelaskan gambar ini."
    assert sent[0][1] is False
    assert len(sent[0][2]) > 0
    assert win.attachment_bar.isVisible() is False
    assert win._pasted_png_bytes == b""
    win.close()
