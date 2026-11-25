"""윈도우 하나 -> 판정 결과. 실시간 진단과 재생 실험이 같은 Analyzer를 쓴다."""
from dataclasses import dataclass, field

from netdiag.analysis.hysteresis import Hysteresis
from netdiag.analysis.rules import WARMUP, Verdict, diagnose
from netdiag.analysis.stats import stats_options, window_stats
from netdiag.analysis.status import evaluate


@dataclass
class WindowResult:
    ts: float
    stats: dict
    status: dict
    raw: Verdict
    verdict: str                 # 히스테리시스 적용 후 확정 판정
    confidence: str = None
    changed: bool = False
    previous: str = None
    reasons: list = field(default_factory=list)


def detect_availability(stats):
    """ping이 막힌 네트워크인지 판단. ping은 전부 실패하는데 DNS/TCP는 되면 '막힘'으로 본다."""
    other_ok = (stats.get("dns_fail_pct") is not None and stats["dns_fail_pct"] < 100) or \
               (stats.get("tcp_fail_pct") is not None and stats["tcp_fail_pct"] < 100)

    def ok(loss, sent):
        if not sent or sent < 10:
            return True
        return not (loss is not None and loss >= 100 and other_ok)

    return {"gw": ok(stats.get("gw_loss_pct"), stats.get("gw_sent")),
            "ext": ok(stats.get("ext_loss_pct"), stats.get("ext_sent")),
            "isp": ok(stats.get("isp_loss_pct"), stats.get("isp_sent"))}     # config-v5


class Analyzer:
    def __init__(self, cfg, baseline_stats, availability=None):
        """baseline_stats: {metric: {median, p90, ...}}. None이면 cfg의 default_baseline 사용."""
        self.cfg = cfg
        self.uses_default = baseline_stats is None
        self.baseline = baseline_stats if baseline_stats is not None else {
            k: v for k, v in cfg["default_baseline"].items() if not k.startswith("_")}
        self.availability = availability     # None이면 첫 윈도우에서 자동 판단
        self.forced_unknown = set()          # 'ext'·'isp': 대상이 기준과 달라짐 -> 그 ping 지표 '모름'
        self.hyst = Hysteresis(cfg["hysteresis_n"])
        self.start_ts = None

    def reset(self):
        """네트워크가 바뀌거나 절전에서 깨어났을 때. (forced_unknown 은 유지: 대상은 그대로 바뀐 상태)"""
        self.hyst.reset()
        self.start_ts = None

    def mark_unavailable(self, part):
        """이후 윈도우에서 part('gw' | 'ext') 의 ping 지표를 '모름'으로 (ping 이 막힌 것과 같은 처리)."""
        self.forced_unknown.add(part)

    def _effective_availability(self):
        avail = dict(self.availability or {"gw": True, "ext": True, "isp": True})
        for p in self.forced_unknown:
            avail[p] = False
        return avail

    def step(self, window, now):
        if self.start_ts is None:
            self.start_ts = now
        stats = window_stats(window, **stats_options(self.cfg))

        if now - self.start_ts < self.cfg["warmup_sec"] - 1e-9:
            raw = Verdict(WARMUP)
            return WindowResult(now, stats, {}, raw, WARMUP)

        if self.availability is None:
            self.availability = detect_availability(stats)

        avail = self._effective_availability()
        status = evaluate(stats, self.baseline, self.cfg, avail)
        raw = diagnose(stats, status, self.cfg, avail)
        if raw.detail.get("weak_signal"):       # 설명용: 수신 링크 속도 (평소 -> 지금)
            raw.detail["rx_rate"] = stats.get("rx_rate_med")
            raw.detail["rx_rate_base"] = (self.baseline.get("rx_rate_med") or {}).get("median")
        confirmed, changed, prev = self.hyst.update(raw.label)
        conf = raw.confidence if confirmed == raw.label else None
        return WindowResult(now, stats, status, raw, confirmed or WARMUP, conf, changed, prev,
                            raw.reasons(status))
