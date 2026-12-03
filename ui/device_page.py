"""Device capability, Bluetooth scan, SDP services, Audio endpoints, and Raw Input page."""

from __future__ import annotations

import threading

from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.models import BluetoothDeviceInfo, DiagnosticReport
from ui.bridge import ControllerBridge


class DevicePage(QWidget):
    """Displays Bluetooth device details, supported interfaces, and capability report."""

    def __init__(self, bridge: ControllerBridge, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._bridge = bridge
        self._controller = bridge.controller
        self._build_ui()
        self._wire_signals()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(14)

        title = QLabel("Device & Interface Inspector")
        title.setObjectName("PageTitle")
        layout.addWidget(title)

        # Target configuration row
        target_card = QFrame()
        target_card.setObjectName("Card")
        t_lay = QHBoxLayout(target_card)
        t_lay.setContentsMargins(14, 12, 14, 12)
        t_lay.addWidget(QLabel("Target Name:"))
        self.input_name = QLineEdit(self._controller.config.target_device.get("name_hint", "pTron BT"))
        t_lay.addWidget(self.input_name)
        t_lay.addWidget(QLabel("MAC:"))
        self.input_mac = QLineEdit(self._controller.config.target_device.get("mac_address", ""))
        t_lay.addWidget(self.input_mac)

        self.btn_apply_target = QPushButton("Save Target")
        self.btn_scan = QPushButton("Scan Bluetooth")
        self.btn_scan.setObjectName("PrimaryButton")
        self.btn_inspect = QPushButton("Inspect Interfaces")
        self.btn_export = QPushButton("Export Report")
        t_lay.addWidget(self.btn_apply_target)
        t_lay.addWidget(self.btn_scan)
        t_lay.addWidget(self.btn_inspect)
        t_lay.addWidget(self.btn_export)
        layout.addWidget(target_card)

        self.summary_label = QLabel("Click 'Inspect Interfaces' to populate live hardware tables.")
        self.summary_label.setWordWrap(True)
        self.summary_label.setObjectName("MutedLabel")
        layout.addWidget(self.summary_label)

        # Tables: Bluetooth Services & Audio Endpoints
        layout.addWidget(QLabel("Detected Bluetooth SDP Services"))
        self.services_table = QTableWidget(0, 5)
        self.services_table.setHorizontalHeaderLabels(
            ["UUID", "Service Name", "Protocol", "RFCOMM Ch", "Version"]
        )
        self.services_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.services_table.setAlternatingRowColors(True)
        layout.addWidget(self.services_table)

        layout.addWidget(QLabel("Audio Endpoints & Raw Input Interface Check"))
        self.endpoints_table = QTableWidget(0, 4)
        self.endpoints_table.setHorizontalHeaderLabels(
            ["Direction", "Friendly Name", "Description", "State"]
        )
        self.endpoints_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.endpoints_table.setAlternatingRowColors(True)
        layout.addWidget(self.endpoints_table)

        layout.addWidget(QLabel("Unsupported Capabilities & Hardware Limitations"))
        self.limitations_label = QLabel("")
        self.limitations_label.setWordWrap(True)
        self.limitations_label.setObjectName("MutedLabel")
        layout.addWidget(self.limitations_label)

    def _wire_signals(self) -> None:
        self._bridge.scan_completed.connect(self._on_scan_done)
        self._bridge.report_ready.connect(self._populate_report)

        self.btn_apply_target.clicked.connect(self._save_target)
        self.btn_scan.clicked.connect(self._run_scan)
        self.btn_inspect.clicked.connect(self._run_inspect)
        self.btn_export.clicked.connect(self._export_report)

    def _save_target(self) -> None:
        self._controller.config.update_target_device(
            self.input_name.text(), self.input_mac.text()
        )
        self._controller.config.save()
        self._controller.apply_settings_to_runtime()
        self.summary_label.setText("Saved target headphone identifier.")

    def _run_scan(self) -> None:
        self.btn_scan.setEnabled(False)
        self.summary_label.setText("Scanning Windows Bluetooth Classic radio & devices...")

        def _work() -> None:
            devices, err = self._controller.bt_manager._scanner.scan_devices(
                issue_inquiry=True, include_unknown=True
            )
            self._bridge.scan_completed.emit(devices, err)

        threading.Thread(target=_work, daemon=True).start()

    def _on_scan_done(self, devices: list[BluetoothDeviceInfo], err: str) -> None:
        self.btn_scan.setEnabled(True)
        names = ", ".join(f"{d.name} ({d.address}, connected={d.connected})" for d in devices)
        self.summary_label.setText(
            f"Scan found {len(devices)} device(s): {names or 'None'}. {err}".strip()
        )
        self._run_inspect()

    def _run_inspect(self) -> None:
        self.btn_inspect.setEnabled(False)
        self.summary_label.setText("Running Windows Bluetooth, Audio, and Raw Input inspection...")

        def _work() -> None:
            report = self._controller.run_diagnostic_inspection()
            self._bridge.report_ready.emit(report)

        threading.Thread(target=_work, daemon=True).start()

    def _populate_report(self, report: DiagnosticReport) -> None:
        self.btn_inspect.setEnabled(True)
        dev = report.target_device
        if dev:
            vid = f"0x{dev.vendor_id:04X}" if dev.vendor_id is not None else "--"
            pid = f"0x{dev.product_id:04X}" if dev.product_id is not None else "--"
            self.summary_label.setText(
                f"Radio: {report.radio.name if report.radio else 'Unavailable'} | "
                f"Target: {dev.name} ({dev.address}) | Connected={dev.connected} | "
                f"VID/PID={vid}/{pid} | {dev.bluetooth_spec_version} | "
                f"HID Match={report.hid_matches_target_device} | Motion Sensor={report.motion_sensor_available}"
            )
            self.services_table.setRowCount(len(dev.services))
            for r, s in enumerate(dev.services):
                self.services_table.setItem(r, 0, QTableWidgetItem(f"0x{s.short_uuid}"))
                self.services_table.setItem(r, 1, QTableWidgetItem(s.name))
                self.services_table.setItem(r, 2, QTableWidgetItem(s.protocol or "-"))
                self.services_table.setItem(
                    r, 3, QTableWidgetItem(str(s.rfcomm_channel) if s.rfcomm_channel else "-")
                )
                self.services_table.setItem(r, 4, QTableWidgetItem(s.profile_version or "-"))
        else:
            self.summary_label.setText("No matching target headphone found.")
            self.services_table.setRowCount(0)

        self.endpoints_table.setRowCount(len(report.audio_endpoints))
        for r, ep in enumerate(report.audio_endpoints):
            self.endpoints_table.setItem(r, 0, QTableWidgetItem(ep.direction))
            self.endpoints_table.setItem(r, 1, QTableWidgetItem(ep.friendly_name))
            self.endpoints_table.setItem(r, 2, QTableWidgetItem(ep.device_desc))
            self.endpoints_table.setItem(r, 3, QTableWidgetItem(ep.state_label))

        lim_lines = [f"• {x}" for x in report.unsupported_capabilities + report.hardware_limitations]
        self.limitations_label.setText("\n".join(lim_lines))

    def _export_report(self) -> None:
        md_path, json_path = self._controller.export_diagnostic_report()
        QMessageBox.information(
            self,
            "Diagnostic Report Exported",
            f"Exported hardware capability report:\n\nMarkdown: {md_path}\nJSON: {json_path}",
        )
