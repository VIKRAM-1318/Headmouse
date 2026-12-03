"""Maps interpreted headphone button gestures to mode-specific mouse actions."""

from __future__ import annotations

import logging
from typing import Iterable

from app.models import ButtonMapping, GestureType, InterpretedEvent, MouseActionType, OperatingMode
from mouse.mouse_actions import MouseActionSpec

logger = logging.getLogger("headmouse.input.mapper")


class InputMapper:
    """Resolves (OperatingMode, event_name, gesture) -> MouseActionSpec."""

    def __init__(self) -> None:
        self._mode_maps: dict[str, dict[tuple[str, str], ButtonMapping]] = {}

    def load_mappings(self, mode: str | OperatingMode, mappings: Iterable[ButtonMapping]) -> None:
        mode_key = mode.value if isinstance(mode, OperatingMode) else str(mode)
        table: dict[tuple[str, str], ButtonMapping] = {}
        for m in mappings:
            if not m.enabled:
                continue
            key = (m.event_name, m.gesture)
            if key in table:
                logger.warning("Duplicate mapping for %s in %s; keeping %s.", key, mode_key, table[key].id)
                continue
            table[key] = m
        self._mode_maps[mode_key] = table

    def resolve(self, mode: str | OperatingMode, event: InterpretedEvent) -> MouseActionSpec | None:
        mode_key = mode.value if isinstance(mode, OperatingMode) else str(mode)
        table = self._mode_maps.get(mode_key, {})
        mapping = table.get((event.event_name, event.gesture.value))
        if mapping is None:
            return None
        try:
            action = MouseActionType(mapping.action)
        except ValueError:
            logger.warning("Unknown action '%s' in mapping '%s'", mapping.action, mapping.id)
            return None
        return MouseActionSpec(action=action, params=dict(mapping.action_params))

    def should_suppress_key(self, mode: str | OperatingMode, event_name: str) -> bool:
        """Return True if an active mapping exists for event_name in this mode."""
        mode_key = mode.value if isinstance(mode, OperatingMode) else str(mode)
        if mode_key == OperatingMode.HEADPHONE.value:
            return False
        table = self._mode_maps.get(mode_key, {})
        return any(ev == event_name for (ev, _) in table.keys())

    def has_gesture(self, mode: str | OperatingMode, event_name: str, gesture: GestureType) -> bool:
        mode_key = mode.value if isinstance(mode, OperatingMode) else str(mode)
        table = self._mode_maps.get(mode_key, {})
        return (event_name, gesture.value) in table
