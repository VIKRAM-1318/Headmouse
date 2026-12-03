# Testing Results, Hardware Verification Procedures & Troubleshooting

## 1. Test Status Summary

### A. Automated Tests Passed (Ran & Verified via `pytest`)

Command: `.venv\Scripts\python.exe -m pytest -v` (17 tests passed):

- `tests/test_modes.py`:
  - Mode transitions (`Headphone Mode` <-> `Mouse Mode`), extensible mode registration, invalid mode rejection.
  - Leaving Mouse Mode automatically releases held mouse buttons (`LEFTUP` emitted).
- `tests/test_configuration.py`:
  - Loading `config/default_mappings.json`, saving/reloading `user_config.json`, schema validation bounds, corrupt JSON fallback, duplicate mapping conflict detection, restore defaults.
- `tests/test_mapping.py`:
  - Mode-specific mapping resolution and media key suppression predicate (`Headphone Mode` never suppresses).
- `tests/test_event_interpreter.py`:
  - Debouncing rapid bounces, Core Audio duplicate suppression after `VK_VOLUME_*`, multi-tap `double_press`, `long_press` + release handling.
- `tests/test_mouse.py`:
  - Left/Right/Middle/Double click, Left/Right hold & release, Drag toggle, Vertical & Horizontal scrolling, custom keyboard shortcuts, `release_all_buttons()` safety.
- `tests/test_bluetooth_and_diagnostics.py`:
  - Bluetooth adapter unavailable handling, duplicate concurrent reconnect prevention, unexpected disconnect safety (releases held mouse clicks and restores Headphone Mode), real binary SDP record decoding (`0x1101` SPP & `0x110C` AVRCP).

### B. Integration / Live System Checks Passed

- **PySide6 GUI Smoke Test** (`main.py --smoke-test`): Passed (clean instantiation and shutdown).
- **Live Hardware Diagnostic Inspection** (`python -m diagnostics.run_cli`): Passed against live `pTron BT` (`41:42:0E:04:50:34`).
- **Live Win32 Hooks & Monitor Lifecycle**: Verified `WH_KEYBOARD_LL`, `RegisterHotKey`, `RawInput`, `CoreAudioVolumeMonitor`, and `ConnectionMonitor` attach and cleanly stop with `pTron BT` connected.

### C. Manual Hardware Tests (Requires Physical Button Presses by User)

Because an automated script cannot physically press buttons on the user's headphones, perform the following guided tests in the **Diagnostics** tab of HeadMouse:

| Physical Button / Gesture | Test Procedure | Expected Channel | Status |
|---|---|---|---|
| **Multifunction / Play-Pause (Single Press)** | Start capture -> Press MFB once | `VK_MEDIA_PLAY_PAUSE` (`WH_KEYBOARD_LL`) | Requires manual press |
| **Multifunction (Double Press)** | Start capture -> Double-press MFB | Firmware Redial/Voice OR 2x `VK_MEDIA_PLAY_PAUSE` | Requires manual press |
| **Volume Up (+) Short Press** | Start capture -> Short press Vol+ | `VK_VOLUME_UP` or `AUDIO_VOLUME_UP` or local-only | Requires manual press |
| **Volume Down (-) Short Press** | Start capture -> Short press Vol- | `VK_VOLUME_DOWN` or `AUDIO_VOLUME_DOWN` or local-only | Requires manual press |
| **Volume Up (+) Long Press (Next Track)** | Start capture -> Hold Vol+ ~1–2s | `VK_MEDIA_NEXT_TRACK` | Requires manual press |
| **Volume Down (-) Long Press (Prev Track)** | Start capture -> Hold Vol- ~1–2s | `VK_MEDIA_PREV_TRACK` | Requires manual press |
| **Power Button** | Start capture -> Short press Power | Usually local firmware only (no BT event) | Requires manual press |
| **Audio Playback during Mouse Mode** | Play music -> Enable Mouse Mode -> Press MFB | Music stays playing; Windows receives Left Click | Requires manual press |
| **Disconnect Safety** | Engage Drag Hold -> Power off headphones | Held click releases; Headphone Mode restored | Automated verified; manual recommended |

### D. Confirmed Unsupported by Hardware

- Raw Bluetooth HID (`0x1124`) button reports
- Bluetooth Low Energy GATT / HOGP (`0x1812`)
- Motion sensor / accelerometer / gyroscope cursor movement
- USB-C data communication
- Firmware-level Mouse Mode switching

---

## 2. Troubleshooting

1. **Pressing headphone buttons does nothing in Diagnostics:**
   - Ensure `pTron BT` is connected as **Audio/Music** (not just charging/idle) in Windows Bluetooth Settings.
   - Play/pause an active media tab briefly or check if the headset uses local-only volume (`Vol+`/`Vol-` may control internal amplifier volume until long-pressed for Next/Prev Track).
   - Check Settings -> uncheck **"Only capture injected media keys"** if Windows clears the injected flag on your system build.
2. **Pressing Play/Pause in Mouse Mode still pauses Spotify/YouTube:**
   - Verify **Settings -> Suppress media keys in Mouse Mode** is checked.
   - Note: UWP/Electron media apps listening directly to Windows SMTC (`GlobalSystemMediaTransportControls`) may still receive AVRCP commands directly from `Microsoft.Bluetooth.AvrcpTransport.sys` even when `WH_KEYBOARD_LL` suppresses `VK_MEDIA_PLAY_PAUSE`. This is a Windows AVRCP driver architectural limit when no HID interface exists.
3. **Shortcut `Ctrl+Alt+M` did not register:**
   - Another application may have already claimed `Ctrl+Alt+M`. Change **Mode Toggle Shortcut** in Settings (e.g., `Ctrl+Shift+F9`) and click **Save & Apply Settings**.
4. **SPP `COM3` error when enabled:**
   - Windows only creates an active RFCOMM connection when the headphone firmware actively accepts SPP connections. If `COM3` returns timeout/semaphore error, leave **Enable SPP monitor** unchecked in Settings.
