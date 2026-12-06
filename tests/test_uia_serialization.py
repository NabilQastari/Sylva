"""Tests for UIA tree serialization, password redaction, and coordinate mapping."""

from __future__ import annotations

from sylva.capture.screen import ScreenCaptureResult
from sylva.capture.uia import WindowContextSnapshot, serialize_raw_nodes


def test_uia_redacts_passwords_and_truncates() -> None:
    raw = [
        {"control_type": "EditControl", "name": "Password", "value": "supersecret123", "is_password": True, "bbox": (10, 10, 200, 40)},
        {"control_type": "PaneControl", "name": "", "value": "", "bbox": (0, 0, 800, 600)},  # empty container skipped
        {"control_type": "ButtonControl", "name": "Submit", "value": "", "bbox": (100, 50, 180, 90)},
        {"control_type": "ButtonControl", "name": "Extra", "value": "", "bbox": (100, 100, 180, 140)},
    ]
    elements, truncated = serialize_raw_nodes(raw, max_elements=2)
    assert truncated is True
    assert len(elements) == 2
    assert elements[0].id == "E1"
    assert elements[0].value == "[REDACTED_PASSWORD]"
    assert elements[1].id == "E2"
    assert elements[1].center == (140, 70)

    snapshot = WindowContextSnapshot(window_title="Login", process_name="app.exe", elements=elements)
    assert snapshot.element_map()["E2"].name == "Submit"


def test_screen_capture_coordinate_scaling() -> None:
    cap = ScreenCaptureResult(
        png_bytes=b"",
        monitor_left=1920,
        monitor_top=0,
        monitor_width=3840,
        monitor_height=2160,
        image_width=1920,
        image_height=1080,
        scale_x=2.0,
        scale_y=2.0,
    )
    assert cap.to_screen_coords(100, 50) == (2120, 100)
