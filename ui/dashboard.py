"""Dashboard page displaying connection state, mode control, and hardware summary."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app import __app_name__, __version__
from app.models import BluetoothDeviceInfo, ConnectionState, OperatingMode
from ui.bridge import ControllerBridge


def _make_card() -> QFrame:
    card = QFrame()
    card.setObjectName("Card")
    return card


class DashboardPage(QWidget):
    """Main status and quick-control overview page."""

    def __init__(self, bridge: ControllerBridge, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._bridge = bridge
        self._controller = bridge.controller
        self._build_ui()
        self._wire_signals()
        self.refresh_view()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)

        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title = QLabel(f"{__app_name__} Dashboard")
        title.setObjectName("PageTitle")
        sub = QLabel(
            f"v{__version__} • Windows Software Mode & Bluetooth AVRCP/Audio Control"
        )
        sub.setObjectName("MutedLabel")
        title_box.addWidget(title)
        title_box.addWidget(sub)
        header.addLayout(title_box)
        header.addStretch()
        layout.addLayout(header)

        grid = QGridLayout()
        grid.setSpacing(16)

        # Card 1: Connection Status
        conn_card = _make_card()
        conn_lay = QVBoxLayout(conn_card)
        conn_lay.setContentsMargins(18, 16, 18, 16)
        conn_lay.setSpacing(10)
        lbl_c = QLabel("Headphone Connection")
        lbl_c.setObjectName("SectionTitle")
        self.conn_badge = QLabel("Checking...")
        self.conn_badge.setStyleSheet("font-size: 16px; font-weight: 700; color: #F59E0B;")
        self.device_label = QLabel("Device: Not yet scanned")
        self.device_meta_label = QLabel("MAC: --  |  VID/PID: --  |  Spec: --")
        self.device_meta_label.setObjectName("MutedLabel")
        self.conn_diag_label = QLabel("")
        self.conn_diag_label.setWordWrap(True)
        self.conn_diag_label.setObjectName("MutedLabel")

        btn_row = QHBoxLayout()
        self.btn_refresh = QPushButton("Refresh")
        self.btn_reconnect = QPushButton("Reconnect")
        self.btn_reconnect.setObjectName("PrimaryButton")
        self.btn_disconnect = QPushButton("Disconnect")
        btn_row.addWidget(self.btn_refresh)
        btn_row.addWidget(self.btn_reconnect)
        btn_row.addWidget(self.btn_disconnect)
        btn_row.addStretch()

        conn_lay.addWidget(lbl_c)
        conn_lay.addWidget(self.conn_badge)
        conn_lay.addWidget(self.device_label)
        conn_lay.addWidget(self.device_meta_label)
        conn_lay.addWidget(self.conn_diag_label)
        conn_lay.addStretch()
        conn_lay.addLayout(btn_row)

        # Card 2: Operating Mode
        mode_card = _make_card()
        mode_lay = QVBoxLayout(mode_card)
        mode_lay.setContentsMargins(18, 16, 18, 16)
        mode_lay.setSpacing(10)
        lbl_m = QLabel("Active Operating Mode")
        lbl_m.setObjectName("SectionTitle")
        self.mode_badge = QLabel("HEADPHONE MODE")
        self.mode_badge.setStyleSheet("font-size: 18px; font-weight: 700; color: #38BDF8;")
        self.mode_desc = QLabel(
            "Normal headphone media playback and volume behavior are preserved."
        )
        self.mode_desc.setWordWrap(True)
        self.shortcut_hint = QLabel("Global Toggle Shortcut: Ctrl+Alt+M")
        self.shortcut_hint.setObjectName("MutedLabel")

        mode_btns = QHBoxLayout()
        self.btn_toggle_mode = QPushButton("Switch to Mouse Mode")
        self.btn_toggle_mode.setObjectName("SuccessButton")
        self.btn_release_held = QPushButton("Release Held Clicks")
        mode_btns.addWidget(self.btn_toggle_mode)
        mode_btns.addWidget(self.btn_release_held)
        mode_btns.addStretch()

        mode_lay.addWidget(lbl_m)
        mode_lay.addWidget(self.mode_badge)
        mode_lay.addWidget(self.mode_desc)
        mode_lay.addWidget(self.shortcut_hint)
        mode_lay.addStretch()
        mode_lay.addLayout(mode_btns)

        grid.addWidget(conn_card, 0, 0)
        grid.addWidget(mode_card, 0, 1)
        layout.addLayout(grid)

        # Card 3: Diagnostic & Hardware Reality Summary
        diag_card = _make_card()
        diag_lay = QVBoxLayout(diag_card)
        diag_lay.setContentsMargins(18, 16, 18, 16)
        diag_lay.setSpacing(8)
        lbl_d = QLabel("Hardware Capability & Diagnostic Summary")
        lbl_d.setObjectName("SectionTitle")
        self.diag_summary = QLabel(
            "Run Device Inspection or open Diagnostics to verify live physical button events."
        )
        self.diag_summary.setWordWrap(True)
        self.limitation_note = QLabel(
            "Engineering Note: Standard Bluetooth Classic headphones (such as pTron BT) expose A2DP, AVRCP, HFP, "
            "and optionally SPP — NOT raw Bluetooth HID or motion/IMU sensors. HeadMouse implements a Windows "
            "software Mouse Mode using verified AVRCP media/volume events for clicks and scrolling. Continuous cursor "
            "movement requires separate sensor/camera input (see docs)."
        )
        self.limitation_note.setWordWrap(True)
        self.limitation_note.setObjectName("MutedLabel")

        diag_actions = QHBoxLayout()
        self.btn_run_diag = QPushButton("Run Hardware Inspection")
        self.btn_run_diag.setObjectName("PrimaryButton")
        diag_actions.addWidget(self.btn_run_diag)
        diag_actions.addStretch()

        diag_lay.addWidget(lbl_d)
        diag_lay.addWidget(self.diag_summary)
        diag_lay.addWidget(self.limitation_note)
        diag_lay.addLayout(diag_actions)
        layout.addWidget(diag_card)
        layout.addStretch()

    def _wire_signals(self) -> None:
        self._bridge.connection_changed.connect(self._on_conn_changed)
        self._bridge.mode_changed.connect(self._on_mode_changed)
        self._bridge.reconnect_completed.connect(self._on_reconnect_done)

        self.btn_refresh.clicked.connect(self._on_refresh_clicked)
        self.btn_reconnect.clicked.connect(self._on_reconnect_clicked)
        self.btn_disconnect.clicked.connect(self._on_disconnect_clicked)
        self.btn_toggle_mode.clicked.connect(lambda: self._controller.toggle_mode())
        self.btn_release_held.clicked.connect(self._on_release_held)
        self.btn_run_diag.clicked.connect(self._on_run_diag)

    def refresh_view(self) -> None:
        bt = self._controller.bt_manager
        self._on_conn_changed(bt.state, bt.target_device, bt.last_diagnostic)
        self._on_mode_changed("", self._controller.mode_manager.current_mode)
        sc = self._controller.config.settings.get("toggle_shortcut", "Ctrl+Alt+M")
        self.shortcut_hint.setText(f"Global Toggle Shortcut: {sc} (Software Mode)")

    def _on_refresh_clicked(self) -> None:
        self.btn_refresh.setEnabled(False)
        self.conn_diag_label.setText("Refreshing Bluetooth state...")
        import threading

        def _work() -> None:
            state, dev, msg = self._controller.bt_manager.refresh_status(issue_inquiry=False)
            self._bridge.connection_changed.emit(state, dev, msg)

        threading.Thread(target=_work, daemon=True).start()

    def _on_reconnect_clicked(self) -> None:
        self.btn_reconnect.setEnabled(False)
        self.conn_diag_label.setText("Attempting reconnect...")
        self._controller.bt_manager.reconnect_async(
            lambda ok, msg: self._bridge.reconnect_completed.emit(ok, msg)
        )

    def _on_disconnect_clicked(self) -> None:
        import threading

        self.btn_disconnect.setEnabled(False)

        def _work() -> None:
            ok, msg = self._controller.bt_manager.disconnect()
            self._bridge.reconnect_completed.emit(ok, msg)

        threading.Thread(target=_work, daemon=True).start()

    def _on_reconnect_done(self, ok: bool, msg: str) -> None:
        self.btn_reconnect.setEnabled(True)
        self.btn_disconnect.setEnabled(True)
        bt = self._controller.bt_manager
        self._on_conn_changed(bt.state, bt.target_device, msg or bt.last_diagnostic)

    def _on_conn_changed(
        self, state: ConnectionState, dev: BluetoothDeviceInfo | None, msg: str
    ) -> None:
        self.btn_refresh.setEnabled(True)
        color_map = {
            ConnectionState.CONNECTED: "#10B981",
            ConnectionState.DISCONNECTED: "#F59E0B",
            ConnectionState.ADAPTER_UNAVAILABLE: "#EF4444",
            ConnectionState.PERMISSION_DENIED: "#EF4444",
            ConnectionState.CONNECTING: "#38BDF8",
            ConnectionState.ERROR: "#EF4444",
        }
        color = color_map.get(state, "#94A3B8")
        self.conn_badge.setText(state.value.replace("_", " ").upper())
        self.conn_badge.setStyleSheet(f"font-size: 16px; font-weight: 700; color: {color};")

        if dev:
            vid = f"0x{dev.vendor_id:04X}" if dev.vendor_id is not None else "--"
            pid = f"0x{dev.product_id:04X}" if dev.product_id is not None else "--"
            self.device_label.setText(f"Device: {dev.name}")
            self.device_meta_label.setText(
                f"MAC: {dev.address}  |  VID/PID: {vid}/{pid}  |  "
                f"Spec: {dev.bluetooth_spec_version or 'Unknown'}  |  SPP: {dev.spp_com_port or 'None'}"
            )
            svc_list = ", ".join(s.short_uuid for s in dev.services) or "None"
            self.diag_summary.setText(
                f"Detected SDP Services: {svc_list}. "
                f"HID Profile: {'Yes' if '1124' in svc_list else 'No (AVRCP/HFP/A2DP/SPP only)'}."
            )
        else:
            self.device_label.setText("Device: Not detected")
            self.device_meta_label.setText("MAC: --  |  VID/PID: --  |  Spec: --")

        self.conn_diag_label.setText(msg or "")

    def _on_mode_changed(self, _old: str, new_mode: str) -> None:
        is_mouse = new_mode == OperatingMode.MOUSE.value
        if is_mouse:
            self.mode_badge.setText("MOUSE MODE (ACTIVE)")
            self.mode_badge.setStyleSheet(
                "font-size: 18px; font-weight: 700; color: #10B981;"
            )
            self.mode_desc.setText(
                "Headphone media/volume events are intercepted and routed to Windows mouse actions. "
                "Bluetooth audio playback remains active."
            )
            self.btn_toggle_mode.setText("Restore Headphone Mode")
            self.btn_toggle_mode.setObjectName("PrimaryButton")
        else:
            self.mode_badge.setText("HEADPHONE MODE")
            self.mode_badge.setStyleSheet(
                "font-size: 18px; font-weight: 700; color: #38BDF8;"
            )
            self.mode_desc.setText(
                "Normal headphone media-control and volume behavior preserved."
            )
            self.btn_toggle_mode.setText("Switch to Mouse Mode")
            self.btn_toggle_mode.setObjectName("SuccessButton")
        self.btn_toggle_mode.style().unpolish(self.btn_toggle_mode)
        self.btn_toggle_mode.style().polish(self.btn_toggle_mode)

    def _on_release_held(self) -> None:
        released = self._controller.mouse_controller.release_all_buttons()
        if released:
            self.diag_summary.setText(f"Released held mouse buttons: {', '.join(released)}")
        else:
            self.diag_summary.setText("No mouse buttons were currently held down.")

    def _on_run_diag(self) -> None:
        import threading

        self.btn_run_diag.setEnabled(False)
        self.diag_summary.setText("Inspecting Windows Bluetooth, Audio, and Raw Input interfaces...")

        def _work() -> None:
            report = self._controller.run_diagnostic_inspection()
            self._bridge.report_ready.emit(report)

        self._bridge.report_ready.connect(self._on_report_ready_once)
        threading.Thread(target=_work, daemon=True).start()

    def _on_report_ready_once(self, report) -> None:
        try:
            self._bridge.report_ready.disconnect(self._on_report_ready_once)
        except Exception:
            pass
        self.btn_run_diag.setEnabled(True)
        svc_count = len(report.target_device.services) if report.target_device else 0
        self.diag_summary.setText(
            f"Inspection Complete ({report.generated_at}): "
            f"{svc_count} SDP services, {len(report.audio_endpoints)} audio endpoints, "
            f"{len(report.raw_input_devices)} Raw Input devices, "
            f"Bluetooth HID Match={report.hid_matches_target_device}, "
            f"Motion Sensor={report.motion_sensor_available}."
        )
