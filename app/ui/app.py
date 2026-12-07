"""Desktop entry point.

Launch with ``python main.py`` or the installed ``opencoeus-gui`` command.
The application creates its SQLite database on first use and never requires a
network connection.
"""

from __future__ import annotations

import sys

from PySide6.QtCore import Qt, QThreadPool
from PySide6.QtWidgets import QApplication, QMessageBox

from app.core.config import AppConfig
from app.core.constants import APP_NAME, APP_VERSION
from app.core.exceptions import OpenCoeusError, OperationConflictError
from app.core.logging_config import get_logger
from app.core.process_lock import APP_LOCK_NAME, ProcessLock
from app.services.context import AppContext
from app.ui.main_window import MainWindow
from app.ui.theme import STYLESHEET
from app.ui.widgets import configure_ui_state

logger = get_logger(__name__)


def run(argv: list[str] | None = None) -> int:
    """Start the Qt application and return its exit code."""

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setOrganizationName(APP_NAME)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLESHEET)

    try:
        config = AppConfig.load()
    except OpenCoeusError as exc:
        QMessageBox.critical(None, f"{APP_NAME} could not start", exc.user_message)
        return 1
    except Exception as exc:
        QMessageBox.critical(None, f"{APP_NAME} could not start", str(exc))
        return 1

    configure_ui_state(config.data_dir / "ui_state.ini")
    try:
        # Held for the GUI's lifetime so a CLI restore cannot swap the database
        # under an open session; backup and organisation keep their own locks.
        with ProcessLock(config.data_dir / APP_LOCK_NAME).locked():
            return _run_locked(app, config)
    except OperationConflictError as exc:
        QMessageBox.critical(None, f"{APP_NAME} is already running", exc.user_message)
        return 1
    except OpenCoeusError as exc:
        QMessageBox.critical(None, f"{APP_NAME} could not start", exc.user_message)
        return 1
    except Exception as exc:
        QMessageBox.critical(None, f"{APP_NAME} could not start", str(exc))
        return 1


def _run_locked(app: QApplication, config: AppConfig) -> int:
    context = AppContext(config, purge=False)
    window = MainWindow(context)
    window.show()
    try:
        return app.exec()
    finally:
        # Never let a stuck background task block the process from exiting.
        if not QThreadPool.globalInstance().waitForDone(10_000):
            logger.warning("Background tasks did not finish before shutdown")
        context.close()


__all__ = ["run"]
