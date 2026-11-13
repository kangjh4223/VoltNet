from netdiag.analysis.hysteresis import Hysteresis
from netdiag.analysis.rules import (CONGESTION, DISCONNECTED, DNS, ISP, NORMAL, OWN_TRAFFIC,
                                    WEAK_SIGNAL, diagnose)
from netdiag.analysis.stats import percentile, window_stats
from netdiag.analysis.status import BAD, OK, UNKNOWN, VERY_BAD, evaluate, level_for
from netdiag.config import load_config
from netdiag.models import PingResult, WindowData

CFG = load_config()
BASE = {
    "gw_rtt_p90": {"median": 3, "p90": 6}, "gw_loss_pct": {"median": 0, "p90": 0},
    "gw_jitter": {"median": 1, "p90": 2}, "ext_rtt_p90": {"median": 33, "p90": 48},
    "ext_loss_pct": {"median": 0, "p90": 0}, "rssi_med": {"median": -55, "p90": -53},
    "dns_med": {"median": 15, "p90": 22}, "tcp_med": {"median": 36, "p90": 45},
}
NORMAL_STATS = {"gw_rtt_p90": 5, "gw_loss_pct": 0, "gw_jitter": 1, "ext_rtt_p90": 40, "ext_loss_pct": 0,
                "rssi_med": -56, "dns_med": 16, "dns_fail_pct": 0, "tcp_med": 38, "bg_mbps": 0.4,
                "connected": True}


def run(**over):
    stats = {**NORMAL_STATS, **over}
    status = evaluate(stats, BASE, CFG)
    return diagnose(stats, status, CFG).label


def test_percentile():
    assert percentile([1, 2, 3, 4, 5], 50) == 3
    assert percentile([], 90) is None


def test_ratio_needs_both_ratio_and_abs():
    rule = CFG["metrics"]["gw_rtt_p90"]
    assert level_for(13, BASE["gw_rtt_p90"], rule) == OK        # 2배는 넘지만 +10ms 미만
    assert level_for(16, BASE["gw_rtt_p90"], rule) == BAD
    assert level_for(40, BASE["gw_rtt_p90"], rule) == VERY_BAD


def test_rssi_floor():
    assert level_for(-76, None, CFG["metrics"]["rssi_med"]) == VERY_BAD


def test_rules_each_cause():
    assert run() == NORMAL
    assert run(gw_loss_pct=100) == DISCONNECTED
    assert run(connected=False) == DISCONNECTED
    assert run(rssi_med=-70, gw_rtt_p90=25) == WEAK_SIGNAL
    assert run(bg_mbps=15, gw_rtt_p90=25, ext_rtt_p90=120) == OWN_TRAFFIC
    assert run(gw_rtt_p90=48, gw_loss_pct=7, gw_jitter=14) == CONGESTION
    assert run(ext_rtt_p90=120) == ISP
    assert run(dns_med=300) == DNS


def test_unavailable_gw_ping_is_unknown_not_disconnect():
    stats = {**NORMAL_STATS, "gw_rtt_p90": None, "gw_loss_pct": 100, "gw_jitter": None}
    avail = {"gw": False, "ext": True}
    status = evaluate(stats, BASE, CFG, avail)
    assert status["gw_loss_pct"]["level"] == UNKNOWN
    assert diagnose(stats, status, CFG, avail).label == NORMAL


def test_hysteresis():
    h = Hysteresis(3)
    assert h.update(NORMAL)[0] == NORMAL               # 첫 '정상'은 바로 확정
    assert h.update(CONGESTION)[0] == NORMAL
    assert h.update(CONGESTION)[0] == NORMAL
    confirmed, changed, prev = h.update(CONGESTION)
    assert (confirmed, changed, prev) == (CONGESTION, True, NORMAL)
    assert h.update(NORMAL)[0] == CONGESTION            # 한 번 정상으로는 안 돌아감


def test_window_stats_loss_uses_sent_count():
    w = WindowData(0, 60, gw=[PingResult("gw", i, i, None if i % 10 == 0 else 3.0) for i in range(1, 51)])
    s = window_stats(w)
    assert s["gw_sent"] == 50 and s["gw_loss_pct"] == 10.0
