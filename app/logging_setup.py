"""Structured local logging setup for HeadMouse."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import sys
from typing import Callable


def get_app_root() -> Path:
    """Return the writable application root directory (supports PyInstaller frozen builds)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_bundle_root() -> Path:
    """Return the read-only bundled resource root (supports PyInstaller _MEIPASS)."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return get_app_root()


class CallbackLogHandler(logging.Handler):
    """Optional in-memory log forwarding handler for UI diagnostic consoles."""

    def __init__(self, callback: Callable[[logging.LogRecord], None]) -> None:
        super().__init__()
        self._callback = callback

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self._callback(record)
        except Exception:
            self.handleError(record)


def configure_logging(level_name: str = "INFO", log_dir: Path | None = None) -> Path:
    """Configure root structured logging writing locally to logs/headmouse.log."""
    target_dir = log_dir or (get_app_root() / "logs")
    target_dir.mkdir(parents=True, exist_ok=True)
    log_file = target_dir / "headmouse.log"

    level = getattr(logging, level_name.upper(), logging.INFO)
    root_logger = logging.getLogger("headmouse")
    root_logger.setLevel(level)

    # Avoid duplicating handlers if called multiple times.
    for existing in list(root_logger.handlers):
        root_logger.removeHandler(existing)
        try:
            existing.close()
        except Exception:
            pass

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = RotatingFileHandler(
        log_file, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    file_handler.setLevel(level)
    file_handler.setFormatter(formatter)
    root_logger.addHandler(file_handler)

    console_handler = logging.StreamHandler()
    console_handler.setLevel(level)
    console_handler.setFormatter(formatter)
    root_logger.addHandler(console_handler)

    return log_file
