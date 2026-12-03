"""Unified physical button event detector orchestrating Windows capture channels."""

from __future__ import annotations

import logging
import time
from typing import Callable

from app.models import RawButtonEvent
from input.smtc_monitor import WinRTSmtcMonitor
from input.win_hooks import (
    CoreAudioVolumeMonitor,
    SppPassiveMonitor,
    WinInputHookThread,
)

logger = logging.getLogger("headmouse.input.detector")


class ButtonDetector:
    """Combines WH_KEYBOARD_LL, RawInputHID, CoreAudioVolume, and optional SPP."""

    def __init__(self) -> None:
        self.on_raw_event: Callable[[RawButtonEvent], None] | None = None
        self.on_hotkey: Callable[[], None] | None = None
        self.suppress_predicate: Callable[[RawButtonEvent], bool] | None = None

        self._hook_thread = WinInputHookThread(
            on_event=self._handle_raw_event,
            on_hotkey=self._handle_hotkey,
            suppress_predicate=self._should_suppress,
        )
        self._audio_monitor: CoreAudioVolumeMonitor | None = None
        self._smtc_monitor: WinRTSmtcMonitor | None = None
        self._spp_monitor: SppPassiveMonitor | None = None
        self._running = False
        self._enable_audio_mon = True
        self._enable_spp_mon = False
        self._spp_port = ""
        self._hotkey = "Ctrl+Alt+M"

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def hook_error(self) -> str:
        return self._hook_thread.last_error

    def configure(
        self,
        hotkey: str = "Ctrl+Alt+M",
        filter_injected_only: bool = False,
        enable_audio_monitor: bool = True,
        enable_spp_monitor: bool = False,
        spp_com_port: str = "",
    ) -> None:
        self._hotkey = hotkey
        self._hook_thread.set_filter_injected_only(filter_injected_only)
        self._hook_thread.set_hotkey(hotkey)
        self._enable_audio_mon = enable_audio_monitor
        self._enable_spp_mon = enable_spp_monitor
        self._spp_port = spp_com_port

    def set_mouse_mode_audio_guard(self, active: bool, restore_volume: bool) -> None:
        if self._audio_monitor is not None:
            self._audio_monitor.set_mouse_mode(active, restore_volume)
        if self._smtc_monitor is not None:
            self._smtc_monitor.set_enabled(active)

    def set_smtc_active(self, active: bool) -> None:
        if self._smtc_monitor is not None:
            self._smtc_monitor.set_enabled(active)

    def start(self) -> bool:
        if self._running:
            return True
        ok = self._hook_thread.start(hotkey_str=self._hotkey)
        self._smtc_monitor = WinRTSmtcMonitor(on_event=self._handle_raw_event)
        self._smtc_monitor.start()
        if self._enable_audio_mon:
            self._audio_monitor = CoreAudioVolumeMonitor(on_event=self._handle_raw_event)
            self._audio_monitor.start()
        if self._enable_spp_mon and self._spp_port:
            self._spp_monitor = SppPassiveMonitor(
                com_port=self._spp_port, on_event=self._handle_raw_event
            )
            self._spp_monitor.start()
        self._running = True
        logger.info("ButtonDetector started (keyboard_hook=%s, smtc_err=%r).", ok, self._smtc_monitor.last_error)
        return ok

    def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        self._hook_thread.stop()
        if self._smtc_monitor is not None:
            self._smtc_monitor.stop()
            self._smtc_monitor = None
        if self._audio_monitor is not None:
            self._audio_monitor.stop()
            self._audio_monitor = None
        if self._spp_monitor is not None:
            self._spp_monitor.stop()
            self._spp_monitor = None
        logger.info("ButtonDetector stopped.")

    def restart_spp_monitor(self, enable: bool, port: str) -> tuple[bool, str]:
        if self._spp_monitor is not None:
            self._spp_monitor.stop()
            self._spp_monitor = None
        self._enable_spp_mon = enable
        self._spp_port = port
        if enable and port and self._running:
            self._spp_monitor = SppPassiveMonitor(com_port=port, on_event=self._handle_raw_event)
            ok = self._spp_monitor.start()
            return ok, self._spp_monitor.last_error or f"Started passive SPP listener on {port}."
        return True, "SPP listener disabled."

    def inject_simulated_event(self, event_name: str, is_down: bool = True) -> None:
        """Emit a synthetic diagnostic/test event through the pipeline."""
        ev = RawButtonEvent(
            event_name=event_name,
            source="SimulatedTest",
            is_key_down=is_down,
            is_key_up=not is_down,
            is_injected=True,
            timestamp=time.monotonic(),
            details="Triggered via UI test control",
        )
        self._handle_raw_event(ev)

    def _should_suppress(self, ev: RawButtonEvent) -> bool:
        if self.suppress_predicate is not None:
            return bool(self.suppress_predicate(ev))
        return False

    def _handle_hotkey(self) -> None:
        if self.on_hotkey:
            self.on_hotkey()

    def _handle_raw_event(self, ev: RawButtonEvent) -> None:
        if self.on_raw_event:
            self.on_raw_event(ev)
