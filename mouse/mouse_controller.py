"""Windows SendInput mouse controller with held-button safety tracking."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import logging
import threading
import time
from typing import Protocol

from app.models import MouseActionType
from mouse.mouse_actions import MouseActionSpec

logger = logging.getLogger("headmouse.mouse.controller")

# Tag placed in dwExtraInfo so HeadMouse never re-captures its own synthetic events.
HEADMOUSE_SYNTHETIC_TAG = 0x484D5345  # 'HMSE'

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000
WHEEL_DELTA = 120

KEYEVENTF_KEYUP = 0x0002

VK_NAME_MAP: dict[str, int] = {
    "CTRL": 0x11,
    "CONTROL": 0x11,
    "ALT": 0x12,
    "MENU": 0x12,
    "SHIFT": 0x10,
    "WIN": 0x5B,
    "TAB": 0x09,
    "ENTER": 0x0D,
    "RETURN": 0x0D,
    "ESC": 0x1B,
    "ESCAPE": 0x1B,
    "SPACE": 0x20,
    "BACKSPACE": 0x08,
    "DELETE": 0x2E,
    "HOME": 0x24,
    "END": 0x23,
    "PAGEUP": 0x21,
    "PAGEDOWN": 0x22,
    "LEFT": 0x25,
    "UP": 0x26,
    "RIGHT": 0x27,
    "DOWN": 0x28,
    "F1": 0x70,
    "F2": 0x71,
    "F3": 0x72,
    "F4": 0x73,
    "F5": 0x74,
    "F6": 0x75,
    "F7": 0x76,
    "F8": 0x77,
    "F9": 0x78,
    "F10": 0x79,
    "F11": 0x7A,
    "F12": 0x7B,
}


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wt.LONG),
        ("dy", wt.LONG),
        ("mouseData", wt.DWORD),
        ("dwFlags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wt.WORD),
        ("wScan", wt.WORD),
        ("dwFlags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wt.DWORD),
        ("wParamL", wt.WORD),
        ("wParamH", wt.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wt.DWORD),
        ("union", _INPUT_UNION),
    ]


class MouseBackend(Protocol):
    """Abstraction allowing real SendInput or deterministic test mocks."""

    def send_mouse_event(self, flags: int, mouse_data: int = 0) -> bool: ...

    def send_key_combo(self, vk_codes: list[int]) -> bool: ...


class Win32SendInputBackend:
    """Real Windows SendInput backend (zero drivers or admin privileges needed)."""

    def __init__(self) -> None:
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._user32.SendInput.argtypes = [wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
        self._user32.SendInput.restype = wt.UINT

    def send_mouse_event(self, flags: int, mouse_data: int = 0) -> bool:
        inp = INPUT()
        inp.type = INPUT_MOUSE
        inp.union.mi = MOUSEINPUT(
            dx=0,
            dy=0,
            mouseData=wt.DWORD(mouse_data & 0xFFFFFFFF),
            dwFlags=wt.DWORD(flags),
            time=0,
            dwExtraInfo=HEADMOUSE_SYNTHETIC_TAG,
        )
        sent = self._user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
        if sent != 1:
            err = ctypes.get_last_error()
            logger.warning("SendInput mouse failed (flags=0x%X, WinError=%d)", flags, err)
            return False
        return True

    def send_key_combo(self, vk_codes: list[int]) -> bool:
        if not vk_codes:
            return False
        events: list[INPUT] = []
        for vk in vk_codes:
            inp = INPUT(type=INPUT_KEYBOARD)
            inp.union.ki = KEYBDINPUT(
                wVk=vk, wScan=0, dwFlags=0, time=0, dwExtraInfo=HEADMOUSE_SYNTHETIC_TAG
            )
            events.append(inp)
        for vk in reversed(vk_codes):
            inp = INPUT(type=INPUT_KEYBOARD)
            inp.union.ki = KEYBDINPUT(
                wVk=vk,
                wScan=0,
                dwFlags=KEYEVENTF_KEYUP,
                time=0,
                dwExtraInfo=HEADMOUSE_SYNTHETIC_TAG,
            )
            events.append(inp)
        arr = (INPUT * len(events))(*events)
        sent = self._user32.SendInput(len(events), arr, ctypes.sizeof(INPUT))
        return sent == len(events)


def parse_shortcut_vks(shortcut_str: str) -> list[int]:
    """Parse a string like 'Ctrl+Alt+Tab' or 'Ctrl+C' into Win32 VK codes."""
    vks: list[int] = []
    for raw_part in shortcut_str.split("+"):
        part = raw_part.strip().upper()
        if not part:
            continue
        if part in VK_NAME_MAP:
            vks.append(VK_NAME_MAP[part])
        elif len(part) == 1 and ("A" <= part <= "Z" or "0" <= part <= "9"):
            vks.append(ord(part))
    return vks


class MouseController:
    """Executes mouse actions and guarantees held buttons are safely released."""

    def __init__(
        self,
        backend: MouseBackend | None = None,
        scroll_speed: int = 3,
        horizontal_scroll_speed: int = 3,
    ) -> None:
        self._backend: MouseBackend = backend or Win32SendInputBackend()
        self._scroll_speed = max(1, int(scroll_speed))
        self._hscroll_speed = max(1, int(horizontal_scroll_speed))
        self._lock = threading.Lock()
        self._held_buttons: set[str] = set()

    @property
    def held_buttons(self) -> set[str]:
        with self._lock:
            return set(self._held_buttons)

    def configure(
        self,
        scroll_speed: int | None = None,
        horizontal_scroll_speed: int | None = None,
    ) -> None:
        if scroll_speed is not None:
            self._scroll_speed = max(1, int(scroll_speed))
        if horizontal_scroll_speed is not None:
            self._hscroll_speed = max(1, int(horizontal_scroll_speed))

    def execute(self, spec: MouseActionSpec) -> tuple[bool, str]:
        """Execute a MouseActionSpec and return (success, description)."""
        action = spec.action
        params = spec.params

        if action == MouseActionType.NONE:
            return True, "No action assigned."

        if action == MouseActionType.LEFT_CLICK:
            ok = self._backend.send_mouse_event(
                MOUSEEVENTF_LEFTDOWN
            ) and self._backend.send_mouse_event(MOUSEEVENTF_LEFTUP)
            return ok, "Left Click"

        if action == MouseActionType.RIGHT_CLICK:
            ok = self._backend.send_mouse_event(
                MOUSEEVENTF_RIGHTDOWN
            ) and self._backend.send_mouse_event(MOUSEEVENTF_RIGHTUP)
            return ok, "Right Click"

        if action == MouseActionType.MIDDLE_CLICK:
            ok = self._backend.send_mouse_event(
                MOUSEEVENTF_MIDDLEDOWN
            ) and self._backend.send_mouse_event(MOUSEEVENTF_MIDDLEUP)
            return ok, "Middle Click"

        if action == MouseActionType.DOUBLE_CLICK:
            ok1 = self._backend.send_mouse_event(
                MOUSEEVENTF_LEFTDOWN
            ) and self._backend.send_mouse_event(MOUSEEVENTF_LEFTUP)
            time.sleep(0.04)
            ok2 = self._backend.send_mouse_event(
                MOUSEEVENTF_LEFTDOWN
            ) and self._backend.send_mouse_event(MOUSEEVENTF_LEFTUP)
            return (ok1 and ok2), "Double Click"

        if action == MouseActionType.LEFT_DOWN:
            with self._lock:
                if "left" in self._held_buttons:
                    return True, "Left button already held"
                ok = self._backend.send_mouse_event(MOUSEEVENTF_LEFTDOWN)
                if ok:
                    self._held_buttons.add("left")
                return ok, "Left Click Hold (Down)"

        if action == MouseActionType.LEFT_UP:
            with self._lock:
                ok = self._backend.send_mouse_event(MOUSEEVENTF_LEFTUP)
                self._held_buttons.discard("left")
                return ok, "Left Click Release (Up)"

        if action == MouseActionType.TOGGLE_LEFT_HOLD:
            with self._lock:
                if "left" in self._held_buttons:
                    ok = self._backend.send_mouse_event(MOUSEEVENTF_LEFTUP)
                    self._held_buttons.discard("left")
                    return ok, "Released Held Left Button"
                ok = self._backend.send_mouse_event(MOUSEEVENTF_LEFTDOWN)
                if ok:
                    self._held_buttons.add("left")
                return ok, "Engaged Left Button Hold (Drag)"

        if action == MouseActionType.RIGHT_DOWN:
            with self._lock:
                if "right" in self._held_buttons:
                    return True, "Right button already held"
                ok = self._backend.send_mouse_event(MOUSEEVENTF_RIGHTDOWN)
                if ok:
                    self._held_buttons.add("right")
                return ok, "Right Click Hold (Down)"

        if action == MouseActionType.RIGHT_UP:
            with self._lock:
                ok = self._backend.send_mouse_event(MOUSEEVENTF_RIGHTUP)
                self._held_buttons.discard("right")
                return ok, "Right Click Release (Up)"

        if action == MouseActionType.SCROLL_UP:
            steps = int(params.get("steps", self._scroll_speed))
            ok = self._backend.send_mouse_event(MOUSEEVENTF_WHEEL, WHEEL_DELTA * max(1, steps))
            return ok, f"Scroll Up ({steps})"

        if action == MouseActionType.SCROLL_DOWN:
            steps = int(params.get("steps", self._scroll_speed))
            ok = self._backend.send_mouse_event(MOUSEEVENTF_WHEEL, -WHEEL_DELTA * max(1, steps))
            return ok, f"Scroll Down ({steps})"

        if action == MouseActionType.SCROLL_LEFT:
            steps = int(params.get("steps", self._hscroll_speed))
            ok = self._backend.send_mouse_event(MOUSEEVENTF_HWHEEL, -WHEEL_DELTA * max(1, steps))
            return ok, f"Horizontal Scroll Left ({steps})"

        if action == MouseActionType.SCROLL_RIGHT:
            steps = int(params.get("steps", self._hscroll_speed))
            ok = self._backend.send_mouse_event(MOUSEEVENTF_HWHEEL, WHEEL_DELTA * max(1, steps))
            return ok, f"Horizontal Scroll Right ({steps})"

        if action == MouseActionType.CUSTOM_SHORTCUT:
            shortcut = str(params.get("shortcut", "")).strip()
            vks = parse_shortcut_vks(shortcut)
            if not vks:
                return False, f"Invalid or empty custom shortcut '{shortcut}'."
            ok = self._backend.send_key_combo(vks)
            return ok, f"Shortcut ({shortcut})"

        return False, f"Unsupported mouse action: {action}"

    def release_all_buttons(self) -> list[str]:
        """Safely release any currently held mouse buttons (disconnect/mode-exit/shutdown)."""
        released: list[str] = []
        with self._lock:
            if "left" in self._held_buttons:
                self._backend.send_mouse_event(MOUSEEVENTF_LEFTUP)
                self._held_buttons.discard("left")
                released.append("left")
            if "right" in self._held_buttons:
                self._backend.send_mouse_event(MOUSEEVENTF_RIGHTUP)
                self._held_buttons.discard("right")
                released.append("right")
            if "middle" in self._held_buttons:
                self._backend.send_mouse_event(MOUSEEVENTF_MIDDLEUP)
                self._held_buttons.discard("middle")
                released.append("middle")
        if released:
            logger.info("Safety release of held mouse buttons: %s", released)
        return released
