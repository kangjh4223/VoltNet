"""설명 카드: '무슨 일이 일어나고 있나요' + 조치 전후 비교 줄 + [지금 불편해요] [조치 후 다시 확인]."""
import time

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout

from netdiag.ui import theme
from netdiag.ui.widgets.common import Card, button, label


class ExplanationPanel(Card):
    discomfort = Signal()
    recheck = Signal()

    def __init__(self):
        super().__init__(margins=(30, 24, 30, 24), spacing=12)
        top = QHBoxLayout()
        top.addWidget(label("무슨 일이 일어나고 있나요", "h2"))
        top.addStretch(1)
        self.meta = label("", "faint")
        top.addWidget(self.meta)
        self.lay.addLayout(top)
        self.compare = label("", wrap=True)
        self.compare.setStyleSheet(f"background: {theme.BLUE_SOFT}; color: {theme.BLUE}; border-radius: 8px; "
                                   f"padding: 8px 12px; font-weight: 700;")
        self.compare.hide()
        self.lay.addWidget(self.compare)
        self.body = label("첫 판정이 나오면 여기에서 쉬운 말로 설명해 드려요.", wrap=True)
        self.body.setStyleSheet("font-size: 16px; line-height: 150%;")
        self.lay.addWidget(self.body)
        self.lay.addStretch(1)
        row = QHBoxLayout()
        self.btn_mark = button("지금 불편해요", "primary")
        self.btn_recheck = button("조치 후 다시 확인", "secondary")
        self.btn_mark.clicked.connect(self.discomfort)
        self.btn_recheck.clicked.connect(self.recheck)
        row.addWidget(self.btn_mark)
        row.addWidget(self.btn_recheck)
        row.addStretch(1)
        self.lay.addLayout(row)

    def set_text(self, text, llm_ok):
        self.body.setText(text)
        src = "LLM 설명" if llm_ok else "기본 안내"
        self.meta.setText(f"{src} · {time.strftime('%H:%M:%S')} 생성 · 판정은 규칙 기반")

    def set_compare(self, line):
        self.compare.setText(line or "")
        self.compare.setVisible(bool(line))

    def reset(self):
        self.body.setText("첫 판정이 나오면 여기에서 쉬운 말로 설명해 드려요.")
        self.meta.setText("")
