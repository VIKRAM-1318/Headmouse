"""Operating Mode switching and safety management page."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.models import OperatingMode
from ui.bridge import ControllerBridge


class ModePage(QWidget):
    """Displays Headphone Mode, Mouse Mode, and software-mode architecture details."""

    def __init__(self, bridge: ControllerBridge, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._bridge = bridge
        self._controller = bridge.controller
        self._build_ui()
        self._bridge.mode_changed.connect(self._on_mode_changed)
        self._on_mode_changed("", self._controller.mode_manager.current_mode)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)

        title = QLabel("Operating Modes")
        title.setObjectName("PageTitle")
        layout.addWidget(title)

        self.current_label = QLabel("Current Mode: Headphone Mode")
        self.current_label.setStyleSheet("font-size: 18px; font-weight: 700; color: #38BDF8;")
        layout.addWidget(self.current_label)

        cards_row = QHBoxLayout()
        cards_row.setSpacing(16)

        # Headphone Mode Card
        hp_card = QFrame()
        hp_card.setObjectName("Card")
        hp_lay = QVBoxLayout(hp_card)
        hp_lay.setContentsMargins(18, 16, 18, 16)
        hp_title = QLabel("Headphone Mode")
        hp_title.setObjectName("SectionTitle")
        hp_desc = QLabel(
            "• Preserves normal Bluetooth media controls (Play/Pause, Next, Previous).\n"
            "• Does not suppress media keys or interfere with volume.\n"
            "• Automatically engaged on app startup and upon headphone disconnect."
        )
        hp_desc.setWordWrap(True)
        self.btn_headphone = QPushButton("Activate Headphone Mode")
        self.btn_headphone.setObjectName("PrimaryButton")
        self.btn_headphone.clicked.connect(
            lambda: self._controller.set_mode(OperatingMode.HEADPHONE)
        )
        hp_lay.addWidget(hp_title)
        hp_lay.addWidget(hp_desc)
        hp_lay.addStretch()
        hp_lay.addWidget(self.btn_headphone)

        # Mouse Mode Card
        ms_card = QFrame()
        ms_card.setObjectName("Card")
        ms_lay = QVBoxLayout(ms_card)
        ms_lay.setContentsMargins(18, 16, 18, 16)
        ms_title = QLabel("Mouse Mode (Windows Software Mode)")
        ms_title.setObjectName("SectionTitle")
        ms_desc = QLabel(
            "• Intercepts verified AVRCP media/volume events and maps them to Windows SendInput mouse actions.\n"
            "• Suppresses default media playback pauses while Mouse Mode is active.\n"
            "• Releases all held mouse clicks automatically when leaving Mouse Mode or disconnecting."
        )
        ms_desc.setWordWrap(True)
        self.btn_mouse = QPushButton("Activate Mouse Mode")
        self.btn_mouse.setObjectName("SuccessButton")
        self.btn_mouse.clicked.connect(
            lambda: self._controller.set_mode(OperatingMode.MOUSE)
        )
        ms_lay.addWidget(ms_title)
        ms_lay.addWidget(ms_desc)
        ms_lay.addStretch()
        ms_lay.addWidget(self.btn_mouse)

        cards_row.addWidget(hp_card)
        cards_row.addWidget(ms_card)
        layout.addLayout(cards_row)

        # Transparency & Safety Card
        info_card = QFrame()
        info_card.setObjectName("Card")
        info_lay = QVBoxLayout(info_card)
        info_lay.setContentsMargins(18, 16, 18, 16)
        info_title = QLabel("Engineering Note: Software Mode vs. Firmware Mode")
        info_title.setObjectName("SectionTitle")
        info_text = QLabel(
            "pTron Studio Classic (pTron BT, VID 0x0642 / PID 0x0220) does not expose a documented "
            "firmware-level Mouse Mode protocol. HeadMouse implements Mouse Mode cleanly at the Windows "
            "software layer without modifying or risking headphone firmware."
        )
        info_text.setWordWrap(True)
        info_text.setObjectName("MutedLabel")

        self.btn_panic_release = QPushButton("Emergency: Release All Held Mouse Buttons")
        self.btn_panic_release.setObjectName("DangerButton")
        self.btn_panic_release.clicked.connect(
            lambda: self._controller.mouse_controller.release_all_buttons()
        )
        info_lay.addWidget(info_title)
        info_lay.addWidget(info_text)
        info_lay.addWidget(self.btn_panic_release)
        layout.addWidget(info_card)
        layout.addStretch()

    def _on_mode_changed(self, _old: str, new_mode: str) -> None:
        is_mouse = new_mode == OperatingMode.MOUSE.value
        if is_mouse:
            self.current_label.setText("Current Mode: Mouse Mode (Active)")
            self.current_label.setStyleSheet("font-size: 18px; font-weight: 700; color: #10B981;")
        else:
            self.current_label.setText("Current Mode: Headphone Mode (Normal)")
            self.current_label.setStyleSheet("font-size: 18px; font-weight: 700; color: #38BDF8;")
        self.btn_headphone.setEnabled(is_mouse)
        self.btn_mouse.setEnabled(not is_mouse)
