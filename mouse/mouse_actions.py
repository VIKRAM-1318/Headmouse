"""Mouse action descriptors and human-readable metadata."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.models import MouseActionType


MOUSE_ACTION_LABELS: dict[str, str] = {
    MouseActionType.NONE.value: "None (Unassigned)",
    MouseActionType.LEFT_CLICK.value: "Left Click",
    MouseActionType.RIGHT_CLICK.value: "Right Click",
    MouseActionType.MIDDLE_CLICK.value: "Middle Click",
    MouseActionType.DOUBLE_CLICK.value: "Double Click",
    MouseActionType.LEFT_DOWN.value: "Click and Hold (Left Down)",
    MouseActionType.LEFT_UP.value: "Release Click (Left Up)",
    MouseActionType.TOGGLE_LEFT_HOLD.value: "Toggle Drag / Left Hold",
    MouseActionType.RIGHT_DOWN.value: "Right Click Hold (Down)",
    MouseActionType.RIGHT_UP.value: "Release Right Click (Up)",
    MouseActionType.SCROLL_UP.value: "Scroll Up",
    MouseActionType.SCROLL_DOWN.value: "Scroll Down",
    MouseActionType.SCROLL_LEFT.value: "Horizontal Scroll Left",
    MouseActionType.SCROLL_RIGHT.value: "Horizontal Scroll Right",
    MouseActionType.CUSTOM_SHORTCUT.value: "Custom Keyboard Shortcut",
}


@dataclass
class MouseActionSpec:
    """Action specification resolved from an input mapping."""

    action: MouseActionType
    params: dict[str, Any] = field(default_factory=dict)

    @property
    def label(self) -> str:
        return MOUSE_ACTION_LABELS.get(self.action.value, self.action.value)
