"""숫자 카드 (공유기 지터, 손실률, 배경 트래픽, TCP 연결) + 아래에 작은 그래프(선 또는 ping 칸 띠).
작은 그래프 숨기기는 진단 화면의 그래프 버튼 하나로 (11-21: 카드마다 있던 ˄/˅ 는 없앰)."""
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from netdiag.ui.widgets.common import Card, InfoIcon, label


GRAPH_H = 44     # 작은 그래프 자리 높이: 선 그래프·ping 칸 띠 모두 같게 (펼친 카드끼리 높이가 같도록)


class MetricCard(Card):
    def __init__(self, title, graph=None, help_text=None, how=None):
        super().__init__(margins=(16, 12, 16, 12), spacing=4)
        top = QHBoxLayout()
        top.setSpacing(6)
        self.title = label(title, "muted")
        top.addWidget(self.title)
        self.info = InfoIcon(help_text, 15, how) if help_text else None
        if self.info:
            top.addWidget(self.info)
        top.addStretch(1)
        self.collapsed = False
        self.lay.addLayout(top)
        self.value = label("-", "big")
        self.value.setStyleSheet("font-size: 22px;")
        self.lay.addWidget(self.value)
        self.sub = label("", "muted", wrap=True)
        self.lay.addWidget(self.sub)
        self.graph = graph                       # Sparkline 또는 PingStrip (접기 = 숨김)
        self.graph_box = None
        if graph is not None:
            self.graph_box = QWidget()
            self.graph_box.setFixedHeight(GRAPH_H + 4)
            box = QVBoxLayout(self.graph_box)
            box.setContentsMargins(0, 4, 0, 0)
            box.addStretch(1)
            box.addWidget(graph)
            box.addStretch(1)
            self.lay.addWidget(self.graph_box)
        self.lay.addStretch(1)

    def set_graph_visible(self, visible):
        self.collapsed = not visible
        if self.graph is not None:
            self.graph.setVisible(visible)
            self.graph_box.setVisible(visible)

    def set(self, card):
        self.title.setText(card["title"])
        self.value.setText(card["value"])
        from netdiag.ui import viewmodel as VM
        self.value.setStyleSheet(f"font-size: 22px; color: {VM.value_color(card['badge'])};")   # 배지 대신 숫자 색 (11-22)
        self.sub.setText(card["sub"])
        if self.info:
            self.info.set_detail(card.get("detail"))
