"""③ 진단 화면: 판정 배너 + 구간 4칸, 그래프 4개, 숫자 카드 5개, 설명, 판정 기록."""
import time

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QComboBox, QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from netdiag.analysis.rules import NORMAL, WARMUP
from netdiag.config import measured_label
from netdiag.explain.fallback import fallback_text
from netdiag.models import PingResult
from netdiag.ui import text as T
from netdiag.ui import theme
from netdiag.ui import viewmodel as VM
from netdiag.ui.widgets.common import Header, button, label, scroll_page
from netdiag.ui.widgets.explanation import ExplanationPanel
from netdiag.ui.widgets.metric_card import MetricCard
from netdiag.ui.widgets.metric_graph import MetricGraph
from netdiag.ui.widgets.sparkline import PingStrip, Sparkline
from netdiag.ui.widgets.timeline import Timeline
from netdiag.ui.widgets.verdict_banner import VerdictBanner

DEFAULT_ITEM = "일반 기준값 (정확도 낮음)"
GRAPHS = (("gw_rtt_p90", "rtt"), ("ext_rtt_p90", "rtt"), ("rssi_med", "signal"), ("dns_med", "dns"))
CARDS = ("gw_jitter", "gw_loss_pct", "ext_loss_pct", "bg_mbps", "tcp_med")
SPARK_FLOOR = {"gw_jitter": 5.0, "bg_mbps": 4.0, "tcp_med": 60.0}     # 작은 그래프 세로 범위 최소값 (평온할 때 납작하게)
SMALL = "small"                     # 예전(11-18) 저장값: 숫자 카드 작은 그래프 전체 -> 읽을 때 카드 5개로 풀어 씀
FOLD_KEY = "diagnosis/collapsed"    # QSettings: 접어 둔 그래프 (다음 실행에도 기억)


