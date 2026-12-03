"""WinRT SystemMediaTransportControls (SMTC) monitor for Bluetooth AVRCP events on Windows 10/11."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import logging
import threading
import time
import uuid
from typing import Callable

from app.models import RawButtonEvent

logger = logging.getLogger("headmouse.input.smtc")

# Windows.Media.SystemMediaTransportControlsButton enum values
SMTC_BUTTON_TO_EVENT: dict[int, str] = {
    0: "VK_MEDIA_PLAY_PAUSE",  # Play
    1: "VK_MEDIA_PLAY_PAUSE",  # Pause
    2: "VK_MEDIA_STOP",        # Stop
    3: "SMTC_RECORD",          # Record
    4: "SMTC_FAST_FORWARD",    # FastForward
    5: "SMTC_REWIND",          # Rewind
    6: "VK_MEDIA_NEXT_TRACK",  # Next
    7: "VK_MEDIA_PREV_TRACK",  # Previous
    8: "VK_VOLUME_UP",         # ChannelUp
    9: "VK_VOLUME_DOWN",       # ChannelDown
}


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wt.DWORD),
        ("Data2", wt.WORD),
        ("Data3", wt.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    def to_str(self) -> str:
        b = bytes(self.Data4)
        return (
            f"{self.Data1:08X}-{self.Data2:04X}-{self.Data3:04X}-"
            f"{b[:2].hex().upper()}-{b[2:].hex().upper()}"
        )


def _guid(s: str) -> _GUID:
    b = uuid.UUID(s).bytes_le
    return _GUID(
        int.from_bytes(b[0:4], "little"),
        int.from_bytes(b[4:6], "little"),
        int.from_bytes(b[6:8], "little"),
        (ctypes.c_ubyte * 8)(*b[8:16]),
    )


IID_IMediaPlayer2 = _guid("3c841218-2123-4fc5-9082-2f883f77bdf5")
IID_IMediaPlayer3 = _guid("ee0660da-031b-4feb-bd9b-92e0a0a8d299")

_ALLOWED_HANDLER_IIDS = {
    "00000000-0000-0000-C000-000000000046",  # IUnknown
    "94EA2B94-E9CC-49E0-C0FF-EE64CA8F5B90",  # IAgileObject
    "0557E996-7B23-5BAE-AA81-EA0D671143A4",  # ITypedEventHandler<SMTC, ButtonPressedArgs>
}

_QI_TYPE = ctypes.WINFUNCTYPE(
    ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)
)
_AR_TYPE = ctypes.WINFUNCTYPE(wt.ULONG, ctypes.c_void_p)
_INVOKE_TYPE = ctypes.WINFUNCTYPE(
    ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p
)


class _HandlerVtbl(ctypes.Structure):
    _fields_ = [
        ("QueryInterface", _QI_TYPE),
        ("AddRef", _AR_TYPE),
        ("Release", _AR_TYPE),
        ("Invoke", _INVOKE_TYPE),
    ]


class _HandlerObj(ctypes.Structure):
    _fields_ = [("lpVtbl", ctypes.POINTER(_HandlerVtbl))]


class WinRTSmtcMonitor:
    """Hosts a Windows MediaPlayer SMTC session to capture AVRCP commands when active."""

    def __init__(self, on_event: Callable[[RawButtonEvent], None]) -> None:
        self._on_event = on_event
        self._stop_event = threading.Event()
        self._ready_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._desired_enabled = False
        self._last_error = ""
        self._smtc_ptr = ctypes.c_void_p()
        self._lock = threading.Lock()
        self._vtbl_ref: _HandlerVtbl | None = None
        self._handler_ref: _HandlerObj | None = None

    @property
    def last_error(self) -> str:
        return self._last_error

    @staticmethod
    def _vt(ptr: ctypes.c_void_p, index: int, restype, *argtypes):
        table = ctypes.cast(
            ctypes.cast(ptr, ctypes.POINTER(ctypes.c_void_p))[0],
            ctypes.POINTER(ctypes.c_void_p),
        )
        return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(table[index])

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._ready_event.clear()
        self._last_error = ""
        self._thread = threading.Thread(
            target=self._run, name="HeadMouse-SMTC", daemon=True
        )
        self._thread.start()
        self._ready_event.wait(timeout=3.0)

    def stop(self, timeout: float = 2.0) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        self._thread = None

    def set_enabled(self, enabled: bool) -> None:
        """Enable SMTC capture (True in Mouse Mode/Probe, False in Headphone Mode)."""
        with self._lock:
            self._desired_enabled = bool(enabled)

    def _run(self) -> None:
        combase = ctypes.WinDLL("combase")
        combase.RoInitialize.argtypes = [ctypes.c_int]
        combase.RoInitialize.restype = ctypes.c_long
        combase.RoUninitialize.argtypes = []
        combase.RoUninitialize.restype = None
        combase.WindowsCreateString.argtypes = [
            wt.LPCWSTR,
            wt.UINT,
            ctypes.POINTER(wt.HANDLE),
        ]
        combase.WindowsCreateString.restype = ctypes.c_long
        combase.WindowsDeleteString.argtypes = [wt.HANDLE]
        combase.WindowsDeleteString.restype = ctypes.c_long
        combase.RoActivateInstance.argtypes = [
            wt.HANDLE,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        combase.RoActivateInstance.restype = ctypes.c_long

        hr_init = combase.RoInitialize(1)  # RO_INIT_MULTITHREADED
        mp = ctypes.c_void_p()
        mp2 = ctypes.c_void_p()
        mp3 = ctypes.c_void_p()
        cmd_mgr = ctypes.c_void_p()
        smtc = ctypes.c_void_p()
        du = ctypes.c_void_p()
        music_props = ctypes.c_void_p()
        token = ctypes.c_int64(0)

        try:
            hs_mp = wt.HANDLE()
            cls_name = "Windows.Media.Playback.MediaPlayer"
            combase.WindowsCreateString(cls_name, len(cls_name), ctypes.byref(hs_mp))
            hr = combase.RoActivateInstance(hs_mp, ctypes.byref(mp))
            combase.WindowsDeleteString(hs_mp)
            if hr != 0 or not mp.value:
                self._last_error = f"RoActivateInstance(MediaPlayer) failed: 0x{hr & 0xFFFFFFFF:08X}"
                self._ready_event.set()
                return

            # Disable MediaPlayer's auto CommandManager so SMTC delivers ButtonPressed directly
            if (
                self._vt(
                    mp,
                    0,
                    ctypes.c_long,
                    ctypes.POINTER(_GUID),
                    ctypes.POINTER(ctypes.c_void_p),
                )(mp, ctypes.byref(IID_IMediaPlayer3), ctypes.byref(mp3))
                == 0
                and mp3.value
            ):
                # IMediaPlayer3::get_CommandManager is vtable slot 17
                if (
                    self._vt(mp3, 17, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))(
                        mp3, ctypes.byref(cmd_mgr)
                    )
                    == 0
                    and cmd_mgr.value
                ):
                    # IMediaPlaybackCommandManager::put_IsEnabled is slot 7
                    self._vt(cmd_mgr, 7, ctypes.c_long, ctypes.c_ubyte)(cmd_mgr, 0)

            hr = self._vt(
                mp,
                0,
                ctypes.c_long,
                ctypes.POINTER(_GUID),
                ctypes.POINTER(ctypes.c_void_p),
            )(mp, ctypes.byref(IID_IMediaPlayer2), ctypes.byref(mp2))
            if hr != 0 or not mp2.value:
                self._last_error = f"QI IMediaPlayer2 failed: 0x{hr & 0xFFFFFFFF:08X}"
                self._ready_event.set()
                return

            hr = self._vt(mp2, 6, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))(
                mp2, ctypes.byref(smtc)
            )
            if hr != 0 or not smtc.value:
                self._last_error = f"get_SystemMediaTransportControls failed: 0x{hr & 0xFFFFFFFF:08X}"
                self._ready_event.set()
                return

            # Configure DisplayUpdater so Windows registers an active media session
            if (
                self._vt(smtc, 8, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))(
                    smtc, ctypes.byref(du)
                )
                == 0
                and du.value
            ):
                # put_Type(Music=1) slot 7
                self._vt(du, 7, ctypes.c_long, ctypes.c_int)(du, 1)
                if (
                    self._vt(du, 12, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))(
                        du, ctypes.byref(music_props)
                    )
                    == 0
                    and music_props.value
                ):
                    hs_title = wt.HANDLE()
                    title = "HeadMouse"
                    combase.WindowsCreateString(title, len(title), ctypes.byref(hs_title))
                    self._vt(music_props, 7, ctypes.c_long, wt.HANDLE)(music_props, hs_title)
                    combase.WindowsDeleteString(hs_title)

                    hs_art = wt.HANDLE()
                    artist = "Bluetooth Mouse Mode"
                    combase.WindowsCreateString(artist, len(artist), ctypes.byref(hs_art))
                    self._vt(music_props, 11, ctypes.c_long, wt.HANDLE)(music_props, hs_art)
                    combase.WindowsDeleteString(hs_art)
                # Update() slot 17
                self._vt(du, 17, ctypes.c_long)(du)

            # Set PlaybackStatus = Paused (4) and enable all AVRCP buttons
            self._vt(smtc, 7, ctypes.c_long, ctypes.c_int)(smtc, 4)
            for slot in (13, 15, 17, 19, 21, 23, 25, 27, 29, 31):
                self._vt(smtc, slot, ctypes.c_long, ctypes.c_ubyte)(smtc, 1)

            def _qi(this, riid, ppv):
                if riid.contents.to_str() in _ALLOWED_HANDLER_IIDS:
                    ppv[0] = this
                    return 0
                ppv[0] = None
                return -2147467262  # E_NOINTERFACE

            def _ar(_this):
                return 1

            def _rel(_this):
                return 1

            def _invoke(_this, _sender, args_ptr):
                if not args_ptr:
                    return 0
                try:
                    btn = ctypes.c_int(-1)
                    if (
                        self._vt(
                            ctypes.c_void_p(args_ptr),
                            6,
                            ctypes.c_long,
                            ctypes.POINTER(ctypes.c_int),
                        )(ctypes.c_void_p(args_ptr), ctypes.byref(btn))
                        == 0
                    ):
                        ev_name = SMTC_BUTTON_TO_EVENT.get(
                            int(btn.value), f"SMTC_BUTTON_{btn.value}"
                        )
                        self._on_event(
                            RawButtonEvent(
                                event_name=ev_name,
                                source="WinRT_SMTC",
                                is_key_down=True,
                                is_key_up=True,
                                is_injected=True,
                                timestamp=time.monotonic(),
                                details=f"smtc_button={btn.value}",
                            )
                        )
                except Exception as exc:
                    logger.debug("SMTC ButtonPressed invoke error: %s", exc)
                return 0

            self._vtbl_ref = _HandlerVtbl(
                _QI_TYPE(_qi), _AR_TYPE(_ar), _AR_TYPE(_rel), _INVOKE_TYPE(_invoke)
            )
            self._handler_ref = _HandlerObj(ctypes.pointer(self._vtbl_ref))

            hr = self._vt(
                smtc,
                32,
                ctypes.c_long,
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_int64),
            )(smtc, ctypes.byref(self._handler_ref), ctypes.byref(token))
            if hr != 0:
                self._last_error = f"add_ButtonPressed failed: 0x{hr & 0xFFFFFFFF:08X}"
                self._ready_event.set()
                return

            last_applied = None
            self._ready_event.set()
            logger.info("WinRT SMTC AVRCP listener initialized cleanly.")

            while not self._stop_event.is_set():
                with self._lock:
                    desired = self._desired_enabled
                if desired != last_applied:
                    self._vt(smtc, 11, ctypes.c_long, ctypes.c_ubyte)(
                        smtc, 1 if desired else 0
                    )
                    if desired:
                        self._vt(smtc, 7, ctypes.c_long, ctypes.c_int)(smtc, 4)
                    last_applied = desired
                self._stop_event.wait(0.1)

            if token.value:
                self._vt(smtc, 33, ctypes.c_long, ctypes.c_int64)(smtc, token)
            self._vt(smtc, 11, ctypes.c_long, ctypes.c_ubyte)(smtc, 0)
        except Exception as exc:
            self._last_error = f"WinRTSmtcMonitor error: {exc}"
            logger.warning(self._last_error)
            self._ready_event.set()
        finally:
            for ptr in (music_props, du, smtc, cmd_mgr, mp3, mp2, mp):
                if ptr and ptr.value:
                    try:
                        self._vt(ptr, 2, wt.ULONG)(ptr)
                    except Exception:
                        pass
            if hr_init in (0, 1):
                combase.RoUninitialize()
