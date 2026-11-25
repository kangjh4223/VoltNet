"""그래프 하나: 최근 3분 1초 값(파랑), 평소 범위 띠, 평소 값 점선, 판정 변경 세로선, 손실 눈금,
문제 판정 구간(옅은 주황 배경).
그래프 숨기기는 진단 화면 범례 줄의 그래프 버튼 하나로 (11-21: 카드마다 있던 ˄/˅ 는 없앰)."""
import time

import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from netdiag.ui import theme
from netdiag.ui import viewmodel as VM
from netdiag.ui.widgets.common import Card, InfoIcon, label

pg.setConfigOptions(antialias=True, background=theme.CARD, foreground=theme.MUTED)
TICKS = [[(-180, "-3분"), (-120, "-2분"), (-60, "-1분"), (0, "지금")]]


LEFT_W = 140                # 가로형 왼쪽 칸 너비 (이름·숫자·평소값). 11-22: 배지를 없앤 만큼 줄여 그래프를 왼쪽으로 늘림 (210 -> 165 -> 140, 가장 긴 'Wi-Fi 신호 세기 ⓘ' 에 맞춤)
PLOT_H_HORIZONTAL = 112     # 가로형 그래프 높이 (세로형은 160~180)
AXIS_W = 32                 # 세로축 눈금 칸 너비 (카드마다 그래프 너비가 같게)


class QuietAxis(pg.AxisItem):
    """휠을 쓰지 않는 축. pyqtgraph 축은 휠을 받으면 그래프 확대·축소용으로 무조건 '썼다'고 처리해서, 확대를 꺼 둔 우리
    그래프에서도 시간 눈금(-3분 … 지금) 위에 커서가 있으면 화면 스크롤이 멈췄음 (2026-11-25 사용자, 좁은 창·터치패드에서 자주)."""

    def wheelEvent(self, ev):
        ev.ignore()

