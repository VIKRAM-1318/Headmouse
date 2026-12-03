"""Background Bluetooth connection and adapter state monitor."""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable

from app.models import BluetoothDeviceInfo, ConnectionState
from bluetooth.device_manager import BluetoothDeviceManager

logger = logging.getLogger("headmouse.bluetooth.monitor")


class ConnectionMonitor:
    """Polls Bluetooth connection state cleanly in a background thread."""

    def __init__(
        self,
        device_manager: BluetoothDeviceManager,
        poll_interval_sec: float = 2.0,
        auto_reconnect: bool = False,
        reconnect_interval_sec: int = 5,
    ) -> None:
        self._manager = device_manager
        self._poll_interval = max(0.5, float(poll_interval_sec))
        self._auto_reconnect = auto_reconnect
        self._reconnect_interval = max(1, int(reconnect_interval_sec))

        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_state: ConnectionState = ConnectionState.UNKNOWN
        self._last_reconnect_attempt: float = 0.0

        self.on_state_changed: Callable[[ConnectionState, BluetoothDeviceInfo | None, str], None] | None = None
        self.on_unexpected_disconnect: Callable[[BluetoothDeviceInfo | None, str], None] | None = None
        self.on_error: Callable[[str], None] | None = None

    def configure(
        self,
        poll_interval_sec: float | None = None,
        auto_reconnect: bool | None = None,
        reconnect_interval_sec: int | None = None,
    ) -> None:
        if poll_interval_sec is not None:
            self._poll_interval = max(0.5, float(poll_interval_sec))
        if auto_reconnect is not None:
            self._auto_reconnect = bool(auto_reconnect)
        if reconnect_interval_sec is not None:
            self._reconnect_interval = max(1, int(reconnect_interval_sec))

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.is_running:
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop, name="HeadMouse-ConnMonitor", daemon=True
        )
        self._thread.start()
        logger.info("Started Bluetooth connection monitor (interval=%.1fs).", self._poll_interval)

    def stop(self, timeout: float = 3.0) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        self._thread = None
        logger.info("Stopped Bluetooth connection monitor.")

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                prev = self._last_state
                state, dev, msg = self._manager.refresh_status(issue_inquiry=False)
                if state != prev:
                    logger.info("Bluetooth state changed: %s -> %s (%s)", prev.value, state.value, msg)
                    self._last_state = state
                    if prev == ConnectionState.CONNECTED and state in (
                        ConnectionState.DISCONNECTED,
                        ConnectionState.ADAPTER_UNAVAILABLE,
                    ):
                        if self.on_unexpected_disconnect:
                            self.on_unexpected_disconnect(dev, msg)
                    if self.on_state_changed:
                        self.on_state_changed(state, dev, msg)

                if (
                    self._auto_reconnect
                    and state == ConnectionState.DISCONNECTED
                    and dev is not None
                    and (time.monotonic() - self._last_reconnect_attempt) >= self._reconnect_interval
                ):
                    self._last_reconnect_attempt = time.monotonic()
                    logger.info("Attempting automatic reconnect to %s...", dev.name)
                    self._manager.reconnect()
            except Exception as exc:
                err_msg = f"Connection monitor error: {exc}"
                logger.exception(err_msg)
                if self.on_error:
                    self.on_error(err_msg)

            self._stop_event.wait(self._poll_interval)
