"""기준점 측정 중: 진행 바(mm:ss / 10:00), 측정 지표(진단 화면과 같은 그래프 4개 + 숫자 카드 5개, 평소 비교 없음),
끝나면 성공·실패 메시지. 지표 숫자는 Engine 의 baseline_window(최근 1분 통계, 표시용)로."""
import time

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QProgressBar, QVBoxLayout, QWidget

from netdiag.ui import text as T
from netdiag.ui import theme
from netdiag.ui import viewmodel as VM
from netdiag.ui.viewmodel import LiveSeries
from netdiag.ui.widgets.common import Card, button, label, scroll_page
from netdiag.ui.widgets.metrics_panel import GRAPHS, MetricsPanel


class BaselineRunScreen(QWidget):
    stopRequested = Signal()
    goDiagnosis = Signal()
    goHome = Signal()
    retry = Signal()

    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        rssi_src = cfg.get("rssi_source", "signal_pct")
        self.series = LiveSeries(rssi_src)
        self.duration = 600
        area, col = scroll_page()
        self.area = area
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(area)

        card = Card(margins=(30, 26, 30, 26), spacing=10)
        self.title = label("기준점 측정 중", "h1")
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
        self.home_btn = button("홈으로", "secondary")
        self.home_btn.clicked.connect(self.goHome)
        for b in (self.stop_btn, self.diag_btn, self.retry_btn, self.home_btn):
            brow.addWidget(b)
        brow.addStretch(1)
        card.lay.addLayout(brow)
        col.addWidget(card)

        # 측정 지표: 진단 화면과 같은 모양 (11-22). 아직 기준이 없어 평소 범위·'평소 …' 줄은 없음
        self.metrics = MetricsPanel(compare=False, margins=(0, 4, 0, 0))
        col.addWidget(self.metrics)
        col.addStretch(1)

    def start(self, name, duration, net_line=""):
        self.duration = duration
        self.series.clear()
        self.on_window(None)
        self.metrics.render_series(self.series)
        self.title.setText("기준점 측정 중")
        self.name.setText(f"저장될 이름: <b style='color:{theme.TEXT}'>{name}</b>"
                          + (f"&nbsp;&nbsp;·&nbsp;&nbsp;{net_line}" if net_line else ""))   # 11-22: 머리글 대신 여기에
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

    def on_tick(self, items):
        self.series.feed(items)
        self.metrics.render_series(self.series)  # 작은 그래프 점선(평소·많음 기준)도 없음

    def on_window(self, d):
        """최근 1분 통계 (Engine baseline_window, 5초마다) -> 큰 숫자. 평소·보통 줄 없음, 숫자는 검정 (판정 안 함).
        d 가 None 이면 '-' (측정 시작 직후)."""
        stats = (d or {}).get("stats") or {}
        if d:
            self.series.feed_window(d.get("ts") or time.time(), stats)   # 공유기 지터 작은 그래프
        for m, _ in GRAPHS:
            v = stats.get(m)
            self.metrics.graphs[m].set_header(T.num(v), ("ok" if v is not None else "unknown", ""), "")
        for c in VM.cards(stats, {}, {}, self.cfg):
            c["badge"] = ("ok" if stats.get(c["key"]) is not None else "unknown", "")
            c["sub"], c["detail"] = "", None
            self.metrics.cards[c["key"]].set(c)

    def stopping(self):
        self.stop_btn.setEnabled(False)
        self.stop_btn.setText("마무리하는 중…")

    def on_done(self, ok, message):
        self.note.hide()
        self.stop_btn.hide()
        self.title.setText("기준점 측정 완료" if ok else "기준점 저장 실패")
        self.result.setText(message)
        self.result.setStyleSheet(f"color: {theme.BLUE if ok else theme.ORANGE}; font-size: 16px; font-weight: 600;")
        self.result.show()
        self.diag_btn.setVisible(ok)
        self.retry_btn.setVisible(not ok)
        self.home_btn.show()
