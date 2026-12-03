"""Main application window with sidebar navigation and system tray support."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QCloseEvent, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QPushButton,
    QStackedWidget,
    QStatusBar,
    QStyle,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from app import __app_name__, __version__
from app.application import HeadMouseController
from app.models import ConnectionState, OperatingMode
from ui.bridge import ControllerBridge
from ui.dashboard import DashboardPage
from ui.device_page import DevicePage
from ui.diagnostic_page import DiagnosticPage
from ui.mapping_page import MappingPage
from ui.mode_page import ModePage
from ui.settings_page import SettingsPage


class MainWindow(QMainWindow):
    """Primary desktop window hosting all 6 HeadMouse pages."""

    def __init__(self, controller: HeadMouseController) -> None:
        super().__init__()
        self._controller = controller
        self._bridge = ControllerBridge(controller)
        self._force_quit = False

        self.setWindowTitle(f"{__app_name__} v{__version__}")
        self.resize(1120, 740)
        self.setMinimumSize(920, 620)

        self._nav_buttons: list[QPushButton] = []
        self._build_ui()
        self._build_tray()
        self._wire_signals()
        self.page_device._run_inspect()

    def _build_ui(self) -> None:
        central = QWidget()
        root_lay = QHBoxLayout(central)
        root_lay.setContentsMargins(0, 0, 0, 0)
        root_lay.setSpacing(0)

        # Sidebar
        sidebar = QWidget()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(220)
        side_lay = QVBoxLayout(sidebar)
        side_lay.setContentsMargins(16, 20, 16, 16)
        side_lay.setSpacing(6)

        brand = QLabel(__app_name__)
        brand.setObjectName("BrandTitle")
        sub = QLabel(f"Bluetooth Headphone Mouse\nv{__version__}")
        sub.setObjectName("BrandSub")
        side_lay.addWidget(brand)
        side_lay.addWidget(sub)
        side_lay.addSpacing(16)

        self.stack = QStackedWidget()
        self.page_dashboard = DashboardPage(self._bridge)
        self.page_device = DevicePage(self._bridge)
        self.page_mapping = MappingPage(self._bridge)
        self.page_mode = ModePage(self._bridge)
        self.page_diagnostic = DiagnosticPage(self._bridge)
        self.page_settings = SettingsPage(self._bridge)

        pages = [
            ("Dashboard", self.page_dashboard),
            ("Device & Interfaces", self.page_device),
            ("Button Mapping", self.page_mapping),
            ("Operating Modes", self.page_mode),
            ("Diagnostics", self.page_diagnostic),
            ("Settings", self.page_settings),
        ]

        for idx, (label, page) in enumerate(pages):
            self.stack.addWidget(page)
            btn = QPushButton(label)
            btn.setObjectName("NavButton")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, i=idx: self._select_page(i))
            side_lay.addWidget(btn)
            self._nav_buttons.append(btn)

        side_lay.addStretch()

        self.sidebar_mode_pill = QLabel("Mode: Headphone")
        self.sidebar_mode_pill.setAlignment(Qt.AlignCenter)
        self.sidebar_mode_pill.setStyleSheet(
            "background-color: #1E293B; border: 1px solid #334155; border-radius: 6px; padding: 8px; font-weight: 600;"
        )
        side_lay.addWidget(self.sidebar_mode_pill)

        root_lay.addWidget(sidebar)
        root_lay.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        status = QStatusBar()
        self.setStatusBar(status)
        status.showMessage("Ready — Headphone Mode active")
        self._select_page(0)

    def _build_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = None
            return
        icon = self.style().standardIcon(QStyle.SP_MediaVolume)
        self.setWindowIcon(icon)
        self.tray = QSystemTrayIcon(icon, self)
        menu = QMenu()
        act_show = QAction("Open HeadMouse", self)
        act_toggle = QAction("Toggle Headphone / Mouse Mode", self)
        act_release = QAction("Release Held Mouse Clicks", self)
        act_quit = QAction("Exit HeadMouse", self)

        act_show.triggered.connect(self._restore_from_tray)
        act_toggle.triggered.connect(lambda: self._controller.toggle_mode())
        act_release.triggered.connect(
            lambda: self._controller.mouse_controller.release_all_buttons()
        )
        act_quit.triggered.connect(self._quit_completely)

        menu.addAction(act_show)
        menu.addAction(act_toggle)
        menu.addAction(act_release)
        menu.addSeparator()
        menu.addAction(act_quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda reason: self._restore_from_tray()
            if reason == QSystemTrayIcon.DoubleClick
            else None
        )
        self.tray.show()

    def _wire_signals(self) -> None:
        self._bridge.mode_changed.connect(self._on_mode_changed)
        self._bridge.connection_changed.connect(self._on_conn_changed)

    def _select_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        for i, btn in enumerate(self._nav_buttons):
            btn.setProperty("active", "true" if i == index else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _on_mode_changed(self, _old: str, new_mode: str) -> None:
        if new_mode == OperatingMode.MOUSE.value:
            self.sidebar_mode_pill.setText("Mode: MOUSE ACTIVE")
            self.sidebar_mode_pill.setStyleSheet(
                "background-color: #064E3B; color: #A7F3D0; border: 1px solid #10B981; border-radius: 6px; padding: 8px; font-weight: 700;"
            )
            self.statusBar().showMessage("Mouse Mode active — verified headphone events routed to mouse.")
        else:
            self.sidebar_mode_pill.setText("Mode: Headphone")
            self.sidebar_mode_pill.setStyleSheet(
                "background-color: #1E293B; color: #7DD3FC; border: 1px solid #334155; border-radius: 6px; padding: 8px; font-weight: 600;"
            )
            self.statusBar().showMessage("Headphone Mode active — normal playback & volume preserved.")

    def _on_conn_changed(self, state: ConnectionState, dev, msg: str) -> None:
        name = dev.name if dev else "No device"
        self.statusBar().showMessage(f"Bluetooth: {state.value} ({name}) — {msg}")

    def _restore_from_tray(self) -> None:
        self.showNormal()
        self.activateWindow()

    def _quit_completely(self) -> None:
        self._force_quit = True
        self._controller.shutdown()
        if self.tray:
            self.tray.hide()
        QApplication.quit()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.tray and self.tray.isVisible() and not self._force_quit:
            self._controller.shutdown()
        else:
            self._controller.shutdown()
        if self.tray:
            self.tray.hide()
        event.accept()
