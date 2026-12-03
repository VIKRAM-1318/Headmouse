"""Debouncing, press/release tracking, long-press, and multi-tap gesture interpreter."""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable

from app.models import GestureType, InterpretedEvent, RawButtonEvent

logger = logging.getLogger("headmouse.input.interpreter")


class EventInterpreter:
    """Converts RawButtonEvent streams into debounced InterpretedEvents."""

    def __init__(
        self,
        debounce_ms: int = 60,
        multi_tap_window_ms: int = 0,
        long_press_ms: int = 600,
    ) -> None:
        self._debounce_sec = max(0.0, debounce_ms / 1000.0)
        self._multi_tap_sec = max(0.0, multi_tap_window_ms / 1000.0)
        self._long_press_sec = max(0.1, long_press_ms / 1000.0)

        self._lock = threading.Lock()
        self._last_trigger_ts: dict[str, float] = {}
        self._last_vk_volume_ts: float = 0.0
        self._pressed_since: dict[str, float] = {}
        self._long_fired: dict[str, bool] = {}
        self._tap_counts: dict[str, int] = {}
        self._tap_timers: dict[str, threading.Timer] = {}
        self._long_timers: dict[str, threading.Timer] = {}
        self._last_source: dict[str, str] = {}

        self.on_interpreted: Callable[[InterpretedEvent], None] | None = None
        self.has_long_press_mapping: Callable[[str], bool] | None = None
        self.has_hold_release_mapping: Callable[[str], bool] | None = None

    def configure(
        self,
        debounce_ms: int | None = None,
        multi_tap_window_ms: int | None = None,
        long_press_ms: int | None = None,
    ) -> None:
        with self._lock:
            if debounce_ms is not None:
                self._debounce_sec = max(0.0, debounce_ms / 1000.0)
            if multi_tap_window_ms is not None:
                self._multi_tap_sec = max(0.0, multi_tap_window_ms / 1000.0)
            if long_press_ms is not None:
                self._long_press_sec = max(0.1, long_press_ms / 1000.0)

    def reset(self) -> None:
        """Cancel pending multi-tap or long-press timers safely."""
        with self._lock:
            for t in self._tap_timers.values():
                t.cancel()
            for t in self._long_timers.values():
                t.cancel()
            self._tap_timers.clear()
            self._long_timers.clear()
            self._pressed_since.clear()
            self._long_fired.clear()
            self._tap_counts.clear()

    def process(self, raw: RawButtonEvent) -> list[InterpretedEvent]:
        """Process a raw event synchronously (or schedule multi-tap timer)."""
        now = raw.timestamp or time.monotonic()
        emitted: list[InterpretedEvent] = []
        name = raw.event_name

        with self._lock:
            # Suppress redundant CoreAudio delta if VK_VOLUME_* just fired within 150ms
            if name in ("VK_VOLUME_UP", "VK_VOLUME_DOWN") and raw.is_key_down:
                self._last_vk_volume_ts = now
            elif name in ("AUDIO_VOLUME_UP", "AUDIO_VOLUME_DOWN"):
                if (now - self._last_vk_volume_ts) < 0.15:
                    logger.debug("Suppressed duplicate %s following VK_VOLUME_*", name)
                    return []

            # Pulse events (like CoreAudioVolume or SimulatedTest single-shot)
            is_pulse = raw.is_key_down and raw.is_key_up

            if raw.is_key_down:
                last_ts = self._last_trigger_ts.get(name, 0.0)
                if (now - last_ts) < self._debounce_sec:
                    logger.debug("Debounced %s (dt=%.1fms)", name, (now - last_ts) * 1000)
                    return []
                self._last_trigger_ts[name] = now
                self._last_source[name] = raw.source

                if not is_pulse:
                    self._pressed_since[name] = now
                    self._long_fired[name] = False

                if self.has_hold_release_mapping and self.has_hold_release_mapping(name):
                    ev = InterpretedEvent(
                        event_name=name,
                        gesture=GestureType.PRESS_AND_HOLD,
                        source=raw.source,
                        timestamp=now,
                    )
                    emitted.append(ev)

                # If long-press mapping is configured and key isn't an instantaneous pulse
                if (
                    not is_pulse
                    and self.has_long_press_mapping
                    and self.has_long_press_mapping(name)
                ):
                    old_lt = self._long_timers.pop(name, None)
                    if old_lt:
                        old_lt.cancel()
                    lt = threading.Timer(
                        self._long_press_sec,
                        self._fire_long_press,
                        args=(name, raw.source, now),
                    )
                    lt.daemon = True
                    self._long_timers[name] = lt
                    lt.start()

                # Instant single_press when multi_tap_window_ms == 0 and no long-press wait needed
                if self._multi_tap_sec <= 0.0:
                    if not (
                        not is_pulse
                        and self.has_long_press_mapping
                        and self.has_long_press_mapping(name)
                    ):
                        emitted.append(
                            InterpretedEvent(
                                event_name=name,
                                gesture=GestureType.SINGLE_PRESS,
                                source=raw.source,
                                timestamp=now,
                            )
                        )
                else:
                    # Accumulate taps in multi-tap window
                    old_tt = self._tap_timers.pop(name, None)
                    if old_tt:
                        old_tt.cancel()
                    count = self._tap_counts.get(name, 0) + 1
                    self._tap_counts[name] = count
                    if count >= 3:
                        self._tap_counts[name] = 0
                        emitted.append(
                            InterpretedEvent(
                                event_name=name,
                                gesture=GestureType.TRIPLE_PRESS,
                                source=raw.source,
                                timestamp=now,
                                tap_count=3,
                            )
                        )
                    else:
                        tt = threading.Timer(
                            self._multi_tap_sec,
                            self._flush_tap_count,
                            args=(name, raw.source, now),
                        )
                        tt.daemon = True
                        self._tap_timers[name] = tt
                        tt.start()

            if raw.is_key_up and not is_pulse:
                start_ts = self._pressed_since.pop(name, now)
                hold_ms = max(0.0, (now - start_ts) * 1000.0)
                lt = self._long_timers.pop(name, None)
                if lt:
                    lt.cancel()
                was_long = self._long_fired.pop(name, False)

                if self.has_hold_release_mapping and self.has_hold_release_mapping(name):
                    emitted.append(
                        InterpretedEvent(
                            event_name=name,
                            gesture=GestureType.RELEASE,
                            source=raw.source,
                            timestamp=now,
                            hold_duration_ms=hold_ms,
                        )
                    )
                elif (
                    not was_long
                    and self._multi_tap_sec <= 0.0
                    and self.has_long_press_mapping
                    and self.has_long_press_mapping(name)
                ):
                    emitted.append(
                        InterpretedEvent(
                            event_name=name,
                            gesture=GestureType.SINGLE_PRESS,
                            source=raw.source,
                            timestamp=now,
                            hold_duration_ms=hold_ms,
                        )
                    )

        for ev in emitted:
            self._emit(ev)
        return emitted

    def _fire_long_press(self, name: str, source: str, down_ts: float) -> None:
        with self._lock:
            if name not in self._pressed_since:
                return
            self._long_fired[name] = True
            tt = self._tap_timers.pop(name, None)
            if tt:
                tt.cancel()
            self._tap_counts.pop(name, None)
        self._emit(
            InterpretedEvent(
                event_name=name,
                gesture=GestureType.LONG_PRESS,
                source=source,
                timestamp=time.monotonic(),
                hold_duration_ms=self._long_press_sec * 1000.0,
            )
        )

    def _flush_tap_count(self, name: str, source: str, ts: float) -> None:
        with self._lock:
            count = self._tap_counts.pop(name, 0)
            self._tap_timers.pop(name, None)
        if count == 1:
            gesture = GestureType.SINGLE_PRESS
        elif count == 2:
            gesture = GestureType.DOUBLE_PRESS
        elif count >= 3:
            gesture = GestureType.TRIPLE_PRESS
        else:
            return
        self._emit(
            InterpretedEvent(
                event_name=name,
                gesture=gesture,
                source=source,
                timestamp=ts,
                tap_count=count,
            )
        )

    def _emit(self, ev: InterpretedEvent) -> None:
        if self.on_interpreted:
            self.on_interpreted(ev)
