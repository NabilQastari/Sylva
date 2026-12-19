"""Main application orchestrator connecting hotkeys, capture, AI brain, safety, and UI."""

from __future__ import annotations

import asyncio
import logging
import queue
import sys
import threading
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable

import pyperclip

if TYPE_CHECKING:
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    from sylva.ui.companion_widget import DesktopCompanionWidget

from sylva.brain.agy_adapter import AgyCliBrain
from sylva.brain.antigravity_adapter import AntigravityBrain
from sylva.brain.base import AnalysisRequest, AnalysisResult, BrainAdapter, clean_plain_text
from sylva.brain.chat_store import QuickChatStore
from sylva.brain.gemini_fallback import GeminiFallbackBrain
from sylva.brain.memory import MemoryTurn, SlidingMemory
from sylva.capture.screen import ScreenCaptureResult, capture_active_monitor, enable_dpi_awareness
from sylva.capture.uia import WindowContextSnapshot, capture_foreground_uia
from sylva import config as config_mod
from sylva.config import AppConfig, OperatingMode, VisualMode, load_config, save_config
from sylva.storage import StorageManager, configure_logging
from sylva.system.autostart import is_autostart_enabled, set_autostart_enabled
from sylva.system.executor import ActionExecutor
from sylva.system.hotkeys import GlobalHotkeyManager
from sylva.system.input_watcher import GlobalInputStopWatcher
from sylva.system.safety import SafetyDecision, SafetyGuard
from sylva.ui.app_icon import apply_windows_app_id, load_app_icon
from sylva.ui.detail_popup import show_detail_popup
from sylva.ui.quick_chat import QuickChatWindow
from sylva.ui.quick_prompt import show_quick_prompt_bar
from sylva.ui.settings_window import show_settings_window
from sylva.ui.toast import ToastNotifier
from sylva.ui.tray import TrayController

logger = logging.getLogger("sylva.app")


@dataclass(slots=True)
class PendingInteraction:
    """Stores context for toast callbacks (Copy, Detail, Run, Cancel)."""

    request_id: str
    capture: ScreenCaptureResult
    uia: WindowContextSnapshot
    result: AnalysisResult
    decision: SafetyDecision
    user_prompt: str


def build_brain(config: AppConfig) -> BrainAdapter:
    """Instantiate primary AI brain adapter with optional Gemini fallback."""
    fallback = (
        GeminiFallbackBrain(api_key=config.gemini_api_key, model=config.fallback_model)
        if config.enable_fallback and config.gemini_api_key
        else None
    )
    if config.ai_provider == "gemini":
        return GeminiFallbackBrain(api_key=config.gemini_api_key, model=config.model)
    if config.ai_provider == "antigravity":
        return AntigravityBrain(
            root_dir=config.root_dir,
            model=config.model,
            api_key=config.gemini_api_key,
            gcp_project=config.gcp_project,
            gcp_location=config.gcp_location,
            fallback=fallback,
        )
    return AgyCliBrain(
        root_dir=config.root_dir,
        model=config.model,
        agy_path=config.agy_path,
        effort=config.agy_effort,
        reuse_session=config.agy_reuse_session,
        timeout_seconds=config.agy_timeout_seconds,
        fallback=fallback,
    )


class _VisualModeNotifier:
    """Routes ToastNotifier calls to Desktop Companion bubbles when VisualMode is desktop_companion."""

    def __init__(self, app: "SylvaApp", fallback_notifier: ToastNotifier) -> None:
        self._app = app
        self._fallback = fallback_notifier

    def _use_companion(self) -> bool:
        return (
            self._app.config.visual_mode == VisualMode.DESKTOP_COMPANION
            and self._app._companion is not None
        )

    def _is_allowed_quiet_tray_info(self, title: str, message: str) -> bool:
        if "Aktif" in title or "Pengaturan Disimpan" in title:
            return True
        if "masih berjalan" in message:
            return True
        return False

    def notify_info(self, title: str, message: str, short_duration: bool = True) -> None:
        if not self._use_companion():
            if not self._is_allowed_quiet_tray_info(title, message):
                return
            self._fallback.notify_info(title=title, message=message, short_duration=short_duration)
            return

        if "Menganalisis" in title:
            self._app._enqueue_ui(
                lambda: self._app._companion and self._app._companion.set_thinking(True, "...")
            )
            return

        mode_now = self._app.get_mode()
        self._app._enqueue_ui(
            lambda: self._app._companion
            and self._app._companion.show_output_bubble(
                title=title,
                summary=message,
                mode=mode_now,
                full_text=message,
                show_actions_row=False,
                duration_ms=2600 if short_duration else None,
            )
        )

    def notify_answer(
        self,
        title: str,
        summary: str,
        request_id: str,
        on_action: Callable[[str, str], None],
    ) -> None:
        if not self._use_companion():
            self._fallback.notify_answer(title=title, summary=summary, request_id=request_id, on_action=on_action)
            return

        full_text = self._app.get_pending_full_answer(request_id) or summary
        mode_now = self._app.get_mode()
        self._app._enqueue_ui(
            lambda: self._app._companion
            and self._app._companion.show_output_bubble(
                title=title,
                summary=summary,
                mode=mode_now,
                full_text=full_text,
                show_actions_row=True,
                on_detail=lambda: on_action("detail", request_id),
            )
        )

    def notify_confirm_actions(
        self,
        title: str,
        summary: str,
        action_count: int,
        request_id: str,
        on_action: Callable[[str, str], None],
    ) -> None:
        if not self._use_companion():
            self._fallback.notify_confirm_actions(
                title=title,
                summary=summary,
                action_count=action_count,
                request_id=request_id,
                on_action=on_action,
            )
            return

        full_text = self._app.get_pending_full_answer(request_id) or summary
        mode_now = self._app.get_mode()
        self._app._enqueue_ui(
            lambda: self._app._companion
            and self._app._companion.show_output_bubble(
                title=title,
                summary=summary,
                mode=mode_now,
                full_text=full_text,
                show_actions_row=True,
                on_detail=lambda: on_action("detail", request_id),
                action_count=action_count,
                on_run=lambda: on_action("run", request_id),
                on_cancel=lambda: on_action("cancel", request_id),
                duration_ms=8000,
            )
        )


