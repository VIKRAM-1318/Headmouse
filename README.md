<div align="center">

<img src="./assets/hero-banner.svg" alt="HeadMouse Animated Hero Banner" width="100%" />

<br />

[![Platform](https://img.shields.io/badge/Platform-Windows%2010%20%2F%2011%20x64-0284C7?style=for-the-badge&logo=windows&logoColor=white)](https://github.com/VIKRAM-1318/Headmouse)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![PySide6](https://img.shields.io/badge/GUI-PySide6%20Qt6-41CD52?style=for-the-badge&logo=qt&logoColor=white)](https://doc.qt.io/qtforpython-6/)
[![Bluetooth](https://img.shields.io/badge/Bluetooth-Classic%205.4%20AVRCP%20%2B%20SMTC-0082FC?style=for-the-badge&logo=bluetooth&logoColor=white)](https://github.com/VIKRAM-1318/Headmouse)
[![Tests](https://img.shields.io/badge/Pytest-17%2F17%20Passing-10B981?style=for-the-badge&logo=pytest&logoColor=white)](#testing--verification)
[![License](https://img.shields.io/badge/License-MIT-F59E0B?style=for-the-badge)](LICENSE)

**Control Windows mouse clicks, drag-and-drop, and scrolling from physical Bluetooth headphone buttons — with full hardware diagnostics, live event telemetry, and zero kernel drivers.**

[Quick Start](#quick-start) · [Hardware Findings](#empirical-hardware-findings-ptron-studio-classic) · [Architecture](#signal-pipeline--architecture) · [Desktop UI](#desktop-application-pages) · [Diagnostics](#phase-2-hardware-diagnostics-cli) · [Roadmap](#cursor-movement-roadmap)

</div>

---

## Why HeadMouse Exists

Most Bluetooth headphones do **not** expose a Bluetooth HID (`0x1124`) or BLE HOGP (`0x1812`) interface to Windows — they only expose **A2DP Audio**, **AVRCP Media Controls**, **HFP Hands-Free**, and sometimes **SPP**.  
Instead of guessing or installing risky unsigned kernel drivers, **HeadMouse** inspects the real Windows Bluetooth stack first, captures every genuine signal path Windows exposes, and introduces a clean **Windows Software Mouse Mode** alongside normal **Headphone Mode**.

- **Headphone Mode (Default):** Normal Bluetooth audio playback, AVRCP media keys, and volume controls pass through untouched.
- **Mouse Mode (`Ctrl+Alt+M`):** Intercepts verified headphone AVRCP / SMTC / Audio volume events and translates them via Win32 `SendInput` into **Left Click**, **Right Click**, **Middle Click**, **Double Click**, **Drag Hold / Release**, **Vertical & Horizontal Scroll**, and **Custom Shortcuts**.
- **Disconnect & Exit Safety:** Any held mouse button is automatically released (`LEFTUP` / `RIGHTUP`) on mode switch, unexpected Bluetooth disconnect, or app shutdown.

---

## Signal Pipeline & Architecture

<div align="center">
  <img src="./assets/architecture-flow.svg" alt="HeadMouse Multi-Channel Signal Pipeline" width="100%" />
</div>

### Multi-Channel Windows Detection (Why Single-Hook Tools Fail on Windows 11)

On Windows 10/11, `Microsoft.Bluetooth.AvrcpTransport.sys` does **not** always emit `WH_KEYBOARD_LL` virtual keys — depending on active media sessions and headset firmware, AVRCP commands can route through **4 distinct Windows subsystems**. HeadMouse instruments all of them in parallel with automatic deduplication:

| Channel | Implementation | Captures |
|---|---|---|
| **WinRT `SystemMediaTransportControls`** | Pure `ctypes` COM (`MediaPlayer` + `SMTC.ButtonPressed`) in [smtc_monitor.py](input/smtc_monitor.py) | `Play`, `Pause`, `Next`, `Previous`, `Stop`, `FastForward`, `Rewind`, `ChannelUp/Down` directly from Windows AVRCP transport |
| **Low-Level Keyboard Hook (`WH_KEYBOARD_LL`)** | Dedicated Win32 message-loop thread in [win_hooks.py](input/win_hooks.py) | `VK_MEDIA_PLAY_PAUSE`, `VK_MEDIA_NEXT_TRACK`, `VK_MEDIA_PREV_TRACK`, `VK_MEDIA_STOP`, `VK_VOLUME_UP/DOWN/MUTE` (with selective suppression in Mouse Mode) |
| **Core Audio Multi-Endpoint Monitor** | COM `IMMDeviceEnumerator::EnumAudioEndpoints` + `IAudioEndpointVolume` | `AUDIO_VOLUME_UP` / `AUDIO_VOLUME_DOWN` across **all active render endpoints** (including `Headphones (pTron BT)` even when speakers are default), with volume-restore guard |
| **Shell AppCommand & Raw Input + Optional SPP** | `RegisterShellHookWindow(HSHELL_APPCOMMAND)`, `RIDEV_INPUTSINK (0x0C/0x01)`, optional read-only `pyserial` | `APPCOMMAND_*`, HID Consumer Control reports, and passive RFCOMM SPP inspection (`COM3`) |

---

## Empirical Hardware Findings (`pTron Studio Classic`)

Before implementing input routing, HeadMouse's diagnostic engine inspected live Windows device registries, `BluetoothApis.dll`, SDP binary `CachedServices`, `MMDevices`, and `GetRawInputDeviceList`:

| Capability / Interface | Observed Result on `pTron BT` | Verification Source |
|---|---|---|
| **Bluetooth Radio** | `Realtek Bluetooth Adapter` (`FC:B0:DE:81:79:F0`) | `BluetoothFindFirstRadio` |
| **Target Device & Chipset** | `pTron BT` (`41:42:0E:04:50:34`) · `VID 0x0642` (Bluetrum) · `PID 0x0220` | `BluetoothFindFirstDevice` + `BTHPORT` |
| **Bluetooth Spec (LMP)** | **Bluetooth 5.4** (`LmpVersion = 14`, `LmpSubversion = 3`) | `BTHPORT` registry |
| **SDP Services Exposed** | `0x1101` SPP (`COM3`) · `0x110B` A2DP · `0x110C`/`0x110E` AVRCP v1.6 · `0x111E` HFP v1.9 | Decoded binary SDP `CachedServices` |
| **Active Audio Endpoints** | `Headphones (pTron BT)` Render · `Headset (pTron BT Hands-Free)` Render & Capture | `MMDevices\Audio` |
| **Bluetooth HID (`0x1124`) / BLE HOGP (`0x1812`)** | **Not Supported** (0 matching HID Raw Input devices, no `BTHLE` node) | `GetRawInputDeviceList` + `BTHLE` |
| **Motion Sensor / IMU** | **Not Supported** (no HID Usage Page `0x20` or BLE IMU) | Raw Input + Registry |
| **Firmware-Level Mouse Mode** | **Not Supported** — implemented safely at the Windows software layer | Capability Audit |

> Full hardware audit and findings: [HARDWARE_FEASIBILITY_AND_DIAGNOSTIC_REPORT.md](docs/HARDWARE_FEASIBILITY_AND_DIAGNOSTIC_REPORT.md)

---

## Desktop Application Pages

HeadMouse features a 6-page **PySide6** dark-slate desktop console with system tray integration and non-blocking background workers:

1. **Dashboard:** Live Bluetooth status badge, device metadata (`MAC`, `VID/PID`, `LMP`, `SPP`), active mode card (`Headphone Mode` vs `Mouse Mode`), Reconnect / Disconnect / Refresh, and quick inspection.
2. **Device & Interfaces:** Target selector, live Bluetooth inquiry scanner, decoded SDP Services table, Audio Endpoints table, Raw Input / HID / IMU checks, and one-click Markdown + JSON report export.
3. **Button Mapping:** Full editable mapping table with **Capture Next Press**, gesture selection (`single_press`, `double_press`, `triple_press`, `long_press`, `press_and_hold`, `release`), conflict detection, **Test Selected Action**, and **Restore Defaults**.
4. **Operating Modes:** Visual Headphone vs Mouse Mode cards, software-vs-firmware transparency notice, and an **Emergency Release All Held Mouse Buttons** safety control.
5. **Diagnostics:** Real-time event log (`Timestamp`, `Event Name`, `Source`, `Detection Result`, `Details / Error`) plus a **Guided Physical Button Verification Matrix** (`Verified` vs `Unavailable`).
6. **Settings:** Debounce (`ms`), multi-tap window (`ms`), long-press threshold (`ms`), vertical/horizontal scroll speed, media-key suppression, Core Audio volume guard, global toggle shortcut, auto-disconnect safety, optional passive SPP port monitor, and Windows startup toggle (`HKCU`).

---

## Quick Start

### 1. Clone & Install

```powershell
git clone https://github.com/VIKRAM-1318/Headmouse.git
cd Headmouse
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 2. Run the Desktop Application

```powershell
.venv\Scripts\python.exe main.py
```

### 3. Build Standalone Windows `.exe` (Optional)

```powershell
.venv\Scripts\pyinstaller.exe --noconfirm --clean HeadMouse.spec
.\dist\HeadMouse.exe
```

---

## Phase 2 Hardware Diagnostics CLI

Run a live terminal hardware audit or capture raw headphone button events directly:

```powershell
# Inspect Bluetooth radio, SDP profiles, Audio endpoints, and Raw Input devices
.venv\Scripts\python.exe -m diagnostics.run_cli

# Listen for 15 seconds of live headphone button presses and export report
.venv\Scripts\python.exe -m diagnostics.run_cli --listen 15
```

Reports are exported automatically to `logs/diagnostic_report.md` and `logs/diagnostic_report.json`.

---

## Testing & Verification

```powershell
.venv\Scripts\python.exe -m pytest -v
```

| Test Suite | Coverage | Status |
|---|---|---|
| [test_modes.py](tests/test_modes.py) | Mode transitions, extensible registry, held-button release on exit | **Passed** |
| [test_configuration.py](tests/test_configuration.py) | JSON load/save, schema bounds, corrupt fallback, conflict detection | **Passed** |
| [test_mapping.py](tests/test_mapping.py) | Mode-specific action resolution & suppression predicate | **Passed** |
| [test_event_interpreter.py](tests/test_event_interpreter.py) | Debouncing, Core Audio dedup, multi-tap, long-press & release | **Passed** |
| [test_mouse.py](tests/test_mouse.py) | Clicks, drag hold/toggle, V/H scroll, shortcuts, `release_all_buttons()` | **Passed** |
| [test_bluetooth_and_diagnostics.py](tests/test_bluetooth_and_diagnostics.py) | Adapter unavailable, reconnect lock, disconnect safety, SDP binary parser | **Passed** |

See [TESTING_AND_TROUBLESHOOTING.md](docs/TESTING_AND_TROUBLESHOOTING.md) for manual physical-button test procedures and Windows AVRCP troubleshooting.

---

## Project Structure

```text
HeadMouse/
├── main.py                              # Desktop GUI entry point
├── HeadMouse.spec                       # PyInstaller build configuration
├── requirements.txt                     # Pinned dependencies
├── assets/                              # Animated SVG banners & architecture diagrams
├── config/default_mappings.json         # Validated default settings & mouse mappings
├── app/                                 # Controller, ConfigurationManager, ModeManager, Models
├── bluetooth/                           # 64-bit BluetoothApis.dll, SDP parser, scanner, monitor
├── diagnostics/                         # DeviceInspector, EventMonitor, Report exporter, CLI
├── input/                               # WH_KEYBOARD_LL, WinRT SMTC, CoreAudio, Interpreter, Mapper
├── mouse/                               # Win32 SendInput MouseController & safety release
├── ui/                                  # PySide6 6-page desktop UI & system tray
├── docs/                                # Feasibility report, testing & troubleshooting guides
└── tests/                               # 17 automated pytest tests
```

---

## Cursor Movement Roadmap

Because `pTron Studio Classic` contains **no IMU/gyroscope** and exposes **no HID mouse report**, button presses alone handle clicks and scrolling while continuous 2D cursor movement is planned via:
1. **Webcam Head-Tracking (Zero Extra Hardware):** MediaPipe Face Mesh / OpenCV head-pose deltas driving `SendInput(MOUSEEVENTF_MOVE)` while headphones handle clicks & scroll.
2. **Clip-On BLE IMU Module:** ESP32 / nRF52 + 6-axis IMU streaming BLE HOGP mouse deltas.

---

<div align="center">
  <sub>Engineered by <a href="https://github.com/VIKRAM-1318">Vikram R</a> · <a href="https://vikram-1318.github.io/vikram-portfolio.github.io/">Portfolio</a> · <a href="https://www.linkedin.com/in/vikram1318">LinkedIn</a> · <a href="mailto:rv367629@gmail.com">Email</a> · MIT License</sub>
</div>
