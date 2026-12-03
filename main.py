"""HeadMouse desktop application entry point."""

from __future__ import annotations

import argparse
import sys

from PySide6.QtWidgets import QApplication

from app.application import HeadMouseController
from ui.main_window import MainWindow
from ui.styles import APP_STYLESHEET


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="HeadMouse Windows Desktop Application")
    parser.add_argument(
        "--smoke-test",
        action="store_true",
        help="Instantiate GUI and controller cleanly then exit (for automated smoke verification).",
    )
    args, qt_args = parser.parse_known_args(argv)

    app = QApplication([sys.argv[0], *qt_args])
    app.setApplicationName("HeadMouse")
    app.setStyleSheet(APP_STYLESHEET)

    controller = HeadMouseController(enable_system_hooks=not args.smoke_test)
    window = MainWindow(controller)

    if args.smoke_test:
        controller.shutdown()
        window.close()
        return 0

    controller.start()
    if controller.config.settings.get("start_minimized", False) and window.tray:
        window.hide()
    else:
        window.show()

    exit_code = app.exec()
    controller.shutdown()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
