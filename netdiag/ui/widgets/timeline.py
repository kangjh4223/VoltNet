"""판정 기록 (최근 것이 위)."""
import time

from PySide6.QtWidgets import QGridLayout, QWidget

from netdiag.ui import theme
from netdiag.ui.widgets.common import Card, label

MAX_ROWS = 10


class Timeline(Card):
    def __init__(self):
        super().__init__(margins=(28, 24, 28, 24), spacing=14)
        self.lay.addWidget(label("판정 기록", "h2"))
        self.box = QWidget()
        self.grid = QGridLayout(self.box)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(18)
        self.grid.setVerticalSpacing(6)
        self.grid.setColumnStretch(0, 0)
        self.grid.setColumnStretch(1, 1)
        self.lay.addWidget(self.box)
        self.lay.addStretch(1)
        self.entries = []

    def add(self, title, sub="", problem=False, ts=None):
        self.entries.insert(0, (ts or time.time(), title, sub, problem))
        del self.entries[MAX_ROWS:]
        self._render()

    def clear(self):
        self.entries = []
        self._render()

    def _render(self):
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w:
                w.deleteLater()
        for i, (ts, title, sub, problem) in enumerate(self.entries):
            t = label(time.strftime("%H:%M:%S", time.localtime(ts)), "mono")
            t.setStyleSheet(f"color: {theme.MUTED};")
            head = label(title)
            head.setStyleSheet(f"font-weight: 800; font-size: 15px; color: {theme.ORANGE if problem else theme.TEXT};")
            self.grid.addWidget(t, i * 2, 0)
            self.grid.addWidget(head, i * 2, 1)
            if sub:
                s = label(sub, "muted", wrap=True)
                s.setContentsMargins(0, 0, 0, 10)
                self.grid.addWidget(s, i * 2 + 1, 1)
