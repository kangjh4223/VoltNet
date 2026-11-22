"""측정 지표 영역: 큰 그래프 4개(가로형, 2×2) + 숫자 카드 5개 + 범례 (회색 바탕 위 카드).
진단 화면과 기준점 측정 화면이 같이 씀 (11-22). 기준점 측정 중에는 비교할 기준이 아직 없어서
평소 범위·평소 값·판정 표시가 없는 범례(compare=False)."""
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from netdiag.ui import text as T
from netdiag.ui import theme
from netdiag.ui import viewmodel as VM
from netdiag.ui.widgets.common import label
from netdiag.ui.widgets.metric_card import MetricCard
from netdiag.ui.widgets.metric_graph import MetricGraph
from netdiag.ui.widgets.sparkline import PingStrip, Sparkline

GRAPHS = (("gw_rtt_p90", "rtt"), ("ext_rtt_p90", "rtt"), ("rssi_med", "signal"), ("dns_med", "dns"))
CARDS = ("gw_jitter", "gw_loss_pct", "ext_loss_pct", "bg_mbps", "tcp_med")
SPARK_FLOOR = {"gw_jitter": 5.0, "bg_mbps": 4.0, "tcp_med": 60.0}     # 작은 그래프 세로 범위 최소값 (평온할 때 납작하게)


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


class MetricsPanel(QWidget):
    def __init__(self, window_sec=60, compare=True, margins=(22, 14, 22, 22)):
        super().__init__()
        self.setObjectName("page")               # 회색 바탕 (지표 카드 영역)
        self.setAttribute(Qt.WA_StyledBackground, True)
        col = QVBoxLayout(self)
        col.setContentsMargins(*margins)
        col.setSpacing(14)
        mhead = QHBoxLayout()                    # 구역 제목 (11-22)
        mhead.addWidget(label("측정 지표", "h2"))
        mhead.addStretch(1)
        mhead.addWidget(label("최근 3분", "muted"), 0, Qt.AlignBottom)
        col.addLayout(mhead)

        grid = QGridLayout()
        grid.setSpacing(14)
        self.graphs = {m: MetricGraph(T.METRIC_VIEW[m]["title"], None, kind, T.METRIC_VIEW[m]["unit"],
                                      help_text=T.METRIC_HELP[m], how=T.metric_how(m), horizontal=True)
                       for m, kind in GRAPHS}           # 재는 방법은 제목 아래 회색 줄 대신 ⓘ 에
        for i, (m, _) in enumerate(GRAPHS):
            grid.addWidget(self.graphs[m], i // 2, i % 2, Qt.AlignTop)
            self.graphs[m].info.set_detail(VM.graph_detail(m, window_sec))   # 큰 숫자가 무슨 값인지
        col.addLayout(grid)

        crow = QHBoxLayout()
        crow.setSpacing(12)
        self.cards = {}
        for m in CARDS:
            g = PingStrip() if m.endswith("loss_pct") else Sparkline(floor=SPARK_FLOOR[m])
            self.cards[m] = MetricCard(T.METRIC_VIEW[m]["title"], g, T.METRIC_HELP[m], T.metric_how(m))
            crow.addWidget(self.cards[m], 1, Qt.AlignTop)
        col.addLayout(crow)
        legend_row = QHBoxLayout()               # 범례: 지표 영역 맨 아래 (그래프 주석)
        self.legend = label(legend_html(compare), "muted", rich=True)
        legend_row.addWidget(self.legend)
        legend_row.addStretch(1)
        col.addLayout(legend_row)

    def render_series(self, series, refs=None, now=None):
        """측정값 선(큰 그래프·작은 그래프·손실 칸 띠). refs: 작은 그래프 점선 {지표: 값}."""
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
