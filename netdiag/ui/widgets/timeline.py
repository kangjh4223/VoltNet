"""판정 기록 (최근 것이 위). 높이는 옆 안내 카드에 맞추고, 넘치면 카드 안에서 스크롤한다
(기록이 쌓이면서 아래 지표들이 밀려 내려가지 않게)."""
import time

from PySide6.QtWidgets import QFrame, QGridLayout, QScrollArea, QSizePolicy, QWidget

from netdiag.ui import theme
from netdiag.ui.widgets.common import Card, label

MAX_ROWS = 10
COMPACT_H = 210           # 좁은 창에서 판정 기록 높이


class Timeline(Card):
    def __init__(self):
        super().__init__(margins=(22, 18, 22, 18), spacing=10)
        self.lay.addWidget(label("판정 기록", "h2"))
        self.box = QWidget()
        self.box.setStyleSheet("background: transparent;")
        self.grid = QGridLayout(self.box)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(18)
        self.grid.setVerticalSpacing(6)
        self.grid.setColumnStretch(0, 0)
        self.grid.setColumnStretch(1, 1)
        self.grid.setRowStretch(MAX_ROWS * 2, 1)          # 기록이 적을 때 위로 붙게
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.NoFrame)
        self.area.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        self.area.setWidget(self.box)
        self.lay.addWidget(self.area, 1)
        # 세로 크기는 옆 안내 카드가 정함 (이 카드는 그 높이 안에서 스크롤)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Ignored)
        self.entries = []

    def set_compact(self, compact):
        """좁은 창 (11-22): 안내 아래에 놓여서 옆 카드에 맞출 높이가 없음 -> 기록 3줄쯤 보이는 고정 높이, 넘치면 스크롤."""
        if compact:
            self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
            self.setFixedHeight(COMPACT_H)
        else:
            self.setMinimumHeight(0)
            self.setMaximumHeight(16777215)
            self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Ignored)

    def add(self, title, sub="", problem=False, ts=None):
        self.entries.insert(0, (ts or time.time(), title, sub, problem))
        del self.entries[MAX_ROWS:]
        self._render()
        self.area.verticalScrollBar().setValue(0)        # 새 기록(맨 위)이 보이게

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
            head.setStyleSheet(f"font-weight: 800; font-size: 14px; color: {theme.ORANGE if problem else theme.TEXT};")
            self.grid.addWidget(t, i * 2, 0)
            self.grid.addWidget(head, i * 2, 1)
            if sub:
                s = label(sub, "muted", wrap=True)
                s.setContentsMargins(0, 0, 0, 10)
                self.grid.addWidget(s, i * 2 + 1, 1)
