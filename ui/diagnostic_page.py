"""Live Event Diagnostic Log and Guided Physical Button Verification Page."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.models import DiagnosticLogEntry
from ui.bridge import ControllerBridge


class DiagnosticPage(QWidget):
    """Displays real-time input/system diagnostics and guided button verification."""

    def __init__(self, bridge: ControllerBridge, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._bridge = bridge
        self._controller = bridge.controller
        self._probing = False
        self._build_ui()
        self._wire_signals()
        self._load_existing_logs()
        self._refresh_probe_table()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)

        top = QHBoxLayout()
        title = QLabel("Live Diagnostics & Hardware Verification")
        title.setObjectName("PageTitle")
        top.addWidget(title)
        top.addStretch()

        self.btn_clear = QPushButton("Clear Log")
        self.btn_export = QPushButton("Export Report")
        self.btn_export.setObjectName("PrimaryButton")
        top.addWidget(self.btn_clear)
        top.addWidget(self.btn_export)
        layout.addLayout(top)

        # Guided Physical Button Verification Bar
        probe_card = QFrame()
        probe_card.setObjectName("Card")
        p_lay = QHBoxLayout(probe_card)
        p_lay.setContentsMargins(14, 12, 14, 12)
        p_lay.addWidget(QLabel("Test Physical Button:"))
        self.probe_combo = QComboBox()
        for res in self._controller.event_monitor.get_probe_results():
            self.probe_combo.addItem(res.control_label)
        p_lay.addWidget(self.probe_combo)

        self.btn_probe_toggle = QPushButton("Start Button Capture")
        self.btn_probe_toggle.setObjectName("SuccessButton")
        self.btn_mark_unavail = QPushButton("Mark Unavailable")
        p_lay.addWidget(self.btn_probe_toggle)
        p_lay.addWidget(self.btn_mark_unavail)
        layout.addWidget(probe_card)

        self.probe_table = QTableWidget(0, 4)
        self.probe_table.setMaximumHeight(200)
        self.probe_table.setHorizontalHeaderLabels(
            ["Physical Control", "Observed Events", "Source", "Verification Status"]
        )
        self.probe_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.probe_table.setAlternatingRowColors(True)
        layout.addWidget(self.probe_table)

        layout.addWidget(QLabel("Live Event Log (Press headphone buttons to observe real Windows events)"))
        self.log_table = QTableWidget(0, 5)
        self.log_table.setHorizontalHeaderLabels(
            ["Timestamp", "Event Name", "Event Source", "Detection Result", "Details / Error"]
        )
        self.log_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.log_table.setAlternatingRowColors(True)
        layout.addWidget(self.log_table)

    def _wire_signals(self) -> None:
        self._bridge.diagnostic_entry_added.connect(self._append_log_row)
        self.btn_clear.clicked.connect(self._clear_log)
        self.btn_export.clicked.connect(self._export_report)
        self.btn_probe_toggle.clicked.connect(self._toggle_probe)
        self.btn_mark_unavail.clicked.connect(self._mark_unavailable)

    def _load_existing_logs(self) -> None:
        for entry in self._controller.event_monitor.get_entries():
            self._append_log_row(entry)

    def _append_log_row(self, entry: DiagnosticLogEntry) -> None:
        if self.log_table.rowCount() >= 300:
            self.log_table.removeRow(0)
        r = self.log_table.rowCount()
        self.log_table.insertRow(r)
        self.log_table.setItem(r, 0, QTableWidgetItem(entry.timestamp))
        self.log_table.setItem(r, 1, QTableWidgetItem(entry.event_name))
        self.log_table.setItem(r, 2, QTableWidgetItem(entry.source))
        self.log_table.setItem(r, 3, QTableWidgetItem(entry.detection_result))
        detail = entry.error_info if entry.error_info else entry.details
        self.log_table.setItem(r, 4, QTableWidgetItem(detail))
        self.log_table.scrollToBottom()
        if self._probing:
            self._refresh_probe_table()

    def _refresh_probe_table(self) -> None:
        results = self._controller.event_monitor.get_probe_results()
        self.probe_table.setRowCount(len(results))
        for r, res in enumerate(results):
            self.probe_table.setItem(r, 0, QTableWidgetItem(res.control_label))
            self.probe_table.setItem(
                r, 1, QTableWidgetItem(", ".join(res.observed_events) or "None observed")
            )
            self.probe_table.setItem(r, 2, QTableWidgetItem(", ".join(res.sources) or "-"))
            self.probe_table.setItem(r, 3, QTableWidgetItem(res.status))

    def _toggle_probe(self) -> None:
        if not self._probing:
            ctrl = self.probe_combo.currentText()
            self._controller.event_monitor.start_probe(ctrl)
            self._controller.detector.set_smtc_active(True)
            self._probing = True
            self.btn_probe_toggle.setText("Stop Capture")
            self.btn_probe_toggle.setObjectName("DangerButton")
        else:
            self._controller.event_monitor.stop_probe(mark_unavailable_if_empty=True)
            self._controller.detector.set_smtc_active(
                self._controller.mode_manager.is_mouse_mode
            )
            self._probing = False
            self.btn_probe_toggle.setText("Start Button Capture")
            self.btn_probe_toggle.setObjectName("SuccessButton")
            self._refresh_probe_table()
        self.btn_probe_toggle.style().unpolish(self.btn_probe_toggle)
        self.btn_probe_toggle.style().polish(self.btn_probe_toggle)

    def _mark_unavailable(self) -> None:
        ctrl = self.probe_combo.currentText()
        self._controller.event_monitor.start_probe(ctrl)
        self._controller.event_monitor.stop_probe(
            mark_unavailable_if_empty=True,
            notes="Marked unavailable during manual hardware test",
        )
        self._probing = False
        self._refresh_probe_table()

    def _clear_log(self) -> None:
        self._controller.event_monitor.clear()
        self.log_table.setRowCount(0)

    def _export_report(self) -> None:
        md_path, json_path = self._controller.export_diagnostic_report()
        QMessageBox.information(
            self,
            "Report Exported",
            f"Saved hardware diagnostic report:\n\n{md_path}\n{json_path}",
        )
