"""Live diagnostic event logger and guided physical button test recorder."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import logging
import threading
from typing import Callable

from app.models import CapabilityStatus, DiagnosticLogEntry, RawButtonEvent

logger = logging.getLogger("headmouse.events")


@dataclass
class PhysicalButtonProbeResult:
    """Outcome of a guided physical button test step."""

    control_label: str
    tested: bool = False
    observed_events: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    status: str = CapabilityStatus.UNVERIFIED.value
    notes: str = ""


DEFAULT_PHYSICAL_CONTROLS: list[str] = [
    "Power Button",
    "Multifunction / Play-Pause Button",
    "Volume Up (+) Single Press",
    "Volume Down (-) Single Press",
    "Volume Up (+) Long Press / Next Track",
    "Volume Down (-) Long Press / Previous Track",
    "Double Press / Voice Assistant Gesture",
    "Simultaneous Button Combination",
]


class DiagnosticEventMonitor:
    """Thread-safe ring buffer of live diagnostic button and system events."""

    def __init__(self, max_entries: int = 500) -> None:
        self._entries: deque[DiagnosticLogEntry] = deque(maxlen=max_entries)
        self._lock = threading.Lock()
        self._listeners: list[Callable[[DiagnosticLogEntry], None]] = []
        self._active_probe_control: str | None = None
        self._probe_results: dict[str, PhysicalButtonProbeResult] = {
            name: PhysicalButtonProbeResult(control_label=name)
            for name in DEFAULT_PHYSICAL_CONTROLS
        }

    def add_listener(self, cb: Callable[[DiagnosticLogEntry], None]) -> None:
        with self._lock:
            self._listeners.append(cb)

    def remove_listener(self, cb: Callable[[DiagnosticLogEntry], None]) -> None:
        with self._lock:
            self._listeners = [l for l in self._listeners if l != cb]

    def record_raw_event(
        self,
        raw: RawButtonEvent,
        detection_result: str = "Captured",
        error_info: str = "",
    ) -> DiagnosticLogEntry:
        phase = "DOWN" if raw.is_key_down else ("UP" if raw.is_key_up else "PULSE")
        detail_parts = [f"phase={phase}"]
        if raw.vk_code:
            detail_parts.append(f"vk=0x{raw.vk_code:02X}")
        if raw.scan_code:
            detail_parts.append(f"scan=0x{raw.scan_code:02X}")
        detail_parts.append(f"injected={raw.is_injected}")
        if raw.details:
            detail_parts.append(raw.details)

        entry = DiagnosticLogEntry(
            timestamp=raw.iso_timestamp,
            event_name=raw.event_name,
            source=raw.source,
            detection_result=detection_result,
            details=" | ".join(detail_parts),
            error_info=error_info,
        )
        self._append_entry(entry)

        with self._lock:
            if self._active_probe_control and raw.is_key_down:
                probe = self._probe_results.setdefault(
                    self._active_probe_control,
                    PhysicalButtonProbeResult(control_label=self._active_probe_control),
                )
                probe.tested = True
                if raw.event_name not in probe.observed_events:
                    probe.observed_events.append(raw.event_name)
                if raw.source not in probe.sources:
                    probe.sources.append(raw.source)
                probe.status = CapabilityStatus.VERIFIED.value

        return entry

    def record_system_event(
        self,
        event_name: str,
        source: str,
        detection_result: str,
        details: str = "",
        error_info: str = "",
    ) -> DiagnosticLogEntry:
        from datetime import datetime

        entry = DiagnosticLogEntry(
            timestamp=datetime.now().strftime("%H:%M:%S.%f")[:-3],
            event_name=event_name,
            source=source,
            detection_result=detection_result,
            details=details,
            error_info=error_info,
        )
        self._append_entry(entry)
        return entry

    def _append_entry(self, entry: DiagnosticLogEntry) -> None:
        logger.info(
            "%s | %s | %s | %s%s",
            entry.event_name,
            entry.source,
            entry.detection_result,
            entry.details,
            f" | ERROR={entry.error_info}" if entry.error_info else "",
        )
        with self._lock:
            self._entries.append(entry)
            listeners = list(self._listeners)
        for cb in listeners:
            try:
                cb(entry)
            except Exception:
                pass

    def get_entries(self) -> list[DiagnosticLogEntry]:
        with self._lock:
            return list(self._entries)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def start_probe(self, control_label: str) -> None:
        with self._lock:
            self._active_probe_control = control_label
            self._probe_results.setdefault(
                control_label, PhysicalButtonProbeResult(control_label=control_label)
            )

    def stop_probe(self, mark_unavailable_if_empty: bool = False, notes: str = "") -> PhysicalButtonProbeResult | None:
        with self._lock:
            ctrl = self._active_probe_control
            self._active_probe_control = None
            if not ctrl:
                return None
            probe = self._probe_results[ctrl]
            probe.tested = True
            if notes:
                probe.notes = notes
            if mark_unavailable_if_empty and not probe.observed_events:
                probe.status = CapabilityStatus.UNAVAILABLE.value
            return probe

    def get_probe_results(self) -> list[PhysicalButtonProbeResult]:
        with self._lock:
            return list(self._probe_results.values())
