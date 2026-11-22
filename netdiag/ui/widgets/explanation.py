"""안내 카드: 판정을 쉬운 말로 설명 + 조치 전후 비교 줄 + [조치 후 다시 확인].
제목 옆 작은 글씨는 안내를 만든 시각만 (LLM 을 쓰지 않아서 'LLM 설명/기본 안내' 구분은 없앰).
11-20: [지금 불편해요] 는 화면에서 뺌 (DB 에 표시만 남기고 다시 보여 주는 곳이 없었음. Engine.mark_discomfort·콘솔 mark 는 그대로).
[조치 후 다시 확인] 은 확정 판정이 문제일 때만 보임 (정상이면 고칠 게 없어서 '조치 후'가 어색함)."""
import time

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout

from netdiag.ui import theme
from netdiag.ui.widgets.common import Card, button, label


class ExplanationPanel(Card):
    recheck = Signal()
    oneClick = Signal()                  # 원클릭 갈아타기 (설정에서 켰을 때만, 11-22)

    def __init__(self):
        super().__init__(margins=(24, 18, 24, 18), spacing=10)
        self.setMinimumHeight(224)          # 옆 판정 기록이 3줄쯤 보이게 (판정 기록 높이는 이 카드가 정함)
        top = QHBoxLayout()
        top.addWidget(label("안내", "h2"))
        top.addStretch(1)
        self.meta = label("", "faint")
        top.addWidget(self.meta)
        self.lay.addLayout(top)
        self.compare = label("", wrap=True)
        self.compare.setStyleSheet(f"background: {theme.BLUE_SOFT}; color: {theme.BLUE}; border-radius: 8px; "
                                   f"padding: 8px 12px; font-weight: 700;")
        self.compare.hide()
        self.lay.addWidget(self.compare)
        self.body = label("첫 판정 후 안내가 표시됩니다.", wrap=True)
        self.body.setStyleSheet("font-size: 14px; line-height: 150%;")
        self.lay.addWidget(self.body)
        self.lay.addStretch(1)
        row = QHBoxLayout()
        self.btn_recheck = button("조치 후 다시 확인", "primary")
        self.btn_recheck.clicked.connect(self.recheck)
        self.btn_recheck.hide()
        row.addWidget(self.btn_recheck)
        self.btn_one = button("더 나은 Wi-Fi 로 갈아타기", "secondary")
        self.btn_one.clicked.connect(self.oneClick)
        self.btn_one.hide()
        row.addWidget(self.btn_one)
        row.addStretch(1)
        self.lay.addLayout(row)

    def set_text(self, text, llm_ok=False):
        """llm_ok 는 이벤트 형식 때문에 받기만 한다 (화면에는 시각만)."""
        self.body.setText(text)
        self.meta.setText(time.strftime("%H:%M:%S"))

    def set_recheck_visible(self, show):
        """문제 판정일 때만 [조치 후 다시 확인]."""
        self.btn_recheck.setVisible(bool(show))

    def set_compare(self, line):
        self.compare.setText(line or "")
        self.compare.setVisible(bool(line))

    def reset(self):
        self.body.setText("첫 판정 후 안내가 표시됩니다.")
        self.meta.setText("")
