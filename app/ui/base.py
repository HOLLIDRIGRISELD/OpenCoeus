"""Shared page base class with task helpers."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QThreadPool, Signal, Slot
from PySide6.QtWidgets import QWidget

from app.services.context import AppContext
from app.ui.workers import Task, TaskFunction


class _TaskRelay(QObject):
    """Receive a task's signals with the page as the owning Qt context.

    Connecting a bare closure would leave Qt holding a callable that can outlive
    the page. A relay parented to the page is destroyed with it, so Qt removes
    the connections automatically.
    """

    def __init__(
        self,
        parent: QObject,
        on_finished: Callable[[Any], None],
        on_failed: Callable[[str], None],
        on_cancelled: Callable[[], None],
        on_progress: Callable[[Any], None] | None,
    ) -> None:
        super().__init__(parent)
        self._on_finished = on_finished
        self._on_failed = on_failed
        self._on_cancelled = on_cancelled
        self._on_progress = on_progress

    @Slot(object)
    def finished(self, result: object) -> None:
        self._on_finished(result)

    @Slot(str)
    def failed(self, error: str) -> None:
        self._on_failed(error)

    @Slot()
    def cancelled(self) -> None:
        self._on_cancelled()

    @Slot(object)
    def progress(self, event: object) -> None:
        if self._on_progress is not None:
            self._on_progress(event)


class BasePage(QWidget):
    """A page that owns a context and can run background tasks safely."""

    message = Signal(str)
    busy = Signal(bool, str)

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = context
        self._tasks: set[Task] = set()

    def refresh(self) -> None:
        """Reload data from the database. Subclasses override."""

    def has_running_tasks(self) -> bool:
        return bool(self._tasks)

    def cancel_tasks(self) -> None:
        for task in list(self._tasks):
            task.cancel()

    def run_task(
        self,
        fn: TaskFunction,
        *,
        label: str = "task",
        on_done: Callable[[Any], None] | None = None,
        on_failed: Callable[[str], None] | None = None,
        on_cancelled: Callable[[], None] | None = None,
        on_progress: Callable[[Any], None] | None = None,
    ) -> Task:
        task = Task(fn, label=label)
        self._tasks.add(task)
        self.busy.emit(True, label)

        def _busy_off() -> None:
            self.busy.emit(bool(self._tasks), label)

        def finish(result: object) -> None:
            self._tasks.discard(task)
            relay.deleteLater()
            _busy_off()
            if on_done is not None:
                on_done(result)
            else:
                self.message.emit(f"{label} finished.")

        def fail(error: str) -> None:
            self._tasks.discard(task)
            relay.deleteLater()
            _busy_off()
            if on_failed is not None:
                on_failed(error)
            else:
                self.message.emit(f"{label} failed: {error}")

        def cancel() -> None:
            self._tasks.discard(task)
            relay.deleteLater()
            _busy_off()
            if on_cancelled is not None:
                on_cancelled()
            else:
                self.message.emit(f"{label} cancelled.")

        relay = _TaskRelay(self, finish, fail, cancel, on_progress)
        task.signals.finished.connect(relay.finished)
        task.signals.failed.connect(relay.failed)
        task.signals.cancelled.connect(relay.cancelled)
        if on_progress is not None:
            task.signals.progress.connect(relay.progress)
        # Keep the Python wrapper alive even if a callback drops the task.
        task._relay = relay  # type: ignore[attr-defined]
        QThreadPool.globalInstance().start(task)
        return task


__all__ = ["BasePage"]
