"""Start the Latin Reader window."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from latin_reader_desktop.model_locator import application_support_dir

log = logging.getLogger(__name__)


def main() -> int:
    _setup_logging()
    try:
        from PySide6.QtWidgets import QApplication

        from latin_reader_desktop.window import MainWindow
    except ImportError as exc:
        log.exception("missing dependency")
        print(
            "Latin Reader could not start because a library is missing.\n"
            "Open Terminal, go to this project's folder, and run:\n"
            "  source .venv/bin/activate\n"
            "  pip install -r requirements.txt\n\n"
            f"Details: {exc}",
            file=sys.stderr,
        )
        return 1

    _ensure_support_dir()
    app = QApplication(sys.argv)
    app.setApplicationName("Latin Reader")
    app.setApplicationDisplayName("Latin Reader")
    app.setOrganizationName("LatinReader")
    window = MainWindow()
    window.show()
    return app.exec()


def _setup_logging() -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    log_dir = application_support_dir(Path.home())
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        handlers.insert(0, logging.FileHandler(log_dir / "LatinReader.log", encoding="utf-8"))
    except OSError:
        pass
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=handlers,
        force=True,
    )


def _ensure_support_dir() -> None:
    path = application_support_dir(Path.home())
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError:
        log.warning("could not create %s", path)
