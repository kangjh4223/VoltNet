"""판정 배너: 판정 중 / 정상 / 정상 + 신호 경고 / 문제 + 구간 4칸."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from netdiag.ui import theme
from netdiag.ui.widgets.common import StatusIcon, label
from netdiag.ui.widgets.segment_chain import SegmentChain


class VerdictBanner(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("banner")
        row = QHBoxLayout(self)
        row.setContentsMargins(30, 22, 24, 22)
        row.setSpacing(20)
        col = QVBoxLayout()
        col.setSpacing(6)
        self.caption = label("현재 판정")
        self.title = label("판정 중")
        self.sub = label("", wrap=True)
        self.warn = label("", wrap=True)
        for w in (self.caption, self.title, self.sub):
            col.addWidget(w)
        self.warn_row = QWidget()
        wr = QHBoxLayout(self.warn_row)
        wr.setContentsMargins(0, 4, 0, 0)
        wr.setSpacing(8)
        wr.addWidget(StatusIcon("warn", 18), 0, Qt.AlignTop)
        wr.addWidget(self.warn, 1)
        col.addWidget(self.warn_row)
        col.addStretch(1)
        row.addLayout(col, 5)
        self.chain = SegmentChain()
        row.addWidget(self.chain, 6)
        self.set_banner(None, [])

    def set_banner(self, banner, segments):
        kind = banner.kind if banner else "warmup"
        bg, line, title_color = theme.BANNER.get(kind, theme.BANNER["warmup"])
        self.setStyleSheet(f"#banner {{ background: {bg}; border: 1px solid {line}; border-radius: 14px; }}")
        self.caption.setStyleSheet(f"color: {title_color}; font-size: 14px; font-weight: 600; background: transparent;")
        self.title.setStyleSheet(f"color: {title_color}; font-size: 40px; font-weight: 800; background: transparent;")
        self.sub.setStyleSheet(f"color: {theme.TEXT}; font-size: 15px; background: transparent;")
        self.warn.setStyleSheet(f"color: {theme.ORANGE}; font-size: 15px; font-weight: 700; background: transparent;")
        self.title.setText(banner.title if banner else "판정 중")
        self.sub.setText(banner.sub if banner else "")
        self.warn.setText(banner.warn if banner and banner.warn else "")
        self.warn_row.setVisible(bool(banner and banner.warn))
        self.chain.set_segments(segments)
