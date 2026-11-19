"""숫자 카드 (공유기 지터, 손실률, 배경 트래픽, TCP 연결) + 아래에 작은 그래프(선 또는 ping 칸 띠)."""
from PySide6.QtWidgets import QHBoxLayout

from netdiag.ui.widgets.common import Badge, Card, InfoIcon, label


class MetricCard(Card):
    def __init__(self, title, graph=None, help_text=None, how=None):
        super().__init__(margins=(20, 16, 20, 16), spacing=6)
        top = QHBoxLayout()
        top.setSpacing(6)
        self.title = label(title, "muted")
        top.addWidget(self.title)
        self.info = InfoIcon(help_text, 15, how) if help_text else None
        if self.info:
            top.addWidget(self.info)
        top.addStretch(1)
        self.badge = Badge()
        top.addWidget(self.badge)
        self.lay.addLayout(top)
        self.value = label("-", "big")
        self.value.setStyleSheet("font-size: 26px;")
        self.lay.addWidget(self.value)
        self.sub = label("", "muted", wrap=True)
        self.lay.addWidget(self.sub)
        self.graph = graph                       # Sparkline 또는 PingStrip (접기 = 숨김)
        if graph is not None:
            self.lay.addSpacing(4)
            self.lay.addWidget(graph)
        self.lay.addStretch(1)

    def set_graph_visible(self, visible):
        if self.graph is not None:
            self.graph.setVisible(visible)

    def set(self, card):
        self.title.setText(card["title"])
        self.value.setText(card["value"])
        self.badge.set(*card["badge"])
        self.sub.setText(card["sub"])
        if self.info:
            self.info.set_detail(card.get("detail"))
