"""③ 진단 화면: 판정 배너 + 구간 4칸, 그래프 4개, 숫자 카드 5개, 설명, 판정 기록."""
import time

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QComboBox, QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from netdiag.analysis.rules import NORMAL, WARMUP
from netdiag.config import measured_label
from netdiag.explain.fallback import fallback_text
from netdiag.ui import text as T
from netdiag.ui import theme
from netdiag.ui import viewmodel as VM
from netdiag.ui.widgets.common import Header, button, label, scroll_page
from netdiag.ui.widgets.explanation import ExplanationPanel
from netdiag.ui.widgets.metric_card import MetricCard
from netdiag.ui.widgets.metric_graph import MetricGraph
from netdiag.ui.widgets.timeline import Timeline
from netdiag.ui.widgets.verdict_banner import VerdictBanner

DEFAULT_ITEM = "일반 기준값 (정확도 낮음)"
GRAPHS = (("gw_rtt_p90", "rtt"), ("ext_rtt_p90", "rtt"), ("rssi_med", "signal"), ("dns_med", "dns"))


class DiagnosisScreen(QWidget):
    stopRequested = Signal()
    recheckRequested = Signal(object)          # 조치 전 판정 요약
    baselineChangeRequested = Signal(str)
    discomfort = Signal()
    simScenario = Signal(str)

    def __init__(self, cfg, sim_scenarios=None):
        super().__init__()
        self.cfg = cfg
        self.window_sec = cfg["window_sec"]
        self.series = VM.LiveSeries(cfg.get("rssi_source", "signal_pct"))
        self.info, self.result, self.before, self.start_ts = None, None, None, None
        self.current_name = None
        area, col = scroll_page()
        self.area = area
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(area)

        self.header = Header("")
        if sim_scenarios:
            self.header.add_right(label("시뮬레이션", "faint"))
            self.sim = self.header.add_right(QComboBox())
            self.sim.addItems(sim_scenarios)
            self.sim.textActivated.connect(self.simScenario)
        self.header.add_right(label("비교 기준", "muted"))
        self.combo = self.header.add_right(QComboBox())
        self.combo.setMinimumWidth(260)
        self.combo.activated.connect(self._combo_changed)
        self.status = self.header.add_right(label("", "mono"))
        self.stop_btn = self.header.add_right(button("진단 중지", "secondary"))
        self.stop_btn.clicked.connect(self.stopRequested)
        col.addWidget(self.header)

        self.banner = VerdictBanner()
        col.addWidget(self.banner)
        col.addWidget(label(f"<span style='color:{theme.BLUE}'>━</span> 현재 값 (1초) &nbsp;&nbsp; "
                            f"<span style='color:{theme.BAND}'>■</span> 평소 범위 &nbsp;&nbsp; "
                            f"<span style='color:{theme.FAINT}'>- - -</span> 평소 값 &nbsp;&nbsp; "
                            f"<span style='color:{theme.ORANGE}'>┃</span> 패킷 손실 · 판정 변경", "muted", rich=True))

        grid = QGridLayout()
        grid.setSpacing(18)
        self.graphs = {
            "gw_rtt_p90": MetricGraph("공유기 RTT", "노트북 ↔ 공유기 · 1초 간격", "rtt", "ms"),
            "ext_rtt_p90": MetricGraph("외부 RTT", "노트북 ↔ 8.8.8.8 · 1초 간격", "rtt", "ms"),
            "rssi_med": MetricGraph("Wi-Fi 신호 세기", "netsh 신호(%) → dBm 환산 · 5초 간격", "signal", "dBm"),
            "dns_med": MetricGraph("DNS 응답 시간", "시스템 DNS 서버 직접 질의 · 5초 간격", "dns", "ms"),
        }
        for i, (m, _) in enumerate(GRAPHS):
            grid.addWidget(self.graphs[m], i // 2, i % 2)
        col.addLayout(grid)

        crow = QHBoxLayout()
        crow.setSpacing(14)
        self.cards = {}
        for m in ("gw_jitter", "gw_loss_pct", "ext_loss_pct", "bg_mbps", "tcp_med"):
            self.cards[m] = MetricCard(T.METRIC_VIEW[m]["title"])
            crow.addWidget(self.cards[m], 1)
        col.addLayout(crow)

        brow = QHBoxLayout()
        brow.setSpacing(18)
        self.explain = ExplanationPanel()
        self.explain.discomfort.connect(self.discomfort)
        self.explain.recheck.connect(lambda: self.recheckRequested.emit(VM.snapshot(self.result)))
        self.timeline = Timeline()
        brow.addWidget(self.explain, 7)
        brow.addWidget(self.timeline, 4)
        col.addLayout(brow)

        self.clock = QTimer(self)
        self.clock.timeout.connect(self._tick_clock)

    # ------------------------------------------------------------------ 시작
    def begin(self, info, overview, before=None):
        self.info, self.result, self.before = info, None, before
        self.start_ts = info["start"] if info else time.time()
        self.series.clear()
        net = info["net"] if info else None
        self.header.subtitle.setText(f"Wi-Fi · {T.network_line(net)}")
        self.current_name = info.get("baseline_name") if info else None
        self.combo.blockSignals(True)
        self.combo.clear()
        names = [b["name"] for b in overview]
        if not self.current_name:
            self.combo.addItem(DEFAULT_ITEM)
        for b in overview:
            self.combo.addItem(f"{b['name']} ({measured_label(b.get('measured_at'), b.get('time_slot'))})", b["name"])
        idx = names.index(self.current_name) if self.current_name in names else -1
        self.combo.setCurrentIndex(idx if self.current_name else 0)
        self.combo.blockSignals(False)
        ext = (info or {}).get("ext_target") or "8.8.8.8"
        self.graphs["ext_rtt_p90"].subtitle.setText(f"노트북 ↔ {ext} · 1초 간격")
        base = (info or {}).get("baseline_stats") or {}
        for m, _ in GRAPHS:
            self.graphs[m].set_baseline(base.get(m))
        self.explain.reset()
        self.explain.set_compare(None)
        self.explain.btn_recheck.setEnabled(True)
        self.stop_btn.setEnabled(True)
        self.timeline.clear()
        self.timeline.add("진단 시작", f"기준: {self.current_name or '일반 기준값'}", ts=self.start_ts)
        self._render(None)
        self.clock.start(1000)

    def revert_combo(self):
        self.combo.blockSignals(True)
        for i in range(self.combo.count()):
            if self.combo.itemData(i) == self.current_name or (not self.current_name and self.combo.itemText(i) == DEFAULT_ITEM):
                self.combo.setCurrentIndex(i)
        self.combo.blockSignals(False)

    def _combo_changed(self, i):
        name = self.combo.itemData(i)
        if name and name != self.current_name:
            self.baselineChangeRequested.emit(name)
        else:
            self.revert_combo()

    def set_busy(self, busy):
        self.explain.btn_recheck.setEnabled(not busy)
        self.explain.btn_recheck.setText("준비 중…" if busy else "조치 후 다시 확인")
        self.combo.setEnabled(not busy)

    def stopping(self):
        self.stop_btn.setEnabled(False)
        self.explain.btn_recheck.setEnabled(False)
        self.status.setText("마무리하는 중…")

    # ------------------------------------------------------------------ 이벤트
    def on_event(self, ev):
        t, d = ev.type, ev.data
        if t == "tick":
            self.series.feed(d.get("items", []))
            self._render_graphs()
        elif t == "window":
            self.result = d["result"]
            self._render(self.result)
            if self.before and self.result.changed and self.result.verdict != WARMUP:
                self.explain.set_compare(VM.before_after(self.before, VM.snapshot(self.result)))
                self.before = None
        elif t == "verdict_change":
            r = d["result"]
            first = r.previous is None
            if not (first and r.verdict == NORMAL):
                self.series.mark(r.ts, VM.mark_label(r.verdict))
            sub = "첫 판정 (평소와 비교할 측정값을 모은 뒤)" if first else (f"확신도 {r.confidence}" if r.confidence else "")
            self.timeline.add(r.verdict, sub, problem=r.verdict != NORMAL, ts=r.ts)
            if r.verdict == NORMAL:
                self.explain.set_text(fallback_text(NORMAL), False)
        elif t == "explanation":
            self.explain.set_text(d["text"], d.get("ok", False))
        elif t == "stopped":
            self.clock.stop()
            self.status.setText("진단 끝")
            self.status.setStyleSheet(f"color: {theme.MUTED}; font-weight: 700;")

    def _tick_clock(self):
        el = time.time() - (self.start_ts or time.time())
        self.status.setText(f"● 진단 중 {T.clock(el)}")
        self.status.setStyleSheet(f"color: {theme.BLUE}; font-weight: 700;")
        if self.result is None or self.result.verdict == WARMUP:
            self._render(self.result)

    # ------------------------------------------------------------------ 그리기
    def _render(self, r):
        now = time.time()
        info = self.info or {}
        elapsed = now - (self.start_ts or now)
        b = VM.banner(r, self._since(r), now, elapsed, self.cfg.get("warmup_sec", 60))
        detail = VM.confirmed_detail(r)
        evidence = r.raw.evidence if r and r.raw.label == r.verdict else []
        segs = VM.segments(r.verdict if r else None, r.status if r else {}, detail, evidence,
                           pending=r.raw.label if r else None)
        self.banner.set_banner(b, segs)
        warm = r is None or r.verdict == WARMUP
        base = info.get("baseline_stats") or {}
        for m, _ in GRAPHS:
            value, unit, badge, sub = VM.graph_header(m, r.stats if r else {}, r.status if r else {}, base, self.window_sec)
            self.graphs[m].set_header(value, ("unknown", "") if warm else badge, sub)
        for c in VM.cards(r.stats if r else {}, r.status if r else {}, base, self.cfg, info.get("availability")):
            if warm:
                c["badge"] = ("unknown", "")
            self.cards[c["key"]].set(c)

    def _since(self, r):
        """지금 확정 판정이 시작된 시각: 판정 기록에서 마지막 변경 시각."""
        if r is None or r.verdict == WARMUP:
            return None
        for ts, title, _, _ in self.timeline.entries:
            if title == r.verdict:
                return ts
        return None

    def _render_graphs(self):
        now = time.time()
        marks = self.series.marks_x(now)
        for m, _ in GRAPHS:
            s = self.series.s[m]
            xs, ys = s.xy(now)
            self.graphs[m].update_data(xs, ys, s.loss_x(now), marks, now)
