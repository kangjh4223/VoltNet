"""기준 통계 계산 (순수 함수).

기준도 진단과 똑같이 '60초 윈도우를 5초씩 밀며' 지표를 계산하고, 그 분포를 기준으로 삼는다.
그래서 진단 때 '현재 윈도우 하나'와 '평소 윈도우들의 분포'를 같은 조건으로 비교한다.
"""
from dataclasses import dataclass

from netdiag.analysis.analyzer import detect_availability
from netdiag.analysis.stats import median, stats_options, summarize_windows, window_stats
from netdiag.pipeline.window import iter_windows


@dataclass
class BaselineResult:
    stats: dict              # {metric: {n, median, p10, p90, max}}
    ok: bool
    message: str
    availability: dict       # {'gw': bool, 'ext': bool}
    windows_used: int
    windows_excluded: int


def compute_baseline(items, cfg):
    bcfg = cfg["baseline"]
    opts = stats_options(cfg)
    all_stats = [window_stats(w, **opts) for _, w in
                 iter_windows(items, cfg["window_sec"], cfg["step_sec"])]
    # 윈도우가 덜 찬 앞부분은 버린다
    full = all_stats[int(cfg["window_sec"] / cfg["step_sec"]) - 1:]

    used, excluded = [], 0
    for s in full:
        if s.get("bg_mbps") is not None and s["bg_mbps"] > bcfg["exclude_bg_mbps"]:
            excluded += 1          # 측정 중 다운로드 등: 기준에서 뺀다 (bg_mbps = 1초 트래픽 p90, 판정과 같은 지표)
        else:
            used.append(s)

    if len(used) < bcfg["min_windows"]:
        return BaselineResult({}, False, f"유효한 윈도우가 부족해요 ({len(used)}개). "
                              "측정 중 인터넷 사용을 줄이고 다시 측정해 주세요.", {}, len(used), excluded)

    # ping이 막힌 네트워크인지: 기준 전체를 하나로 보고 판단
    whole = window_stats(_whole_window(items), **opts)
    availability = detect_availability(whole)

    ok, msg = stability_check(used, bcfg)
    return BaselineResult(summarize_windows(used), ok, msg, availability, len(used), excluded)


def stability_check(stats_list, bcfg):
    """앞 절반과 뒤 절반의 RTT 중앙값이 크게 다르면 불안정."""
    half = len(stats_list) // 2
    first, second = stats_list[:half], stats_list[half:]
    for m in ("gw_rtt_p90", "ext_rtt_p90"):
        a = median(s[m] for s in first)
        b = median(s[m] for s in second)
        if a is None or b is None:
            continue
        lo, hi = sorted((a, b))
        if hi > lo * bcfg["stability_max_ratio"] and hi - lo > bcfg["stability_abs_ms"]:
            return False, (f"측정 중 상태가 불안정했어요 ({m}: 앞 {a:.0f}ms → 뒤 {b:.0f}ms). "
                           "다시 측정해 주세요.")
    return True, "기준을 저장했어요."


def _whole_window(items):
    from netdiag.models import PingResult, SlowSample, TrafficSample, WindowData
    w = WindowData(start=0, end=0)
    for x in items:
        if isinstance(x, PingResult):
            if x.target.startswith("peer:"):
                w.peer.append(x)                                            # 다른 통신사 DNS
            else:
                {"gw": w.gw, "isp": w.isp}.get(x.target, w.ext).append(x)  # config-v5: 통신사 구간
        elif isinstance(x, SlowSample):
            w.slow.append(x)
        elif isinstance(x, TrafficSample):
            w.traffic.append(x)
    return w
