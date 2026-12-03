# HeadMouse — Hardware Feasibility, Diagnostic Report & Cursor Movement Proposal

## 1. Hardware Feasibility Summary

Target Hardware Tested: **pTron Studio Classic** (reported over Bluetooth as **`pTron BT`**)  
Host Environment: **Windows 10/11 (`10.0.26300`)**, **Python `3.10.11`**, Local Adapter **`Realtek Bluetooth Adapter` (`FC:B0:DE:81:79:F0`)**

### Empirically Verified Facts

1. **Bluetooth Radio & Pairing:**
   - `pTron BT` (`41:42:0E:04:50:34`) is paired, authenticated, and actively connected.
   - Chipset VID/PID: `VID = 0x0642` (Bluetrum Technology Co., Ltd.), `PID = 0x0220`.
   - LMP Version `14` confirms **Bluetooth 5.4** baseband compliance.
2. **Bluetooth Classic Profiles Exposed (Decoded from SDP `CachedServices`):**
   - `0x1101` — **Serial Port Profile (SPP)**, RFCOMM Ch 1 -> `Standard Serial over Bluetooth link (COM3)`
   - `0x110B` — **A2DP Audio Sink** -> `Headphones (pTron BT)` (Active Render endpoint)
   - `0x110C` — **AVRCP Target** v1.6 (Category 2 Monitor/Amplifier — Absolute Volume)
   - `0x110E` / `0x110F` — **AVRCP Controller** v1.6 (Category 1 Player/Recorder — Media Keys)
   - `0x111E` — **HFP Hands-Free** v1.9, RFCOMM Ch 2 -> `Headset (pTron BT Hands-Free)` (Active Render + Capture)
3. **Interfaces Confirmed Absent:**
   - **No Bluetooth HID (`0x1124`)** and **No BLE HOGP (`0x1812`)**: Enumerating `GetRawInputDeviceList` (10 devices) and Windows `BTHLE` / `BTHLEDevice` registry confirms `pTron BT` exposes **zero** HID Raw Input devices and **zero** BLE GATT services.
   - **No Motion Sensor / IMU**: No HID Sensor (`UsagePage 0x0020`) or BLE motion service exists.
   - **USB-C is Power-Only**: Confirmed by absence of USB device enumeration.
   - **No Documented Firmware Mode Protocol**: No firmware command exists to reprogram headphone buttons inside the Bluetrum SoC; HeadMouse therefore implements a **Windows-side Software Mode**.

---

## 2. Button Event Routing Architecture on Windows

Because `pTron BT` has no HID interface, HeadMouse uses a **multi-channel detection pipeline**:

1. **Primary Channel — `WH_KEYBOARD_LL` (Low-Level Keyboard Hook):**
   - Captures AVRCP-translated Windows virtual keys (`VK_MEDIA_PLAY_PAUSE`, `VK_MEDIA_NEXT_TRACK`, `VK_MEDIA_PREV_TRACK`, `VK_MEDIA_STOP`, `VK_VOLUME_UP`, `VK_VOLUME_DOWN`, `VK_VOLUME_MUTE`).
   - In **Headphone Mode**, all events pass through unmodified (`CallNextHookEx`).
   - In **Mouse Mode**, mapped media/volume keys are suppressed (`return 1`) so media players do not pause/skip while clicking or scrolling, and queued asynchronously to `EventInterpreter` -> `InputMapper` -> `MouseController` (`SendInput`).
2. **Fallback Channel — Core Audio Endpoint Volume (`IAudioEndpointVolume`):**
   - If the headphones adjust Windows endpoint volume via AVRCP Absolute Volume without emitting `VK_VOLUME_UP`/`VK_VOLUME_DOWN`, `CoreAudioVolumeMonitor` detects the volume scalar delta (`AUDIO_VOLUME_UP` / `AUDIO_VOLUME_DOWN`) and optionally restores the previous volume level in Mouse Mode.
   - Automatically deduplicated against `VK_VOLUME_*` within a 150 ms window so a single press never triggers twice.
3. **Diagnostic Channels — `WM_INPUT` Consumer Control & Passive `SPP` (`COM3`):**
   - `RawInputHID` (`UsagePage 0x0C`, `Usage 0x01`) is monitored for diagnostics and future HID-capable headsets.
   - `SPP` (`COM3`) is disabled by default and available as an optional read-only listener in Settings for inspecting whether the Bluetrum firmware emits vendor bytes over RFCOMM Ch 1.

---

## 3. Technical Proposal for Continuous Cursor Movement (Future Phase)

Because the `pTron Studio Classic` hardware contains **no accelerometer, gyroscope, optical sensor, or Bluetooth HID mouse report**, physical headphone buttons alone cannot produce smooth 2D `(dx, dy)` cursor coordinates without severe usability limitations.

To add genuine continuous cursor movement while keeping the headphones as the click/scroll controller ("HeadMouse"), the minimum additional hardware/software options are:

1. **Option A — Webcam-Based Head Tracking (Zero Extra Hardware on Laptops):**
   - Use the laptop's integrated webcam with MediaPipe Face Mesh / OpenCV (pose/nose-tip vector) to drive relative or absolute cursor movement via `SendInput(MOUSEEVENTF_MOVE)`, while the Bluetooth headphones handle Left Click, Right Click, Drag Hold, and Scrolling.
   - *Minimum requirement:* Standard webcam + `opencv-python` + `mediapipe`.
2. **Option B — External Clip-On BLE IMU Sensor (e.g., ESP32-S3 / nRF52 + MPU-6050 / BNO085):**
   - Attach a lightweight BLE GATT / HOGP IMU module to the headphone headband that streams gyroscope pitch/yaw deltas over BLE HID Mouse or custom GATT characteristic.
   - *Minimum requirement:* BLE microcontroller + 6-axis IMU (~5–10 g).
3. **Option C — Discrete Stepped Nudge Mode (Software-Only Accessibility Fallback):**
   - Map headphone buttons to fixed directional nudges (not recommended as primary pointer because only 3–5 AVRCP buttons are typically exposed).
