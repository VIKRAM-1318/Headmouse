"""Thread-safe Qt signal bridge connecting HeadMouseController to PySide6 widgets."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from app.application import HeadMouseController
from app.models import (
    BluetoothDeviceInfo,
    ConnectionState,
    DiagnosticLogEntry,
    DiagnosticReport,
)


class ControllerBridge(QObject):
    """Forwards background controller callbacks safely onto the Qt UI thread."""

    connection_changed = Signal(object, object, str)
    mode_changed = Signal(str, str)
    diagnostic_entry_added = Signal(object)
    scan_completed = Signal(object, str)
    reconnect_completed = Signal(bool, str)
    report_ready = Signal(object)

    def __init__(self, controller: HeadMouseController) -> None:
        super().__init__()
        self.controller = controller
        controller.on_connection_changed = self._on_conn
        controller.on_mode_changed = self._on_mode
        controller.on_diagnostic_entry = self._on_diag

    def _on_conn(
        self, state: ConnectionState, dev: BluetoothDeviceInfo | None, msg: str
    ) -> None:
        self.connection_changed.emit(state, dev, msg)

    def _on_mode(self, old_mode: str, new_mode: str) -> None:
        self.mode_changed.emit(old_mode, new_mode)

    def _on_diag(self, entry: DiagnosticLogEntry) -> None:
        self.diagnostic_entry_added.emit(entry)