class MetricGraph(Card):
    def __init__(self, title, subtitle=None, kind="rtt", unit="ms", horizon=180, compact=False, help_text=None,
                 how=None, horizontal=False):
        """subtitle: 제목 아래 회색 줄 (없으면 안 그림. 진단 화면은 '재는 방법'을 ⓘ 로 옮겨서 안 씀).
        horizontal: 가로형 (11-22, 진단 화면): 왼쪽 칸에 이름·배지·숫자·평소값, 오른쪽에 낮고 넓은 그래프 (카드 높이 약 140px)."""
        super().__init__(margins=(14, 8, 8, 6) if horizontal else (20, 14, 20, 12), spacing=4)   # 11-22: 가로형 여백 줄임
        self.kind, self.unit, self.horizon, self.horizontal = kind, unit, horizon, horizontal
        target = self.lay
        if horizontal:
            self.left = QWidget()
            self.left.setFixedWidth(LEFT_W)
            target = QVBoxLayout(self.left)
            target.setContentsMargins(0, 7, 6, 0)     # 11-22: 글자가 카드 위에 붙어 보여서 위 여백 조금
            target.setSpacing(4)
        self._base, self._ys = None, []       # 기준 통계 / 지금 보이는 값 (세로축 계산용)
        top = QHBoxLayout()
        top.setSpacing(6)
        top.addWidget(label(title, "h3"))
        self.info = InfoIcon(help_text, how=how) if help_text else None
        if self.info:
            top.addWidget(self.info)
        top.addStretch(1)
        target.addLayout(top)                    # 11-22: 상태 배지 없음 -> 큰 숫자 색으로 (VM.value_color)
        self.collapsed = False
        self.subtitle = label(subtitle, "muted") if subtitle else None
        if self.subtitle:
            target.addWidget(self.subtitle)
        vrow = QHBoxLayout()
        vrow.setSpacing(8)
        self.value = label("-", "big")
        self.unit_lb = label(unit, "mono")
        self.unit_lb.setStyleSheet(f"color: {theme.MUTED}; font-size: 15px; font-weight: 700;")
        self.sub = label("", "muted", wrap=horizontal)
        vrow.addWidget(self.value)
        vrow.addWidget(self.unit_lb, 0, Qt.AlignBottom)
        if not horizontal:
            vrow.addWidget(self.sub, 0, Qt.AlignBottom)
        vrow.addStretch(1)
        self._value_size = "font-size: 22px;" if compact else ""
        target.addLayout(vrow)
        if horizontal:                           # 가로형: '평소 13ms' / '보통 17ms 이하' 를 숫자 아래 두 줄로
            target.addWidget(self.sub)
            target.addStretch(1)

        self.plot = pg.PlotWidget(axisItems={"left": QuietAxis("left"), "bottom": QuietAxis("bottom")})
        if horizontal:
            self.plot.setMinimumHeight(PLOT_H_HORIZONTAL)
            self.plot.setMaximumHeight(PLOT_H_HORIZONTAL)
        else:
            self.plot.setMinimumHeight(150 if compact else 160)
            self.plot.setMaximumHeight(170 if compact else 180)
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
        pi.getAxis("left").setWidth(AXIS_W)            # 11-22: 눈금 글자 길이(40 / 100 / -50)와 상관없이 그래프 시작 위치를 같게
        pi.setXRange(-horizon - 4, 9 if horizontal else 4, padding=0)   # 양 끝 눈금(-3분, 지금)이 보이게 (가로형은 폭이 좁아 오른쪽 여유 더)
        pi.setYRange(*self._range([]), padding=0)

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
        if horizontal:
            body = QHBoxLayout()
            body.setSpacing(6)
            body.addWidget(self.left, 0, Qt.AlignTop)
            body.addWidget(self.plot, 1)
            self.lay.addLayout(body)
        else:
            self.lay.addWidget(self.plot)

    def set_collapsed(self, collapsed):
        """그래프만 숨김 (측정값은 화면이 계속 모으므로 다시 펴면 지난 3분이 그대로 보인다)."""
        self.collapsed = bool(collapsed)
        self.plot.setVisible(not self.collapsed)

    def set_header(self, value_text, badge, sub):
        from netdiag.ui import viewmodel as VM
        self.value.setText(value_text)
        self.value.setStyleSheet(f"{self._value_size} color: {VM.value_color(badge)};")
        if self.horizontal and " (보통 " in sub:   # '평소 13ms (보통 17ms 이하)' -> 두 줄
            sub = sub.replace(" (보통 ", "\n보통 ").rstrip(")")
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
        self.plot.getPlotItem().setYRange(*self._range(self._ys), padding=0)    # 데이터가 오기 전에도 평소 범위 띠가 보이게

    def _range(self, ys):
        """세로축 (아래, 위): 응답 시간·DNS 는 VM.graph_top, 신호 세기는 VM.signal_range (둘 다 평소 값에 맞춰 늘고 줄음)."""
        base = self._base or {}
        if self.kind == "signal":
            return VM.signal_range(ys, base.get("median"))
        return 0, VM.graph_top(ys, base.get("p90"))

    def retheme(self, old, new):
        """테마를 바꿨을 때 (retheme.py): pyqtgraph 는 스타일시트를 안 따르므로 바탕·축·선을 직접 새 색으로."""
        self.plot.setBackground(theme.CARD)
        pi = self.plot.getPlotItem()
        for ax in ("left", "bottom"):
            a = pi.getAxis(ax)
            a.setPen(pg.mkPen(theme.BORDER))
            a.setTextPen(pg.mkPen(theme.FAINT))
        self.band.setBrush(pg.mkBrush(QColor(theme.BAND)))
        self.median.setPen(pg.mkPen(theme.FAINT, width=1, style=Qt.DashLine))
        self.curve.setPen(pg.mkPen(theme.BLUE, width=2))
        self.loss.setBrush(pg.mkBrush(theme.ORANGE))
        fill = QColor(theme.ORANGE)
        fill.setAlphaF(theme.SPAN_ALPHA)
        for it in self.span_items:
            it.setBrush(pg.mkBrush(fill))
        for it in self.mark_items:
            if isinstance(it, pg.TextItem):
                it.setColor(theme.ORANGE)
            else:
                it.setPen(pg.mkPen(theme.ORANGE, width=2))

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
        lo, hi = self._range(ys)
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
