"""Automated tests for EventInterpreter debouncing, multi-tap, long-press, and audio dedup."""

from __future__ import annotations

import time

from app.models import GestureType, RawButtonEvent
from input.event_interpreter import EventInterpreter


def test_debounce_blocks_rapid_bounces() -> None:
    interp = EventInterpreter(debounce_ms=100, multi_tap_window_ms=0)
    ev1 = RawButtonEvent(
        event_name="VK_MEDIA_PLAY_PAUSE",
        source="WH_KEYBOARD_LL",
        is_key_down=True,
        timestamp=10.00,
    )
    ev2 = RawButtonEvent(
        event_name="VK_MEDIA_PLAY_PAUSE",
        source="WH_KEYBOARD_LL",
        is_key_down=True,
        timestamp=10.03,
    )
    ev3 = RawButtonEvent(
        event_name="VK_MEDIA_PLAY_PAUSE",
        source="WH_KEYBOARD_LL",
        is_key_down=True,
        timestamp=10.15,
    )
    assert len(interp.process(ev1)) == 1
    assert len(interp.process(ev2)) == 0
    assert len(interp.process(ev3)) == 1


def test_core_audio_suppressed_after_vk_volume() -> None:
    interp = EventInterpreter(debounce_ms=20, multi_tap_window_ms=0)
    vk_vol = RawButtonEvent(
        event_name="VK_VOLUME_UP",
        source="WH_KEYBOARD_LL",
        is_key_down=True,
        timestamp=20.00,
    )
    ca_vol = RawButtonEvent(
        event_name="AUDIO_VOLUME_UP",
        source="CoreAudioVolume",
        is_key_down=True,
        is_key_up=True,
        timestamp=20.05,
    )
    assert len(interp.process(vk_vol)) == 1
    assert len(interp.process(ca_vol)) == 0


def test_multi_tap_double_press() -> None:
    results = []
    interp = EventInterpreter(debounce_ms=10, multi_tap_window_ms=120)
    interp.on_interpreted = lambda ev: results.append(ev)

    interp.process(
        RawButtonEvent(
            event_name="VK_MEDIA_PLAY_PAUSE",
            source="WH_KEYBOARD_LL",
            is_key_down=True,
            timestamp=1.00,
        )
    )
    interp.process(
        RawButtonEvent(
            event_name="VK_MEDIA_PLAY_PAUSE",
            source="WH_KEYBOARD_LL",
            is_key_down=True,
            timestamp=1.05,
        )
    )
    time.sleep(0.22)
    assert len(results) == 1
    assert results[0].gesture == GestureType.DOUBLE_PRESS


def test_long_press_and_release() -> None:
    results = []
    interp = EventInterpreter(debounce_ms=10, multi_tap_window_ms=0, long_press_ms=100)
    interp.has_long_press_mapping = lambda name: name == "VK_MEDIA_NEXT_TRACK"
    interp.on_interpreted = lambda ev: results.append(ev)

    interp.process(
        RawButtonEvent(
            event_name="VK_MEDIA_NEXT_TRACK",
            source="WH_KEYBOARD_LL",
            is_key_down=True,
            is_key_up=False,
            timestamp=5.00,
        )
    )
    time.sleep(0.18)
    interp.process(
        RawButtonEvent(
            event_name="VK_MEDIA_NEXT_TRACK",
            source="WH_KEYBOARD_LL",
            is_key_down=False,
            is_key_up=True,
            timestamp=5.18,
        )
    )
    assert any(r.gesture == GestureType.LONG_PRESS for r in results)
    assert not any(r.gesture == GestureType.SINGLE_PRESS for r in results)
