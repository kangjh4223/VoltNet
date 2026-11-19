"""숫자 카드 (공유기 지터, 손실률, 배경 트래픽, TCP 연결) + 아래에 작은 그래프(선 또는 ping 칸 띠).
배지 옆 작은 ˄/˅ 로 이 카드의 작은 그래프만 접는다 (제목·배지·숫자·설명 줄은 남음)."""
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from netdiag.ui.widgets.common import Badge, Card, FoldButton, InfoIcon, label


GRAPH_H = 44     # 작은 그래프 자리 높이: 선 그래프·ping 칸 띠 모두 같게 (펼친 카드끼리 높이가 같도록)


class MetricCard(Card):
    foldToggled = Signal(bool)          # 사용자가 ˄/˅ 를 눌렀을 때 (True = 접힘)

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
        self.collapsed = False
        self.fold = None
        if graph is not None:
            self.fold = FoldButton()
            self.fold.setObjectName("foldSmall")
            self.fold.clicked.connect(lambda: self.foldToggled.emit(not self.collapsed))
            top.addWidget(self.fold)
        self.lay.addLayout(top)
        self.value = label("-", "big")
        self.value.setStyleSheet("font-size: 26px;")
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
        if self.fold is not None:
            self.fold.set_open(visible)

    def set(self, card):
        self.title.setText(card["title"])
        self.value.setText(card["value"])
        self.badge.set(*card["badge"])
        self.sub.setText(card["sub"])
        if self.info:
            self.info.set_detail(card.get("detail"))
