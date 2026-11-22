"""판정 배너: 판정 중 / 정상 / 정상 + 신호 경고 / 문제 + 구간 4칸.
11-22 (패널 기반 진단 화면): 둥근 카드 대신 창 가로 전체의 색 띠 (아래 경계선만). 맨 아래 줄 오른쪽에 조작
(비교 기준·진단 시간·진단 중지, 시뮬레이션 상황) — 예전엔 머리글 오른쪽에 있어서 위가 복잡했음. 진단 화면이 controls 에 넣음."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from netdiag.ui import theme
from netdiag.ui.widgets.common import StatusIcon, hline, label
from netdiag.ui.widgets.segment_chain import SegmentChain


# 판정 이름 상자: (바탕, 테두리). 정상 = 파랑, 문제 = 주황, 판정 중 = 회색
BOX = {"warmup": (theme.GREY_SOFT, theme.LINE), "normal": (theme.BLUE_SOFT, theme.BLUE),
       "normal_warn": (theme.BLUE_SOFT, theme.BLUE), "busy": (theme.BLUE_SOFT, theme.BLUE),
       "problem": (theme.ORANGE_SOFT, theme.ORANGE), "uncertain": (theme.ORANGE_SOFT, theme.ORANGE)}

class VerdictBanner(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("banner")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(32, 14, 32, 18)
        outer.setSpacing(6)
        self.caption = label("현재 판정")
        outer.addWidget(self.caption)
        row = QHBoxLayout()
        row.setSpacing(20)
        outer.addLayout(row)
        col = QVBoxLayout()
        col.setSpacing(6)
        self.title = label("판정 중")
        self.title.setAlignment(Qt.AlignCenter)  # 11-22: 판정 이름만 상태 색 테두리 상자 안에 (가운데 정렬, 글자 길이에 맞춤)
        self.title.setMinimumWidth(220)
        self.sub = label("", wrap=True)
        self.warn = label("", wrap=True)
        col.addStretch(1)                        # 11-22: 판정 상자·근거를 조작 줄 위 공간의 가운데에 (가로·세로)
        col.addWidget(self.title, 0, Qt.AlignHCenter)
        col.addSpacing(4)
        self.sub.setAlignment(Qt.AlignHCenter)
        self.warn.setAlignment(Qt.AlignHCenter)
        col.addWidget(self.sub)
        self.warn_row = QWidget()
        wr = QHBoxLayout(self.warn_row)
        wr.setContentsMargins(0, 4, 0, 0)
        wr.setSpacing(8)
        wr.addStretch(1)
        wr.addWidget(StatusIcon("warn", 18), 0, Qt.AlignTop)
        wr.addWidget(self.warn)
        wr.addStretch(1)
        col.addWidget(self.warn_row)
        col.addStretch(1)
        # 조작 줄은 왼쪽 아래 (11-22: 왼쪽이 비어 보였음. 아래 끝이 구간 카드 아래 끝과 맞음). 시뮬레이션 상황은 그 위 따로 한 줄
        self.sim_controls = QHBoxLayout()
        self.sim_controls.setSpacing(12)
        col.addSpacing(8)
        col.addWidget(hline())                   # 판정과 조작 줄을 나누는 구분선 (11-22)
        col.addSpacing(8)
        col.addLayout(self.sim_controls)
        self.controls = QHBoxLayout()
        self.controls.setSpacing(12)
        col.addLayout(self.controls)
        row.addLayout(col, 5)
        self.chain = SegmentChain()
        card = QFrame()                          # 구간 그림 + 이름표 4개를 흰 카드 하나로 (11-22)
        card.setObjectName("chaincard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 12, 16, 14)
        cl.addWidget(self.chain)
        row.addWidget(card, 6)
        self.set_banner(None, [])

    def add_control(self, w, stretch=0, sim=False):
        """왼쪽 아래 조작 줄에 붙임. stretch=1 이면 남는 너비를 차지 (비교 기준 드롭다운). sim=True 면 그 위 시뮬레이션 줄."""
        (self.sim_controls if sim else self.controls).addWidget(w, stretch, Qt.AlignVCenter)
        return w

    def set_banner(self, banner, segments):
        kind = banner.kind if banner else "warmup"
        bg, line, title_color = theme.BANNER.get(kind, theme.BANNER["warmup"])
        self.setStyleSheet(f"#banner {{ background: {bg}; border: none; border-bottom: 1px solid {line}; }}")
        self.caption.setStyleSheet(f"color: {title_color}; font-size: 13px; font-weight: 600; background: transparent;")
        box_bg, box_line = BOX.get(kind, BOX["warmup"])
        self.title.setStyleSheet(f"color: {title_color}; font-size: 30px; font-weight: 800; background: {box_bg}; "
                                 f"border: 2px solid {box_line}; border-radius: 8px; padding: 10px 36px;")
        self.sub.setStyleSheet(f"color: {theme.TEXT}; font-size: 14px; background: transparent;")
        self.warn.setStyleSheet(f"color: {theme.ORANGE}; font-size: 14px; font-weight: 700; background: transparent;")
        self.title.setText(banner.title if banner else "판정 중")
        self.sub.setText(banner.sub if banner else "")
        self.warn.setText(banner.warn if banner and banner.warn else "")
        self.warn_row.setVisible(bool(banner and banner.warn))
        self.chain.set_segments(segments)
