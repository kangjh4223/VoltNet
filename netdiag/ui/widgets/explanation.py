"""안내 카드: 판정을 쉬운 말로 설명.
11-20: [지금 불편해요] 는 화면에서 뺌 (DB 에 표시만 남기고 다시 보여 주는 곳이 없었음. Engine.mark_discomfort·콘솔 mark 는 그대로).
11-27 (사용자 결정): [조치 후 다시 확인] 과 조치 전후 비교 줄도 뺌 — 진단은 계속 돌아서 조치하면 약 1분 안에 판정이 저절로 바뀌고,
다시 시작하고 싶으면 [진단 중지] → [진단 시작]. 오른쪽 '안내를 만든 시각'도 뺌."""
from PySide6.QtWidgets import QHBoxLayout

from netdiag.ui.widgets.common import Card, label


class ExplanationPanel(Card):

    def __init__(self):
        super().__init__(margins=(24, 18, 24, 18), spacing=10)
        self.setObjectName("netcard")       # 11-27: 판정 원 아래 흰 카드 (판정 기록 칸이 없어져 높이를 맞출 필요 없음)
        top = QHBoxLayout()
        top.addWidget(label("안내", "h2"))
        top.addStretch(1)                        # 11-27: 오른쪽 '안내를 만든 시각'은 뺌 (사용자)
        self.lay.addLayout(top)
        self.body = label("첫 판정 후 안내가 표시됩니다.", wrap=True)
        self.body.setStyleSheet("font-size: 14px; line-height: 150%;")
        self.lay.addWidget(self.body)
        self.lay.addStretch(1)

    def set_text(self, text, llm_ok=False):
        """llm_ok 는 이벤트 형식 때문에 받기만 한다."""
        self.body.setText(text)

    def reset(self):
        self.body.setText("첫 판정 후 안내가 표시됩니다.")
