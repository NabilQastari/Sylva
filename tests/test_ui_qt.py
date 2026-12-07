"""Tests for borderless PySide6 popups, shadows, copywriting hygiene, and interactions."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QGraphicsDropShadowEffect

from sylva.brain.agy_adapter import QuotaBucket, QuotaGroup, QuotaSnapshot
from sylva.config import OperatingMode, load_config
from sylva.ui.detail_popup import show_detail_popup
from sylva.ui.quick_prompt import show_quick_prompt_bar
from sylva.ui.settings_window import _QuotaBar, show_settings_window
from sylva.ui.theme import BorderlessCard, InnerShadowWell


@pytest.fixture(scope="module")
def qt_app() -> QApplication:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    return app


def test_quick_prompt_borderless_shadow_and_submit(qt_app: QApplication) -> None:
    submitted: list[str] = []
    win = show_quick_prompt_bar(mode=OperatingMode.READ_ONLY, on_submit=submitted.append)

    assert bool(win.windowFlags() & Qt.WindowType.FramelessWindowHint)
    assert win.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    cards = win.findChildren(BorderlessCard)
    wells = win.findChildren(InnerShadowWell)
    assert len(cards) == 1
    assert len(wells) == 1

    effect = cards[0].graphicsEffect()
    assert isinstance(effect, QGraphicsDropShadowEffect)
    assert effect.blurRadius() == 28
    assert effect.color().alpha() == 64

    win.entry.setText("ringkas error ini")
    win.entry.returnPressed.emit()
    qt_app.processEvents()
    assert submitted == ["ringkas error ini"]


def test_detail_popup_copy_run_and_no_slop_strings(
    qt_app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    copied: list[str] = []
    ran: list[bool] = []
    monkeypatch.setattr("sylva.ui.detail_popup.pyperclip.copy", lambda txt: copied.append(txt))

    win = show_detail_popup(
        title="SYLVA: Detail",
        mode=OperatingMode.READ_ONLY,
        full_answer="Solusi bersih tanpa slop",
        proposed_descriptions=["Klik tombol Simpan"],
        on_run_actions=lambda: ran.append(True),
    )

    assert bool(win.windowFlags() & Qt.WindowType.FramelessWindowHint)
    assert win.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert len(win.findChildren(InnerShadowWell)) == 1
    assert "Rencana Aksi:" in win.viewer.toPlainText()

    win.copy_btn.click()
    assert copied == ["Solusi bersih tanpa slop"]
    assert win.copy_btn.text() == "Tersalin"
    assert "!" not in win.copy_btn.text()

    esc = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
    win.keyPressEvent(esc)
    qt_app.processEvents()


def test_no_em_dash_in_ui_or_app_copy() -> None:
    src_root = Path(__file__).resolve().parents[1] / "src" / "sylva"
    for path in [src_root / "app.py", *sorted((src_root / "ui").glob("*.py"))]:
        text = path.read_text(encoding="utf-8")
        assert "\u2014" not in text, f"Em dash found in {path.name}"


def test_settings_window_toggle_validation_and_save(qt_app: QApplication, tmp_path: Path) -> None:
    cfg = load_config(root_dir=tmp_path)
    saved: list[tuple] = []

    win = show_settings_window(
        config=cfg,
        current_mode=OperatingMode.READ_ONLY,
        autostart_enabled=False,
        on_save=lambda new_cfg, auto: saved.append((new_cfg, auto)),
        auto_load_quota=False,
    )
    assert bool(win.windowFlags() & Qt.WindowType.FramelessWindowHint)
    assert win.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    # Only Read-Only mode is exposed in Settings dropdown while Hybrid/Full are disabled
    assert win.combo_mode.count() == 1
    assert win.combo_mode.currentData() == OperatingMode.READ_ONLY.value

    # Toggle off concise mode & auto-copy, test Study Helper accordion + invalid shortcut
    assert win.toggle_concise_answer.isChecked() is True
    assert win.toggle_auto_copy.isChecked() is True
    assert win.study_accordion.isExpanded() is False
    assert win.toggle_study_helper.isChecked() is False
    win.toggle_concise_answer.setChecked(False)
    win.toggle_auto_copy.setChecked(False)
    win.toggle_study_helper.setChecked(True)
    qt_app.processEvents()
    assert win.study_accordion.status_lbl.text() == "Aktif"
    win.hk_open_settings.setText("Ctrl+Alt+InvalidKey")
    win.save_btn.click()
    assert win.error_lbl.isVisible() is True
    assert saved == []

    # Fix shortcut and save cleanly
    win.hk_open_settings.setText("Ctrl+Alt+K")
    win.toggle_autostart.setChecked(True)
    win.save_btn.click()
    qt_app.processEvents()

    assert len(saved) == 1
    new_cfg, auto = saved[0]
    assert new_cfg.notifications.auto_copy_full_answer is False
    assert new_cfg.concise_direct_answer is False
    assert new_cfg.study_helper.enabled is True
    assert new_cfg.hotkeys.open_settings == "Ctrl+Alt+K"
    assert auto is True


def test_settings_window_account_quota_indicator(qt_app: QApplication, tmp_path: Path) -> None:
    cfg = load_config(root_dir=tmp_path)
    snapshots = [
        QuotaSnapshot(
            ok=True,
            fetched_at="16:25",
            groups=(
                QuotaGroup(
                    name="Gemini Models",
                    raw_name="Gemini Models",
                    buckets=(
                        QuotaBucket("gemini-5h", "5 Jam", "5h", 65, 0.65, reset_summary="Reset 1 jam 59 mnt"),
                        QuotaBucket("gemini-weekly", "Mingguan", "weekly", 91, 0.91, reset_summary="Reset 6 hari"),
                    ),
                ),
                QuotaGroup(
                    name="Claude & GPT",
                    raw_name="Claude and GPT models",
                    buckets=(
                        QuotaBucket("3p-5h", "5 Jam", "5h", 100, 1.0, reset_summary="Penuh"),
                        QuotaBucket("3p-weekly", "Mingguan", "weekly", 18, 0.18, reset_summary="Reset 5 hari"),
                    ),
                ),
            ),
        ),
        QuotaSnapshot(ok=False, error="Sesi agy berakhir."),
    ]
    call_count = 0

    def fake_fetcher() -> QuotaSnapshot:
        nonlocal call_count
        snap = snapshots[min(call_count, len(snapshots) - 1)]
        call_count += 1
        return snap

    win = show_settings_window(
        config=cfg,
        current_mode=OperatingMode.READ_ONLY,
        autostart_enabled=False,
        on_save=lambda *_args: None,
        quota_fetcher=fake_fetcher,
    )

    for _ in range(30):
        qt_app.processEvents()
        if not win._quota_timer.isActive():
            break
        qt_app.thread().msleep(20)

    assert call_count == 1
    assert win.quota_groups_host.isVisibleTo(win) is True
    assert win.quota_message_lbl.isVisibleTo(win) is False
    assert win.quota_status_lbl.text() == "Diperbarui 16:25"
    assert len(win.quota_groups_host.findChildren(_QuotaBar)) == 4

    pills = dict(win._quota_active_pills)
    assert pills["Gemini Models"].isVisibleTo(win.quota_groups_host) is True
    assert pills["Claude and GPT models"].isVisibleTo(win.quota_groups_host) is False

    claude_idx = win.combo_model.findData("claude-sonnet-5-5-medium")
    assert claude_idx >= 0
    win.combo_model.setCurrentIndex(claude_idx)
    qt_app.processEvents()
    assert pills["Gemini Models"].isVisibleTo(win.quota_groups_host) is False
    assert pills["Claude and GPT models"].isVisibleTo(win.quota_groups_host) is True

    win.quota_refresh_btn.click()
    for _ in range(30):
        qt_app.processEvents()
        if not win._quota_timer.isActive():
            break
        qt_app.thread().msleep(20)

    assert call_count == 2
    assert win.quota_groups_host.isVisibleTo(win) is False
    assert win.quota_message_lbl.isVisibleTo(win) is True
    assert win.quota_message_lbl.text() == "Sesi agy berakhir."

    assert win.toggle_show_quota.isChecked() is True
    win.toggle_show_quota.setChecked(False)
    qt_app.processEvents()
    assert win.quota_well.isVisibleTo(win) is False
    assert win.quota_refresh_btn.isVisibleTo(win) is False
    assert win.quota_status_lbl.text() == "Nonaktif"

    win.toggle_show_quota.setChecked(True)
    for _ in range(30):
        qt_app.processEvents()
        if not win._quota_timer.isActive():
            break
        qt_app.thread().msleep(20)
    assert win.quota_well.isVisibleTo(win) is True
    assert win.quota_refresh_btn.isVisibleTo(win) is True
    assert call_count == 3

    win.close()
    qt_app.processEvents()


def test_settings_window_quota_disabled_skips_fetch_and_saves(
    qt_app: QApplication, tmp_path: Path
) -> None:
    cfg = load_config(root_dir=tmp_path)
    cfg.show_account_quota = False
    saved: list = []
    calls = 0

    def fake_fetcher() -> QuotaSnapshot:
        nonlocal calls
        calls += 1
        return QuotaSnapshot(ok=True, fetched_at="17:00")

    win = show_settings_window(
        config=cfg,
        current_mode=OperatingMode.READ_ONLY,
        autostart_enabled=False,
        on_save=lambda new_cfg, _auto: saved.append(new_cfg),
        quota_fetcher=fake_fetcher,
    )
    qt_app.processEvents()
    assert calls == 0
    assert win.toggle_show_quota.isChecked() is False
    assert win.quota_well.isVisibleTo(win) is False
    assert win.quota_status_lbl.text() == "Nonaktif"

    win.save_btn.click()
    qt_app.processEvents()
    assert len(saved) == 1
    assert saved[0].show_account_quota is False


def test_app_icon_exe_launcher_and_autostart(qt_app: QApplication, tmp_path: Path) -> None:
    from sylva.system.autostart import get_autostart_command
    from sylva.ui.app_icon import load_app_icon

    repo_root = Path(__file__).resolve().parents[1]
    assert (repo_root / "assets" / "icon" / "sylva.ico").exists()
    assert (repo_root / "assets" / "icon" / "sylva_256.png").exists()
    assert (repo_root / "SYLVA.exe").exists()
    assert not (repo_root / "run_sylva.vbs").exists()

    icon = load_app_icon(repo_root)
    assert not icon.isNull()
    fallback_icon = load_app_icon(tmp_path)
    assert not fallback_icon.isNull()

    cfg = load_config(root_dir=tmp_path)
    settings = show_settings_window(
        config=cfg,
        current_mode=OperatingMode.READ_ONLY,
        autostart_enabled=False,
        on_save=lambda *_args: None,
        auto_load_quota=False,
    )
    assert not settings.windowIcon().isNull()
    settings.close()
    qt_app.processEvents()

    fake_exe = tmp_path / "SYLVA.exe"
    fake_exe.write_bytes(b"MZ")
    assert get_autostart_command(tmp_path) == f'"{fake_exe}"'
    fake_exe.unlink()
    assert "-m sylva" in get_autostart_command(tmp_path)
