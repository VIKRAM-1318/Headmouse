"""Low-level Windows hooks, Raw Input Consumer Control, Global Hotkey, and Core Audio monitor."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import logging
import queue
import threading
import time
from typing import Callable

from app.models import RawButtonEvent
from mouse.mouse_controller import HEADMOUSE_SYNTHETIC_TAG

logger = logging.getLogger("headmouse.input.win_hooks")

# Virtual Key Codes for Windows Media / Volume controls
MEDIA_VK_NAMES: dict[int, str] = {
    0xAD: "VK_VOLUME_MUTE",
    0xAE: "VK_VOLUME_DOWN",
    0xAF: "VK_VOLUME_UP",
    0xB0: "VK_MEDIA_NEXT_TRACK",
    0xB1: "VK_MEDIA_PREV_TRACK",
    0xB2: "VK_MEDIA_STOP",
    0xB3: "VK_MEDIA_PLAY_PAUSE",
    0xB4: "VK_LAUNCH_MAIL",
    0xB5: "VK_LAUNCH_MEDIA_SELECT",
}

# APPCOMMAND IDs (GET_APPCOMMAND_LPARAM(lParam) = (HIWORD(lParam) & ~FAPPCOMMAND_MASK))
APPCOMMAND_TO_EVENT: dict[int, str] = {
    8: "VK_VOLUME_MUTE",
    9: "VK_VOLUME_DOWN",
    10: "VK_VOLUME_UP",
    11: "VK_MEDIA_NEXT_TRACK",
    12: "VK_MEDIA_PREV_TRACK",
    13: "VK_MEDIA_STOP",
    14: "VK_MEDIA_PLAY_PAUSE",
    46: "VK_MEDIA_PLAY_PAUSE",  # APPCOMMAND_MEDIA_PLAY
    47: "VK_MEDIA_PLAY_PAUSE",  # APPCOMMAND_MEDIA_PAUSE
}
HSHELL_APPCOMMAND = 12

WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_QUIT = 0x0012
WM_HOTKEY = 0x0312
WM_INPUT = 0x00FF
WM_APP_RECONFIGURE_HOTKEY = 0x8001

LLKHF_INJECTED = 0x00000010
LLKHF_LOWER_IL_INJECTED = 0x00000002

RIDEV_INPUTSINK = 0x00000100
RID_INPUT = 0x10000003
RIM_TYPEHID = 2

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

HWND_MESSAGE = wt.HANDLE(-3)

LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wt.DWORD),
        ("scanCode", wt.DWORD),
        ("flags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [
        ("usUsagePage", wt.USHORT),
        ("usUsage", wt.USHORT),
        ("dwFlags", wt.DWORD),
        ("hwndTarget", wt.HWND),
    ]


class RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [
        ("dwType", wt.DWORD),
        ("dwSize", wt.DWORD),
        ("hDevice", wt.HANDLE),
        ("wParam", WPARAM),
    ]


class RAWHID(ctypes.Structure):
    _fields_ = [
        ("dwSizeHid", wt.DWORD),
        ("dwCount", wt.DWORD),
        ("bRawData", ctypes.c_ubyte * 1),
    ]


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.UINT),
        ("style", wt.UINT),
        ("lpfnWndProc", ctypes.c_void_p),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wt.HINSTANCE),
        ("hIcon", wt.HICON),
        ("hCursor", wt.HANDLE),
        ("hbrBackground", wt.HBRUSH),
        ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR),
        ("hIconSm", wt.HICON),
    ]


HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, WPARAM, LPARAM)
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, WPARAM, LPARAM)


def parse_hotkey_string(hotkey_str: str) -> tuple[int, int] | None:
    """Parse 'Ctrl+Alt+M' -> (modifiers, vk_code)."""
    if not hotkey_str or not hotkey_str.strip():
        return None
    mods = MOD_NOREPEAT
    vk = 0
    for raw in hotkey_str.split("+"):
        part = raw.strip().upper()
        if part in ("CTRL", "CONTROL"):
            mods |= MOD_CONTROL
        elif part == "ALT":
            mods |= MOD_ALT
        elif part == "SHIFT":
            mods |= MOD_SHIFT
        elif part == "WIN":
            mods |= MOD_WIN
        elif len(part) == 1 and ("A" <= part <= "Z" or "0" <= part <= "9"):
            vk = ord(part)
        elif part.startswith("F") and part[1:].isdigit():
            fnum = int(part[1:])
            if 1 <= fnum <= 12:
                vk = 0x6F + fnum
    if vk == 0:
        return None
    return mods, vk


class WinInputHookThread:
    """Dedicated Win32 message loop hosting WH_KEYBOARD_LL, WM_INPUT, and RegisterHotKey."""

    def __init__(
        self,
        on_event: Callable[[RawButtonEvent], None],
        on_hotkey: Callable[[], None] | None = None,
        suppress_predicate: Callable[[RawButtonEvent], bool] | None = None,
    ) -> None:
        self._on_event = on_event
        self._on_hotkey = on_hotkey
        self._suppress_predicate = suppress_predicate

        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._configure_win32_apis()

        self._event_queue: queue.Queue[RawButtonEvent | None] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._dispatch_thread: threading.Thread | None = None
        self._thread_id: int = 0
        self._hwnd: wt.HWND | None = None
        self._hook_handle: wt.HANDLE | None = None
        self._ready_event = threading.Event()
        self._stop_requested = threading.Event()
        self._hotkey_str = "Ctrl+Alt+M"
        self._hotkey_id = 1
        self._filter_injected_only = False
        self._last_error = ""

        # Keep callback references alive for GC safety
        self._kb_proc_ref: HOOKPROC | None = None
        self._wnd_proc_ref: WNDPROC | None = None

    def _configure_win32_apis(self) -> None:
        u = self._user32
        k = self._kernel32

        k.GetModuleHandleW.argtypes = [wt.LPCWSTR]
        k.GetModuleHandleW.restype = wt.HMODULE
        k.GetCurrentThreadId.argtypes = []
        k.GetCurrentThreadId.restype = wt.DWORD

        u.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wt.HINSTANCE, wt.DWORD]
        u.SetWindowsHookExW.restype = wt.HANDLE
        u.UnhookWindowsHookEx.argtypes = [wt.HANDLE]
        u.UnhookWindowsHookEx.restype = wt.BOOL
        u.CallNextHookEx.argtypes = [wt.HANDLE, ctypes.c_int, WPARAM, LPARAM]
        u.CallNextHookEx.restype = LRESULT

        u.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, WPARAM, LPARAM]
        u.DefWindowProcW.restype = LRESULT
        u.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
        u.RegisterClassExW.restype = wt.ATOM
        u.UnregisterClassW.argtypes = [wt.LPCWSTR, wt.HINSTANCE]
        u.UnregisterClassW.restype = wt.BOOL
        u.CreateWindowExW.argtypes = [
            wt.DWORD,
            wt.LPCWSTR,
            wt.LPCWSTR,
            wt.DWORD,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wt.HWND,
            wt.HMENU,
            wt.HINSTANCE,
            wt.LPVOID,
        ]
        u.CreateWindowExW.restype = wt.HWND
        u.DestroyWindow.argtypes = [wt.HWND]
        u.DestroyWindow.restype = wt.BOOL
        u.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
        u.GetMessageW.restype = wt.BOOL
        u.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
        u.TranslateMessage.restype = wt.BOOL
        u.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
        u.DispatchMessageW.restype = LRESULT
        u.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, WPARAM, LPARAM]
        u.PostThreadMessageW.restype = wt.BOOL
        u.PostMessageW.argtypes = [wt.HWND, wt.UINT, WPARAM, LPARAM]
        u.PostMessageW.restype = wt.BOOL

        u.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
        u.RegisterHotKey.restype = wt.BOOL
        u.UnregisterHotKey.argtypes = [wt.HWND, ctypes.c_int]
        u.UnregisterHotKey.restype = wt.BOOL

        u.RegisterRawInputDevices.argtypes = [
            ctypes.POINTER(RAWINPUTDEVICE),
            wt.UINT,
            wt.UINT,
        ]
        u.RegisterRawInputDevices.restype = wt.BOOL
        u.GetRawInputData.argtypes = [
            wt.HANDLE,
            wt.UINT,
            wt.LPVOID,
            ctypes.POINTER(wt.UINT),
            wt.UINT,
        ]
        u.GetRawInputData.restype = wt.UINT
        u.RegisterWindowMessageW.argtypes = [wt.LPCWSTR]
        u.RegisterWindowMessageW.restype = wt.UINT
        u.RegisterShellHookWindow.argtypes = [wt.HWND]
        u.RegisterShellHookWindow.restype = wt.BOOL
        u.DeregisterShellHookWindow.argtypes = [wt.HWND]
        u.DeregisterShellHookWindow.restype = wt.BOOL

    @property
    def last_error(self) -> str:
        return self._last_error

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def set_filter_injected_only(self, enabled: bool) -> None:
        self._filter_injected_only = bool(enabled)

    def set_hotkey(self, hotkey_str: str) -> None:
        self._hotkey_str = hotkey_str
        if self._hwnd:
            self._user32.PostMessageW(self._hwnd, WM_APP_RECONFIGURE_HOTKEY, 0, 0)

    def start(self, hotkey_str: str = "Ctrl+Alt+M") -> bool:
        if self.is_running:
            return True
        self._hotkey_str = hotkey_str
        self._stop_requested.clear()
        self._ready_event.clear()
        self._last_error = ""

        self._dispatch_thread = threading.Thread(
            target=self._dispatch_loop, name="HeadMouse-EventDispatch", daemon=True
        )
        self._dispatch_thread.start()

        self._thread = threading.Thread(
            target=self._win32_loop, name="HeadMouse-Win32Hooks", daemon=True
        )
        self._thread.start()
        self._ready_event.wait(timeout=3.0)
        return self._hook_handle is not None

    def stop(self, timeout: float = 3.0) -> None:
        self._stop_requested.set()
        if self._thread_id:
            self._user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        self._event_queue.put(None)
        if self._dispatch_thread and self._dispatch_thread.is_alive():
            self._dispatch_thread.join(timeout=timeout)
        self._thread = None
        self._dispatch_thread = None
        self._thread_id = 0
        self._hwnd = None
        self._hook_handle = None

    def _dispatch_loop(self) -> None:
        while True:
            item = self._event_queue.get()
            if item is None:
                break
            try:
                self._on_event(item)
            except Exception as exc:
                logger.exception("Error dispatching input event %s: %s", item.event_name, exc)

    def _win32_loop(self) -> None:
        self._thread_id = int(self._kernel32.GetCurrentThreadId())
        h_mod = self._kernel32.GetModuleHandleW(None)
        class_name = f"HeadMouseMsgWin_{self._thread_id}"
        shell_hook_msg = int(self._user32.RegisterWindowMessageW("SHELLHOOK"))

        def _wnd_proc(hwnd: wt.HWND, msg: int, wparam: WPARAM, lparam: LPARAM) -> LRESULT:
            if msg == WM_HOTKEY and wparam == self._hotkey_id:
                if self._on_hotkey:
                    threading.Thread(
                        target=self._on_hotkey, name="HeadMouse-Hotkey", daemon=True
                    ).start()
                return 0
            if msg == WM_INPUT:
                self._handle_raw_input(lparam)
                return 0
            if shell_hook_msg and msg == shell_hook_msg and (wparam & 0x7FFF) == HSHELL_APPCOMMAND:
                app_cmd = (int(lparam) >> 16) & 0x0FFF
                ev_name = APPCOMMAND_TO_EVENT.get(app_cmd)
                if ev_name:
                    self._event_queue.put(
                        RawButtonEvent(
                            event_name=ev_name,
                            source="ShellAppCommand",
                            is_key_down=True,
                            is_key_up=True,
                            is_injected=True,
                            timestamp=time.monotonic(),
                            details=f"app_cmd={app_cmd}",
                        )
                    )
                return 0
            if msg == WM_APP_RECONFIGURE_HOTKEY:
                self._register_current_hotkey(hwnd)
                return 0
            return self._user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._wnd_proc_ref = WNDPROC(_wnd_proc)
        wc = WNDCLASSEXW(
            cbSize=ctypes.sizeof(WNDCLASSEXW),
            style=0,
            lpfnWndProc=ctypes.cast(self._wnd_proc_ref, ctypes.c_void_p).value,
            cbClsExtra=0,
            cbWndExtra=0,
            hInstance=h_mod,
            hIcon=None,
            hCursor=None,
            hbrBackground=None,
            lpszMenuName=None,
            lpszClassName=class_name,
            hIconSm=None,
        )
        atom = self._user32.RegisterClassExW(ctypes.byref(wc))
        if atom:
            # Top-level zero-size tool window supports both RIDEV_INPUTSINK and RegisterShellHookWindow
            WS_EX_TOOLWINDOW = 0x00000080
            self._hwnd = self._user32.CreateWindowExW(
                WS_EX_TOOLWINDOW,
                class_name,
                "HeadMouseHiddenWindow",
                0,
                0,
                0,
                0,
                0,
                None,
                None,
                h_mod,
                None,
            )
        if self._hwnd:
            self._register_current_hotkey(self._hwnd)
            self._user32.RegisterShellHookWindow(self._hwnd)
            # Register Raw Input Consumer Control (0x0C / 0x01) for diagnostics
            rid = RAWINPUTDEVICE(
                usUsagePage=0x000C,
                usUsage=0x0001,
                dwFlags=RIDEV_INPUTSINK,
                hwndTarget=self._hwnd,
            )
            self._user32.RegisterRawInputDevices(
                ctypes.byref(rid), 1, ctypes.sizeof(RAWINPUTDEVICE)
            )

        def _kb_proc(n_code: int, wparam: WPARAM, lparam: LPARAM) -> LRESULT:
            if n_code >= 0 and lparam:
                kb = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                vk = int(kb.vkCode)
                if vk in MEDIA_VK_NAMES and int(kb.dwExtraInfo) != HEADMOUSE_SYNTHETIC_TAG:
                    is_injected = bool(kb.flags & (LLKHF_INJECTED | LLKHF_LOWER_IL_INJECTED))
                    if not (self._filter_injected_only and not is_injected):
                        is_down = wparam in (WM_KEYDOWN, WM_SYSKEYDOWN)
                        is_up = wparam in (WM_KEYUP, WM_SYSKEYUP)
                        raw_ev = RawButtonEvent(
                            event_name=MEDIA_VK_NAMES[vk],
                            source="WH_KEYBOARD_LL",
                            is_key_down=is_down,
                            is_key_up=is_up,
                            is_injected=is_injected,
                            vk_code=vk,
                            scan_code=int(kb.scanCode),
                            flags=int(kb.flags),
                            extra_info=int(kb.dwExtraInfo),
                            timestamp=time.monotonic(),
                        )
                        should_suppress = False
                        if self._suppress_predicate is not None:
                            try:
                                should_suppress = bool(self._suppress_predicate(raw_ev))
                            except Exception:
                                should_suppress = False
                        self._event_queue.put(raw_ev)
                        if should_suppress:
                            return 1
            return self._user32.CallNextHookEx(self._hook_handle, n_code, wparam, lparam)

        self._kb_proc_ref = HOOKPROC(_kb_proc)
        self._hook_handle = self._user32.SetWindowsHookExW(
            WH_KEYBOARD_LL, self._kb_proc_ref, None, 0
        )
        if not self._hook_handle:
            err = ctypes.get_last_error()
            self._last_error = f"SetWindowsHookExW(WH_KEYBOARD_LL) failed (WinError {err})."
            logger.error(self._last_error)

        self._ready_event.set()

        msg = wt.MSG()
        while not self._stop_requested.is_set():
            ret = self._user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if ret <= 0:
                break
            self._user32.TranslateMessage(ctypes.byref(msg))
            self._user32.DispatchMessageW(ctypes.byref(msg))

        if self._hook_handle:
            self._user32.UnhookWindowsHookEx(self._hook_handle)
            self._hook_handle = None
        if self._hwnd:
            self._user32.DeregisterShellHookWindow(self._hwnd)
            self._user32.UnregisterHotKey(self._hwnd, self._hotkey_id)
            self._user32.DestroyWindow(self._hwnd)
            self._hwnd = None
        if atom:
            self._user32.UnregisterClassW(class_name, h_mod)

    def _register_current_hotkey(self, hwnd: wt.HWND) -> None:
        self._user32.UnregisterHotKey(hwnd, self._hotkey_id)
        parsed = parse_hotkey_string(self._hotkey_str)
        if parsed:
            mods, vk = parsed
            ok = self._user32.RegisterHotKey(hwnd, self._hotkey_id, mods, vk)
            if not ok:
                logger.warning(
                    "RegisterHotKey(%s) failed (WinError %d); shortcut may already be claimed.",
                    self._hotkey_str,
                    ctypes.get_last_error(),
                )

    def _handle_raw_input(self, lparam: LPARAM) -> None:
        sz = wt.UINT(0)
        hdr_sz = ctypes.sizeof(RAWINPUTHEADER)
        h_raw = wt.HANDLE(lparam)
        self._user32.GetRawInputData(h_raw, RID_INPUT, None, ctypes.byref(sz), hdr_sz)
        if sz.value < hdr_sz or sz.value > 4096:
            return
        buf = (ctypes.c_ubyte * sz.value)()
        got = self._user32.GetRawInputData(h_raw, RID_INPUT, buf, ctypes.byref(sz), hdr_sz)
        if got < hdr_sz:
            return
        hdr = ctypes.cast(buf, ctypes.POINTER(RAWINPUTHEADER)).contents
        if hdr.dwType != RIM_TYPEHID:
            return
        raw_payload = bytes(buf[hdr_sz:got])
        if len(raw_payload) <= 8:
            return
        hid_bytes = raw_payload[8:]  # after dwSizeHid(4) + dwCount(4)
        if not any(hid_bytes):
            return
        raw_ev = RawButtonEvent(
            event_name="RAWINPUT_CONSUMER_HID",
            source="RawInputHID",
            is_key_down=True,
            is_key_up=False,
            is_injected=False,
            timestamp=time.monotonic(),
            details=f"hDevice=0x{int(hdr.hDevice or 0):X} data={hid_bytes.hex()}",
        )
        self._event_queue.put(raw_ev)


# ---- Pure ctypes COM Core Audio Endpoint Volume Monitor ----


class _GUID_COM(ctypes.Structure):
    _fields_ = [
        ("Data1", wt.DWORD),
        ("Data2", wt.WORD),
        ("Data3", wt.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


def _make_guid(d1: int, d2: int, d3: int, b: tuple[int, ...]) -> _GUID_COM:
    return _GUID_COM(d1, d2, d3, (ctypes.c_ubyte * 8)(*b))


CLSID_MMDeviceEnumerator = _make_guid(
    0xBCDE0395, 0xE52F, 0x467C, (0x8E, 0x3D, 0xC4, 0x57, 0x92, 0x91, 0x69, 0x2E)
)
IID_IMMDeviceEnumerator = _make_guid(
    0xA95664D2, 0x9614, 0x4F35, (0xA7, 0x46, 0xDE, 0x8D, 0xB6, 0x36, 0x17, 0xE6)
)
IID_IAudioEndpointVolume = _make_guid(
    0x5CDF2C82, 0x841E, 0x4546, (0x97, 0x22, 0x0C, 0xF7, 0x40, 0x78, 0x22, 0x9A)
)


class CoreAudioVolumeMonitor:
    """Detects volume changes across ALL active Windows render audio endpoints."""

    def __init__(
        self,
        on_event: Callable[[RawButtonEvent], None],
        poll_interval_sec: float = 0.08,
    ) -> None:
        self._on_event = on_event
        self._poll_interval = poll_interval_sec
        self._restore_in_mouse_mode = False
        self._is_mouse_mode = False
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_error = ""

    def set_mouse_mode(self, active: bool, restore_volume: bool = True) -> None:
        self._is_mouse_mode = bool(active)
        self._restore_in_mouse_mode = bool(restore_volume)

    @property
    def last_error(self) -> str:
        return self._last_error

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run, name="HeadMouse-CoreAudioMon", daemon=True
        )
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        self._thread = None

    @staticmethod
    def _vtable_fn(com_ptr: ctypes.c_void_p, index: int, restype, *argtypes):
        vtable = ctypes.cast(
            ctypes.cast(com_ptr, ctypes.POINTER(ctypes.c_void_p))[0],
            ctypes.POINTER(ctypes.c_void_p),
        )
        proto = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
        return proto(vtable[index])

    def _run(self) -> None:
        ole32 = ctypes.WinDLL("ole32")
        ole32.CoInitializeEx(None, 0x0)  # COINIT_MULTITHREADED
        enumerator = ctypes.c_void_p()
        try:
            hr = ole32.CoCreateInstance(
                ctypes.byref(CLSID_MMDeviceEnumerator),
                None,
                1 | 4,  # CLSCTX_INPROC_SERVER | CLSCTX_LOCAL_SERVER
                ctypes.byref(IID_IMMDeviceEnumerator),
                ctypes.byref(enumerator),
            )
            if hr != 0 or not enumerator.value:
                self._last_error = f"CoCreateInstance(MMDeviceEnumerator) failed hr=0x{hr & 0xFFFFFFFF:08X}"
                return

            # IMMDeviceEnumerator::EnumAudioEndpoints is vtable index 3
            enum_endpoints = self._vtable_fn(
                enumerator,
                3,
                ctypes.c_long,
                ctypes.c_int,
                wt.DWORD,
                ctypes.POINTER(ctypes.c_void_p),
            )
            release_enum = self._vtable_fn(enumerator, 2, wt.ULONG)

            # Map endpoint_id -> (ep_vol_ptr, prev_level)
            tracked: dict[str, tuple[ctypes.c_void_p, float]] = {}

            def _clear_tracked() -> None:
                for ep_ptr, _ in tracked.values():
                    if ep_ptr.value:
                        self._vtable_fn(ep_ptr, 2, wt.ULONG)(ep_ptr)
                tracked.clear()

            def _refresh_endpoints() -> None:
                collection = ctypes.c_void_p()
                # eRender=0, DEVICE_STATE_ACTIVE=1
                if enum_endpoints(enumerator, 0, 1, ctypes.byref(collection)) != 0 or not collection.value:
                    return
                try:
                    cnt = wt.UINT(0)
                    # IMMDeviceCollection::GetCount index 3, Item index 4
                    self._vtable_fn(collection, 3, ctypes.c_long, ctypes.POINTER(wt.UINT))(
                        collection, ctypes.byref(cnt)
                    )
                    new_ids: set[str] = set()
                    for i in range(cnt.value):
                        dev = ctypes.c_void_p()
                        if (
                            self._vtable_fn(
                                collection, 4, ctypes.c_long, wt.UINT, ctypes.POINTER(ctypes.c_void_p)
                            )(collection, i, ctypes.byref(dev))
                            != 0
                            or not dev.value
                        ):
                            continue
                        try:
                            sid = wt.LPWSTR()
                            ep_id = f"idx_{i}"
                            if (
                                self._vtable_fn(dev, 5, ctypes.c_long, ctypes.POINTER(wt.LPWSTR))(
                                    dev, ctypes.byref(sid)
                                )
                                == 0
                                and sid.value
                            ):
                                ep_id = sid.value
                                ole32.CoTaskMemFree(sid)
                            new_ids.add(ep_id)
                            if ep_id in tracked:
                                continue
                            ep_vol = ctypes.c_void_p()
                            activate = self._vtable_fn(
                                dev,
                                3,
                                ctypes.c_long,
                                ctypes.POINTER(_GUID_COM),
                                wt.DWORD,
                                ctypes.c_void_p,
                                ctypes.POINTER(ctypes.c_void_p),
                            )
                            if (
                                activate(
                                    dev,
                                    ctypes.byref(IID_IAudioEndpointVolume),
                                    1 | 4,
                                    None,
                                    ctypes.byref(ep_vol),
                                )
                                == 0
                                and ep_vol.value
                            ):
                                lvl = ctypes.c_float(0.0)
                                self._vtable_fn(
                                    ep_vol, 9, ctypes.c_long, ctypes.POINTER(ctypes.c_float)
                                )(ep_vol, ctypes.byref(lvl))
                                tracked[ep_id] = (ep_vol, float(lvl.value))
                        finally:
                            self._vtable_fn(dev, 2, wt.ULONG)(dev)
                    # Remove stale endpoints
                    for dead_id in [k for k in tracked if k not in new_ids]:
                        ep_ptr, _ = tracked.pop(dead_id)
                        if ep_ptr.value:
                            self._vtable_fn(ep_ptr, 2, wt.ULONG)(ep_ptr)
                finally:
                    self._vtable_fn(collection, 2, wt.ULONG)(collection)

            _refresh_endpoints()
            recheck_counter = 0

            while not self._stop_event.is_set():
                recheck_counter += 1
                if recheck_counter >= 25:
                    recheck_counter = 0
                    _refresh_endpoints()

                for ep_id, (ep_vol, prev_level) in list(tracked.items()):
                    if not ep_vol.value:
                        continue
                    get_scalar = self._vtable_fn(
                        ep_vol, 9, ctypes.c_long, ctypes.POINTER(ctypes.c_float)
                    )
                    lvl = ctypes.c_float(0.0)
                    if get_scalar(ep_vol, ctypes.byref(lvl)) == 0:
                        cur = float(lvl.value)
                        delta = cur - prev_level
                        if abs(delta) >= 0.005:
                            ev_name = (
                                "AUDIO_VOLUME_UP" if delta > 0 else "AUDIO_VOLUME_DOWN"
                            )
                            restored = False
                            if self._is_mouse_mode and self._restore_in_mouse_mode:
                                set_scalar = self._vtable_fn(
                                    ep_vol,
                                    7,
                                    ctypes.c_long,
                                    ctypes.c_float,
                                    ctypes.c_void_p,
                                )
                                if set_scalar(ep_vol, ctypes.c_float(prev_level), None) == 0:
                                    restored = True
                            if not restored:
                                tracked[ep_id] = (ep_vol, cur)
                            self._on_event(
                                RawButtonEvent(
                                    event_name=ev_name,
                                    source="CoreAudioVolume",
                                    is_key_down=True,
                                    is_key_up=True,
                                    is_injected=True,
                                    timestamp=time.monotonic(),
                                    details=f"ep={ep_id[-14:]} delta={delta:+.3f} restored={restored}",
                                )
                            )
                self._stop_event.wait(self._poll_interval)

            _clear_tracked()
            release_enum(enumerator)
        except Exception as exc:
            self._last_error = f"CoreAudioVolumeMonitor error: {exc}"
            logger.debug(self._last_error)
        finally:
            ole32.CoUninitialize()


class SppPassiveMonitor:
    """Optional passive read-only Bluetooth SPP COM port monitor (never writes commands)."""

    def __init__(
        self,
        com_port: str,
        on_event: Callable[[RawButtonEvent], None],
    ) -> None:
        self._port = com_port
        self._on_event = on_event
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_error = ""

    @property
    def last_error(self) -> str:
        return self._last_error

    def start(self) -> bool:
        if not self._port:
            self._last_error = "No SPP COM port configured."
            return False
        if self._thread and self._thread.is_alive():
            return True
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run, name="HeadMouse-SPPMon", daemon=True
        )
        self._thread.start()
        return True

    def stop(self, timeout: float = 2.0) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        self._thread = None

    def _run(self) -> None:
        try:
            import serial  # pyserial
        except ImportError:
            self._last_error = "pyserial is not installed."
            return

        try:
            with serial.Serial(self._port, baudrate=115200, timeout=0.25) as ser:
                logger.info("Opened passive SPP monitor on %s", self._port)
                while not self._stop_event.is_set():
                    data = ser.read(64)
                    if data:
                        self._on_event(
                            RawButtonEvent(
                                event_name="SPP_PACKET",
                                source="SPP_COM",
                                is_key_down=True,
                                is_key_up=True,
                                timestamp=time.monotonic(),
                                details=f"port={self._port} hex={data.hex()} ascii={data!r}",
                            )
                        )
        except Exception as exc:
            self._last_error = f"SPP {self._port} unavailable: {exc}"
            logger.info(self._last_error)
