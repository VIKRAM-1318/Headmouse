"""64-bit safe Windows BluetoothApis.dll wrapper, Registry reader, and SDP record parser."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
from datetime import datetime
import logging
import re
import winreg
from typing import Any

from app.models import (
    AudioEndpointInfo,
    BluetoothDeviceInfo,
    BluetoothRadioInfo,
    BluetoothServiceInfo,
    RawInputDeviceInfo,
)

logger = logging.getLogger("headmouse.bluetooth.winapi")

# Standard Bluetooth SIG 16-bit Service/Protocol UUID names
KNOWN_BT_UUIDS: dict[str, str] = {
    "1101": "Serial Port Profile (SPP)",
    "1108": "Headset Profile (HSP)",
    "110a": "Audio Source (A2DP)",
    "110b": "Audio Sink (A2DP)",
    "110c": "A/V Remote Control Target (AVRCP)",
    "110d": "Advanced Audio Distribution (A2DP)",
    "110e": "A/V Remote Control (AVRCP)",
    "110f": "A/V Remote Control Controller (AVRCP)",
    "111e": "Handsfree (HFP)",
    "111f": "Handsfree Audio Gateway (HFP AG)",
    "1124": "Human Interface Device (HID)",
    "1200": "PnP Information",
    "1203": "Generic Audio",
    "1812": "HID over GATT Profile (HOGP BLE)",
}

LMP_VERSION_MAP: dict[int, str] = {
    6: "Bluetooth 4.0",
    7: "Bluetooth 4.1",
    8: "Bluetooth 4.2",
    9: "Bluetooth 5.0",
    10: "Bluetooth 5.1",
    11: "Bluetooth 5.2",
    12: "Bluetooth 5.3",
    14: "Bluetooth 5.4",
    15: "Bluetooth 6.0",
}


def format_mac(address_int: int) -> str:
    """Format a 48-bit Bluetooth address integer as AA:BB:CC:DD:EE:FF."""
    raw = f"{address_int & 0xFFFFFFFFFFFF:012X}"
    return ":".join(raw[i : i + 2] for i in range(0, 12, 2))


def normalize_mac(mac: str) -> str:
    """Normalize a MAC string to lowercase 12-hex-char form."""
    return re.sub(r"[^0-9a-fA-F]", "", mac).lower()


# ---- Win32 BluetoothApis.dll structures ----


class SYSTEMTIME(ctypes.Structure):
    _fields_ = [
        ("wYear", wt.WORD),
        ("wMonth", wt.WORD),
        ("wDayOfWeek", wt.WORD),
        ("wDay", wt.WORD),
        ("wHour", wt.WORD),
        ("wMinute", wt.WORD),
        ("wSecond", wt.WORD),
        ("wMilliseconds", wt.WORD),
    ]

    def to_iso(self) -> str:
        if self.wYear == 0:
            return ""
        try:
            return datetime(
                self.wYear,
                self.wMonth,
                self.wDay,
                self.wHour,
                self.wMinute,
                self.wSecond,
            ).strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            return ""


class BLUETOOTH_FIND_RADIO_PARAMS(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD)]


class BLUETOOTH_RADIO_INFO(ctypes.Structure):
    _fields_ = [
        ("dwSize", wt.DWORD),
        ("address", ctypes.c_uint64),
        ("szName", ctypes.c_wchar * 248),
        ("ulClassofDevice", wt.ULONG),
        ("lmpSubversion", wt.USHORT),
        ("manufacturer", wt.USHORT),
    ]


class BLUETOOTH_DEVICE_SEARCH_PARAMS(ctypes.Structure):
    _fields_ = [
        ("dwSize", wt.DWORD),
        ("fReturnAuthenticated", wt.BOOL),
        ("fReturnRemembered", wt.BOOL),
        ("fReturnUnknown", wt.BOOL),
        ("fReturnConnected", wt.BOOL),
        ("fIssueInquiry", wt.BOOL),
        ("cTimeoutMultiplier", ctypes.c_ubyte),
        ("hRadio", wt.HANDLE),
    ]


class BLUETOOTH_DEVICE_INFO(ctypes.Structure):
    _fields_ = [
        ("dwSize", wt.DWORD),
        ("Address", ctypes.c_uint64),
        ("ulClassofDevice", wt.ULONG),
        ("fConnected", wt.BOOL),
        ("fRemembered", wt.BOOL),
        ("fAuthenticated", wt.BOOL),
        ("stLastSeen", SYSTEMTIME),
        ("stLastUsed", SYSTEMTIME),
        ("szName", ctypes.c_wchar * 248),
    ]


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wt.DWORD),
        ("Data2", wt.WORD),
        ("Data3", wt.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def from_uuid16(cls, uuid16: int) -> "GUID":
        # Bluetooth Base UUID: 0000xxxx-0000-1000-8000-00805F9B34FB
        data4 = (ctypes.c_ubyte * 8)(0x80, 0x00, 0x00, 0x80, 0x5F, 0x9B, 0x34, 0xFB)
        return cls(uuid16 & 0xFFFF, 0x0000, 0x1000, data4)


class WinBluetoothAPI:
    """Thin 64-bit safe wrapper around Windows BluetoothApis.dll."""

    def __init__(self) -> None:
        self._bth = ctypes.WinDLL("BluetoothApis.dll", use_last_error=True)
        self._kernel32 = ctypes.WinDLL("kernel32.dll", use_last_error=True)
        self._configure_signatures()

    def _configure_signatures(self) -> None:
        b = self._bth
        b.BluetoothFindFirstRadio.argtypes = [
            ctypes.POINTER(BLUETOOTH_FIND_RADIO_PARAMS),
            ctypes.POINTER(wt.HANDLE),
        ]
        b.BluetoothFindFirstRadio.restype = wt.HANDLE

        b.BluetoothFindNextRadio.argtypes = [wt.HANDLE, ctypes.POINTER(wt.HANDLE)]
        b.BluetoothFindNextRadio.restype = wt.BOOL

        b.BluetoothFindRadioClose.argtypes = [wt.HANDLE]
        b.BluetoothFindRadioClose.restype = wt.BOOL

        b.BluetoothGetRadioInfo.argtypes = [
            wt.HANDLE,
            ctypes.POINTER(BLUETOOTH_RADIO_INFO),
        ]
        b.BluetoothGetRadioInfo.restype = wt.DWORD

        b.BluetoothFindFirstDevice.argtypes = [
            ctypes.POINTER(BLUETOOTH_DEVICE_SEARCH_PARAMS),
            ctypes.POINTER(BLUETOOTH_DEVICE_INFO),
        ]
        b.BluetoothFindFirstDevice.restype = wt.HANDLE

        b.BluetoothFindNextDevice.argtypes = [
            wt.HANDLE,
            ctypes.POINTER(BLUETOOTH_DEVICE_INFO),
        ]
        b.BluetoothFindNextDevice.restype = wt.BOOL

        b.BluetoothFindDeviceClose.argtypes = [wt.HANDLE]
        b.BluetoothFindDeviceClose.restype = wt.BOOL

        b.BluetoothGetDeviceInfo.argtypes = [
            wt.HANDLE,
            ctypes.POINTER(BLUETOOTH_DEVICE_INFO),
        ]
        b.BluetoothGetDeviceInfo.restype = wt.DWORD

        b.BluetoothEnumerateInstalledServices.argtypes = [
            wt.HANDLE,
            ctypes.POINTER(BLUETOOTH_DEVICE_INFO),
            ctypes.POINTER(wt.DWORD),
            ctypes.POINTER(GUID),
        ]
        b.BluetoothEnumerateInstalledServices.restype = wt.DWORD

        b.BluetoothSetServiceState.argtypes = [
            wt.HANDLE,
            ctypes.POINTER(BLUETOOTH_DEVICE_INFO),
            ctypes.POINTER(GUID),
            wt.DWORD,
        ]
        b.BluetoothSetServiceState.restype = wt.DWORD

        self._kernel32.CloseHandle.argtypes = [wt.HANDLE]
        self._kernel32.CloseHandle.restype = wt.BOOL

    def get_primary_radio(self) -> tuple[BluetoothRadioInfo | None, str]:
        """Return the first available local Bluetooth radio info, or (None, reason)."""
        params = BLUETOOTH_FIND_RADIO_PARAMS(ctypes.sizeof(BLUETOOTH_FIND_RADIO_PARAMS))
        h_radio = wt.HANDLE()
        h_find = self._bth.BluetoothFindFirstRadio(ctypes.byref(params), ctypes.byref(h_radio))
        if not h_find:
            err = ctypes.get_last_error()
            if err == 259:  # ERROR_NO_MORE_ITEMS
                return None, "No local Bluetooth radio found or adapter is disabled."
            if err == 5:  # ERROR_ACCESS_DENIED
                return None, "Access denied enumerating Bluetooth radio."
            return None, f"BluetoothFindFirstRadio failed (WinError {err})."

        try:
            info = BLUETOOTH_RADIO_INFO()
            info.dwSize = ctypes.sizeof(BLUETOOTH_RADIO_INFO)
            rc = self._bth.BluetoothGetRadioInfo(h_radio, ctypes.byref(info))
            if rc != 0:
                return (
                    BluetoothRadioInfo(
                        name="Windows Bluetooth Radio",
                        address="",
                        is_available=True,
                        error_message=f"BluetoothGetRadioInfo returned {rc}",
                    ),
                    "",
                )
            return (
                BluetoothRadioInfo(
                    name=info.szName or "Bluetooth Radio",
                    address=format_mac(info.address),
                    manufacturer_id=int(info.manufacturer),
                    is_available=True,
                ),
                "",
            )
        finally:
            if h_radio:
                self._kernel32.CloseHandle(h_radio)
            self._bth.BluetoothFindRadioClose(h_find)

    def enumerate_devices(
        self,
        issue_inquiry: bool = False,
        timeout_multiplier: int = 2,
        include_unknown: bool = False,
    ) -> tuple[list[BluetoothDeviceInfo], str]:
        """Enumerate paired, remembered, connected, or nearby Bluetooth Classic devices."""
        params = BLUETOOTH_FIND_RADIO_PARAMS(ctypes.sizeof(BLUETOOTH_FIND_RADIO_PARAMS))
        h_radio = wt.HANDLE()
        h_find_radio = self._bth.BluetoothFindFirstRadio(
            ctypes.byref(params), ctypes.byref(h_radio)
        )
        if not h_find_radio:
            err = ctypes.get_last_error()
            return [], f"Bluetooth adapter unavailable (WinError {err})."

        devices: list[BluetoothDeviceInfo] = []
        try:
            search = BLUETOOTH_DEVICE_SEARCH_PARAMS(
                dwSize=ctypes.sizeof(BLUETOOTH_DEVICE_SEARCH_PARAMS),
                fReturnAuthenticated=1,
                fReturnRemembered=1,
                fReturnUnknown=1 if include_unknown else 0,
                fReturnConnected=1,
                fIssueInquiry=1 if issue_inquiry else 0,
                cTimeoutMultiplier=max(1, min(10, timeout_multiplier)),
                hRadio=h_radio,
            )
            di = BLUETOOTH_DEVICE_INFO()
            di.dwSize = ctypes.sizeof(BLUETOOTH_DEVICE_INFO)
            h_dev_find = self._bth.BluetoothFindFirstDevice(
                ctypes.byref(search), ctypes.byref(di)
            )
            if not h_dev_find:
                err = ctypes.get_last_error()
                if err in (0, 259):
                    return [], ""
                return [], f"BluetoothFindFirstDevice failed (WinError {err})."

            try:
                while True:
                    mac_fmt = format_mac(di.Address)
                    reg_meta = read_bthport_device_metadata(mac_fmt)
                    dev = BluetoothDeviceInfo(
                        name=di.szName or mac_fmt,
                        address=mac_fmt,
                        class_of_device=int(di.ulClassofDevice),
                        connected=bool(di.fConnected),
                        remembered=bool(di.fRemembered),
                        authenticated=bool(di.fAuthenticated),
                        vendor_id=reg_meta.get("vendor_id"),
                        product_id=reg_meta.get("product_id"),
                        lmp_version=reg_meta.get("lmp_version"),
                        bluetooth_spec_version=reg_meta.get("bt_spec", ""),
                        spp_com_port=reg_meta.get("spp_com_port", ""),
                        services=reg_meta.get("services", []),
                        last_seen=di.stLastSeen.to_iso(),
                        last_connected=di.stLastUsed.to_iso(),
                        pnp_instance_id=reg_meta.get("pnp_instance_id", ""),
                    )
                    devices.append(dev)
                    if not self._bth.BluetoothFindNextDevice(h_dev_find, ctypes.byref(di)):
                        break
            finally:
                self._bth.BluetoothFindDeviceClose(h_dev_find)
        finally:
            if h_radio:
                self._kernel32.CloseHandle(h_radio)
            self._bth.BluetoothFindRadioClose(h_find_radio)

        return devices, ""

    def set_audio_services_state(self, mac_address: str, enable: bool) -> tuple[bool, str]:
        """Attempt to enable/disable standard audio/AVRCP services on a paired device.

        Uses documented BluetoothSetServiceState API without bypassing pairing/security.
        """
        target_hex = normalize_mac(mac_address)
        if len(target_hex) != 12:
            return False, f"Invalid Bluetooth MAC address: {mac_address}"
        addr_int = int(target_hex, 16)

        params = BLUETOOTH_FIND_RADIO_PARAMS(ctypes.sizeof(BLUETOOTH_FIND_RADIO_PARAMS))
        h_radio = wt.HANDLE()
        h_find_radio = self._bth.BluetoothFindFirstRadio(
            ctypes.byref(params), ctypes.byref(h_radio)
        )
        if not h_find_radio:
            err = ctypes.get_last_error()
            return False, f"Bluetooth adapter unavailable (WinError {err})."

        try:
            di = BLUETOOTH_DEVICE_INFO()
            di.dwSize = ctypes.sizeof(BLUETOOTH_DEVICE_INFO)
            di.Address = addr_int
            rc = self._bth.BluetoothGetDeviceInfo(h_radio, ctypes.byref(di))
            if rc != 0:
                return False, f"Device not paired or unavailable (BluetoothGetDeviceInfo={rc})."

            flags = 0x01 if enable else 0x00  # BLUETOOTH_SERVICE_ENABLE / DISABLE
            # Standard audio & control UUIDs: A2DP Sink (0x110B), HFP (0x111E), AVRCP (0x110E/0x110C)
            results: list[str] = []
            any_ok = False
            for uuid16 in (0x110B, 0x111E):
                guid = GUID.from_uuid16(uuid16)
                srv_rc = self._bth.BluetoothSetServiceState(
                    h_radio, ctypes.byref(di), ctypes.byref(guid), flags
                )
                if srv_rc == 0:
                    any_ok = True
                    results.append(f"0x{uuid16:04X}:OK")
                else:
                    results.append(f"0x{uuid16:04X}:err={srv_rc}")
            detail = ", ".join(results)
            if any_ok:
                return True, f"Service state updated ({detail})."
            return (
                False,
                f"Windows could not toggle service state ({detail}). "
                "Headphones may be powered off or out of range; connect via Windows Bluetooth Settings if needed.",
            )
        finally:
            if h_radio:
                self._kernel32.CloseHandle(h_radio)
            self._bth.BluetoothFindRadioClose(h_find_radio)


# ---- SDP Binary Parser & Registry Fallback ----


def _parse_sdp_element(buf: bytes, offset: int) -> tuple[Any, int]:
    """Minimal Bluetooth SDP Data Element parser per Bluetooth Core Spec Vol 3 Part B."""
    if offset >= len(buf):
        return None, len(buf)
    header = buf[offset]
    de_type = header >> 3
    size_desc = header & 0x07
    pos = offset + 1

    if de_type == 0:  # Nil
        return None, pos

    if size_desc == 0:
        size = 1
    elif size_desc == 1:
        size = 2
    elif size_desc == 2:
        size = 4
    elif size_desc == 3:
        size = 8
    elif size_desc == 4:
        size = 16
    elif size_desc == 5:
        if pos >= len(buf):
            return None, len(buf)
        size = buf[pos]
        pos += 1
    elif size_desc == 6:
        if pos + 2 > len(buf):
            return None, len(buf)
        size = int.from_bytes(buf[pos : pos + 2], "big")
        pos += 2
    else:
        if pos + 4 > len(buf):
            return None, len(buf)
        size = int.from_bytes(buf[pos : pos + 4], "big")
        pos += 4

    end = min(len(buf), pos + size)
    payload = buf[pos:end]

    if de_type == 1:  # Unsigned int
        return int.from_bytes(payload, "big"), end
    if de_type == 3:  # UUID
        if len(payload) == 2:
            return f"{int.from_bytes(payload, 'big'):04x}", end
        if len(payload) == 4:
            return f"{int.from_bytes(payload, 'big'):08x}", end
        return payload.hex(), end
    if de_type == 4:  # Text string
        return payload.decode("utf-8", errors="replace").rstrip("\x00"), end
    if de_type in (6, 7):  # Data Element Sequence / Alternative
        items = []
        cur = pos
        while cur < end:
            val, nxt = _parse_sdp_element(buf, cur)
            if nxt <= cur:
                break
            items.append(val)
            cur = nxt
        return items, end
    return payload.hex(), end


def parse_sdp_record(raw_bytes: bytes, handle_name: str = "") -> BluetoothServiceInfo | None:
    """Parse a Windows CachedServices binary SDP record into BluetoothServiceInfo."""
    if not raw_bytes:
        return None
    try:
        parsed, _ = _parse_sdp_element(raw_bytes, 0)
        if not isinstance(parsed, list):
            return None
        attrs: dict[int, Any] = {}
        for i in range(0, len(parsed) - 1, 2):
            if isinstance(parsed[i], int):
                attrs[parsed[i]] = parsed[i + 1]

        uuids: list[str] = []
        svc_class_list = attrs.get(0x0001)
        if isinstance(svc_class_list, list):
            for u in svc_class_list:
                if isinstance(u, str):
                    uuids.append(u.lower())

        short_uuid = uuids[0] if uuids else "unknown"
        full_uuid = (
            f"0000{short_uuid}-0000-1000-8000-00805f9b34fb"
            if len(short_uuid) == 4
            else short_uuid
        )
        svc_name = str(attrs.get(0x0100, "") or "").strip()
        if not svc_name:
            svc_name = KNOWN_BT_UUIDS.get(short_uuid, f"Service 0x{short_uuid.upper()}")
        elif short_uuid in KNOWN_BT_UUIDS:
            svc_name = f"{KNOWN_BT_UUIDS[short_uuid]} [{svc_name}]"

        rfcomm_ch: int | None = None
        protocol_names: list[str] = []
        proto_list = attrs.get(0x0004)
        if isinstance(proto_list, list):
            for entry in proto_list:
                if isinstance(entry, list) and entry:
                    p_uuid = str(entry[0]).lower()
                    if p_uuid == "0100":
                        protocol_names.append("L2CAP")
                    elif p_uuid == "0003":
                        protocol_names.append("RFCOMM")
                        if len(entry) > 1 and isinstance(entry[1], int):
                            rfcomm_ch = entry[1]
                    elif p_uuid == "0017":
                        protocol_names.append("AVCTP")
                    elif p_uuid == "0019":
                        protocol_names.append("AVDTP")
                    else:
                        protocol_names.append(f"0x{p_uuid}")

        profile_ver = ""
        prof_list = attrs.get(0x0009)
        if isinstance(prof_list, list):
            for entry in prof_list:
                if isinstance(entry, list) and len(entry) >= 2 and isinstance(entry[1], int):
                    ver = entry[1]
                    profile_ver = f"{(ver >> 8) & 0xFF}.{ver & 0xFF}"
                    break

        return BluetoothServiceInfo(
            uuid=full_uuid,
            short_uuid=short_uuid.upper(),
            name=svc_name,
            protocol=" / ".join(protocol_names),
            rfcomm_channel=rfcomm_ch,
            profile_version=profile_ver,
            raw_handle=handle_name,
        )
    except Exception as exc:
        logger.debug("SDP parse failed for %s: %s", handle_name, exc)
        return None


def read_bthport_device_metadata(mac_address: str) -> dict[str, Any]:
    """Read VID/PID, LMP version, cached SDP services, and SPP COM port from Windows registry."""
    norm = normalize_mac(mac_address)
    result: dict[str, Any] = {
        "vendor_id": None,
        "product_id": None,
        "lmp_version": None,
        "bt_spec": "",
        "services": [],
        "spp_com_port": "",
        "pnp_instance_id": "",
        "name": "",
        "cod": 0,
    }
    if len(norm) != 12:
        return result

    dev_key_path = rf"SYSTEM\CurrentControlSet\Services\BTHPORT\Parameters\Devices\{norm}"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, dev_key_path) as key:
            for reg_name, out_key in (
                ("VID", "vendor_id"),
                ("PID", "product_id"),
                ("LmpVersion", "lmp_version"),
                ("COD", "cod"),
            ):
                try:
                    val, _ = winreg.QueryValueEx(key, reg_name)
                    result[out_key] = int(val)
                except OSError:
                    pass
            try:
                raw_name, _ = winreg.QueryValueEx(key, "Name")
                if isinstance(raw_name, bytes):
                    result["name"] = raw_name.split(b"\x00", 1)[0].decode(
                        "utf-8", errors="replace"
                    )
            except OSError:
                pass
            if result["lmp_version"] is not None:
                result["bt_spec"] = LMP_VERSION_MAP.get(
                    result["lmp_version"], f"LMP {result['lmp_version']}"
                )

            # Parse CachedServices SDP records
            try:
                with winreg.OpenKey(key, "CachedServices") as cs_key:
                    idx = 0
                    while True:
                        try:
                            val_name, raw_blob, _ = winreg.EnumValue(cs_key, idx)
                            idx += 1
                            if isinstance(raw_blob, bytes):
                                parsed = parse_sdp_record(raw_blob, val_name)
                                if parsed:
                                    result["services"].append(parsed)
                        except OSError:
                            break
            except OSError:
                pass
    except OSError:
        pass

    # Look up SPP COM port and PnP instance in BTHENUM
    mac_upper = norm.upper()
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            rf"SYSTEM\CurrentControlSet\Enum\BTHENUM\Dev_{mac_upper}",
        ) as dev_enum:
            sub_name = winreg.EnumKey(dev_enum, 0)
            result["pnp_instance_id"] = rf"BTHENUM\Dev_{mac_upper}\{sub_name}"
    except OSError:
        pass

    spp_root = r"SYSTEM\CurrentControlSet\Enum\BTHENUM"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, spp_root) as bthenum:
            idx = 0
            while True:
                try:
                    sub = winreg.EnumKey(bthenum, idx)
                    idx += 1
                    if not sub.lower().startswith("{00001101-0000-1000-8000-00805f9b34fb}"):
                        continue
                    with winreg.OpenKey(bthenum, sub) as svc_key:
                        j = 0
                        while True:
                            try:
                                inst = winreg.EnumKey(svc_key, j)
                                j += 1
                                if mac_upper in inst.upper():
                                    with winreg.OpenKey(
                                        svc_key, rf"{inst}\Device Parameters"
                                    ) as dp:
                                        port, _ = winreg.QueryValueEx(dp, "PortName")
                                        result["spp_com_port"] = str(port)
                            except OSError:
                                break
                except OSError:
                    break
    except OSError:
        pass

    return result


def read_registry_bluetooth_devices() -> list[BluetoothDeviceInfo]:
    """Fallback reader returning cached paired Bluetooth Classic devices from Registry."""
    devices: list[BluetoothDeviceInfo] = []
    root = r"SYSTEM\CurrentControlSet\Services\BTHPORT\Parameters\Devices"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, root) as key:
            idx = 0
            while True:
                try:
                    mac_hex = winreg.EnumKey(key, idx)
                    idx += 1
                    if len(mac_hex) != 12:
                        continue
                    mac_fmt = format_mac(int(mac_hex, 16))
                    meta = read_bthport_device_metadata(mac_fmt)
                    devices.append(
                        BluetoothDeviceInfo(
                            name=meta.get("name") or mac_fmt,
                            address=mac_fmt,
                            class_of_device=int(meta.get("cod") or 0),
                            connected=False,
                            remembered=True,
                            authenticated=True,
                            vendor_id=meta.get("vendor_id"),
                            product_id=meta.get("product_id"),
                            lmp_version=meta.get("lmp_version"),
                            bluetooth_spec_version=meta.get("bt_spec", ""),
                            spp_com_port=meta.get("spp_com_port", ""),
                            services=meta.get("services", []),
                            pnp_instance_id=meta.get("pnp_instance_id", ""),
                        )
                    )
                except OSError:
                    break
    except OSError:
        pass
    return devices


def enumerate_audio_endpoints(filter_text: str = "") -> list[AudioEndpointInfo]:
    """Read Windows MMDevices Render/Capture audio endpoints from Registry."""
    endpoints: list[AudioEndpointInfo] = []
    base = r"SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio"
    for direction in ("Render", "Capture"):
        dir_path = rf"{base}\{direction}"
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, dir_path) as dkey:
                idx = 0
                while True:
                    try:
                        ep_id = winreg.EnumKey(dkey, idx)
                        idx += 1
                        with winreg.OpenKey(dkey, ep_id) as ekey:
                            try:
                                state, _ = winreg.QueryValueEx(ekey, "DeviceState")
                            except OSError:
                                state = 0
                            fname = ""
                            desc = ""
                            try:
                                with winreg.OpenKey(ekey, "Properties") as pkey:
                                    try:
                                        fname, _ = winreg.QueryValueEx(
                                            pkey,
                                            "{b3f8fa53-0004-438e-9003-51a46e139bfc},6",
                                        )
                                    except OSError:
                                        pass
                                    try:
                                        desc, _ = winreg.QueryValueEx(
                                            pkey,
                                            "{a45c254e-df1c-4efd-8020-67d146a850e0},2",
                                        )
                                    except OSError:
                                        pass
                            except OSError:
                                pass
                            if filter_text:
                                hay = f"{fname} {desc}".lower()
                                if filter_text.lower() not in hay:
                                    continue
                            endpoints.append(
                                AudioEndpointInfo(
                                    endpoint_id=ep_id,
                                    direction=direction,
                                    friendly_name=str(fname),
                                    device_desc=str(desc),
                                    state=int(state),
                                )
                            )
                    except OSError:
                        break
        except OSError:
            pass
    return endpoints


def enumerate_raw_input_devices() -> tuple[list[RawInputDeviceInfo], str]:
    """Enumerate Windows Raw Input devices via GetRawInputDeviceList."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)

    class RAWINPUTDEVICELIST(ctypes.Structure):
        _fields_ = [("hDevice", wt.HANDLE), ("dwType", wt.DWORD)]

    class RID_DEVICE_INFO_HID(ctypes.Structure):
        _fields_ = [
            ("dwVendorId", wt.DWORD),
            ("dwProductId", wt.DWORD),
            ("dwVersionNumber", wt.DWORD),
            ("usUsagePage", wt.USHORT),
            ("usUsage", wt.USHORT),
        ]

    class RID_DEVICE_INFO_U(ctypes.Union):
        _fields_ = [
            ("mouse", ctypes.c_byte * 24),
            ("keyboard", ctypes.c_byte * 24),
            ("hid", RID_DEVICE_INFO_HID),
        ]

    class RID_DEVICE_INFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wt.DWORD),
            ("dwType", wt.DWORD),
            ("u", RID_DEVICE_INFO_U),
        ]

    count = wt.UINT(0)
    rc = user32.GetRawInputDeviceList(None, ctypes.byref(count), ctypes.sizeof(RAWINPUTDEVICELIST))
    if rc == 0xFFFFFFFF or count.value == 0:
        err = ctypes.get_last_error()
        return [], f"GetRawInputDeviceList returned {count.value} devices (WinError {err})."

    arr = (RAWINPUTDEVICELIST * count.value)()
    got = user32.GetRawInputDeviceList(arr, ctypes.byref(count), ctypes.sizeof(RAWINPUTDEVICELIST))
    if got == 0xFFFFFFFF:
        err = ctypes.get_last_error()
        return [], f"GetRawInputDeviceList failed (WinError {err})."

    devices: list[RawInputDeviceInfo] = []
    for item in arr[:got]:
        sz = wt.UINT(0)
        user32.GetRawInputDeviceInfoW(item.hDevice, 0x20000007, None, ctypes.byref(sz))
        path = ""
        if sz.value > 0:
            buf = ctypes.create_unicode_buffer(sz.value)
            user32.GetRawInputDeviceInfoW(item.hDevice, 0x20000007, buf, ctypes.byref(sz))
            path = buf.value

        info = RID_DEVICE_INFO()
        info.cbSize = ctypes.sizeof(RID_DEVICE_INFO)
        isz = wt.UINT(info.cbSize)
        user32.GetRawInputDeviceInfoW(item.hDevice, 0x2000000B, ctypes.byref(info), ctypes.byref(isz))
        if item.dwType == 2:
            devices.append(
                RawInputDeviceInfo(
                    device_type=int(item.dwType),
                    path=path,
                    vendor_id=int(info.u.hid.dwVendorId),
                    product_id=int(info.u.hid.dwProductId),
                    version_number=int(info.u.hid.dwVersionNumber),
                    usage_page=int(info.u.hid.usUsagePage),
                    usage=int(info.u.hid.usUsage),
                )
            )
        else:
            devices.append(RawInputDeviceInfo(device_type=int(item.dwType), path=path))

    return devices, ""


def enumerate_ble_registry_devices() -> list[str]:
    """List paired BLE device instance names from HKLM BTHLE / BTHLEDevice."""
    found: list[str] = []
    for root in (
        r"SYSTEM\CurrentControlSet\Enum\BTHLEDevice",
        r"SYSTEM\CurrentControlSet\Enum\BTHLE",
    ):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, root) as key:
                idx = 0
                while True:
                    try:
                        root_leaf = root.rsplit("\\", 1)[-1]
                        sub_key = winreg.EnumKey(key, idx)
                        found.append(f"{root_leaf}\\{sub_key}")
                        idx += 1
                    except OSError:
                        break
        except OSError:
            pass
    return found
