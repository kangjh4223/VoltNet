"""숫자 카드 아래 작은 그래프: 최근 3분 선(Sparkline), 최근 ping 60개 칸 띠(PingStrip).
축·격자 없이 흐름만 보여 준다 (정확한 값은 카드 숫자가 보여 줌). QPainter 로 직접 그림 (pyqtgraph 보다 가볍고 선명)."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from netdiag.ui import theme


class Sparkline(QWidget):
    """xs: 지금 기준 초(-horizon..0), ys: 값 (None = 실패 → 위쪽 주황 점). ref: 점선 (카드 설명 줄과 같은 값)."""

    def __init__(self, horizon=180, floor=1.0, height=44):
        super().__init__()
        self.horizon, self.floor = horizon, floor      # floor: 값이 아주 작아도 세로 범위가 너무 좁아지지 않게
        self.xs, self.ys, self.fails, self.ref, self.spans = [], [], [], None, []
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_data(self, xs, ys, fails=(), ref=None, spans=()):
        self.xs, self.ys, self.fails, self.ref, self.spans = list(xs), list(ys), list(fails), ref, list(spans)
        self.update()

    def _top(self):
        top = max([self.floor] + [v * 1.2 for v in self.ys] + ([self.ref * 1.4] if self.ref else []))
        return top or 1.0

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        pad = 3
        top = self._top()

        def X(x):
            return (x + self.horizon) / self.horizon * (w - 2 * pad) + pad

        def Y(v):
            return h - pad - (v / top) * (h - 2 * pad)

        if self.spans:                                                         # 문제 판정 구간
            fill = QColor(theme.ORANGE)
            fill.setAlphaF(theme.SPAN_ALPHA)
            p.setPen(Qt.NoPen)
            p.setBrush(fill)
            for a, b in self.spans:
                p.drawRect(QRectF(X(a), 0, max(1.0, X(b) - X(a)), h))
            p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(theme.BORDER), 1))
        p.drawLine(QPointF(pad, h - pad), QPointF(w - pad, h - pad))           # 바닥선
        if self.ref is not None:
            p.setPen(QPen(QColor(theme.FAINT), 1, Qt.DashLine))
            p.drawLine(QPointF(pad, Y(self.ref)), QPointF(w - pad, Y(self.ref)))
        if self.xs:
            path = QPainterPath(QPointF(X(self.xs[0]), Y(self.ys[0])))
            for x, v in zip(self.xs[1:], self.ys[1:]):
                path.lineTo(X(x), Y(v))
            p.setPen(QPen(QColor(theme.BLUE), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(path)
        if self.fails:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.ORANGE))
            for x in self.fails:
                p.drawRect(QRectF(X(x) - 1.5, pad, 3, 3))


class PingStrip(QWidget):
    """최근 ping 칸 띠: 응답 = 하늘색 칸, 손실 = 주황 칸, 아직 없음 = 빈 칸. 오른쪽이 최신."""

    def __init__(self, slots=60, height=18):
        super().__init__()
        self.slots = slots
        self.results = []
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_data(self, results):
        self.results = list(results)[-self.slots:]
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        gap = 1.5
        cw = max(1.0, (w - gap * (self.slots - 1)) / self.slots)
        ok, lost, empty = QColor(theme.BLUE), QColor(theme.ORANGE), QColor(theme.GREY_SOFT)
        ok.setAlphaF(0.55)
        start = self.slots - len(self.results)
        p.setPen(Qt.NoPen)
        for i in range(self.slots):
            r = self.results[i - start] if i >= start else None
            p.setBrush(empty if r is None else ok if r else lost)
            p.drawRoundedRect(QRectF(i * (cw + gap), 2 if r is False else 4, cw, h - (4 if r is False else 8)), 1.5, 1.5)
