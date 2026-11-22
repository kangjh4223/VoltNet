"""기준 측정 중: 진행 바(mm:ss / 10:00), 실시간 그래프, 끝나면 성공·실패 메시지. (목업 없음, 같은 스타일)"""
import time

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QProgressBar, QVBoxLayout, QWidget

from netdiag.ui import text as T
from netdiag.ui import theme
from netdiag.ui.viewmodel import LiveSeries
from netdiag.ui.widgets.common import Card, Header, button, label, scroll_page
from netdiag.ui.widgets.metric_graph import MetricGraph


class BaselineRunScreen(QWidget):
    stopRequested = Signal()
    goDiagnosis = Signal()
    goHome = Signal()
    retry = Signal()

    def __init__(self, rssi_src="signal_pct"):
        super().__init__()
        self.series = LiveSeries(rssi_src)
        self.duration = 600
        area, col = scroll_page()
        self.area = area
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(area)
        self.header = Header("기준 측정 중")
        self.status = self.header.add_right(label("", "mono"))
        lay.insertWidget(0, self.header)          # 머리글 띠: 스크롤 영역 위에 고정, 창 가로 끝까지

        card = Card(margins=(30, 26, 30, 26), spacing=10)
        self.title = label("평소 상태 측정 중", "h1")
        card.lay.addWidget(self.title)
        self.name = label("", "muted", rich=True)
        card.lay.addWidget(self.name)
        prow = QHBoxLayout()
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(12)
        prow.addWidget(self.bar, 1)
        self.clock = label("00:00 / 10:00", "mono")
        self.clock.setStyleSheet("font-size: 18px; font-weight: 700;")
        prow.addWidget(self.clock)
        card.lay.addLayout(prow)
        self.note = label("측정 중에는 다운로드와 영상 시청을 중지하고, 노트북을 평소 사용하는 위치에 두십시오.",
                          "muted", wrap=True)
        card.lay.addWidget(self.note)
        self.result = label("", wrap=True)
        self.result.hide()
        card.lay.addWidget(self.result)
        brow = QHBoxLayout()
        self.stop_btn = button("측정 중단", "secondary")
        self.stop_btn.clicked.connect(self.stopRequested)
        self.diag_btn = button("진단 시작", "primary")
        self.diag_btn.clicked.connect(self.goDiagnosis)
        self.retry_btn = button("다시 측정", "primary")
        self.retry_btn.clicked.connect(self.retry)
        self.home_btn = button("처음 화면으로", "secondary")
        self.home_btn.clicked.connect(self.goHome)
        for b in (self.stop_btn, self.diag_btn, self.retry_btn, self.home_btn):
            brow.addWidget(b)
        brow.addStretch(1)
        card.lay.addLayout(brow)
        col.addWidget(card)

        grid = QGridLayout()
        grid.setSpacing(14)
        self.g_gw = MetricGraph("공유기 RTT", None, "rtt", "ms", compact=True,
                                help_text=T.METRIC_HELP["gw_rtt_p90"], how=T.metric_how("gw_rtt_p90"))
        self.g_ext = MetricGraph("외부 RTT", None, "rtt", "ms", compact=True,
                                 help_text=T.METRIC_HELP["ext_rtt_p90"], how=T.metric_how("ext_rtt_p90"))
        grid.addWidget(self.g_gw, 0, 0)
        grid.addWidget(self.g_ext, 0, 1)
        col.addLayout(grid)
        col.addStretch(1)

    def start(self, name, duration, net_line=""):
        self.duration = duration
        self.series.clear()
        self.title.setText("평소 상태 측정 중")
        self.name.setText(f"저장될 이름: <b style='color:{theme.TEXT}'>{name}</b>")
        self.header.subtitle.setText(f"기준 측정 중 · {net_line}" if net_line else "기준 측정 중")
        self.bar.setRange(0, int(duration))
        self.on_progress(0, duration)
        self.result.hide()
        self.note.show()
        self.stop_btn.show()
        self.stop_btn.setEnabled(True)
        self.stop_btn.setText("측정 중단")
        for b in (self.diag_btn, self.retry_btn, self.home_btn):
            b.hide()

    def on_progress(self, elapsed, duration):
        self.bar.setValue(int(min(elapsed, duration)))
        self.clock.setText(f"{T.clock(elapsed)} / {T.clock(duration)}")
        self.status.setText(f"● 측정 중 {T.clock(elapsed)}")
        self.status.setStyleSheet(f"color: {theme.BLUE}; font-weight: 700;")

    def on_tick(self, items):
        self.series.feed(items)
        now = time.time()
        for g, m in ((self.g_gw, "gw_rtt_p90"), (self.g_ext, "ext_rtt_p90")):
            s = self.series.s[m]
            xs, ys = s.xy(now)
            g.update_data(xs, ys, s.loss_x(now), [], now)
            g.set_header(T.num(ys[-1]) if ys else "-", ("unknown", ""), "현재 값 · 1초 간격")

    def stopping(self):
        self.stop_btn.setEnabled(False)
        self.stop_btn.setText("마무리하는 중…")

    def on_done(self, ok, message):
        self.note.hide()
        self.stop_btn.hide()
        self.status.setText("측정 끝" if ok else "측정 실패")
        self.status.setStyleSheet(f"color: {theme.BLUE if ok else theme.ORANGE}; font-weight: 700;")
        self.title.setText("기준점 측정 완료" if ok else "기준점 저장 실패")
        self.result.setText(message)
        self.result.setStyleSheet(f"color: {theme.BLUE if ok else theme.ORANGE}; font-size: 16px; font-weight: 600;")
        self.result.show()
        self.diag_btn.setVisible(ok)
        self.retry_btn.setVisible(not ok)
        self.home_btn.show()
