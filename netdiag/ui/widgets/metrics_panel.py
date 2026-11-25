"""측정 지표 영역: 큰 그래프 4개(가로형, 2×2) + 숫자 카드 5개 + 범례 (회색 바탕 위 카드).
진단 화면과 기준점 측정 화면이 같이 씀 (11-22). 기준점 측정 중에는 비교할 기준이 아직 없어서
평소 범위·평소 값·판정 표시가 없는 범례(compare=False).

좁은 창 (11-22 사용자 결정: 결과 위주로 보여 주고, 근거는 원하면 펴서 봄): set_compact(True) 면 그래프 1열·카드 2열로 세우고
처음엔 접어 둔다. 머리줄에 한 줄 요약(평소보다 나쁜 지표 이름, VM.metrics_summary)과 펼치기 버튼.
넓은 창(set_compact(False))은 예전 그대로 늘 펼침 (11-22 팀 결정 '그래프는 늘 보임'). 접혀 있어도 측정값은 계속 모은다."""
import time

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QToolButton, QVBoxLayout, QWidget

from netdiag.ui import text as T
from netdiag.ui import theme
from netdiag.ui import viewmodel as VM
from netdiag.ui.widgets.common import label, line_icon
from netdiag.ui.widgets.metric_card import MetricCard
from netdiag.ui.widgets.metric_graph import MetricGraph
from netdiag.ui.widgets.sparkline import PingStrip, Sparkline

GRAPHS = (("gw_rtt_p90", "rtt"), ("ext_rtt_p90", "rtt"), ("rssi_med", "signal"), ("dns_med", "dns"))
CARDS = ("gw_jitter", "gw_loss_pct", "ext_loss_pct", "bg_mbps", "tcp_med")
SPARK_FLOOR = {"gw_jitter": 5.0, "bg_mbps": 4.0, "tcp_med": 60.0}     # 작은 그래프 세로 범위 최소값 (평온할 때 납작하게)
COLS_WIDE = (2, 5)        # (그래프 열, 카드 열)
COLS_COMPACT = (1, 2)


def legend_html(compare=True):
    """범례 한 줄. compare=False: 기준점 측정 중 (평소 범위·평소 값·판정 변경·문제 판정 구간 없음)."""
    parts = [f"<span style='color:{theme.BLUE}'>━</span> 현재 값 (1초)"]
    if compare:
        parts += [f"<span style='color:{theme.BAND}'>■</span> 평소 범위",
                  f"<span style='color:{theme.FAINT}'>- - -</span> 평소 값"]
    # 손실은 그래프 맨 위 작은 네모 점, 판정 변경은 세로선이라 따로 (11-20: 묶여 있어 점이 뭔지 몰랐음)
    parts.append(f"<span style='color:{theme.ORANGE}; font-size:9px'>■</span> 패킷 손실 (위쪽 점)")
    if compare:
        parts += [f"<span style='color:{theme.ORANGE}'>┃</span> 판정 변경",
                  f"<span style='color:{theme.blend(theme.ORANGE, theme.BG, 0.45)}'>■</span> 문제 판정 구간"]
    return " &nbsp;&nbsp; ".join(parts)


class _Head(QWidget):
    """머리줄 (좁은 창에서는 줄 어디를 눌러도 펼치기/접기)."""
    clicked = Signal()

    def __init__(self):
        super().__init__()
        self.clickable = False

    def mouseReleaseEvent(self, e):
        if self.clickable and e.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(e)


