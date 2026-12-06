"""Windows UI Automation (UIA) inspection for the foreground window."""

from __future__ import annotations

import ctypes
import time
from typing import Any

import psutil
from pydantic import BaseModel, Field


class UIElementInfo(BaseModel):
    """Compact serialized UI element from the active window."""

    id: str
    control_type: str
    name: str = ""
    value: str = ""
    bbox: tuple[int, int, int, int]
    is_enabled: bool = True

    @property
    def center(self) -> tuple[int, int]:
        """Return screen center (x, y) of this element's bounding box."""
        x1, y1, x2, y2 = self.bbox
        return (x1 + x2) // 2, (y1 + y2) // 2


class WindowContextSnapshot(BaseModel):
    """Active window metadata + extracted UI elements."""

    hwnd: int = 0
    window_title: str = ""
    process_name: str = ""
    window_bbox: tuple[int, int, int, int] = (0, 0, 0, 0)
    elements: list[UIElementInfo] = Field(default_factory=list)
    truncated: bool = False

    def element_map(self) -> dict[str, UIElementInfo]:
        return {el.id: el for el in self.elements}

    def to_prompt_dict(self) -> dict[str, Any]:
        return {
            "window_title": self.window_title,
            "process_name": self.process_name,
            "window_bbox": list(self.window_bbox),
            "truncated": self.truncated,
            "elements": [
                {
                    "id": el.id,
                    "type": el.control_type,
                    "name": el.name,
                    "value": el.value,
                    "bbox": list(el.bbox),
                    "enabled": el.is_enabled,
                }
                for el in self.elements
            ],
        }


def sanitize_element_value(value: str, is_password: bool = False, max_len: int = 160) -> str:
    """Redact passwords and clamp long values for prompt efficiency."""
    if is_password:
        return "[REDACTED_PASSWORD]"
    cleaned = " ".join((value or "").split())
    if len(cleaned) > max_len:
        return cleaned[: max_len - 3] + "..."
    return cleaned


def serialize_raw_nodes(
    raw_nodes: list[dict[str, Any]],
    max_elements: int = 150,
) -> tuple[list[UIElementInfo], bool]:
    """Filter, redact, and assign compact IDs (E1..En) to raw UIA nodes."""
    elements: list[UIElementInfo] = []
    truncated = False
    for node in raw_nodes:
        if len(elements) >= max_elements:
            truncated = True
            break
        bbox = tuple(int(v) for v in node.get("bbox", (0, 0, 0, 0)))
        if len(bbox) != 4:
            continue
        x1, y1, x2, y2 = bbox
        if x2 <= x1 or y2 <= y1:
            continue

        name = sanitize_element_value(str(node.get("name", "")), is_password=False, max_len=120)
        value = sanitize_element_value(
            str(node.get("value", "")),
            is_password=bool(node.get("is_password", False)),
            max_len=160,
        )
        control_type = str(node.get("control_type", "Control")).replace("Control", "") or "Control"
        if not name and not value and control_type in ("Pane", "Group", "Custom", "Window"):
            continue

        elements.append(
            UIElementInfo(
                id=f"E{len(elements) + 1}",
                control_type=control_type,
                name=name,
                value=value,
                bbox=(x1, y1, x2, y2),
                is_enabled=bool(node.get("is_enabled", True)),
            )
        )
    return elements, truncated


def _get_process_name_for_hwnd(hwnd: int) -> str:
    try:
        pid = ctypes.c_ulong()
        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value:
            return psutil.Process(pid.value).name()
    except Exception:
        pass
    return ""


def _read_value_pattern(ctrl: Any) -> str:
    try:
        pattern = ctrl.GetValuePattern()
        if pattern:
            return str(pattern.Value or "")
    except Exception:
        pass
    return ""


def capture_foreground_uia(
    max_depth: int = 6,
    max_elements: int = 150,
    timeout_ms: int = 350,
) -> WindowContextSnapshot:
    """Capture UIA tree metadata from the current foreground window within timeout_ms."""
    hwnd = int(ctypes.windll.user32.GetForegroundWindow() or 0)
    if not hwnd:
        return WindowContextSnapshot()

    process_name = _get_process_name_for_hwnd(hwnd)

    try:
        import uiautomation as auto
    except Exception:
        return WindowContextSnapshot(hwnd=hwnd, process_name=process_name)

    deadline = time.perf_counter() + (timeout_ms / 1000.0)
    raw_nodes: list[dict[str, Any]] = []
    window_title = ""
    window_bbox = (0, 0, 0, 0)
    truncated = False

    with auto.UIAutomationInitializerInThread():
        try:
            root = auto.ControlFromHandle(hwnd)
            if root is None:
                return WindowContextSnapshot(hwnd=hwnd, process_name=process_name)
            window_title = str(root.Name or "")
            rect = root.BoundingRectangle
            if rect:
                window_bbox = (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))

            stack: list[tuple[Any, int]] = [(root, 0)]
            while stack:
                if time.perf_counter() > deadline or len(raw_nodes) >= max_elements * 2:
                    truncated = True
                    break
                ctrl, depth = stack.pop(0)
                if depth > max_depth:
                    continue

                try:
                    c_rect = ctrl.BoundingRectangle
                    if c_rect and not c_rect.isempty():
                        raw_nodes.append(
                            {
                                "control_type": ctrl.ControlTypeName or "Control",
                                "name": ctrl.Name or "",
                                "value": _read_value_pattern(ctrl),
                                "is_password": bool(getattr(ctrl, "IsPassword", False)),
                                "is_enabled": bool(getattr(ctrl, "IsEnabled", True)),
                                "bbox": (int(c_rect.left), int(c_rect.top), int(c_rect.right), int(c_rect.bottom)),
                            }
                        )
                except Exception:
                    pass

                if depth < max_depth:
                    try:
                        children = ctrl.GetChildren()
                        for child in children:
                            stack.append((child, depth + 1))
                    except Exception:
                        pass
        except Exception:
            pass

    elements, list_truncated = serialize_raw_nodes(raw_nodes, max_elements=max_elements)
    return WindowContextSnapshot(
        hwnd=hwnd,
        window_title=window_title,
        process_name=process_name,
        window_bbox=window_bbox,
        elements=elements,
        truncated=truncated or list_truncated,
    )
