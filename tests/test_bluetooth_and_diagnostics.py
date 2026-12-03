"""Automated tests for Bluetooth manager, disconnect safety, reconnect locking, and SDP parsing."""

from __future__ import annotations

from pathlib import Path
import threading
import time

from app.application import HeadMouseController
from app.configuration_manager import ConfigurationManager
from app.models import (
    BluetoothDeviceInfo,
    BluetoothRadioInfo,
    ConnectionState,
    MouseActionType,
    OperatingMode,
)
from bluetooth.device_manager import BluetoothDeviceManager
from bluetooth.device_scanner import BluetoothDeviceScanner
from bluetooth.win_bt_api import parse_sdp_record
from mouse.mouse_actions import MouseActionSpec


class FakeBtAPI:
    def __init__(self, radio_ok: bool = True, connected: bool = True, slow_reconnect: bool = False) -> None:
        self.radio_ok = radio_ok
        self.connected = connected
        self.slow_reconnect = slow_reconnect
        self.service_calls: list[tuple[str, bool]] = []

    def get_primary_radio(self):
        if not self.radio_ok:
            return None, "No local Bluetooth radio found."
        return BluetoothRadioInfo(name="TestRadio", address="AA:BB:CC:DD:EE:FF"), ""

    def enumerate_devices(self, issue_inquiry=False, timeout_multiplier=2, include_unknown=False):
        return (
            [
                BluetoothDeviceInfo(
                    name="pTron BT",
                    address="41:42:0E:04:50:34",
                    class_of_device=0x240418,
                    connected=self.connected,
                    remembered=True,
                    authenticated=True,
                )
            ],
            "",
        )

    def set_audio_services_state(self, mac_address: str, enable: bool):
        if self.slow_reconnect:
            time.sleep(0.2)
        self.service_calls.append((mac_address, enable))
        self.connected = enable
        return True, "OK"


def test_adapter_unavailable_and_disconnect_handling() -> None:
    api = FakeBtAPI(radio_ok=False)
    mgr = BluetoothDeviceManager(bt_api=api, scanner=BluetoothDeviceScanner(api))
    state, _, msg = mgr.refresh_status()
    assert state == ConnectionState.ADAPTER_UNAVAILABLE
    assert "radio" in msg.lower()


def test_duplicate_reconnect_prevention() -> None:
    api = FakeBtAPI(radio_ok=True, connected=False, slow_reconnect=True)
    mgr = BluetoothDeviceManager(bt_api=api, scanner=BluetoothDeviceScanner(api))
    results: list[tuple[bool, str]] = []

    t1 = threading.Thread(target=lambda: results.append(mgr.reconnect()))
    t1.start()
    time.sleep(0.05)
    ok2, msg2 = mgr.reconnect()
    t1.join()

    assert not ok2
    assert "already in progress" in msg2.lower()
    assert len(api.service_calls) == 1


def test_unexpected_disconnect_releases_buttons_and_restores_headphone_mode(tmp_path: Path) -> None:
    cfg = ConfigurationManager(
        default_path=Path("config/default_mappings.json"),
        user_path=tmp_path / "user.json",
    )
    ctrl = HeadMouseController(config_manager=cfg, enable_system_hooks=False)
    ctrl.set_mode(OperatingMode.MOUSE)
    # Pretend a drag/hold was engaged (using mock or direct state)
    ctrl.mouse_controller._held_buttons.add("left")
    ctrl._handle_unexpected_disconnect(None, "Headphones powered off")

    assert ctrl.mouse_controller.held_buttons == set()
    assert ctrl.mode_manager.current_mode == OperatingMode.HEADPHONE.value
    ctrl.shutdown()


def test_sdp_record_parser_decodes_real_avrcp_and_spp_blobs() -> None:
    # Real cached SDP hex observed from pTron BT (00010001 SPP Ch 1, 00010005 AVRCP Target)
    spp_hex = "35540900000a0001000109000136000319110109000436000e360003190100360005190003080109000536000319100209000636000909656e09006a0901000900093600093600061911010901020901002503535050"
    spp = parse_sdp_record(bytes.fromhex(spp_hex), "00010001")
    assert spp is not None
    assert spp.short_uuid == "1101"
    assert spp.rfcomm_channel == 1
    assert "SPP" in spp.name

    avrcp_hex = "353e0900000a0001000509000136000319110c09000436001236000619010009001736000619001709010409000936000936000619110e090106090311090002"
    avrcp = parse_sdp_record(bytes.fromhex(avrcp_hex), "00010005")
    assert avrcp is not None
    assert avrcp.short_uuid == "110C"
    assert avrcp.profile_version == "1.6"
