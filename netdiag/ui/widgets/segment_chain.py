"""구간 4칸: Wi-Fi 신호 → 노트북↔공유기 → 공유기↔인터넷 → DNS."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from netdiag.ui import theme
from netdiag.ui.viewmodel import SEGMENTS
from netdiag.ui.widgets.common import label


class SegmentBox(QFrame):
    def __init__(self, title):
        super().__init__()
        self.setObjectName("seg")
        col = QVBoxLayout(self)
        col.setContentsMargins(16, 14, 16, 14)
        col.setSpacing(4)
        self.title = label(title)
        self.state = label("확인 중", wrap=True)
        col.addWidget(self.title)
        col.addWidget(self.state)
        self.setMinimumWidth(130)
        self.set("확인 중", "pending")

    def set(self, text, tone):
        fg, bg, border = theme.TONES.get(tone, theme.TONES["pending"])
        width = 2 if tone in ("issue", "busy") else 1
        self.setStyleSheet(f"#seg {{ background: {bg}; border: {width}px solid {border}; border-radius: 12px; }}")
        self.title.setStyleSheet(f"color: {theme.MUTED}; font-size: 13px; background: transparent;")
        size = 17 if len(text) <= 6 else 15
        self.state.setStyleSheet(f"color: {fg}; font-size: {size}px; font-weight: 800; background: transparent;")
        self.state.setText(text)


class SegmentChain(QWidget):
    def __init__(self):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.boxes = {}
        for i, (key, title, _) in enumerate(SEGMENTS):
            if i:
                arrow = label("→")
                arrow.setStyleSheet(f"color: {theme.FAINT}; font-size: 18px; background: transparent;")
                arrow.setAlignment(Qt.AlignCenter)
                row.addWidget(arrow)
            self.boxes[key] = SegmentBox(title)
            row.addWidget(self.boxes[key], 1)

    def set_segments(self, segments):
        for s in segments or []:
            self.boxes[s.key].set(s.label, s.tone)
        if not segments:
            for b in self.boxes.values():
                b.set("확인 중", "pending")
