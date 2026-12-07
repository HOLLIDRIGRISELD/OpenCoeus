"""Dashboard: aggregate health and recent activity."""

from __future__ import annotations

import html
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QResizeEvent, QShowEvent
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
)

from app.ui.base import BasePage
from app.ui.theme import ACCENT, FAINT, GREEN, RED
from app.ui.widgets import (
    Badge,
    Card,
    FlowLayout,
    StatCard,
    add_actions,
    format_datetime,
    format_size,
    make_table,
    muted_label,
    scrollable_page,
    set_cell,
)


class DashboardPage(BasePage):
    navigate = Signal(str)

    def __init__(self, context) -> None:  # type: ignore[no-untyped-def]
        super().__init__(context)
        self._capability_probe_active = False
        self._onboarding_target = "scanner"
        self._build()
        self.refresh()

    def _build(self) -> None:
        layout = scrollable_page(self)

        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh)
        top = add_actions(layout, refresh)
        top.insertWidget(
            0,
            muted_label("A local, private view of everything OpenCoeus has indexed."),
            1,
        )

        self.stats_grid = QGridLayout()
        self.stats_grid.setSpacing(12)
        self.cards: dict[str, StatCard] = {}
        self._stat_cards: list[StatCard] = []
        self._stat_columns: int | None = None
        specs = [
            ("total", "Files indexed", ""),
            ("analysed", "Analysed", ""),
            ("review", "Pending review", ""),
            ("organised", "Organised", ""),
            ("duplicates", "Duplicate sets", ""),
            ("failed", "Failed", ""),
        ]
        for key, caption, hint in specs:
            card = StatCard(caption, "0", hint)
            self.cards[key] = card
            self._stat_cards.append(card)
        layout.addLayout(self.stats_grid)

        self.onboarding_card = Card(
            "Getting started",
            subtitle="Four steps from scan to organised library.",
        )
        self.onboarding_steps = QLabel("")
        self.onboarding_steps.setWordWrap(True)
        self.onboarding_steps.setTextFormat(Qt.TextFormat.RichText)
        self.onboarding_steps.setAccessibleName("Getting started checklist")
        self.onboarding_card.add(self.onboarding_steps)
        onboarding_actions = FlowLayout()
        self.onboarding_button = QPushButton("Open Scan & Analyse")
        self.onboarding_button.setProperty("primary", True)
        self.onboarding_button.clicked.connect(
            lambda: self.navigate.emit(self._onboarding_target)
        )
        self.hide_onboarding_button = QPushButton("Hide")
        self.hide_onboarding_button.setProperty("flat", True)
        self.hide_onboarding_button.clicked.connect(self._toggle_onboarding)
        onboarding_actions.addWidget(self.onboarding_button)
        onboarding_actions.addWidget(self.hide_onboarding_button)
        self.onboarding_card.add_layout(onboarding_actions)
        layout.addWidget(self.onboarding_card)

        columns = QHBoxLayout()
        columns.setSpacing(14)

        categories_card = Card("Categories", subtitle="files by top-level category")
        self.category_table = make_table(
            ["Category", "Files", "Share"],
            stretch=0,
            sortable=True,
            state_key="dashboard.categories",
            default_sort=(1, Qt.SortOrder.DescendingOrder),
        )
        categories_card.add(self.category_table)
        columns.addWidget(categories_card, 2)

        activity_card = Card("Recent operations", subtitle="newest first")
        self.operation_table = make_table(
            ["#", "File", "Type", "Status", "When"],
            stretch=1,
            sortable=True,
            state_key="dashboard.operations",
            default_sort=(4, Qt.SortOrder.DescendingOrder),
        )
        activity_card.add(self.operation_table)
        columns.addWidget(activity_card, 3)
        layout.addLayout(columns, 1)

        self.capability_badge = Badge("ready", "completed")
        capability_card = Card(
            "Local capabilities",
            subtitle="required for context-aware naming and organisation",
            trailing=self.capability_badge,
        )
        self.capability_label = QLabel("")
        self.capability_label.setProperty("role", "surface")
        self.capability_label.setWordWrap(True)
        self.capability_label.setTextFormat(Qt.TextFormat.RichText)
        capability_card.add(self.capability_label)
        layout.addWidget(capability_card)

        self.next_step_label = QLabel("")
        self.next_step_label.setProperty("role", "surface")
        self.next_step_label.setWordWrap(True)
        self.next_step_label.setAccessibleName("Suggested next step")
        layout.addWidget(self.next_step_label)

        self.empty_hint = QLabel(
            "Each session starts empty. On the Scanner page, choose a folder, scan it, "
            "then analyse the files."
        )
        self._empty_hint_text = self.empty_hint.text()
        self.empty_hint.setProperty("role", "surface")
        self.empty_hint.setWordWrap(True)
        layout.addWidget(self.empty_hint)

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt naming
        super().showEvent(event)
        self._relayout_stats()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt naming
        super().resizeEvent(event)
        self._relayout_stats()

    def _relayout_stats(self) -> None:
        """Wrap stat cards into responsive columns (max 4 for readability)."""

        width = self.width()
        if width >= 1120:
            columns = 4
        elif width >= 820:
            columns = 3
        elif width >= 520:
            columns = 2
        else:
            columns = 1
        if columns == self._stat_columns:
            return
        self._stat_columns = columns
        while self.stats_grid.count():
            self.stats_grid.takeAt(0)
        for index, card in enumerate(self._stat_cards):
            self.stats_grid.addWidget(card, index // columns, index % columns)

    def refresh(self) -> None:
        try:
            self._refresh()
        except Exception as exc:
            self.empty_hint.setText(f"Dashboard could not be loaded: {exc}")
            self.empty_hint.setVisible(True)
            self.message.emit(f"Could not refresh the dashboard: {exc}")

    def _refresh(self) -> None:
        self.empty_hint.setText(self._empty_hint_text)
        stats = self.ctx.stats()
        counts = self.ctx.analyses.active_file_counts()
        stats.total_files = counts["total"]
        stats.total_bytes = counts["total_bytes"]
        stats.analysed = counts["analysed"]
        stats.pending_review = counts["pending_review"]
        stats.organised = counts["organised"]
        stats.duplicates = counts["duplicates"]
        stats.failed = counts["failed"]
        self.empty_hint.setVisible(stats.total_files == 0)
        total = stats.total_files
        self.cards["total"].set_value(total, format_size(stats.total_bytes))
        self.cards["total"].set_progress(1.0 if total else 0.0)
        analysed_pct = (
            f"{stats.analysed * 100 / total:.0f}% of library"
            if total
            else "no files yet"
        )
        self.cards["analysed"].set_value(stats.analysed, analysed_pct)
        self.cards["analysed"].set_progress((stats.analysed / total) if total else 0.0)
        self.cards["review"].set_value(stats.pending_review, "needs a human decision")
        self.cards["review"].set_progress((stats.pending_review / total) if total else 0.0)
        self.cards["organised"].set_value(stats.organised, "approved and applied")
        self.cards["organised"].set_progress((stats.organised / total) if total else 0.0)
        self.cards["duplicates"].set_value(stats.duplicates, "identical SHA-256 groups")
        self.cards["duplicates"].set_progress(min(1.0, stats.duplicates / 10) if stats.duplicates else 0.0)
        self.cards["failed"].set_value(stats.failed, "see logs for details")
        self.cards["failed"].set_progress((stats.failed / total) if total else 0.0)
        self._render_onboarding(stats)

        if stats.total_files == 0:
            next_step = "Next step: open Scan & analyse, choose a folder, then scan it."
        elif stats.pending_review > 0:
            next_step = f"Next step: review {stats.pending_review} suggestion(s) before planning."
        elif stats.analysed < stats.total_files:
            next_step = "Next step: analyse pending files from Scan & analyse."
        elif stats.analysed > 0:
            next_step = "Next step: build a plan in Organisation planner, or search your library."
        else:
            next_step = "Next step: scan a folder to begin."
        self.next_step_label.setText(next_step)

        self.category_table.begin_populate()
        self.category_table.setRowCount(0)
        categories = sorted(stats.categories.items(), key=lambda item: item[1], reverse=True)
        total = max(1, sum(count for _, count in categories))
        for row, (category, count) in enumerate(categories):
            self.category_table.insertRow(row)
            set_cell(self.category_table, row, 0, category)
            set_cell(self.category_table, row, 1, str(count), sort_key=count)
            set_cell(
                self.category_table,
                row,
                2,
                f"{count * 100 / total:.0f}%",
                sort_key=count * 100 / total,
            )
        self.category_table.end_populate()

        self.operation_table.begin_populate()
        self.operation_table.setRowCount(0)
        for row, operation in enumerate(stats.recent_operations):
            self.operation_table.insertRow(row)
            set_cell(self.operation_table, row, 0, str(operation.id), sort_key=operation.id)
            set_cell(self.operation_table, row, 1, operation.filename)
            set_cell(self.operation_table, row, 2, operation.operation_type.replace("_", " "))
            set_cell(self.operation_table, row, 3, operation.status.replace("_", " "))
            self.operation_table.item(row, 3).setForeground(
                _qcolor(operation.status)
            )
            stamp = operation.completed_at or operation.created_at
            set_cell(
                self.operation_table,
                row,
                4,
                format_datetime(stamp),
                sort_key=stamp.timestamp() if hasattr(stamp, "timestamp") else 0,
            )
        self.operation_table.end_populate()

        self._refresh_capabilities()

    def _toggle_onboarding(self) -> None:
        visible = self.onboarding_steps.isVisible()
        self.onboarding_steps.setVisible(not visible)
        self.onboarding_button.setVisible(not visible)
        self.hide_onboarding_button.setText("Hide" if not visible else "Show")

    def _render_onboarding(self, stats: object) -> None:
        total = stats.total_files
        analysed_done = total > 0 and (
            stats.analysed + stats.organised >= max(0, total - stats.failed)
        )
        steps = [
            ("Scan a folder", total > 0, "scanner", "Open Scan & analyse"),
            ("Analyse the files", analysed_done, "scanner", "Open Scan & analyse"),
            (
                "Review suggestions",
                analysed_done and stats.pending_review == 0,
                "recommendations",
                f"Review {stats.pending_review} suggestion(s)"
                if stats.pending_review
                else "Open review",
            ),
            ("Create and execute a plan", stats.organised > 0, "planner", "Open planner"),
        ]
        current = next((index for index, step in enumerate(steps) if not step[1]), None)
        lines: list[str] = []
        for index, (label, done, _target, _button) in enumerate(steps, start=1):
            if done:
                marker, colour = "✓", GREEN
            elif current == index - 1:
                marker, colour = "●", ACCENT
            else:
                marker, colour = "○", FAINT
            weight = "bold" if current == index - 1 else "normal"
            lines.append(
                f"<span style='color:{colour}; font-weight:{weight}'>{marker}</span> "
                f"<span style='font-weight:{weight}'>{index}. {html.escape(label)}</span>"
            )
        self.onboarding_steps.setText("<br>".join(lines))
        if current is None:
            self._onboarding_target = "files"
            self.onboarding_button.setText("Browse your library")
            self.hide_onboarding_button.setText("Dismiss")
            self.onboarding_card.setVisible(False)
        else:
            self._onboarding_target = steps[current][2]
            self.onboarding_button.setText(steps[current][3])
            self.hide_onboarding_button.setText("Hide")
            self.onboarding_card.setVisible(True)

    def _refresh_capabilities(self) -> None:
        """Probe local capabilities off the GUI thread.

        A stopped runtime or a filtered port makes the health check wait for its
        socket timeout, and a missing OCR binary spawns subprocesses. Rendering a
        pending state first keeps the window responsive while that runs.
        """

        if self._capability_probe_active:
            return
        self._capability_probe_active = True
        self.capability_badge.set_status("pending")
        self.capability_badge.setText("checking")
        self.capability_label.setText("Checking local capabilities…")

        def probe(_progress, _cancel):  # type: ignore[no-untyped-def]
            return list(self.ctx.capabilities(probe=True))

        def done(result: object) -> None:
            self._capability_probe_active = False
            self._render_capabilities(list(result))  # type: ignore[arg-type]

        def failed(error: str) -> None:
            self._capability_probe_active = False
            self.capability_badge.set_status("failed")
            self.capability_badge.setText("unknown")
            self.capability_label.setText(html.escape(error))
            self.message.emit(f"Could not probe local capabilities: {error}")

        self.run_task(probe, label="Capability probe", on_done=done, on_failed=failed)

    def _render_capabilities(self, capabilities: list[Any]) -> None:
        parts: list[str] = []
        for capability in capabilities:
            colour = GREEN if capability.available else RED
            state = "ready" if capability.available else "missing"
            label = html.escape(capability.label)
            detail = html.escape(capability.detail)
            parts.append(
                f'<span style="color:{colour};">● {label} — {state}</span>'
                f'<span style="color:{FAINT};"> ({detail})</span>'
            )
        missing_required = any(not item.available and item.required for item in capabilities)
        missing_optional = any(not item.available and not item.required for item in capabilities)
        status = "failed" if missing_required else ("pending" if missing_optional else "completed")
        summary = (
            "required missing"
            if missing_required
            else ("optional missing" if missing_optional else "all ready")
        )
        self.capability_badge.set_status(status)
        self.capability_badge.setText(summary)
        self.capability_label.setText("&nbsp;&nbsp;&nbsp;".join(parts))


def _qcolor(status: str):  # type: ignore[no-untyped-def]
    from PySide6.QtGui import QColor

    from app.ui.theme import status_color

    return QColor(status_color(status))
