"""Automated tests for ModeManager and HeadMouseController mode safety transitions."""

from __future__ import annotations

from pathlib import Path

from app.application import HeadMouseController
from app.configuration_manager import ConfigurationManager
from app.mode_manager import ModeDefinition, ModeManager
from app.models import OperatingMode
from mouse.mouse_actions import MouseActionSpec
from mouse.mouse_controller import MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP
from app.models import MouseActionType


class FakeMouseBackend:
    def __init__(self) -> None:
        self.mouse_events: list[tuple[int, int]] = []
        self.key_combos: list[list[int]] = []

    def send_mouse_event(self, flags: int, mouse_data: int = 0) -> bool:
        self.mouse_events.append((flags, mouse_data))
        return True

    def send_key_combo(self, vk_codes: list[int]) -> bool:
        self.key_combos.append(vk_codes)
        return True


def test_mode_transitions_and_extensibility() -> None:
    mm = ModeManager()
    assert mm.current_mode == OperatingMode.HEADPHONE.value
    assert not mm.is_mouse_mode

    ok, _ = mm.set_mode(OperatingMode.MOUSE)
    assert ok
    assert mm.is_mouse_mode

    ok, _ = mm.toggle_mode()
    assert ok
    assert mm.current_mode == OperatingMode.HEADPHONE.value

    # Future mode registration without redesign
    mm.register_mode(
        ModeDefinition(
            mode_id="presentation_mode",
            display_name="Presentation Mode",
            description="Slide navigation mode",
            intercepts_media_keys=True,
        )
    )
    ok, _ = mm.set_mode("presentation_mode")
    assert ok
    assert mm.current_mode == "presentation_mode"

    bad_ok, msg = mm.set_mode("nonexistent_mode")
    assert not bad_ok
    assert "Unknown" in msg


def test_leaving_mouse_mode_releases_held_buttons(tmp_path: Path) -> None:
    cfg = ConfigurationManager(
        default_path=Path("config/default_mappings.json"),
        user_path=tmp_path / "user.json",
    )
    backend = FakeMouseBackend()
    ctrl = HeadMouseController(
        config_manager=cfg, mouse_backend=backend, enable_system_hooks=False
    )
    ctrl.set_mode(OperatingMode.MOUSE)
    ctrl.mouse_controller.execute(MouseActionSpec(action=MouseActionType.LEFT_DOWN))
    assert "left" in ctrl.mouse_controller.held_buttons

    ctrl.set_mode(OperatingMode.HEADPHONE)
    assert ctrl.mouse_controller.held_buttons == set()
    assert (MOUSEEVENTF_LEFTDOWN, 0) in backend.mouse_events
    assert (MOUSEEVENTF_LEFTUP, 0) in backend.mouse_events
    ctrl.shutdown()
