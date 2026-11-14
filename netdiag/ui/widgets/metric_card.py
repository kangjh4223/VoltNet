"""숫자 카드 (공유기 지터, 손실률, 배경 트래픽, TCP 연결)."""
from PySide6.QtWidgets import QHBoxLayout

from netdiag.ui.widgets.common import Badge, Card, label


class MetricCard(Card):
    def __init__(self, title):
        super().__init__(margins=(20, 16, 20, 16), spacing=6)
        top = QHBoxLayout()
        self.title = label(title, "muted")
        top.addWidget(self.title)
        top.addStretch(1)
        self.badge = Badge()
        top.addWidget(self.badge)
        self.lay.addLayout(top)
        self.value = label("-", "big")
        self.value.setStyleSheet("font-size: 26px;")
        self.lay.addWidget(self.value)
        self.sub = label("", "muted", wrap=True)
        self.lay.addWidget(self.sub)

    def set(self, card):
        self.title.setText(card["title"])
        self.value.setText(card["value"])
        self.badge.set(*card["badge"])
        self.sub.setText(card["sub"])
