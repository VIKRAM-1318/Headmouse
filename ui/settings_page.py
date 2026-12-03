"""Application Settings and Preferences Page."""

from __future__ import annotations

import logging
import sys
import winreg

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ui.bridge import ControllerBridge

logger = logging.getLogger("headmouse.ui.settings")
RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE_NAME = "HeadMouse"


def apply_windows_startup_preference(enable: bool) -> tuple[bool, str]:
    """Safely configure HKCU Run entry without requiring admin privileges."""
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_SET_VALUE
        ) as key:
            if enable:
                exe = sys.executable
                if getattr(sys, "frozen", False):
                    cmd = f'"{exe}"'
                else:
                    from app.logging_setup import get_app_root

                    cmd = f'"{exe}" "{get_app_root() / "main.py"}"'
                winreg.SetValueEx(key, RUN_VALUE_NAME, 0, winreg.REG_SZ, cmd)
                return True, "Enabled Windows startup launch (HKCU)."
            else:
                try:
                    winreg.DeleteValue(key, RUN_VALUE_NAME)
                except FileNotFoundError:
                    pass
                return True, "Disabled Windows startup launch."
    except OSError as exc:
        return False, f"Could not update startup registry key: {exc}"


class SettingsPage(QWidget):
    """Configures input timing, scroll sensitivity, shortcuts, logging, and reconnection."""

    def __init__(self, bridge: ControllerBridge, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._bridge = bridge
        self._controller = bridge.controller
        self._build_ui()
        self.load_from_config()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 24, 24, 24)
        outer.setSpacing(12)

        title = QLabel("Settings")
        title.setObjectName("PageTitle")
        outer.addWidget(title)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)

        card = QFrame()
        card.setObjectName("Card")
        form = QFormLayout(card)
        form.setContentsMargins(20, 18, 20, 18)
        form.setSpacing(12)

        self.sp_debounce = QSpinBox()
        self.sp_debounce.setRange(0, 2000)
        self.sp_debounce.setSuffix(" ms")
        form.addRow("Event Debounce:", self.sp_debounce)

        self.sp_multitap = QSpinBox()
        self.sp_multitap.setRange(0, 1500)
        self.sp_multitap.setSuffix(" ms (0 = instant)")
        form.addRow("Multi-Tap Window:", self.sp_multitap)

        self.sp_longpress = QSpinBox()
        self.sp_longpress.setRange(150, 5000)
        self.sp_longpress.setSuffix(" ms")
        form.addRow("Long Press Threshold:", self.sp_longpress)

        self.sp_scroll = QSpinBox()
        self.sp_scroll.setRange(1, 20)
        form.addRow("Vertical Scroll Speed:", self.sp_scroll)

        self.sp_hscroll = QSpinBox()
        self.sp_hscroll.setRange(1, 20)
        form.addRow("Horizontal Scroll Speed:", self.sp_hscroll)

        self.ed_shortcut = QLineEdit()
        form.addRow("Mode Toggle Shortcut:", self.ed_shortcut)

        self.cb_suppress = QCheckBox("Suppress media keys in Mouse Mode (prevent pausing music)")
        form.addRow("Media Key Suppression:", self.cb_suppress)

        self.cb_injected_only = QCheckBox(
            "Only capture injected media keys (ignore physical laptop keyboard media keys)"
        )
        form.addRow("Source Filter:", self.cb_injected_only)

        self.cb_audio_mon = QCheckBox(
            "Monitor Core Audio endpoint volume changes (AVRCP Absolute Volume fallback)"
        )
        form.addRow("Audio Volume Monitor:", self.cb_audio_mon)

        self.cb_restore_vol = QCheckBox(
            "Restore Windows volume when volume button triggers scroll in Mouse Mode"
        )
        form.addRow("Volume Guard:", self.cb_restore_vol)

        self.cb_auto_hp = QCheckBox(
            "Automatically restore Headphone Mode & release clicks on Bluetooth disconnect"
        )
        form.addRow("Disconnect Safety:", self.cb_auto_hp)

        self.cb_auto_reconn = QCheckBox("Attempt automatic reconnect when paired headphones drop")
        form.addRow("Auto Reconnect:", self.cb_auto_reconn)

        self.sp_reconn_sec = QSpinBox()
        self.sp_reconn_sec.setRange(1, 120)
        self.sp_reconn_sec.setSuffix(" s")
        form.addRow("Reconnect Interval:", self.sp_reconn_sec)

        self.sp_poll_sec = QDoubleSpinBox()
        self.sp_poll_sec.setRange(0.5, 30.0)
        self.sp_poll_sec.setSingleStep(0.5)
        self.sp_poll_sec.setSuffix(" s")
        form.addRow("Connection Poll Interval:", self.sp_poll_sec)

        self.cb_spp = QCheckBox("Enable passive read-only SPP COM port listener (advanced)")
        form.addRow("SPP Monitor:", self.cb_spp)

        self.ed_spp_port = QLineEdit()
        self.ed_spp_port.setPlaceholderText("Auto-detected (e.g. COM3) or leave blank")
        form.addRow("SPP COM Port:", self.ed_spp_port)

        self.combo_log = QComboBox()
        self.combo_log.addItems(["DEBUG", "INFO", "WARNING", "ERROR"])
        form.addRow("Log Level:", self.combo_log)

        self.cb_minimized = QCheckBox("Start minimized to system tray")
        form.addRow("Tray Behavior:", self.cb_minimized)

        self.cb_startup = QCheckBox("Launch HeadMouse automatically when signing in to Windows")
        form.addRow("Windows Startup:", self.cb_startup)

        scroll.setWidget(card)
        outer.addWidget(scroll)

        btn_row = QHBoxLayout()
        self.btn_save = QPushButton("Save & Apply Settings")
        self.btn_save.setObjectName("PrimaryButton")
        self.btn_reset = QPushButton("Reset All to Defaults")
        btn_row.addWidget(self.btn_save)
        btn_row.addWidget(self.btn_reset)
        btn_row.addStretch()
        outer.addLayout(btn_row)

        self.btn_save.clicked.connect(self._on_save)
        self.btn_reset.clicked.connect(self._on_reset)

    def load_from_config(self) -> None:
        s = self._controller.config.settings
        self.sp_debounce.setValue(int(s.get("debounce_ms", 60)))
        self.sp_multitap.setValue(int(s.get("multi_tap_window_ms", 0)))
        self.sp_longpress.setValue(int(s.get("long_press_ms", 600)))
        self.sp_scroll.setValue(int(s.get("scroll_speed", 3)))
        self.sp_hscroll.setValue(int(s.get("horizontal_scroll_speed", 3)))
        self.ed_shortcut.setText(str(s.get("toggle_shortcut", "Ctrl+Alt+M")))
        self.cb_suppress.setChecked(bool(s.get("suppress_media_keys_in_mouse_mode", True)))
        self.cb_injected_only.setChecked(bool(s.get("filter_injected_only", False)))
        self.cb_audio_mon.setChecked(bool(s.get("enable_core_audio_volume_monitor", True)))
        self.cb_restore_vol.setChecked(bool(s.get("restore_volume_in_mouse_mode", True)))
        self.cb_auto_hp.setChecked(bool(s.get("auto_switch_headphone_on_disconnect", True)))
        self.cb_auto_reconn.setChecked(bool(s.get("auto_reconnect", False)))
        self.sp_reconn_sec.setValue(int(s.get("reconnect_interval_sec", 5)))
        self.sp_poll_sec.setValue(float(s.get("connection_poll_interval_sec", 2.0)))
        self.cb_spp.setChecked(bool(s.get("enable_spp_monitor", False)))
        self.ed_spp_port.setText(str(s.get("spp_com_port", "")))
        self.combo_log.setCurrentText(str(s.get("log_level", "INFO")).upper())
        self.cb_minimized.setChecked(bool(s.get("start_minimized", False)))
        self.cb_startup.setChecked(bool(s.get("launch_on_startup", False)))

    def _on_save(self) -> None:
        updates = {
            "debounce_ms": self.sp_debounce.value(),
            "multi_tap_window_ms": self.sp_multitap.value(),
            "long_press_ms": self.sp_longpress.value(),
            "scroll_speed": self.sp_scroll.value(),
            "horizontal_scroll_speed": self.sp_hscroll.value(),
            "toggle_shortcut": self.ed_shortcut.text().strip(),
            "suppress_media_keys_in_mouse_mode": self.cb_suppress.isChecked(),
            "filter_injected_only": self.cb_injected_only.isChecked(),
            "enable_core_audio_volume_monitor": self.cb_audio_mon.isChecked(),
            "restore_volume_in_mouse_mode": self.cb_restore_vol.isChecked(),
            "auto_switch_headphone_on_disconnect": self.cb_auto_hp.isChecked(),
            "auto_reconnect": self.cb_auto_reconn.isChecked(),
            "reconnect_interval_sec": self.sp_reconn_sec.value(),
            "connection_poll_interval_sec": round(self.sp_poll_sec.value(), 2),
            "enable_spp_monitor": self.cb_spp.isChecked(),
            "spp_com_port": self.ed_spp_port.text().strip(),
            "log_level": self.combo_log.currentText(),
            "start_minimized": self.cb_minimized.isChecked(),
            "launch_on_startup": self.cb_startup.isChecked(),
        }
        try:
            self._controller.config.update_settings(updates)
            self._controller.config.save()
            self._controller.apply_settings_to_runtime()
            ok, startup_msg = apply_windows_startup_preference(self.cb_startup.isChecked())
            if not ok:
                logger.warning(startup_msg)
            QMessageBox.information(self, "Settings Saved", "Settings updated and applied.")
        except Exception as exc:
            QMessageBox.critical(self, "Invalid Setting", str(exc))

    def _on_reset(self) -> None:
        self._controller.restore_default_mappings()
        self.load_from_config()
        QMessageBox.information(self, "Defaults Restored", "All settings and mappings reset.")
