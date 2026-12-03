"""Deep Windows hardware, Bluetooth, Audio, HID, and Sensor capability inspector."""

from __future__ import annotations

from datetime import datetime
import logging
import platform
import sys

from app.models import (
    AudioEndpointInfo,
    BluetoothDeviceInfo,
    BluetoothRadioInfo,
    DiagnosticLogEntry,
    DiagnosticReport,
    RawInputDeviceInfo,
)
from bluetooth.device_manager import BluetoothDeviceManager
from bluetooth.win_bt_api import (
    WinBluetoothAPI,
    enumerate_audio_endpoints,
    enumerate_ble_registry_devices,
    enumerate_raw_input_devices,
    normalize_mac,
)

logger = logging.getLogger("headmouse.diagnostics.inspector")


class DeviceInspector:
    """Investigates real Windows interfaces exposed by the connected headphones."""

    def __init__(
        self,
        bt_api: WinBluetoothAPI | None = None,
        device_manager: BluetoothDeviceManager | None = None,
    ) -> None:
        self._api = bt_api or WinBluetoothAPI()
        self._manager = device_manager

    def inspect(
        self,
        target_name_hint: str = "pTron BT",
        target_mac: str = "",
        observed_events: list[DiagnosticLogEntry] | None = None,
    ) -> DiagnosticReport:
        """Collect live Windows hardware interfaces and build a factual capability report."""
        notes: list[str] = []
        unsupported: list[str] = []
        limitations: list[str] = []
        options: list[str] = []

        radio: BluetoothRadioInfo | None = None
        all_bt: list[BluetoothDeviceInfo] = []
        target_dev: BluetoothDeviceInfo | None = None

        if self._manager is not None:
            _, target_dev, msg = self._manager.refresh_status(issue_inquiry=False)
            radio = self._manager.radio
            all_bt = self._manager.last_devices
            if msg:
                notes.append(msg)
        else:
            radio, radio_err = self._api.get_primary_radio()
            if radio_err:
                notes.append(radio_err)
            all_bt, scan_err = self._api.enumerate_devices(issue_inquiry=False)
            if scan_err:
                notes.append(scan_err)
            norm_target = normalize_mac(target_mac)
            for dev in all_bt:
                if norm_target and normalize_mac(dev.address) == norm_target:
                    target_dev = dev
                    break
                if target_name_hint and target_name_hint.lower() in dev.name.lower():
                    target_dev = dev
                    break

        filter_hint = target_dev.name if target_dev else target_name_hint
        endpoints: list[AudioEndpointInfo] = enumerate_audio_endpoints(filter_text=filter_hint)
        if not endpoints and target_name_hint:
            endpoints = enumerate_audio_endpoints(filter_text="pTron")

        raw_inputs, raw_err = enumerate_raw_input_devices()
        if raw_err:
            notes.append(raw_err)

        ble_devices = enumerate_ble_registry_devices()

        # Check whether any Raw Input HID device belongs to the target headphone's VID/PID or MAC
        hid_match = False
        motion_sensor = False
        if target_dev is not None:
            t_vid = target_dev.vendor_id
            t_pid = target_dev.product_id
            t_mac = normalize_mac(target_dev.address)
            for ri in raw_inputs:
                path_low = ri.path.lower()
                if t_mac and t_mac in path_low:
                    hid_match = True
                if t_vid and t_pid and ri.vendor_id == t_vid and ri.product_id == t_pid:
                    hid_match = True
                # Usage Page 0x0020 = HID Sensors
                if ri.usage_page == 0x0020:
                    if t_mac and t_mac in path_low:
                        motion_sensor = True

        # Analyze exposed services on target_dev
        service_uuids = {s.short_uuid.upper() for s in (target_dev.services if target_dev else [])}

        if not hid_match and "1124" not in service_uuids:
            unsupported.append(
                "Bluetooth HID Profile (UUID 0x1124 / HOGP 0x1812): Not advertised in SDP and no matching Raw Input HID device found."
            )
            limitations.append(
                "Headphone buttons are NOT exposed as raw HID reports. Windows receives only firmware-translated media/audio profile events."
            )

        if not any(target_name_hint.lower() in b.name.lower() if hasattr(b, "name") else False for b in []) and not any(
            (target_dev and normalize_mac(target_dev.address) in b.lower()) for b in ble_devices
        ):
            unsupported.append(
                "Bluetooth Low Energy (BLE GATT / HOGP): No paired BLE/BTHLEDevice instance associated with target headphones."
            )

        if not motion_sensor:
            unsupported.append(
                "Motion Sensor / Accelerometer / Gyroscope: No HID Sensor (Usage Page 0x20) or BLE IMU service detected."
            )
            limitations.append(
                "Continuous 2D cursor movement cannot be driven directly by these headphones because no IMU/motion hardware is exposed."
            )

        # Firmware mode switching analysis
        firmware_mode_switching = False
        unsupported.append(
            "Verified Firmware-Level Mouse Mode: No documented vendor protocol for switching headphone firmware into a mouse mode."
        )
        limitations.append(
            "Press-and-hold or multi-button combinations handled internally by headset firmware cannot be reprogrammed from Windows if only a single AVRCP command is emitted."
        )

        # Implementation options based on verified interfaces
        if "110E" in service_uuids or "110C" in service_uuids:
            options.append(
                "AVRCP Media Key Interception (WH_KEYBOARD_LL): Intercept VK_MEDIA_PLAY_PAUSE, VK_MEDIA_NEXT_TRACK, VK_MEDIA_PREV_TRACK, VK_VOLUME_UP/DOWN in Mouse Mode and suppress default media actions."
            )
        if endpoints:
            options.append(
                "Core Audio Endpoint Volume Monitor (IAudioEndpointVolumeCallback): Detect AVRCP Absolute Volume step changes on Headphones endpoint as fallback for Volume+/Volume-."
            )
        if target_dev and target_dev.spp_com_port:
            options.append(
                f"SPP Serial Port ({target_dev.spp_com_port}): Exposed via RFCOMM (UUID 0x1101). Can be safely probed read-only in Diagnostics; no unverified commands are sent."
            )
        options.append(
            "Software-Level Mode Switching: HeadMouse implements Headphone Mode vs Mouse Mode in Windows software, preserving normal media playback in Headphone Mode."
        )

        return DiagnosticReport(
            generated_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            os_version=f"{platform.system()} {platform.release()} ({platform.version()})",
            python_version=sys.version.split()[0],
            radio=radio,
            target_device=target_dev,
            all_bluetooth_devices=all_bt,
            audio_endpoints=endpoints,
            raw_input_devices=raw_inputs,
            ble_devices_found=ble_devices,
            hid_matches_target_device=hid_match,
            motion_sensor_available=motion_sensor,
            firmware_mode_switching_supported=firmware_mode_switching,
            observed_events=list(observed_events or []),
            unsupported_capabilities=unsupported,
            implementation_options=options,
            hardware_limitations=limitations,
            diagnostic_notes=notes,
        )