class MetricsPanel(QWidget):
    def __init__(self, window_sec=60, compare=True, margins=(22, 14, 22, 22)):
        super().__init__()
        self.setObjectName("page")               # 회색 바탕 (지표 카드 영역)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.compact, self.expanded = False, False
        self._margins = margins
        col = self.col = QVBoxLayout(self)
        col.setContentsMargins(*margins)
        col.setSpacing(14)
        self.head = _Head()                      # 구역 제목 (11-22)
        mhead = QHBoxLayout(self.head)
        mhead.setContentsMargins(0, 0, 0, 0)
        mhead.addWidget(label("측정 지표", "h2"))
        mhead.addStretch(1)
        self.period = label("최근 3분", "muted")
        mhead.addWidget(self.period, 0, Qt.AlignBottom)
        # 좁은 창에서만: 꺾쇠 ˅(펼치기) / ˄(접기) (11-22 사용자: 글자 버튼 대신 아래를 향한 꺾쇠). 머리줄 어디를 눌러도 됨
        self.toggle = QToolButton()
        self.toggle.setAutoRaise(True)
        self.toggle.setIconSize(QSize(20, 20))
        self.toggle.setCursor(Qt.PointingHandCursor)
        self.toggle.setStyleSheet("QToolButton { border: none; background: transparent; padding: 2px; }")
        self.toggle.clicked.connect(self._flip)
        self.head.clicked.connect(self._flip)
        mhead.addWidget(self.toggle, 0, Qt.AlignVCenter)
        col.addWidget(self.head)
        self.summary = label("", "muted", wrap=True)   # 좁은 창에서 접혀 있을 때 한 줄 요약
        col.addWidget(self.summary)

        self.body = QWidget()
        body = QVBoxLayout(self.body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(14)
        self.grid = QGridLayout()
        self.grid.setSpacing(14)
        self.graphs = {m: MetricGraph(T.METRIC_VIEW[m]["title"], None, kind, T.METRIC_VIEW[m]["unit"],
                                      help_text=T.METRIC_HELP[m], how=T.metric_how(m), horizontal=True)
                       for m, kind in GRAPHS}           # 재는 방법은 제목 아래 회색 줄 대신 ⓘ 에
        for m, _ in GRAPHS:
            self.graphs[m].info.set_detail(VM.graph_detail(m, window_sec))   # 큰 숫자가 무슨 값인지
        body.addLayout(self.grid)

        self.cgrid = QGridLayout()
        self.cgrid.setHorizontalSpacing(12)
        self.cgrid.setVerticalSpacing(12)
        self.cards = {}
        for m in CARDS:
            g = PingStrip() if m.endswith("loss_pct") else Sparkline(floor=SPARK_FLOOR[m])
            self.cards[m] = MetricCard(T.METRIC_VIEW[m]["title"], g, T.METRIC_HELP[m], T.metric_how(m))
        body.addLayout(self.cgrid)
        legend_row = QHBoxLayout()               # 범례: 지표 영역 맨 아래 (그래프 주석)
        self.legend = label(legend_html(compare), "muted", rich=True, wrap=True)
        legend_row.addWidget(self.legend, 1)
        body.addLayout(legend_row)
        col.addWidget(self.body)
        self._summary = ("판정 중", False)
        self.set_compact(False)

    # ------------------------------------------------------------------ 좁은 창 / 넓은 창
    def _place(self, layout, widgets, cols):
        for w in widgets:
            layout.removeWidget(w)
        for i, w in enumerate(widgets):
            layout.addWidget(w, i // cols, i % cols, Qt.AlignTop)
        for c in range(max(COLS_WIDE)):
            layout.setColumnStretch(c, 1 if c < cols else 0)

    def set_compact(self, compact):
        self.compact = bool(compact)
        gcols, ccols = COLS_COMPACT if self.compact else COLS_WIDE
        self._place(self.grid, [self.graphs[m] for m, _ in GRAPHS], gcols)
        self._place(self.cgrid, [self.cards[m] for m in CARDS], ccols)
        left, top, right, bottom = self._margins
        if self.compact:
            left, right = 14, 14
        self.col.setContentsMargins(left, top, right, bottom)
        self._apply()

    def _flip(self):
        self.set_expanded(not self.expanded)

    def set_expanded(self, expanded):
        """좁은 창에서 펴기/접기 (넓은 창은 늘 펼침이라 영향 없음)."""
        self.expanded = bool(expanded)
        self._apply()

    def set_summary(self, text, problem=False):
        """접혀 있을 때 보이는 한 줄 요약 (VM.metrics_summary). problem 이면 주황."""
        self._summary = (text, problem)
        self.summary.setText(text)
        self.summary.setStyleSheet(f"color: {theme.ORANGE if problem else theme.MUTED}; "
                                   f"font-weight: {700 if problem else 400}; background: transparent;")

    def retheme(self, old, new):
        """테마를 바꿨을 때 (retheme.py): 접기 화살표 아이콘을 새 색으로."""
        self._apply()

    def _apply(self):
        shown = not self.compact or self.expanded
        self.body.setVisible(shown)
        self.toggle.setVisible(self.compact)
        self.toggle.setIcon(line_icon("up" if self.expanded else "down", theme.MUTED, 20))
        self.toggle.setToolTip("접기" if self.expanded else "펼치기")
        self.head.clickable = self.compact
        self.head.setCursor(Qt.PointingHandCursor if self.compact else Qt.ArrowCursor)
        self.summary.setVisible(self.compact and not self.expanded)
        self.period.setVisible(shown)

    def render_series(self, series, refs=None, now=None):
        """측정값 선(큰 그래프·작은 그래프·손실 칸 띠). refs: 작은 그래프 점선 {지표: 값}.
        접혀 있어도 그린다 (펴자마자 최근 3분이 보이게, 그리기 비용은 작음)."""
        now = now or time.time()
        refs = refs or {}
        marks = series.marks_x(now)
        spans = series.spans_x(now)
        for m, _ in GRAPHS:
            s = series.s[m]
            xs, ys = s.xy(now)
            self.graphs[m].update_data(xs, ys, s.loss_x(now), marks, now, spans)
        for m in CARDS:
            g = self.cards[m].graph
            if m.endswith("loss_pct"):
                g.set_data(series.pings["gw" if m.startswith("gw") else "ext"])
            else:
                s = series.s[m]
                xs, ys = s.xy(now)
                g.set_data(xs, ys, s.loss_x(now), refs.get(m), spans)
