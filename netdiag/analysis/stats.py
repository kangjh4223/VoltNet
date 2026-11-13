"""윈도우 하나에서 지표를 계산한다."""

# 판정에 쓰는 지표 이름. thresholds.json의 metrics 키와 같다.
METRICS = [
    "gw_rtt_p90", "gw_loss_pct", "gw_jitter",
    "ext_rtt_p90", "ext_loss_pct",
    "rssi_med", "dns_med", "dns_fail_pct", "tcp_med", "bg_mbps",
]


def percentile(values, q):
    """선형 보간 백분위수. q는 0~100. 값이 없으면 None."""
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return None
    if len(vals) == 1:
        return float(vals[0])
    k = (len(vals) - 1) * q / 100.0
    lo = int(k)
    hi = min(lo + 1, len(vals) - 1)
    return float(vals[lo] + (vals[hi] - vals[lo]) * (k - lo))


def median(values):
    return percentile(values, 50)


def _ping_stats(results):
    """ping 응답 목록 -> (p90, 손실률, 지터, 보낸 개수)."""
    sent = len(results)
    if sent == 0:
        return None, None, None, 0
    ok = [r.rtt_ms for r in sorted(results, key=lambda r: r.seq) if r.rtt_ms is not None]
    loss = 100.0 * (sent - len(ok)) / sent
    p90 = percentile(ok, 90)
    jitter = (sum(abs(a - b) for a, b in zip(ok, ok[1:])) / (len(ok) - 1)) if len(ok) > 1 else None
    return p90, loss, jitter, sent


def _fail_pct(flags):
    tried = [f for f in flags if f is not None]
    if not tried:
        return None
    return 100.0 * sum(1 for f in tried if not f) / len(tried)


def window_stats(w):
    """WindowData -> 지표 딕셔너리. 측정값이 없으면 해당 지표는 None."""
    gw_p90, gw_loss, gw_jit, gw_sent = _ping_stats(w.gw)
    ext_p90, ext_loss, ext_jit, ext_sent = _ping_stats(w.ext)

    connected = None
    for s in reversed(w.slow):
        if s.connected is not None:
            connected = s.connected
            break

    bg = [((t.rx_kbps or 0) + (t.tx_kbps or 0)) / 1000.0
          for t in w.traffic if t.rx_kbps is not None or t.tx_kbps is not None]

    return {
        "gw_rtt_p90": gw_p90,
        "gw_loss_pct": gw_loss,
        "gw_jitter": gw_jit,
        "ext_rtt_p90": ext_p90,
        "ext_loss_pct": ext_loss,
        "rssi_med": median(s.rssi_dbm for s in w.slow),
        "dns_med": median(s.dns_ms for s in w.slow if s.dns_ok),
        "dns_fail_pct": _fail_pct(s.dns_ok for s in w.slow),
        "tcp_med": median(s.tcp_ms for s in w.slow if s.tcp_ok),
        "tcp_fail_pct": _fail_pct(s.tcp_ok for s in w.slow),
        "bg_mbps": (sum(bg) / len(bg)) if bg else None,
        "connected": connected,
        "gw_sent": gw_sent,
        "ext_sent": ext_sent,
        "slow_n": len(w.slow),
    }


def summarize_windows(stats_list):
    """여러 윈도우의 지표 -> 지표별 분포 요약 (기준 통계)."""
    out = {}
    for m in METRICS:
        vals = [s[m] for s in stats_list if s.get(m) is not None]
        if not vals:
            continue
        out[m] = {
            "n": len(vals),
            "median": median(vals),
            "p10": percentile(vals, 10),
            "p90": percentile(vals, 90),
            "max": max(vals),
        }
    return out
