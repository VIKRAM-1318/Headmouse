"""Automated tests for MouseController actions, scrolling, hold/release, and safety."""

from __future__ import annotations

from app.models import MouseActionType
from mouse.mouse_actions import MouseActionSpec
from mouse.mouse_controller import (
    MOUSEEVENTF_HWHEEL,
    MOUSEEVENTF_LEFTDOWN,
    MOUSEEVENTF_LEFTUP,
    MOUSEEVENTF_MIDDLEDOWN,
    MOUSEEVENTF_MIDDLEUP,
    MOUSEEVENTF_RIGHTDOWN,
    MOUSEEVENTF_RIGHTUP,
    MOUSEEVENTF_WHEEL,
    WHEEL_DELTA,
    MouseController,
    parse_shortcut_vks,
)


class MockBackend:
    def __init__(self) -> None:
        self.events: list[tuple[int, int]] = []
        self.combos: list[list[int]] = []

    def send_mouse_event(self, flags: int, mouse_data: int = 0) -> bool:
        self.events.append((flags, mouse_data))
        return True

    def send_key_combo(self, vk_codes: list[int]) -> bool:
        self.combos.append(vk_codes)
        return True


def test_clicks_scroll_and_shortcuts() -> None:
    b = MockBackend()
    mc = MouseController(backend=b, scroll_speed=4, horizontal_scroll_speed=2)

    assert mc.execute(MouseActionSpec(MouseActionType.LEFT_CLICK))[0]
    assert mc.execute(MouseActionSpec(MouseActionType.RIGHT_CLICK))[0]
    assert mc.execute(MouseActionSpec(MouseActionType.MIDDLE_CLICK))[0]
    assert mc.execute(MouseActionSpec(MouseActionType.DOUBLE_CLICK))[0]
    assert mc.execute(MouseActionSpec(MouseActionType.SCROLL_UP))[0]
    assert mc.execute(MouseActionSpec(MouseActionType.SCROLL_DOWN))[0]
    assert mc.execute(MouseActionSpec(MouseActionType.SCROLL_LEFT))[0]
    assert mc.execute(MouseActionSpec(MouseActionType.SCROLL_RIGHT))[0]
    assert mc.execute(MouseActionSpec(MouseActionType.CUSTOM_SHORTCUT, {"shortcut": "Ctrl+C"}))[0]

    assert (MOUSEEVENTF_LEFTDOWN, 0) in b.events
    assert (MOUSEEVENTF_LEFTUP, 0) in b.events
    assert (MOUSEEVENTF_RIGHTDOWN, 0) in b.events
    assert (MOUSEEVENTF_RIGHTUP, 0) in b.events
    assert (MOUSEEVENTF_MIDDLEDOWN, 0) in b.events
    assert (MOUSEEVENTF_MIDDLEUP, 0) in b.events
    assert (MOUSEEVENTF_WHEEL, WHEEL_DELTA * 4) in b.events
    assert (MOUSEEVENTF_WHEEL, -WHEEL_DELTA * 4) in b.events
    assert (MOUSEEVENTF_HWHEEL, -WHEEL_DELTA * 2) in b.events
    assert (MOUSEEVENTF_HWHEEL, WHEEL_DELTA * 2) in b.events
    assert b.combos == [[0x11, ord("C")]]
    assert parse_shortcut_vks("Ctrl+Alt+M") == [0x11, 0x12, ord("M")]


def test_hold_toggle_and_release_all_safety() -> None:
    b = MockBackend()
    mc = MouseController(backend=b)

    mc.execute(MouseActionSpec(MouseActionType.TOGGLE_LEFT_HOLD))
    assert "left" in mc.held_buttons
    mc.execute(MouseActionSpec(MouseActionType.RIGHT_DOWN))
    assert "right" in mc.held_buttons

    released = mc.release_all_buttons()
    assert set(released) == {"left", "right"}
    assert mc.held_buttons == set()
    assert (MOUSEEVENTF_LEFTUP, 0) in b.events
    assert (MOUSEEVENTF_RIGHTUP, 0) in b.events
