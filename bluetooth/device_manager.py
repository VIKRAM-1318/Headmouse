"""Bluetooth device identification, state tracking, and reconnect management."""

from __future__ import annotations

import logging
import threading
from typing import Callable

from app.models import BluetoothDeviceInfo, BluetoothRadioInfo, ConnectionState
from bluetooth.device_scanner import BluetoothDeviceScanner
from bluetooth.win_bt_api import WinBluetoothAPI, normalize_mac

logger = logging.getLogger("headmouse.bluetooth.manager")


class BluetoothDeviceManager:
    """Manages target headphone identification, connection state, and reconnects."""

    def __init__(
        self,
        name_hint: str = "pTron BT",
        mac_address: str = "",
        bt_api: WinBluetoothAPI | None = None,
        scanner: BluetoothDeviceScanner | None = None,
    ) -> None:
        self._api = bt_api or WinBluetoothAPI()
        self._scanner = scanner or BluetoothDeviceScanner(self._api)
        self._name_hint = name_hint
        self._mac_address = mac_address
        self._lock = threading.Lock()
        self._connect_in_progress = False
        self._state = ConnectionState.UNKNOWN
        self._radio: BluetoothRadioInfo | None = None
        self._target_device: BluetoothDeviceInfo | None = None
        self._last_devices: list[BluetoothDeviceInfo] = []
        self._last_diagnostic: str = ""

    @property
    def state(self) -> ConnectionState:
        return self._state

    @property
    def radio(self) -> BluetoothRadioInfo | None:
        return self._radio

    @property
    def target_device(self) -> BluetoothDeviceInfo | None:
        return self._target_device

    @property
    def last_devices(self) -> list[BluetoothDeviceInfo]:
        return list(self._last_devices)

    @property
    def last_diagnostic(self) -> str:
        return self._last_diagnostic

    def set_target(self, name_hint: str, mac_address: str = "") -> None:
        with self._lock:
            self._name_hint = name_hint.strip()
            self._mac_address = mac_address.strip()

    def _select_target(self, devices: list[BluetoothDeviceInfo]) -> BluetoothDeviceInfo | None:
        target_mac = normalize_mac(self._mac_address)
        if target_mac:
            for dev in devices:
                if normalize_mac(dev.address) == target_mac:
                    return dev
        hint = self._name_hint.lower().strip()
        if hint:
            for dev in devices:
                if hint in dev.name.lower():
                    return dev
        # Fallback: first connected audio/rendering headphone (COD major device 0x04)
        for dev in devices:
            if dev.connected and ((dev.class_of_device >> 8) & 0x1F) == 0x04:
                return dev
        return devices[0] if devices else None

    def refresh_status(self, issue_inquiry: bool = False) -> tuple[ConnectionState, BluetoothDeviceInfo | None, str]:
        """Refresh radio and target headphone state synchronously."""
        radio, radio_err = self._scanner.get_radio_status()
        self._radio = radio
        if radio is None:
            self._state = ConnectionState.ADAPTER_UNAVAILABLE
            self._last_diagnostic = radio_err or "Bluetooth adapter unavailable."
            return self._state, self._target_device, self._last_diagnostic

        devices, scan_err = self._scanner.scan_devices(issue_inquiry=issue_inquiry)
        self._last_devices = devices

        if "permission denied" in scan_err.lower():
            self._state = ConnectionState.PERMISSION_DENIED
            self._last_diagnostic = scan_err
            return self._state, self._target_device, scan_err

        match = self._select_target(devices)
        self._target_device = match

        if match is None:
            self._state = ConnectionState.DISCONNECTED
            self._last_diagnostic = (
                scan_err
                or f"Headphones '{self._name_hint or self._mac_address}' not found in paired/nearby Bluetooth devices."
            )
            return self._state, None, self._last_diagnostic

        if match.connected:
            self._state = ConnectionState.CONNECTED
            self._last_diagnostic = (
                f"Connected to {match.name} ({match.address})."
                + (f" Note: {scan_err}" if scan_err else "")
            )
        else:
            self._state = ConnectionState.DISCONNECTED
            self._last_diagnostic = (
                f"{match.name} ({match.address}) is paired but currently disconnected."
                + (f" ({scan_err})" if scan_err else "")
            )
        return self._state, match, self._last_diagnostic

    def reconnect(self) -> tuple[bool, str]:
        """Attempt a manual reconnect using documented BluetoothSetServiceState API.

        Prevents duplicate concurrent connection attempts.
        """
        with self._lock:
            if self._connect_in_progress:
                return False, "Connection attempt already in progress."
            self._connect_in_progress = True

        try:
            self._state = ConnectionState.CONNECTING
            radio, radio_err = self._scanner.get_radio_status()
            self._radio = radio
            if radio is None:
                self._state = ConnectionState.ADAPTER_UNAVAILABLE
                self._last_diagnostic = radio_err
                return False, radio_err

            if self._target_device is None:
                self.refresh_status()

            mac = (
                self._target_device.address
                if self._target_device
                else self._mac_address
            )
            if not mac:
                self._state = ConnectionState.DISCONNECTED
                msg = "No paired target headphone MAC address available to reconnect."
                self._last_diagnostic = msg
                return False, msg

            ok, detail = self._api.set_audio_services_state(mac, enable=True)
            state, dev, status_msg = self.refresh_status()
            combined = f"{detail} | Status: {status_msg}"
            self._last_diagnostic = combined
            return (state == ConnectionState.CONNECTED) or ok, combined
        except PermissionError as exc:
            self._state = ConnectionState.PERMISSION_DENIED
            msg = f"Permission denied during reconnect: {exc}"
            self._last_diagnostic = msg
            return False, msg
        except Exception as exc:
            self._state = ConnectionState.ERROR
            msg = f"Reconnect failed: {exc}"
            self._last_diagnostic = msg
            logger.exception(msg)
            return False, msg
        finally:
            with self._lock:
                self._connect_in_progress = False

    def disconnect(self) -> tuple[bool, str]:
        """Request disabling active Bluetooth audio services for target headphones."""
        with self._lock:
            if self._connect_in_progress:
                return False, "Connection operation currently in progress."
            self._connect_in_progress = True

        try:
            mac = (
                self._target_device.address
                if self._target_device
                else self._mac_address
            )
            if not mac:
                return False, "No target headphone device selected."
            ok, detail = self._api.set_audio_services_state(mac, enable=False)
            self.refresh_status()
            self._last_diagnostic = detail
            return ok, detail
        except Exception as exc:
            msg = f"Disconnect failed: {exc}"
            self._last_diagnostic = msg
            return False, msg
        finally:
            with self._lock:
                self._connect_in_progress = False

    def reconnect_async(self, callback: Callable[[bool, str], None]) -> threading.Thread:
        """Execute reconnect on a background thread."""

        def _worker() -> None:
            ok, msg = self.reconnect()
            callback(ok, msg)

        t = threading.Thread(target=_worker, name="HeadMouse-BTReconnect", daemon=True)
        t.start()
        return t
