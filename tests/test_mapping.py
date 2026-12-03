"""Automated tests for InputMapper and mode-specific suppression."""

from __future__ import annotations

from app.models import ButtonMapping, GestureType, InterpretedEvent, MouseActionType, OperatingMode
from input.input_mapper import InputMapper


def test_mapping_resolution_and_suppression() -> None:
    mapper = InputMapper()
    mappings = [
        ButtonMapping(
            id="m1",
            physical_control="Play/Pause",
            event_name="VK_MEDIA_PLAY_PAUSE",
            gesture=GestureType.SINGLE_PRESS.value,
            action=MouseActionType.LEFT_CLICK.value,
            enabled=True,
        ),
        ButtonMapping(
            id="m2",
            physical_control="Disabled",
            event_name="VK_MEDIA_STOP",
            gesture=GestureType.SINGLE_PRESS.value,
            action=MouseActionType.RIGHT_CLICK.value,
            enabled=False,
        ),
    ]
    mapper.load_mappings(OperatingMode.MOUSE, mappings)
    mapper.load_mappings(OperatingMode.HEADPHONE, [])

    ev = InterpretedEvent(
        event_name="VK_MEDIA_PLAY_PAUSE",
        gesture=GestureType.SINGLE_PRESS,
        source="WH_KEYBOARD_LL",
        timestamp=1.0,
    )
    spec = mapper.resolve(OperatingMode.MOUSE, ev)
    assert spec is not None
    assert spec.action == MouseActionType.LEFT_CLICK

    # Headphone mode does not resolve mouse actions or suppress media keys
    assert mapper.resolve(OperatingMode.HEADPHONE, ev) is None
    assert not mapper.should_suppress_key(OperatingMode.HEADPHONE, "VK_MEDIA_PLAY_PAUSE")
    assert mapper.should_suppress_key(OperatingMode.MOUSE, "VK_MEDIA_PLAY_PAUSE")
    assert not mapper.should_suppress_key(OperatingMode.MOUSE, "VK_MEDIA_STOP")