class SylvaApp:
    """Coordinates background screen analysis, mode state, and Windows UI delivery."""

    def __init__(
        self,
        config: AppConfig,
        brain: BrainAdapter | None = None,
        notifier: ToastNotifier | None = None,
    ) -> None:
        self.config = config
        allowed = config_mod.AVAILABLE_MODES
        self.mode = config.default_mode if config.default_mode in allowed else allowed[0]
        self._mode_lock = threading.Lock()
        self._busy_lock = threading.Lock()
        self._pending: dict[str, PendingInteraction] = {}
        self._pending_lock = threading.Lock()
        self._ui_queue: queue.Queue[Callable[[], None]] = queue.Queue()

        self.storage = StorageManager(
            captures_dir=config.captures_dir,
            logs_dir=config.logs_dir,
            max_saved_captures=config.capture.max_saved_captures,
        )
        self.memory = SlidingMemory(
            memory_file=config.memory_dir / "session.json",
            max_turns=config.memory.max_turns,
            ttl_seconds=config.memory.ttl_seconds,
            reset_on_app_switch=config.memory.reset_on_app_switch,
        )
        self.chat_store = QuickChatStore(
            chat_file=config.memory_dir / "quick_chat.json",
            max_turns=config.quick_chat.max_history_turns,
        )
        self.safety = SafetyGuard(
            max_actions_per_trigger=config.safety.max_actions_per_trigger,
            require_confirm_high_risk=config.safety.require_confirm_high_risk,
        )
        self.executor = ActionExecutor(
            safety=self.safety,
            step_delay_seconds=config.safety.step_delay_seconds,
        )
        self.brain = brain or build_brain(config)
        self._base_notifier = notifier or ToastNotifier(
            aumid=config.notifications.aumid,
            display_name=config.app_display_name,
        )
        self.notifier = _VisualModeNotifier(self, self._base_notifier)

        self._async_loop: asyncio.AbstractEventLoop | None = None
        self._async_thread: threading.Thread | None = None
        self._hotkeys = GlobalHotkeyManager()
        self._tray: TrayController | None = None
        self._qt_app: QApplication | None = None
        self._ui_timer: QTimer | None = None
        self._chat_window: QuickChatWindow | None = None
        self._companion: DesktopCompanionWidget | None = None
        self._shutdown_lock = threading.Lock()
        self._qt_shutdown_bridge = None
        self._whiplash_active = False
        self._whiplash_variant = "manual"
        self._input_stop_watcher = GlobalInputStopWatcher(on_stop=self.stop_whiplash_auto_mode)
        self._running = False

    def get_pending_full_answer(self, request_id: str) -> str:
        """Return stored full_answer for a pending interaction request_id if available."""
        with self._pending_lock:
            interaction = self._pending.get(request_id)
        if interaction is None:
            return ""
        return interaction.result.full_answer

    def sync_visual_mode_ui(self) -> DesktopCompanionWidget | None:
        """Create/show or tear down the Desktop Companion widget on the Qt UI thread."""
        if self.config.visual_mode == VisualMode.DESKTOP_COMPANION:
            from sylva.ui.companion_renderer import set_active_companion_palette

            set_active_companion_palette(self.config.companion.palette)
            created = False
            if self._companion is None:
                from sylva.ui.companion_widget import DesktopCompanionWidget

                self._companion = DesktopCompanionWidget()
                self._companion.set_default_anchor_immediate(self.config.companion.default_anchor)
                created = True
            self._companion.set_palette(self.config.companion.palette)
            self._companion.configure_whiplash(
                root_dir=self.config.root_dir,
                whip_length_px=self.config.whiplash_skill.whip_length_px,
                gravity_scale=self.config.whiplash_skill.gravity_scale,
                sfx_enabled=self.config.whiplash_skill.sfx_enabled,
                auto_interval_sec=self.config.whiplash_skill.auto_interval_sec,
            )
            self._companion.configure_idle_play(
                enabled=self.config.companion.idle_play_enabled,
                min_seconds=float(self.config.companion.idle_play_min_seconds),
                max_seconds=float(self.config.companion.idle_play_max_seconds),
                sleep_enabled=self.config.companion.sleep_enabled,
                sleep_after_seconds=float(self.config.companion.sleep_after_seconds),
                suppressed_fn=lambda: self._whiplash_active,
            )
            if not self.config.whiplash_skill.enabled:
                self._whiplash_active = False
                self._whiplash_variant = "manual"
                self._input_stop_watcher.stop()
            variant_now = self._whiplash_variant
            on_stop_cb = self.stop_whiplash_auto_mode if variant_now == "auto_jump" else None
            self._companion.set_whiplash_active(
                self._whiplash_active,
                variant=variant_now,
                on_auto_stop=on_stop_cb,
            )
            if not self._whiplash_active:
                if created:
                    self._companion.spawn_at_default(show_now=True)
                elif self.config.companion.default_anchor != self._companion.default_anchor:
                    self._companion.request_default_anchor(self.config.companion.default_anchor)
            if self._chat_window is not None:
                self._chat_window.set_companion_theme(True, force=True)
                self._companion.attach_quick_chat(self._chat_window)
                if self._chat_window.isVisible() and not self._whiplash_active:
                    self._chat_window.anchor_to_rect(self._companion.visual_anchor_rect())
            return self._companion

        self._whiplash_active = False
        self._whiplash_variant = "manual"
        self._input_stop_watcher.stop()
        if self._companion is not None:
            self._companion.shutdown()
            self._companion = None
        if self._chat_window is not None:
            self._chat_window.set_companion_theme(False)
            self._chat_window.clear_anchor()
        return None

    def get_mode(self) -> OperatingMode:
        with self._mode_lock:
            return self.mode

    def set_mode(self, new_mode: OperatingMode, notify: bool = True) -> None:
        allowed = config_mod.AVAILABLE_MODES
        if new_mode not in allowed:
            locked_mode = allowed[0]
            with self._mode_lock:
                self.mode = locked_mode
            if self._tray:
                self._tray.refresh_mode(locked_mode)
            logger.info("Mode %s is disabled; keeping %s", new_mode.value, locked_mode.value)
            if notify:
                self.notifier.notify_info(
                    title=f"{self.config.app_display_name}: Mode Read-Only",
                    message="SYLVA hanya mendukung mode Read-Only (otomasi perangkat milik F.A.U.Z.I.H.).",
                )
            return

        with self._mode_lock:
            self.mode = new_mode
        if self._tray:
            self._tray.refresh_mode(new_mode)
        logger.info("Switched operating mode to %s", new_mode.value)
        if notify:
            self.notifier.notify_info(
                title=f"{self.config.app_display_name}: Mode Diubah",
                message=f"Mode aktif: {new_mode.display_label}",
            )

    def cycle_mode(self) -> None:
        allowed = config_mod.AVAILABLE_MODES
        if len(allowed) <= 1:
            self.notifier.notify_info(
                title=f"{self.config.app_display_name}: Mode Read-Only",
                message="SYLVA beroperasi dalam mode Read-Only (otomasi perangkat milik F.A.U.Z.I.H.).",
            )
            return
        next_m = self.get_mode().next_mode(allowed)
        self.set_mode(next_m, notify=True)

    def trigger_emergency_stop(self) -> None:
        self.safety.trigger_abort()
        if self._whiplash_active:
            self._whiplash_active = False
            self._whiplash_variant = "manual"
            self._input_stop_watcher.stop()
            if self._companion is not None:
                self._enqueue_ui(lambda: self._companion and self._companion.set_whiplash_active(False))
            if self._tray:
                self._tray.refresh_mode(self.get_mode())
        logger.warning("Emergency stop triggered by user")
        self.notifier.notify_info(
            title=f"{self.config.app_display_name}: Emergency Stop",
            message="Eksekusi aksi dihentikan segera.",
        )

    def toggle_whiplash_mode(self) -> None:
        """Toggle manual Desktop Companion Whiplash Mode ON/OFF from global hotkey or tray."""
        if not self.config.whiplash_skill.enabled:
            self.notifier.notify_info(
                title=f"{self.config.app_display_name}: Whiplash Nonaktif",
                message="Aktifkan dulu Whiplash Mode di Settings -> Skills Mode.",
            )
            return
        if self.config.visual_mode != VisualMode.DESKTOP_COMPANION or self._companion is None:
            self.notifier.notify_info(
                title=f"{self.config.app_display_name}: Whiplash Mode",
                message="Whiplash Mode hanya tersedia saat Visual Mode = Desktop Companion.",
            )
            return
        self._input_stop_watcher.stop()
        if self._whiplash_active and self._whiplash_variant == "manual":
            self._whiplash_active = False
            self._whiplash_variant = "manual"
            self._enqueue_ui(lambda: self._companion and self._companion.set_whiplash_active(False))
        elif self._companion and self._companion.is_peak_emotion:
            return
        else:
            self._whiplash_active = True
            self._whiplash_variant = "manual"
            self._enqueue_ui(
                lambda: self._companion and self._companion.set_whiplash_active(True, variant="manual")
            )
        if self._tray:
            self._tray.refresh_mode(self.get_mode())

    def stop_whiplash_auto_mode(self) -> None:
        """Exit Auto-Jump Whiplash variant cleanly when any user input occurs."""
        self._input_stop_watcher.stop()
        if not (self._whiplash_active and self._whiplash_variant == "auto_jump"):
            return
        self._whiplash_active = False
        self._whiplash_variant = "manual"
        if self._companion is not None:
            self._enqueue_ui(lambda: self._companion and self._companion.set_whiplash_active(False))
        if self._tray:
            self._tray.refresh_mode(self.get_mode())

    def toggle_whiplash_auto_mode(self) -> None:
        """Toggle Auto-Jump Whiplash variant ON/OFF (character holds whip, jumps & whips every 3s)."""
        if not self.config.whiplash_skill.enabled:
            self.notifier.notify_info(
                title=f"{self.config.app_display_name}: Whiplash Nonaktif",
                message="Aktifkan dulu Whiplash Mode di Settings -> Skills Mode.",
            )
            return
        if self.config.visual_mode != VisualMode.DESKTOP_COMPANION or self._companion is None:
            self.notifier.notify_info(
                title=f"{self.config.app_display_name}: Whiplash Auto-Jump",
                message="Whiplash Mode hanya tersedia saat Visual Mode = Desktop Companion.",
            )
            return
        if self._whiplash_active and self._whiplash_variant == "auto_jump":
            self.stop_whiplash_auto_mode()
            return
        if self._companion and self._companion.is_peak_emotion:
            return
        self._whiplash_active = True
        self._whiplash_variant = "auto_jump"
        self._enqueue_ui(
            lambda: self._companion
            and self._companion.set_whiplash_active(
                True,
                variant="auto_jump",
                on_auto_stop=self.stop_whiplash_auto_mode,
            )
        )
        self._input_stop_watcher.start(install_hooks=self._running)
        if self._tray:
            self._tray.refresh_mode(self.get_mode())

    def trigger_analyze(self, user_prompt: str = "") -> None:
        """Schedule screen analysis in the background event loop."""
        if self._whiplash_active and self.config.visual_mode == VisualMode.DESKTOP_COMPANION:
            return
        if self._async_loop is None:
            return
        if self.config.visual_mode == VisualMode.DESKTOP_COMPANION and self._companion is not None:
            self._enqueue_ui(lambda: self._companion and self._companion.interrupt_for_shortcut())
        asyncio.run_coroutine_threadsafe(self.process_trigger(user_prompt=user_prompt), self._async_loop)

    def open_quick_prompt(self) -> None:
        """Dispatch Quick Prompt input (anchored bubble in Companion mode, bar in Quiet Tray)."""
        if self._whiplash_active and self.config.visual_mode == VisualMode.DESKTOP_COMPANION:
            return
        active_mode = self.get_mode()
        if self.config.visual_mode == VisualMode.DESKTOP_COMPANION and self._companion is not None:
            def _submit_companion_prompt(text: str) -> None:
                if self._companion is not None:
                    self._companion.set_thinking(True, "...")
                self.trigger_analyze(user_prompt=text)

            self._enqueue_ui(
                lambda: self._companion
                and self._companion.open_prompt_bubble(
                    mode=active_mode,
                    on_submit=_submit_companion_prompt,
                )
            )
            return
        self._enqueue_ui(
            lambda: show_quick_prompt_bar(
                mode=active_mode,
                on_submit=lambda text: self.trigger_analyze(user_prompt=text),
            )
        )

    def _get_or_create_chat_window(self) -> QuickChatWindow:
        if self._chat_window is None:
            self._chat_window = QuickChatWindow(
                mode=self.get_mode(),
                model_name=self.config.model,
                include_screen_default=self.config.quick_chat.include_screen_by_default,
                initial_messages=self.chat_store.list_messages(),
                on_send=self._send_quick_chat_message,
                on_reset=self._reset_quick_chat,
            )
        self._chat_window.set_companion_theme(self.config.visual_mode == VisualMode.DESKTOP_COMPANION)
        return self._chat_window

    def toggle_quick_chat(self) -> None:
        """Toggle floating Quick Chat window on/off from global hotkey or tray."""
        if self._whiplash_active and self.config.visual_mode == VisualMode.DESKTOP_COMPANION:
            return
        if not self.config.quick_chat.enabled:
            self.notifier.notify_info(
                title=f"{self.config.app_display_name}: Quick Chat Nonaktif",
                message="Fitur Quick Chat sedang dinonaktifkan di konfigurasi.",
            )
            return

        def _toggle_ui() -> None:
            win = self._get_or_create_chat_window()
            if self.config.visual_mode == VisualMode.DESKTOP_COMPANION and self._companion is not None:
                self._companion.attach_quick_chat(win)
                self._companion.interrupt_for_shortcut()
            else:
                win.clear_anchor()
            win.toggle_visibility()

        self._enqueue_ui(_toggle_ui)

    def _reset_quick_chat(self) -> None:
        self.chat_store.clear()
        if isinstance(self.brain, AgyCliBrain):
            self.brain.reset_chat_session()

    def _send_quick_chat_message(self, text: str, include_screen: bool, pasted_png: bytes = b"") -> None:
        if self._async_loop is None:
            return
        win = self._chat_window
        if win is None:
            return
        history_before = [
            {"role": m.role, "text": m.text}
            for m in self.chat_store.list_messages()
        ]
        self.chat_store.append("user", text, had_screenshot=bool(include_screen or pasted_png))
        asyncio.run_coroutine_threadsafe(
            self._async_quick_chat_reply(win, text, include_screen, history_before, pasted_png),
            self._async_loop,
        )

    async def _async_quick_chat_reply(
        self,
        window: QuickChatWindow,
        user_text: str,
        include_screen: bool,
        history_before: list[dict[str, str]],
        pasted_png: bytes = b"",
    ) -> None:
        try:
            png_bytes = b""
            capture_path = self.config.captures_dir / "quick_chat.png"
            img_w, img_h = 0, 0
            if pasted_png:
                png_bytes = pasted_png
                capture_path, _ = self.storage.save_capture(
                    png_bytes,
                    {"quick_chat": True, "pasted_image": True},
                )
            elif include_screen:
                cap = await asyncio.to_thread(
                    lambda: capture_active_monitor(max_image_width=self.config.capture.max_image_width)
                )
                png_bytes = cap.png_bytes
                img_w = cap.image_width
                img_h = cap.image_height
                capture_path, _ = self.storage.save_capture(png_bytes, {"quick_chat": True})

            if isinstance(self.brain, AgyCliBrain):
                on_chunk = (
                    (lambda delta: window.chunk_received.emit(delta))
                    if self.config.quick_chat.stream_responses
                    else None
                )
                reply = await self.brain.stream_chat(
                    message=user_text,
                    history=history_before,
                    png_bytes=png_bytes,
                    on_chunk=on_chunk,
                    study_helper_enabled=self.config.study_helper.enabled,
                )
            else:
                req = AnalysisRequest(
                    png_bytes=png_bytes,
                    capture_path=capture_path,
                    uia_snapshot=WindowContextSnapshot(),
                    image_width=img_w,
                    image_height=img_h,
                    mode=self.get_mode(),
                    user_prompt=user_text,
                    memory_context=history_before[-8:],
                    concise_direct_answer=False,
                    study_helper_enabled=self.config.study_helper.enabled,
                )
                res = await self.brain.analyze(req)
                reply = clean_plain_text(res.full_answer or res.summary)

            final_reply = reply.strip() or "Tidak ada respons."
            self.chat_store.append("assistant", final_reply, had_screenshot=False)
            window.reply_finished.emit(final_reply)
        except Exception as exc:
            logger.exception("Quick Chat reply failed: %s", exc)
            window.reply_failed.emit(str(exc))

    def open_settings(self) -> None:
        """Dispatch borderless Settings window to the Qt UI thread."""
        active_mode = self.get_mode()
        autostart_now = is_autostart_enabled()
        cfg_snapshot = self.config
        self._enqueue_ui(
            lambda: show_settings_window(
                config=cfg_snapshot,
                current_mode=active_mode,
                autostart_enabled=autostart_now,
                on_save=self.apply_settings,
            )
        )

    def apply_settings(self, updated_cfg: AppConfig, autostart_enabled: bool) -> None:
        """Persist updated settings and apply them live to the running daemon."""
        hotkeys_changed = updated_cfg.hotkeys != self.config.hotkeys
        study_helper_changed = updated_cfg.study_helper.enabled != self.config.study_helper.enabled
        self.config = updated_cfg
        save_config(updated_cfg)

        self.storage.max_saved_captures = max(1, updated_cfg.capture.max_saved_captures)
        self.safety.max_actions_per_trigger = max(1, updated_cfg.safety.max_actions_per_trigger)
        self.safety.require_confirm_high_risk = updated_cfg.safety.require_confirm_high_risk

        if not updated_cfg.whiplash_skill.enabled or updated_cfg.visual_mode != VisualMode.DESKTOP_COMPANION:
            self._whiplash_active = False
            self._whiplash_variant = "manual"
            self._input_stop_watcher.stop()
        if self._companion is not None:
            self._enqueue_ui(
                lambda: self._companion
                and self._companion.configure_whiplash(
                    root_dir=updated_cfg.root_dir,
                    whip_length_px=updated_cfg.whiplash_skill.whip_length_px,
                    gravity_scale=updated_cfg.whiplash_skill.gravity_scale,
                    sfx_enabled=updated_cfg.whiplash_skill.sfx_enabled,
                    auto_interval_sec=updated_cfg.whiplash_skill.auto_interval_sec,
                )
            )

        self.chat_store.set_max_turns(updated_cfg.quick_chat.max_history_turns)
        if self._chat_window is not None:
            model_now = updated_cfg.model
            self._enqueue_ui(lambda: self._chat_window and self._chat_window.update_model_label(model_now))

        if isinstance(self.brain, AgyCliBrain):
            model_changed = self.brain.model != updated_cfg.model
            self.brain.model = updated_cfg.model
            self.brain.reuse_session = updated_cfg.agy_reuse_session
            if not updated_cfg.agy_reuse_session:
                self.brain.reset_session()
            if model_changed or study_helper_changed:
                self.brain.reset_chat_session()

        try:
            set_autostart_enabled(autostart_enabled, updated_cfg.root_dir)
        except OSError:
            logger.warning("Could not update Windows autostart registry key.")

        if hotkeys_changed and self._running:
            try:
                self._hotkeys.rebind(self._build_hotkey_bindings())
            except Exception:
                logger.exception("Failed to rebind hotkeys live.")

        if self._tray:
            self._tray.refresh_mode(self.get_mode())

        def _sync_and_notify() -> None:
            self.sync_visual_mode_ui()
            self.notifier.notify_info(
                title=f"{self.config.app_display_name}: Pengaturan Disimpan",
                message=f"Model: {self.config.model} | Visual: {self.config.visual_mode.display_label}",
            )

        self._enqueue_ui(_sync_and_notify)

    def move_default_anchor(self, anchor: str) -> None:
        """Request moving Desktop Companion default position left/right (non-interruptible while returning)."""
        target = "bottom_left" if str(anchor).strip().lower() in ("bottom_left", "left") else "bottom_right"
        if self.config.visual_mode != VisualMode.DESKTOP_COMPANION or self._companion is None:
            return

        def _apply() -> None:
            if self._companion is None:
                return
            if self._companion.request_default_anchor(target):
                self.config.companion.default_anchor = target
                try:
                    save_config(self.config)
                except OSError:
                    logger.warning("Could not persist companion default_anchor=%s", target)
                if self._tray is not None:
                    self._tray.refresh_mode(self.get_mode())

        self._enqueue_ui(_apply)

    def _build_hotkey_bindings(self) -> list[tuple[str, Callable[[], None]]]:
        return [
            (self.config.hotkeys.analyze, lambda: self.trigger_analyze("")),
            (self.config.hotkeys.cycle_mode, self.cycle_mode),
            (self.config.hotkeys.quick_prompt, self.open_quick_prompt),
            (self.config.hotkeys.quick_chat, self.toggle_quick_chat),
            (self.config.hotkeys.emergency_stop, self.trigger_emergency_stop),
            (self.config.hotkeys.open_settings, self.open_settings),
            (self.config.hotkeys.toggle_whiplash, self.toggle_whiplash_mode),
            (self.config.hotkeys.toggle_whiplash_auto, self.toggle_whiplash_auto_mode),
            (self.config.hotkeys.move_anchor_left, lambda: self.move_default_anchor("bottom_left")),
            (self.config.hotkeys.move_anchor_right, lambda: self.move_default_anchor("bottom_right")),
        ]

    def reset_memory(self) -> None:
        self.memory.clear()
        if isinstance(self.brain, AgyCliBrain):
            self.brain.reset_session()
        self.notifier.notify_info(
            title=self.config.app_display_name,
            message="Short-term memory & sesi Antigravity berhasil di-reset.",
        )

    def toggle_autostart(self) -> None:
        enabled = not is_autostart_enabled()
        new_state = set_autostart_enabled(enabled, self.config.root_dir)
        state_text = "aktif" if new_state else "nonaktif"
        self.notifier.notify_info(
            title=self.config.app_display_name,
            message=f"Autostart Windows sekarang {state_text}.",
        )

    async def process_trigger(
        self,
        user_prompt: str = "",
        capture_fn: Callable[[], ScreenCaptureResult] | None = None,
        uia_fn: Callable[[], WindowContextSnapshot] | None = None,
    ) -> AnalysisResult | None:
        """Execute one full capture -> analyze -> notify/act pipeline."""
        if not self._busy_lock.acquire(blocking=False):
            self.notifier.notify_info(
                title=self.config.app_display_name,
                message="Analisis sebelumnya masih berjalan...",
            )
            return None

        try:
            active_mode = self.get_mode()
            cap_fn = capture_fn or (
                lambda: capture_active_monitor(max_image_width=self.config.capture.max_image_width)
            )
            skip_uia = active_mode == OperatingMode.READ_ONLY and self.config.capture.skip_uia_in_read_only
            if uia_fn is not None:
                ui_fn = uia_fn
            elif skip_uia:
                ui_fn = lambda: WindowContextSnapshot()
            else:
                ui_fn = lambda: capture_foreground_uia(
                    max_depth=self.config.capture.uia_max_depth,
                    max_elements=self.config.capture.uia_max_elements,
                    timeout_ms=self.config.capture.uia_timeout_ms,
                )

            capture = await asyncio.to_thread(cap_fn)
            uia = await asyncio.to_thread(ui_fn)
            png_path, _ = self.storage.save_capture(capture.png_bytes, uia.to_prompt_dict())

            if self.config.visual_mode == VisualMode.DESKTOP_COMPANION and self._companion is not None:
                self._enqueue_ui(lambda: self._companion and self._companion.set_thinking(True, "..."))

            memory_ctx = self.memory.get_context(current_process=uia.process_name)
            req = AnalysisRequest(
                png_bytes=capture.png_bytes,
                capture_path=png_path,
                uia_snapshot=uia,
                image_width=capture.image_width,
                image_height=capture.image_height,
                mode=active_mode,
                user_prompt=user_prompt,
                memory_context=memory_ctx,
                max_actions=self.config.safety.max_actions_per_trigger,
                concise_direct_answer=self.config.concise_direct_answer,
                study_helper_enabled=self.config.study_helper.enabled,
            )

            result = await self.brain.analyze(req)
            element_names = {el.id: el.name for el in uia.elements}
            decision = self.safety.evaluate(
                result=result,
                mode=active_mode,
                window_title=uia.window_title,
                element_names=element_names,
            )

            if self.config.notifications.auto_copy_full_answer and result.full_answer:
                try:
                    pyperclip.copy(result.full_answer)
                except Exception:
                    logger.warning("Failed to copy answer to clipboard.")

            req_id = uuid.uuid4().hex[:12]
            interaction = PendingInteraction(
                request_id=req_id,
                capture=capture,
                uia=uia,
                result=result,
                decision=decision,
                user_prompt=user_prompt,
            )
            with self._pending_lock:
                self._pending[req_id] = interaction
                if len(self._pending) > 20:
                    oldest_key = next(iter(self._pending))
                    self._pending.pop(oldest_key, None)

            actions_taken: list[str] = []
            if decision.allowed and decision.requires_confirmation:
                self.notifier.notify_confirm_actions(
                    title=f"{self.config.app_display_name}: Konfirmasi Aksi",
                    summary=result.summary[: self.config.notifications.toast_summary_max_chars],
                    action_count=len(decision.capped_actions),
                    request_id=req_id,
                    on_action=self._handle_toast_action,
                )
            else:
                is_study_quiz = self.config.study_helper.enabled and result.detected_intent == "study_quiz"
                answer_title = (
                    f"{self.config.app_display_name}: Study Helper"
                    if is_study_quiz
                    else f"{self.config.app_display_name}: Jawaban Siap"
                )
                self.notifier.notify_answer(
                    title=answer_title,
                    summary=result.summary[: self.config.notifications.toast_summary_max_chars],
                    request_id=req_id,
                    on_action=self._handle_toast_action,
                )

            self.memory.record_turn(
                MemoryTurn(
                    window_title=uia.window_title,
                    process_name=uia.process_name,
                    user_prompt=user_prompt,
                    summary=result.summary,
                    actions_taken=actions_taken,
                )
            )
            self.storage.append_history(
                {
                    "mode": active_mode.value,
                    "window_title": uia.window_title,
                    "process_name": uia.process_name,
                    "user_prompt": user_prompt,
                    "intent": result.detected_intent,
                    "summary": result.summary,
                    "planned_actions": len(decision.capped_actions),
                    "executed_actions": actions_taken,
                    "risk_level": result.risk_level,
                }
            )
            return result
        except Exception as exc:
            logger.exception("Trigger pipeline failed")
            self.notifier.notify_info(
                title=f"{self.config.app_display_name}: Gagal Analisis",
                message=str(exc)[:180],
                short_duration=False,
            )
            return None
        finally:
            self._busy_lock.release()

    def _handle_toast_action(self, action: str, request_id: str) -> None:
        with self._pending_lock:
            interaction = self._pending.get(request_id)
        if interaction is None:
            return

        if action == "copy":
            pyperclip.copy(interaction.result.full_answer)
        elif action == "cancel":
            self.notifier.notify_info(
                title=self.config.app_display_name,
                message="Rencana aksi dibatalkan.",
            )
        elif action == "run":
            self._run_confirmed_interaction(interaction)
        elif action == "detail":
            descriptions = [step.reason or step.kind for step in interaction.decision.capped_actions]
            can_run = interaction.decision.allowed and bool(descriptions)
            active_mode = self.get_mode()
            use_companion = self.config.visual_mode == VisualMode.DESKTOP_COMPANION
            anchor_rect = (
                self._companion.visual_anchor_rect()
                if (use_companion and self._companion is not None)
                else None
            )
            self._enqueue_ui(
                lambda: show_detail_popup(
                    title=f"{self.config.app_display_name}: Detail",
                    mode=active_mode,
                    full_answer=interaction.result.full_answer,
                    proposed_descriptions=descriptions if can_run else None,
                    on_run_actions=(lambda: self._run_confirmed_interaction(interaction)) if can_run else None,
                    companion_theme=use_companion,
                    anchor_rect=anchor_rect,
                )
            )

    def _run_confirmed_interaction(self, interaction: PendingInteraction) -> None:
        if self._async_loop is None:
            return

        async def _execute() -> None:
            report = await asyncio.to_thread(
                self.executor.execute_steps,
                interaction.decision.capped_actions,
                interaction.capture,
                interaction.uia,
            )
            if report.aborted:
                self.notifier.notify_info(
                    title=f"{self.config.app_display_name}: Dihentikan",
                    message=f"Eksekusi dibatalkan di langkah {report.executed_count}/{report.total_planned}.",
                )
            elif report.error:
                self.notifier.notify_info(
                    title=f"{self.config.app_display_name}: Error Aksi",
                    message=report.error[:180],
                )
            else:
                self.notifier.notify_info(
                    title=f"{self.config.app_display_name}: Aksi Selesai",
                    message=f"{report.executed_count} aksi berhasil dijalankan.",
                )

        asyncio.run_coroutine_threadsafe(_execute(), self._async_loop)

    def _enqueue_ui(self, fn: Callable[[], None]) -> None:
        self._ui_queue.put(fn)

    def _drain_ui_queue(self) -> None:
        while True:
            try:
                fn = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception:
                logger.exception("Error in Qt UI callback")

    def _start_async_worker(self) -> None:
        ready = threading.Event()

        def worker() -> None:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self._async_loop = loop
            ready.set()
            loop.run_forever()
            loop.close()

        self._async_thread = threading.Thread(target=worker, name="sylva-async-worker", daemon=True)
        self._async_thread.start()
        ready.wait(timeout=3.0)

    def run(self) -> None:
        """Start daemon threads, hotkeys, system tray, and Qt UI event loop."""
        from PySide6.QtCore import QObject, QTimer, Qt, Signal
        from PySide6.QtWidgets import QApplication

        enable_dpi_awareness()
        apply_windows_app_id(self.config.notifications.aumid)
        self._running = True
        self._start_async_worker()

        self._qt_app = QApplication.instance() or QApplication(sys.argv)
        self._qt_app.setWindowIcon(load_app_icon(self.config.root_dir))
        self._qt_app.setQuitOnLastWindowClosed(False)

        class _ShutdownBridge(QObject):
            requested = Signal()

        bridge = _ShutdownBridge()
        bridge.requested.connect(self._shutdown_qt_ui, Qt.ConnectionType.QueuedConnection)
        self._qt_shutdown_bridge = bridge

        self._ui_timer = QTimer()
        self._ui_timer.timeout.connect(self._drain_ui_queue)
        self._ui_timer.start(80)

        self._tray = TrayController(
            app_name=self.config.app_display_name,
            root_dir=self.config.root_dir,
            get_mode=self.get_mode,
            on_analyze=lambda: self.trigger_analyze(""),
            on_quick_prompt=self.open_quick_prompt,
            on_quick_chat=self.toggle_quick_chat,
            on_toggle_whiplash=self.toggle_whiplash_mode,
            is_whiplash_active=lambda: self._whiplash_active and self._whiplash_variant == "manual",
            on_toggle_whiplash_auto=self.toggle_whiplash_auto_mode,
            is_whiplash_auto_active=lambda: self._whiplash_active and self._whiplash_variant == "auto_jump",
            on_settings=self.open_settings,
            on_set_mode=lambda m: self.set_mode(m, notify=True),
            on_reset_memory=self.reset_memory,
            is_autostart=is_autostart_enabled,
            on_toggle_autostart=self.toggle_autostart,
            on_set_anchor=self.move_default_anchor,
            get_anchor=lambda: self.config.companion.default_anchor,
            on_quit=self.shutdown,
        )
        self._tray.start()
        self.sync_visual_mode_ui()

        for binding, cb in self._build_hotkey_bindings():
            self._hotkeys.register(binding, cb)
        self._hotkeys.start()

        if isinstance(self.brain, AgyCliBrain) and self._async_loop is not None:
            asyncio.run_coroutine_threadsafe(self.brain.warmup(), self._async_loop)

        self.notifier.notify_info(
            title=f"{self.config.app_display_name} Aktif",
            message=(
                f"Mode: {self.mode.display_label} | "
                f"Analisis: {self.config.hotkeys.analyze}"
            ),
        )
        logger.info("SYLVA started in %s mode.", self.mode.value)

        try:
            self._qt_app.exec()
        finally:
            self.shutdown()

    def _shutdown_qt_ui(self) -> None:
        """Close Qt timers, companion, bubbles, and exit QApplication on the GUI thread."""
        if self._ui_timer is not None:
            try:
                self._ui_timer.stop()
            except Exception:
                pass
        if self._companion is not None:
            try:
                self._companion.shutdown()
            except Exception:
                pass
            self._companion = None
        if self._chat_window is not None:
            try:
                self._chat_window.clear_anchor()
                self._chat_window.close()
            except Exception:
                pass
            self._chat_window = None
        if self._qt_app is not None:
            try:
                self._qt_app.closeAllWindows()
                self._qt_app.quit()
            except Exception:
                pass

    def shutdown(self) -> None:
        """Cleanly stop hotkeys, tray, async loop, and Qt UI event loop from any thread."""
        with self._shutdown_lock:
            if not self._running:
                return
            self._running = False

        self.safety.trigger_abort()

        if self._qt_app is not None:
            from PySide6.QtCore import QThread

            if QThread.currentThread() == self._qt_app.thread():
                self._shutdown_qt_ui()
            else:
                if self._qt_shutdown_bridge is not None:
                    self._qt_shutdown_bridge.requested.emit()
                self._enqueue_ui(self._shutdown_qt_ui)

        self._hotkeys.stop()
        self._input_stop_watcher.stop()
        if self._tray:
            self._tray.stop()
        if self._async_loop and self._async_loop.is_running():
            if isinstance(self.brain, AgyCliBrain):
                try:
                    fut = asyncio.run_coroutine_threadsafe(self.brain.close(), self._async_loop)
                    fut.result(timeout=1.5)
                except Exception:
                    pass
            self._async_loop.call_soon_threadsafe(self._async_loop.stop)
        logger.info("SYLVA shut down cleanly.")


def main() -> None:
    config = load_config()
    configure_logging(config.logs_dir)
    app = SylvaApp(config=config)
    app.run()
