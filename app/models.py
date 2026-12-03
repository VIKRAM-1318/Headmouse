"""Shared domain models, enums, and typed data structures for HeadMouse."""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class OperatingMode(str, Enum):
    """Supported application operating modes."""

    HEADPHONE = "headphone_mode"
    MOUSE = "mouse_mode"


class ConnectionState(str, Enum):
    """Bluetooth connection states for the target headphone device."""

    UNKNOWN = "unknown"
    ADAPTER_UNAVAILABLE = "adapter_unavailable"
    DISCONNECTED = "disconnected"
    SCANNING = "scanning"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    PERMISSION_DENIED = "permission_denied"
    ERROR = "error"


class GestureType(str, Enum):
    """Supported button gesture interpretations."""

    SINGLE_PRESS = "single_press"
    DOUBLE_PRESS = "double_press"
    TRIPLE_PRESS = "triple_press"
    LONG_PRESS = "long_press"
    PRESS_AND_HOLD = "press_and_hold"
    RELEASE = "release"


class MouseActionType(str, Enum):
    """Supported mouse actions in Mouse Mode."""

    NONE = "none"
    LEFT_CLICK = "left_click"
    RIGHT_CLICK = "right_click"
    MIDDLE_CLICK = "middle_click"
    DOUBLE_CLICK = "double_click"
    LEFT_DOWN = "left_down"
    LEFT_UP = "left_up"
    TOGGLE_LEFT_HOLD = "toggle_left_hold"
    RIGHT_DOWN = "right_down"
    RIGHT_UP = "right_up"
    SCROLL_UP = "scroll_up"
    SCROLL_DOWN = "scroll_down"
    SCROLL_LEFT = "scroll_left"
    SCROLL_RIGHT = "scroll_right"
    CUSTOM_SHORTCUT = "custom_shortcut"


class CapabilityStatus(str, Enum):
    """Empirical verification status of hardware capabilities."""

    VERIFIED = "Verified"
    OBSERVED = "Observed"
    UNVERIFIED = "Unverified"
    UNAVAILABLE = "Unavailable"


@dataclass
class BluetoothRadioInfo:
    """Represents a local Windows Bluetooth radio adapter."""

    name: str
    address: str
    manufacturer_id: int | None = None
    lmp_version: int | None = None
    is_available: bool = True
    error_message: str = ""


@dataclass
class BluetoothServiceInfo:
    """Decoded Bluetooth Classic SDP service record."""

    uuid: str
    short_uuid: str
    name: str
    protocol: str = ""
    rfcomm_channel: int | None = None
    profile_version: str = ""
    raw_handle: str = ""


@dataclass
class AudioEndpointInfo:
    """Windows Core Audio / MMDevices endpoint associated with a device."""

    endpoint_id: str
    direction: str  # "Render" or "Capture"
    friendly_name: str
    device_desc: str
    state: int  # 1=Active, 2=Disabled, 4=NotPresent, 8=Unplugged

    @property
    def state_label(self) -> str:
        return {
            1: "Active",
            2: "Disabled",
            4: "NotPresent",
            8: "Unplugged",
        }.get(self.state, f"Unknown({self.state})")


@dataclass
class RawInputDeviceInfo:
    """Windows Raw Input device descriptor."""

    device_type: int  # 0=Mouse, 1=Keyboard, 2=HID, 3=Other
    path: str
    vendor_id: int = 0
    product_id: int = 0
    version_number: int = 0
    usage_page: int = 0
    usage: int = 0

    @property
    def type_label(self) -> str:
        return {0: "Mouse", 1: "Keyboard", 2: "HID"}.get(self.device_type, f"Type({self.device_type})")


@dataclass
class BluetoothDeviceInfo:
    """Complete Bluetooth device state and metadata."""

    name: str
    address: str  # Formatted AA:BB:CC:DD:EE:FF
    class_of_device: int = 0
    connected: bool = False
    remembered: bool = False
    authenticated: bool = False
    vendor_id: int | None = None
    product_id: int | None = None
    lmp_version: int | None = None
    bluetooth_spec_version: str = ""
    spp_com_port: str = ""
    services: list[BluetoothServiceInfo] = field(default_factory=list)
    last_seen: str = ""
    last_connected: str = ""
    pnp_instance_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RawButtonEvent:
    """Normalized low-level event captured from a Windows input or audio channel."""

    event_name: str  # e.g., VK_MEDIA_PLAY_PAUSE, AUDIO_VOLUME_UP
    source: str  # e.g., WH_KEYBOARD_LL, CoreAudioVolume, RawInputHID, SPP_COM
    is_key_down: bool = True
    is_key_up: bool = False
    is_injected: bool = False
    vk_code: int = 0
    scan_code: int = 0
    flags: int = 0
    extra_info: int = 0
    timestamp: float = 0.0
    details: str = ""

    @property
    def iso_timestamp(self) -> str:
        dt = datetime.fromtimestamp(self.timestamp or datetime.now(timezone.utc).timestamp())
        return dt.strftime("%H:%M:%S.%f")[:-3]


@dataclass
class InterpretedEvent:
    """Button event after debouncing and gesture interpretation."""

    event_name: str
    gesture: GestureType
    source: str
    timestamp: float
    hold_duration_ms: float = 0.0
    tap_count: int = 1
    details: str = ""


@dataclass
class ButtonMapping:
    """Configurable mapping from a detected headphone event/gesture to a mouse action."""

    id: str
    physical_control: str
    event_name: str
    gesture: str
    action: str
    action_params: dict[str, Any] = field(default_factory=dict)
    availability: str = CapabilityStatus.UNVERIFIED.value
    enabled: bool = True
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ButtonMapping":
        return cls(
            id=str(data["id"]),
            physical_control=str(data.get("physical_control", data["event_name"])),
            event_name=str(data["event_name"]),
            gesture=str(data.get("gesture", GestureType.SINGLE_PRESS.value)),
            action=str(data.get("action", MouseActionType.NONE.value)),
            action_params=dict(data.get("action_params", {})),
            availability=str(data.get("availability", CapabilityStatus.UNVERIFIED.value)),
            enabled=bool(data.get("enabled", True)),
            notes=str(data.get("notes", "")),
        )


@dataclass
class DiagnosticLogEntry:
    """Single row in the live diagnostic event log."""

    timestamp: str
    event_name: str
    source: str
    detection_result: str
    details: str = ""
    error_info: str = ""


@dataclass
class DiagnosticReport:
    """Full hardware capability and diagnostic investigation report."""

    generated_at: str
    os_version: str
    python_version: str
    radio: BluetoothRadioInfo | None
    target_device: BluetoothDeviceInfo | None
    all_bluetooth_devices: list[BluetoothDeviceInfo] = field(default_factory=list)
    audio_endpoints: list[AudioEndpointInfo] = field(default_factory=list)
    raw_input_devices: list[RawInputDeviceInfo] = field(default_factory=list)
    ble_devices_found: list[str] = field(default_factory=list)
    hid_matches_target_device: bool = False
    motion_sensor_available: bool = False
    firmware_mode_switching_supported: bool = False
    observed_events: list[DiagnosticLogEntry] = field(default_factory=list)
    unsupported_capabilities: list[str] = field(default_factory=list)
    implementation_options: list[str] = field(default_factory=list)
    hardware_limitations: list[str] = field(default_factory=list)
    diagnostic_notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
