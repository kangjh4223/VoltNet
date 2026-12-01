"""판정 배너: 판정 중 / 정상 / 정상 + 신호 경고 / 문제 + 구간 4칸.
11-22 (패널 기반 진단 화면): 둥근 카드 대신 창 가로 전체의 색 띠 (아래 경계선만). 맨 아래 줄 오른쪽에 조작
(비교 기준·진단 시간·진단 중지, 시뮬레이션 상황) — 예전엔 머리글 오른쪽에 있어서 위가 복잡했음. 진단 화면이 controls 에 넣음."""
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QBoxLayout, QFrame, QHBoxLayout, QVBoxLayout, QWidget

from netdiag.ui import theme
from netdiag.ui.widgets.common import StatusIcon, hline, label
from netdiag.ui.widgets.segment_chain import SegmentChain


# 판정 이름: 상자 대신 아이콘 + 큰 글씨 (11-22 사용자 결정, 상자가 'AI 가 만든 화면' 같아서).
# (아이콘, 글자 색): 판정 중 = 도는 파란 원호 + 검정, 정상 = 초록 체크 + 파랑, 문제 = 주황 삼각형 + 주황
def title_style(kind):
    """판정 종류 -> (아이콘, 제목 색). 테마를 바꾸면 그때 값을 읽게 함수로 (11-25)."""
    t = {"warmup": ("spin", theme.TEXT), "normal": ("ok", theme.BLUE), "normal_warn": ("ok", theme.BLUE),
         "busy": ("ok", theme.BLUE), "problem": ("warn", theme.ORANGE), "uncertain": ("warn", theme.ORANGE)}
    return t.get(kind, t["warmup"])


class VerdictIcon(QWidget):
    """판정 이름 앞 아이콘 (직접 그림): spin(판정 중, 도는 원호) / ok(초록 동그라미 체크) / warn(주황 삼각형 느낌표)."""

    def __init__(self, size=34):
        super().__init__()
        self.setFixedSize(size, size)
        self.kind, self.angle = "spin", 0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._step)

    def set_kind(self, kind):
        self.kind = kind
        if kind == "spin":
            if not self.timer.isActive():
                self.timer.start(40)
        else:
            self.timer.stop()
        self.update()

    def _step(self):
        self.angle = (self.angle + 12) % 360
        self.update()

    def hideEvent(self, e):                      # 화면에 안 보이면 돌리기 쉼
        self.timer.stop()
        super().hideEvent(e)

    def showEvent(self, e):
        if self.kind == "spin":
            self.timer.start(40)
        super().showEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        s = self.width()
        w = max(2.4, s * 0.1)
        m = w / 2 + 1
        rect = QRectF(m, m, s - 2 * m, s - 2 * m)
        if self.kind == "spin":
            p.setPen(QPen(QColor(theme.BLUE), w, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(rect, int(-self.angle * 16), int(270 * 16))
        elif self.kind == "ok":
            pen = QPen(QColor(theme.GREEN), w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            p.setPen(pen)
            p.drawEllipse(rect)
            path = QPainterPath(QPointF(s * 0.29, s * 0.52))
            path.lineTo(QPointF(s * 0.44, s * 0.66))
            path.lineTo(QPointF(s * 0.72, s * 0.37))
            p.drawPath(path)
        else:
            p.setPen(QPen(QColor(theme.ORANGE), w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            path = QPainterPath(QPointF(s * 0.5, s * 0.1))
            path.lineTo(QPointF(s * 0.94, s * 0.88))
            path.lineTo(QPointF(s * 0.06, s * 0.88))
            path.closeSubpath()
            p.drawPath(path)
            p.drawLine(QPointF(s * 0.5, s * 0.38), QPointF(s * 0.5, s * 0.6))
            p.drawPoint(QPointF(s * 0.5, s * 0.74))
        p.end()


class VerdictBanner(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("banner")
        outer = self.outer = QVBoxLayout(self)
        outer.setContentsMargins(32, 14, 32, 18)
        outer.setSpacing(6)
        self.caption = label("현재 판정")
        outer.addWidget(self.caption)
        row = self.row = QHBoxLayout()
        row.setSpacing(20)
        outer.addLayout(row)
        col = QVBoxLayout()
        col.setSpacing(6)
        self.title = label("판정 중")              # 11-22: 상자 없이 아이콘 + 큰 글씨 (가운데)
        self.icon = VerdictIcon()
        self.sub = label("", wrap=True)
        self.warn = label("", wrap=True)
        col.addStretch(1)                        # 11-22: 판정 상자·근거를 조작 줄 위 공간의 가운데에 (가로·세로)
        trow = QHBoxLayout()
        trow.setSpacing(14)
        trow.addStretch(1)
        trow.addWidget(self.icon, 0, Qt.AlignVCenter)
        trow.addWidget(self.title, 0, Qt.AlignVCenter)
        trow.addStretch(1)
        col.addLayout(trow)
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

    def set_compact(self, compact):
        """좁은 창 (11-22 사용자 결정): 판정 | 구간 카드를 위아래로. 조작 줄은 판정 아래 그대로, 구간 카드가 맨 아래."""
        self.row.setDirection(QBoxLayout.TopToBottom if compact else QBoxLayout.LeftToRight)
        self.row.setSpacing(14 if compact else 20)
        self.outer.setContentsMargins(*((16, 12, 16, 14) if compact else (32, 14, 32, 18)))

    def add_control(self, w, stretch=0, sim=False):
        """왼쪽 아래 조작 줄에 붙임. stretch=1 이면 남는 너비를 차지 (비교 기준 드롭다운). sim=True 면 그 위 시뮬레이션 줄."""
        (self.sim_controls if sim else self.controls).addWidget(w, stretch, Qt.AlignVCenter)
        return w

    def set_banner(self, banner, segments):
        kind = banner.kind if banner else "warmup"
        bg, line, _ = theme.BANNER.get(kind, theme.BANNER["warmup"])
        self.setStyleSheet(f"#banner {{ background: {bg}; border: none; border-bottom: 1px solid {line}; }}")
        # '현재 판정' 글씨는 판정과 상관없이 늘 같은 색 (11-22: 판정 중일 때의 회색)
        self.caption.setStyleSheet(f"color: {theme.MUTED}; font-size: 13px; font-weight: 600; background: transparent;")
        icon, color = title_style(kind)
        self.icon.set_kind(icon)
        self.title.setStyleSheet(f"color: {color}; font-size: 32px; font-weight: 800; background: transparent;")
        self.sub.setStyleSheet(f"color: {theme.MUTED if kind == 'warmup' else theme.TEXT}; font-size: 14px; "
                               f"background: transparent;")
        self.warn.setStyleSheet(f"color: {theme.ORANGE}; font-size: 14px; font-weight: 700; background: transparent;")
        self.title.setText(banner.title if banner else "판정 중")
        self.sub.setText(banner.sub if banner else "")
        self.warn.setText(banner.warn if banner and banner.warn else "")
        self.warn_row.setVisible(bool(banner and banner.warn))
        self.chain.set_segments(segments)
