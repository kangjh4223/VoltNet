"""그래프 하나: 최근 3분 1초 값(파랑), 평소 범위 띠, 평소 값 점선, 판정 변경 세로선, 손실 눈금,
문제 판정 구간(옅은 주황 배경).
오른쪽 위 ˄/˅ 로 그래프만 접는다 (제목·배지·숫자·설명 줄은 남음)."""
import time

import pyqtgraph as pg
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF
from PySide6.QtWidgets import QHBoxLayout

from netdiag.ui import theme
from netdiag.ui import viewmodel as VM
from netdiag.ui.widgets.common import Badge, Card, FoldButton, InfoIcon, label

pg.setConfigOptions(antialias=True, background=theme.CARD, foreground=theme.MUTED)
TICKS = [[(-180, "-3분"), (-120, "-2분"), (-60, "-1분"), (0, "지금")]]
SIGNAL_RANGE = (-90, -30)     # 신호 세기(dBm). 응답 시간·DNS 는 평소 값에 맞춰 늘고 줄음 (VM.graph_top)


class MetricGraph(Card):
    foldToggled = Signal(bool)          # 사용자가 ˄/˅ 를 눌렀을 때 (True = 접힘)

    def __init__(self, title, subtitle=None, kind="rtt", unit="ms", horizon=180, compact=False, help_text=None,
                 how=None):
        """subtitle: 제목 아래 회색 줄 (없으면 안 그림. 진단 화면은 '재는 방법'을 ⓘ 로 옮겨서 안 씀)."""
        super().__init__(margins=(24, 20, 24, 16), spacing=6)
        self.kind, self.unit, self.horizon = kind, unit, horizon
        top = QHBoxLayout()
        top.setSpacing(6)
        top.addWidget(label(title, "h3"))
        self.info = InfoIcon(help_text, how=how) if help_text else None
        if self.info:
            top.addWidget(self.info)
        top.addStretch(1)
        self.badge = Badge()
        top.addWidget(self.badge)
        self.fold = FoldButton()
        self.fold.clicked.connect(lambda: self.foldToggled.emit(not self.collapsed))
        top.addWidget(self.fold)
        self.lay.addLayout(top)
        self.collapsed = False
        self.subtitle = label(subtitle, "muted") if subtitle else None
        if self.subtitle:
            self.lay.addWidget(self.subtitle)
        vrow = QHBoxLayout()
        vrow.setSpacing(8)
        self.value = label("-", "big")
        self.unit_lb = label(unit, "mono")
        self.unit_lb.setStyleSheet(f"color: {theme.MUTED}; font-size: 17px; font-weight: 700;")
        self.sub = label("", "muted")
        vrow.addWidget(self.value)
        vrow.addWidget(self.unit_lb, 0, Qt.AlignBottom)
        vrow.addWidget(self.sub, 0, Qt.AlignBottom)
        vrow.addStretch(1)
        if compact:
            self.value.setStyleSheet("font-size: 24px;")
        self.lay.addLayout(vrow)

        self.plot = pg.PlotWidget()
        self.plot.setMinimumHeight(170 if compact else 200)
        self.plot.setMaximumHeight(200 if compact else 230)
        self.plot.setMenuEnabled(False)
        self.plot.setMouseEnabled(False, False)
        self.plot.hideButtons()
        pi = self.plot.getPlotItem()
        pi.showGrid(x=False, y=True, alpha=0.12)
        for ax in ("left", "bottom"):
            a = pi.getAxis(ax)
            a.setPen(pg.mkPen(theme.BORDER))
            a.setTextPen(pg.mkPen(theme.FAINT))
            a.setStyle(tickFont=QFont("", 9), hideOverlappingLabels=False)   # 양 끝 눈금(-3분, 지금)도 항상 표시
        pi.getAxis("bottom").setTicks(TICKS)
        pi.setXRange(-horizon - 4, 4, padding=0)       # 양 끝 눈금(-3분, 지금)이 보이게
        pi.setYRange(*(SIGNAL_RANGE if kind == "signal" else (0, VM.graph_top([]))), padding=0)

        self.band = pg.LinearRegionItem(values=(0, 0), orientation="horizontal", movable=False,
                                        brush=pg.mkBrush(QColor(theme.BAND)), pen=pg.mkPen(None))
        self.band.setZValue(-10)
        pi.addItem(self.band)
        self.median = pg.InfiniteLine(angle=0, pen=pg.mkPen(theme.FAINT, width=1, style=Qt.DashLine))
        pi.addItem(self.median)
        self.curve = pi.plot([], [], pen=pg.mkPen(theme.BLUE, width=2))
        self.loss = pg.ScatterPlotItem(symbol="s", size=4, brush=pg.mkBrush(theme.ORANGE), pen=pg.mkPen(None))
        pi.addItem(self.loss)
        self.mark_items = []
        self.span_items = []
        self.lay.addWidget(self.plot)
        self._base = None
        self._ys = []

    def set_collapsed(self, collapsed):
        """그래프만 숨김 (측정값은 화면이 계속 모으므로 다시 펴면 지난 3분이 그대로 보인다)."""
        self.collapsed = bool(collapsed)
        self.plot.setVisible(not self.collapsed)
        self.fold.set_open(not self.collapsed)

    def set_header(self, value_text, badge, sub):
        self.value.setText(value_text)
        self.badge.set(badge[0], badge[1])
        self.sub.setText(sub)

    def set_baseline(self, base):
        """base: 기준 통계 {median, p10, p90} (없으면 띠를 숨김)."""
        self._base = base or None
        if base and base.get("p10") is not None and base.get("p90") is not None:
            self.band.setRegion((base["p10"], base["p90"]))
            self.band.show()
        else:
            self.band.hide()
        if base and base.get("median") is not None:
            self.median.setValue(base["median"])
            self.median.show()
        else:
            self.median.hide()
        if self.kind != "signal":                 # 데이터가 오기 전에도 평소 범위 띠가 보이게
            self.plot.getPlotItem().setYRange(0, VM.graph_top(self._ys, self._p90()), padding=0)

    def _p90(self):
        return (self._base or {}).get("p90")

    def update_data(self, xs, ys, loss_x=(), marks=(), now=None, spans=()):
        pi = self.plot.getPlotItem()
        for it in self.span_items:
            pi.removeItem(it)
        self.span_items = []
        fill = QColor(theme.ORANGE)
        fill.setAlphaF(theme.SPAN_ALPHA)
        for a, b in spans:                        # 문제 판정 구간: 평소 범위 띠보다 뒤에 깔림
            it = pg.LinearRegionItem(values=(a, b), orientation="vertical", movable=False,
                                     brush=pg.mkBrush(fill), pen=pg.mkPen(None))
            it.setZValue(-20)
            pi.addItem(it)
            self.span_items.append(it)
        self.curve.setData(xs, ys)
        self._ys = list(ys)
        if self.kind != "signal":
            lo, hi = 0, VM.graph_top(ys, self._p90())
        else:
            lo, hi = SIGNAL_RANGE
            lo = min([lo] + [v - 5 for v in ys])
        pi.setYRange(lo, hi, padding=0)
        self.loss.setData([x for x in loss_x], [hi * 0.97 if self.kind != "signal" else hi - 2] * len(loss_x))
        for it in self.mark_items:
            pi.removeItem(it)
        self.mark_items = []
        now = now or time.time()
        font = QFont("", 8)
        fm = QFontMetricsF(font)
        # 라벨 폭을 초 단위로 바꾸는 비율 (그래프 가로 = horizon + 양 끝 여유 8초)
        sec_per_px = (self.horizon + 8) / max(1.0, pi.getViewBox().width())
        placed = []                              # 이미 놓은 라벨의 [시작, 끝] (초)
        for x, verdict in sorted(marks, key=lambda m: m[0], reverse=True):     # 최근 것부터
            ln = pg.InfiniteLine(pos=x, angle=90, pen=pg.mkPen(theme.ORANGE, width=2))
            pi.addItem(ln)
            self.mark_items.append(ln)
            text = f"{verdict} {time.strftime('%H:%M:%S', time.localtime(now + x))}"
            right = x > -self.horizon * 0.3          # 오른쪽 끝 근처면 선의 왼쪽에 라벨
            tw = (fm.horizontalAdvance(text) + 12) * sec_per_px
            span = (x - 1 - tw, x - 1) if right else (x + 1, x + 1 + tw)
            if any(span[0] < b and a < span[1] for a, b in placed):
                continue                         # 겹치면 오래된 라벨은 생략 (세로선·구간은 남고, 내용은 '판정 기록'에)
            placed.append(span)
            txt = pg.TextItem(text, color=theme.ORANGE, anchor=(1, 0) if right else (0, 0))
            txt.setFont(font)
            txt.setPos(x - 1 if right else x + 1, hi)
            pi.addItem(txt)
            self.mark_items.append(txt)
