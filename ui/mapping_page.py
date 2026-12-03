"""Configurable Button-to-Mouse Mapping Editor Page."""

from __future__ import annotations

import uuid

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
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

from app.models import (
    ButtonMapping,
    CapabilityStatus,
    DiagnosticLogEntry,
    GestureType,
    MouseActionType,
    OperatingMode,
)
from mouse.mouse_actions import MOUSE_ACTION_LABELS
from ui.bridge import ControllerBridge

KNOWN_EVENTS = [
    "VK_MEDIA_PLAY_PAUSE",
    "VK_MEDIA_NEXT_TRACK",
    "VK_MEDIA_PREV_TRACK",
    "VK_MEDIA_STOP",
    "VK_VOLUME_UP",
    "VK_VOLUME_DOWN",
    "VK_VOLUME_MUTE",
    "AUDIO_VOLUME_UP",
    "AUDIO_VOLUME_DOWN",
    "SMTC_FAST_FORWARD",
    "SMTC_REWIND",
    "SMTC_RECORD",
    "RAWINPUT_CONSUMER_HID",
    "SPP_PACKET",
]


class MappingPage(QWidget):
    """Allows viewing, adding, editing, testing, saving, and restoring button mappings."""

    def __init__(self, bridge: ControllerBridge, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._bridge = bridge
        self._controller = bridge.controller
        self._capturing_next = False
        self._mappings: list[ButtonMapping] = []
        self._build_ui()
        self._wire_signals()
        self.reload_from_config()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)

        top = QHBoxLayout()
        title = QLabel("Button Mapping")
        title.setObjectName("PageTitle")
        top.addWidget(title)
        top.addStretch()

        top.addWidget(QLabel("Configure Mode:"))
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Mouse Mode", OperatingMode.MOUSE.value)
        self.mode_combo.addItem("Headphone Mode", OperatingMode.HEADPHONE.value)
        top.addWidget(self.mode_combo)
        layout.addLayout(top)

        self.conflict_banner = QLabel("")
        self.conflict_banner.setStyleSheet("color: #F59E0B; font-weight: 600;")
        self.conflict_banner.setWordWrap(True)
        layout.addWidget(self.conflict_banner)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            [
                "Physical Control",
                "Detected Event",
                "Gesture",
                "Mouse Action",
                "Availability",
                "Enabled",
            ]
        )
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setAlternatingRowColors(True)
        layout.addWidget(self.table)

        # Editor form card
        edit_card = QFrame()
        edit_card.setObjectName("Card")
        e_lay = QVBoxLayout(edit_card)
        e_lay.setContentsMargins(14, 12, 14, 12)
        e_lay.setSpacing(8)

        row1 = QHBoxLayout()
        row1.addWidget(QLabel("Physical Control:"))
        self.ed_control = QLineEdit()
        self.ed_control.setPlaceholderText("e.g., Multifunction Button")
        row1.addWidget(self.ed_control)

        row1.addWidget(QLabel("Detected Event:"))
        self.ed_event = QComboBox()
        self.ed_event.setEditable(True)
        self.ed_event.addItems(KNOWN_EVENTS)
        row1.addWidget(self.ed_event)

        self.btn_capture = QPushButton("Capture Next Press")
        row1.addWidget(self.btn_capture)
        e_lay.addLayout(row1)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Gesture:"))
        self.ed_gesture = QComboBox()
        for g in GestureType:
            self.ed_gesture.addItem(g.value, g.value)
        row2.addWidget(self.ed_gesture)

        row2.addWidget(QLabel("Mouse Action:"))
        self.ed_action = QComboBox()
        for a in MouseActionType:
            self.ed_action.addItem(MOUSE_ACTION_LABELS.get(a.value, a.value), a.value)
        idx_left = self.ed_action.findData(MouseActionType.LEFT_CLICK.value)
        if idx_left >= 0:
            self.ed_action.setCurrentIndex(idx_left)
        row2.addWidget(self.ed_action)

        row2.addWidget(QLabel("Shortcut / Steps:"))
        self.ed_param = QLineEdit()
        self.ed_param.setPlaceholderText("e.g., Ctrl+C or steps=3")
        row2.addWidget(self.ed_param)

        self.ed_enabled = QCheckBox("Enabled")
        self.ed_enabled.setChecked(True)
        row2.addWidget(self.ed_enabled)
        e_lay.addLayout(row2)

        btns = QHBoxLayout()
        self.btn_add_update = QPushButton("Add / Update Mapping")
        self.btn_add_update.setObjectName("PrimaryButton")
        self.btn_remove = QPushButton("Remove Selected")
        self.btn_test = QPushButton("Test Selected Action")
        self.btn_test.setObjectName("SuccessButton")
        self.btn_restore = QPushButton("Restore Defaults")
        self.btn_save = QPushButton("Save All Mappings")
        btns.addWidget(self.btn_add_update)
        btns.addWidget(self.btn_remove)
        btns.addWidget(self.btn_test)
        btns.addStretch()
        btns.addWidget(self.btn_restore)
        btns.addWidget(self.btn_save)
        e_lay.addLayout(btns)

        layout.addWidget(edit_card)

    def _wire_signals(self) -> None:
        self.mode_combo.currentIndexChanged.connect(self.reload_from_config)
        self.table.itemSelectionChanged.connect(self._on_row_selected)
        self.btn_add_update.clicked.connect(self._on_add_or_update)
        self.btn_remove.clicked.connect(self._on_remove)
        self.btn_test.clicked.connect(self._on_test)
        self.btn_restore.clicked.connect(self._on_restore)
        self.btn_save.clicked.connect(self._on_save)
        self.btn_capture.clicked.connect(self._on_capture_next)
        self._bridge.diagnostic_entry_added.connect(self._on_diag_event)

    def _selected_mode(self) -> str:
        return str(self.mode_combo.currentData() or OperatingMode.MOUSE.value)

    def reload_from_config(self) -> None:
        mode = self._selected_mode()
        self._mappings = self._controller.config.get_mappings(mode)
        self._refresh_table()

    def _refresh_table(self) -> None:
        self.table.setRowCount(len(self._mappings))
        for r, m in enumerate(self._mappings):
            self.table.setItem(r, 0, QTableWidgetItem(m.physical_control))
            self.table.setItem(r, 1, QTableWidgetItem(m.event_name))
            self.table.setItem(r, 2, QTableWidgetItem(m.gesture))
            self.table.setItem(r, 3, QTableWidgetItem(MOUSE_ACTION_LABELS.get(m.action, m.action)))
            self.table.setItem(r, 4, QTableWidgetItem(m.availability))
            en_item = QTableWidgetItem("Yes" if m.enabled else "No")
            en_item.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(r, 5, en_item)

        conflicts = self._controller.config.find_conflicts(self._selected_mode())
        self.conflict_banner.setText(" | ".join(conflicts) if conflicts else "")

    def _on_row_selected(self) -> None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self._mappings):
            return
        m = self._mappings[row]
        self.ed_control.setText(m.physical_control)
        self.ed_event.setCurrentText(m.event_name)
        idx_g = self.ed_gesture.findData(m.gesture)
        if idx_g >= 0:
            self.ed_gesture.setCurrentIndex(idx_g)
        idx_a = self.ed_action.findData(m.action)
        if idx_a >= 0:
            self.ed_action.setCurrentIndex(idx_a)
        if "shortcut" in m.action_params:
            self.ed_param.setText(str(m.action_params["shortcut"]))
        elif "steps" in m.action_params:
            self.ed_param.setText(str(m.action_params["steps"]))
        else:
            self.ed_param.clear()
        self.ed_enabled.setChecked(m.enabled)

    def _build_mapping_from_editor(self, existing_id: str | None = None) -> ButtonMapping:
        action = str(self.ed_action.currentData())
        param_txt = self.ed_param.text().strip()
        params = {}
        if action == MouseActionType.CUSTOM_SHORTCUT.value and param_txt:
            params["shortcut"] = param_txt
        elif action in (
            MouseActionType.SCROLL_UP.value,
            MouseActionType.SCROLL_DOWN.value,
            MouseActionType.SCROLL_LEFT.value,
            MouseActionType.SCROLL_RIGHT.value,
        ) and param_txt.isdigit():
            params["steps"] = int(param_txt)

        return ButtonMapping(
            id=existing_id or f"map_{uuid.uuid4().hex[:8]}",
            physical_control=self.ed_control.text().strip() or self.ed_event.currentText().strip(),
            event_name=self.ed_event.currentText().strip(),
            gesture=str(self.ed_gesture.currentData()),
            action=action,
            action_params=params,
            availability=CapabilityStatus.OBSERVED.value,
            enabled=self.ed_enabled.isChecked(),
        )

    def _on_add_or_update(self) -> None:
        ev_name = self.ed_event.currentText().strip()
        if not ev_name:
            QMessageBox.warning(self, "Validation", "Please select or enter an event name.")
            return
        gesture = str(self.ed_gesture.currentData())
        row = self.table.currentRow()
        if 0 <= row < len(self._mappings):
            existing = self._mappings[row]
            updated = self._build_mapping_from_editor(existing_id=existing.id)
            updated.availability = existing.availability
            self._mappings[row] = updated
        else:
            # Update matching (event_name, gesture) instead of creating duplicate
            matched_idx = next(
                (i for i, m in enumerate(self._mappings) if m.event_name == ev_name and m.gesture == gesture),
                None,
            )
            if matched_idx is not None:
                existing = self._mappings[matched_idx]
                updated = self._build_mapping_from_editor(existing_id=existing.id)
                updated.availability = existing.availability
                self._mappings[matched_idx] = updated
            else:
                self._mappings.append(self._build_mapping_from_editor())
        self._on_save()

    def _on_remove(self) -> None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self._mappings):
            return
        self._mappings.pop(row)
        self._on_save()

    def _on_test(self) -> None:
        row = self.table.currentRow()
        if 0 <= row < len(self._mappings):
            m = self._mappings[row]
        else:
            m = self._build_mapping_from_editor()
        ok, desc = self._controller.test_mapping_action(m)
        if not ok:
            QMessageBox.warning(self, "Test Failed", desc)

    def _on_save(self) -> None:
        conflicts = self._controller.save_mappings(self._selected_mode(), self._mappings)
        self._refresh_table()
        if conflicts:
            QMessageBox.warning(self, "Mapping Conflict", "\n".join(conflicts))

    def _on_restore(self) -> None:
        self._controller.restore_default_mappings()
        self.reload_from_config()

    def _on_capture_next(self) -> None:
        self._capturing_next = True
        self._controller.detector.set_smtc_active(True)
        self.btn_capture.setText("Press headphone button...")
        self.btn_capture.setEnabled(False)

    def _on_diag_event(self, entry: DiagnosticLogEntry) -> None:
        if not self._capturing_next:
            return
        if entry.source in (
            "WH_KEYBOARD_LL",
            "WinRT_SMTC",
            "ShellAppCommand",
            "CoreAudioVolume",
            "RawInputHID",
            "SPP_COM",
        ):
            self._capturing_next = False
            self._controller.detector.set_smtc_active(
                self._controller.mode_manager.is_mouse_mode
            )
            self.ed_event.setCurrentText(entry.event_name)
            for idx, m in enumerate(self._mappings):
                if m.event_name == entry.event_name:
                    self.table.selectRow(idx)
                    break
            self.btn_capture.setText("Capture Next Press")
            self.btn_capture.setEnabled(True)
