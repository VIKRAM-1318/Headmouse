"""Cancellable Bluetooth device scanner using Windows BluetoothApis.dll."""

from __future__ import annotations

import logging
import threading
from typing import Callable

from app.models import BluetoothDeviceInfo, BluetoothRadioInfo
from bluetooth.win_bt_api import WinBluetoothAPI, read_registry_bluetooth_devices

logger = logging.getLogger("headmouse.bluetooth.scanner")


class BluetoothDeviceScanner:
    """Scans local Bluetooth radio and paired/nearby devices without blocking callers."""

    def __init__(self, bt_api: WinBluetoothAPI | None = None) -> None:
        self._api = bt_api or WinBluetoothAPI()
        self._cancel_event = threading.Event()
        self._lock = threading.Lock()
        self._scanning = False

    @property
    def is_scanning(self) -> bool:
        return self._scanning

    def cancel(self) -> None:
        """Signal any active scan to abort."""
        self._cancel_event.set()

    def get_radio_status(self) -> tuple[BluetoothRadioInfo | None, str]:
        """Inspect local Windows Bluetooth adapter availability."""
        try:
            return self._api.get_primary_radio()
        except OSError as exc:
            msg = f"Failed to load or query Windows Bluetooth APIs: {exc}"
            logger.error(msg)
            return None, msg

    def scan_devices(
        self,
        issue_inquiry: bool = False,
        include_unknown: bool = False,
        timeout_multiplier: int = 2,
    ) -> tuple[list[BluetoothDeviceInfo], str]:
        """Scan paired/connected (and optionally nearby) Bluetooth devices.

        Falls back to registry metadata if Win32 radio enumeration is restricted
        (e.g., restricted sandbox), while explicitly noting the fallback.
        """
        with self._lock:
            if self._scanning:
                return [], "Scan already in progress."
            self._scanning = True
            self._cancel_event.clear()

        try:
            if self._cancel_event.is_set():
                return [], "Scan cancelled."

            devices, err = self._api.enumerate_devices(
                issue_inquiry=issue_inquiry,
                timeout_multiplier=timeout_multiplier,
                include_unknown=include_unknown,
            )
            if self._cancel_event.is_set():
                return [], "Scan cancelled."

            if err and not devices:
                # Provide registry fallback only as cached metadata, never claiming connected=True
                cached = read_registry_bluetooth_devices()
                if cached:
                    return (
                        cached,
                        f"{err} Showing cached paired device metadata from Windows Registry.",
                    )
                return [], err

            return devices, err
        except PermissionError as exc:
            msg = f"Permission denied during Bluetooth scan: {exc}"
            logger.error(msg)
            return [], msg
        except Exception as exc:
            msg = f"Unexpected Bluetooth scan error: {exc}"
            logger.exception(msg)
            return [], msg
        finally:
            self._scanning = False

    def scan_async(
        self,
        callback: Callable[[list[BluetoothDeviceInfo], str], None],
        issue_inquiry: bool = False,
        include_unknown: bool = False,
    ) -> threading.Thread:
        """Run a cancellable scan on a background worker thread."""

        def _worker() -> None:
            devices, err = self.scan_devices(
                issue_inquiry=issue_inquiry,
                include_unknown=include_unknown,
            )
            callback(devices, err)

        thread = threading.Thread(target=_worker, name="HeadMouse-BTScan", daemon=True)
        thread.start()
        return thread
