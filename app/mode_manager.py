"""Extensible operating mode registry and transition manager."""

from __future__ import annotations

from dataclasses import dataclass
import logging
import threading
from typing import Callable

from app.models import OperatingMode

logger = logging.getLogger("headmouse.modes")


@dataclass
class ModeDefinition:
    """Descriptor for an operating mode."""

    mode_id: str
    display_name: str
    description: str
    intercepts_media_keys: bool = False
    is_firmware_mode: bool = False  # Software mode on Windows (not headset firmware)


class ModeManager:
    """Manages active operating mode and safe transitions."""

    def __init__(self, initial_mode: str = OperatingMode.HEADPHONE.value) -> None:
        self._lock = threading.Lock()
        self._modes: dict[str, ModeDefinition] = {
            OperatingMode.HEADPHONE.value: ModeDefinition(
                mode_id=OperatingMode.HEADPHONE.value,
                display_name="Headphone Mode",
                description="Normal headphone playback, media keys, and volume behavior.",
                intercepts_media_keys=False,
                is_firmware_mode=False,
            ),
            OperatingMode.MOUSE.value: ModeDefinition(
                mode_id=OperatingMode.MOUSE.value,
                display_name="Mouse Mode",
                description="Windows software mode routing verified headphone events to mouse actions.",
                intercepts_media_keys=True,
                is_firmware_mode=False,
            ),
        }
        self._current_mode: str = (
            initial_mode if initial_mode in self._modes else OperatingMode.HEADPHONE.value
        )
        self._listeners: list[Callable[[str, str], None]] = []
        self._before_exit_callbacks: list[Callable[[str], None]] = []

    def register_mode(self, definition: ModeDefinition) -> None:
        """Register an additional mode without redesigning the manager."""
        with self._lock:
            self._modes[definition.mode_id] = definition

    def list_modes(self) -> list[ModeDefinition]:
        with self._lock:
            return list(self._modes.values())

    @property
    def current_mode(self) -> str:
        with self._lock:
            return self._current_mode

    @property
    def current_definition(self) -> ModeDefinition:
        with self._lock:
            return self._modes[self._current_mode]

    @property
    def is_mouse_mode(self) -> bool:
        return self.current_mode == OperatingMode.MOUSE.value

    def add_mode_changed_listener(self, cb: Callable[[str, str], None]) -> None:
        with self._lock:
            self._listeners.append(cb)

    def add_before_exit_callback(self, cb: Callable[[str], None]) -> None:
        with self._lock:
            self._before_exit_callbacks.append(cb)

    def set_mode(self, target_mode: str | OperatingMode) -> tuple[bool, str]:
        mode_id = target_mode.value if isinstance(target_mode, OperatingMode) else str(target_mode)
        with self._lock:
            if mode_id not in self._modes:
                return False, f"Unknown mode '{mode_id}'."
            if mode_id == self._current_mode:
                return True, f"Already in {self._modes[mode_id].display_name}."
            old_mode = self._current_mode
            exit_cbs = list(self._before_exit_callbacks)
            listeners = list(self._listeners)

        # Release held inputs before switching modes
        for cb in exit_cbs:
            try:
                cb(old_mode)
            except Exception as exc:
                logger.exception("Error in before_exit callback for %s: %s", old_mode, exc)

        with self._lock:
            self._current_mode = mode_id
            disp = self._modes[mode_id].display_name

        logger.info("Mode switched: %s -> %s", old_mode, mode_id)
        for cb in listeners:
            try:
                cb(old_mode, mode_id)
            except Exception as exc:
                logger.exception("Error in mode_changed listener: %s", exc)
        return True, f"Switched to {disp}."

    def toggle_mode(self) -> tuple[bool, str]:
        target = (
            OperatingMode.HEADPHONE.value
            if self.current_mode == OperatingMode.MOUSE.value
            else OperatingMode.MOUSE.value
        )
        return self.set_mode(target)