class DiagnosisScreen(QWidget):
    stopRequested = Signal()
    recheckRequested = Signal(object)          # 조치 전 판정 요약
    baselineChangeRequested = Signal(str)
    simScenario = Signal(str)

    def __init__(self, cfg, sim_scenarios=None, settings=None):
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

        # 결론(판정) → 안내·판정 기록(할 일) → 근거(그래프·지표) 순서
        brow = QHBoxLayout()
        brow.setSpacing(18)
        self.explain = ExplanationPanel()
        self.explain.recheck.connect(lambda: self.recheckRequested.emit(VM.snapshot(self.result)))
        self.timeline = Timeline()
        brow.addWidget(self.explain, 7)
        brow.addWidget(self.timeline, 4)
        col.addLayout(brow)

        legend = QHBoxLayout()
        legend.addWidget(label(f"<span style='color:{theme.BLUE}'>━</span> 현재 값 (1초) &nbsp;&nbsp; "
                               f"<span style='color:{theme.BAND}'>■</span> 평소 범위 &nbsp;&nbsp; "
                               f"<span style='color:{theme.FAINT}'>- - -</span> 평소 값 &nbsp;&nbsp; "
                               # 손실은 그래프 맨 위 작은 네모 점, 판정 변경은 세로선이라 따로 (11-20: 묶여 있어 점이 뭔지 몰랐음)
                               f"<span style='color:{theme.ORANGE}; font-size:9px'>■</span> 패킷 손실 (위쪽 점) &nbsp;&nbsp; "
                               f"<span style='color:{theme.ORANGE}'>┃</span> 판정 변경 &nbsp;&nbsp; "
                               f"<span style='color:{theme.blend(theme.ORANGE, theme.BG, 0.45)}'>■</span> 문제 판정 구간", "muted", rich=True))
        legend.addStretch(1)
        self.fold_all = button("그래프 모두 접기", "link")
        self.fold_all.clicked.connect(self._toggle_all)
        legend.addWidget(self.fold_all)
        col.addLayout(legend)

        grid = QGridLayout()
        grid.setSpacing(18)
        H = T.METRIC_HELP
        self.graphs = {m: MetricGraph(T.METRIC_VIEW[m]["title"], None, kind, T.METRIC_VIEW[m]["unit"],
                                      help_text=H[m], how=T.metric_how(m))
                       for m, kind in GRAPHS}           # 재는 방법은 제목 아래 회색 줄 대신 ⓘ 에
        for i, (m, _) in enumerate(GRAPHS):
            grid.addWidget(self.graphs[m], i // 2, i % 2, Qt.AlignTop)   # 한쪽만 접혀도 위로 붙게
            self.graphs[m].foldToggled.connect(lambda c, m=m: self._set_folded({m}, c))
        col.addLayout(grid)

        crow = QHBoxLayout()
        crow.setSpacing(14)
        self.cards = {}
        for m in CARDS:
            g = PingStrip() if m.endswith("loss_pct") else Sparkline(floor=SPARK_FLOOR[m])
            self.cards[m] = MetricCard(T.METRIC_VIEW[m]["title"], g, T.METRIC_HELP[m], T.metric_how(m))
            crow.addWidget(self.cards[m], 1, Qt.AlignTop)          # 하나만 접혀도 위로 붙게
            self.cards[m].foldToggled.connect(lambda c, m=m: self._set_folded({m}, c))
        col.addLayout(crow)
        self.refs = {}
        self.settings = settings
        self.folded = set()
        saved = {k for k in str((settings.value(FOLD_KEY, "") if settings is not None else "") or "").split(",") if k}
        if SMALL in saved:                       # 예전 저장값 (작은 그래프 전체)
            saved = (saved - {SMALL}) | set(CARDS)
        self._set_folded(saved, True, save=False)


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
        for m in ("ext_rtt_p90", "ext_loss_pct"):           # 외부 ping 대상이 바뀌면 '재는 방법'도
            w = self.graphs.get(m) or self.cards.get(m)
            w.info.set_how(T.metric_how(m, ext))
        base = (info or {}).get("baseline_stats") or {}
        for m, _ in GRAPHS:
            self.graphs[m].set_baseline(base.get(m))
        self.refs = VM.card_refs(base, self.cfg)
        self.explain.reset()
        self.explain.set_compare(None)
        self.explain.btn_recheck.setEnabled(True)
        self.stop_btn.setEnabled(True)
        self.timeline.clear()
        self.banner.chain.stop_pulses()          # 이전 진단의 ping 막대가 남지 않게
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
            for x in d.get("items", []):          # 구간 그림의 ping 막대 (실제 ping 하나 = 막대 하나)
                if isinstance(x, PingResult):
                    self.banner.chain.add_ping(x.target, x.rtt_ms is not None)
            self._render_graphs()
        elif t == "window":
            self.result = d["result"]
            self.series.feed_window(self.result.ts, self.result.stats)
            self._render(self.result)
            if self.before and self.result.changed and self.result.verdict != WARMUP:
                self.explain.set_compare(VM.before_after(self.before, VM.snapshot(self.result)))
                self.before = None
        elif t == "verdict_change":
            r = d["result"]
            first = r.previous is None
            if not (first and r.verdict == NORMAL):
                self.series.mark(r.ts, VM.mark_label(r.verdict))
            self.series.verdict(r.ts, r.verdict)
            sub = "첫 판정 (평소와 비교할 측정값을 모은 뒤)" if first else T.confidence(r.confidence)
            self.timeline.add(T.verdict_name(r.verdict), sub, problem=r.verdict != NORMAL, ts=r.ts)
            if r.verdict == NORMAL:
                self.explain.set_text(fallback_text(NORMAL), False)
        elif t == "explanation":
            self.explain.set_text(d["text"], d.get("ok", False))
        elif t == "stopped":
            self.clock.stop()
            self.banner.chain.stop_pulses()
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
        self.explain.set_recheck_visible(not warm and r.verdict != NORMAL)     # 고칠 게 있을 때만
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
            if title == T.verdict_name(r.verdict):
                return ts
        return None

    def _render_graphs(self):
        now = time.time()
        marks = self.series.marks_x(now)
        spans = self.series.spans_x(now)
        for m, _ in GRAPHS:
            if m in self.folded:                 # 접힌 그래프는 그리기만 쉼 (측정값은 계속 모음)
                continue
            s = self.series.s[m]
            xs, ys = s.xy(now)
            self.graphs[m].update_data(xs, ys, s.loss_x(now), marks, now, spans)
        for m in CARDS:
            if m in self.folded:
                continue
            g = self.cards[m].graph
            if m.endswith("loss_pct"):
                g.set_data(self.series.pings["gw" if m.startswith("gw") else "ext"])
            else:
                s = self.series.s[m]
                xs, ys = s.xy(now)
                g.set_data(xs, ys, s.loss_x(now), self.refs.get(m), spans)

    # ------------------------------------------------------------------ 그래프 접기
    def _set_folded(self, keys, collapsed, save=True):
        """keys: 큰 그래프·숫자 카드의 지표 이름들 (카드마다 따로 접힘)."""
        keys = {k for k in keys if k in self.graphs or k in self.cards}
        self.folded = (self.folded | keys) if collapsed else (self.folded - keys)
        for m in keys & set(self.graphs):
            self.graphs[m].set_collapsed(collapsed)
        for m in keys & set(self.cards):
            self.cards[m].set_graph_visible(not collapsed)
        self.fold_all.setText("그래프 모두 펴기" if self.folded >= self._all_folds() else "그래프 모두 접기")
        if save and self.settings is not None:
            self.settings.setValue(FOLD_KEY, ",".join(sorted(self.folded)))
        if not collapsed:
            self._render_graphs()                # 다시 펴면 지난 3분을 바로 그림

    def _all_folds(self):
        return set(self.graphs) | {m for m, c in self.cards.items() if c.graph is not None}

    def _toggle_all(self):
        everything = self._all_folds()
        self._set_folded(everything, not self.folded >= everything)
