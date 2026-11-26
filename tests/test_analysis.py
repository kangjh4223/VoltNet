import pytest

from netdiag.analysis.hysteresis import Hysteresis
from netdiag.analysis.rules import (CONGESTION, DISCONNECTED, DNS, ISP, NORMAL, OWN_TRAFFIC,
                                    UNCERTAIN, WEAK_SIGNAL, diagnose)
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


def test_rssi_drop_from_strong_signal_is_still_ok():
    """기준 -34 에서 -44 로 10dB 떨어져도 -44 는 아주 좋은 신호라 정상."""
    rule, base = CFG["metrics"]["rssi_med"], {"median": -34, "p90": -34}
    assert level_for(-44, base, rule) == OK
    assert level_for(-50, base, rule) == OK         # 16dB 하락이어도 -65 보다 좋으면 정상
    assert level_for(-66, base, rule) == BAD        # 크게 떨어지고 -65 이하
    stats = {**NORMAL_STATS, "rssi_med": -44, "gw_rtt_p90": 25}   # 공유기 지표가 나빠도
    status = evaluate(stats, {**BASE, "rssi_med": base}, CFG)
    assert status["rssi_med"]["level"] == OK
    assert diagnose(stats, status, CFG).label == CONGESTION      # '신호 약함'이 아니라 혼잡


def test_rssi_drop_below_limit_is_bad():
    """기준 -50 에서 -66 이면 나쁨 (16dB 하락 AND -65 이하)."""
    rule, base = CFG["metrics"]["rssi_med"], {"median": -50, "p90": -50}
    assert level_for(-66, base, rule) == BAD
    assert level_for(-62, base, rule) == OK          # 12dB 하락이지만 -65 보다 좋음
    assert level_for(-65, base, rule) == BAD         # 경계값 -65 는 '이하'라 포함
    assert level_for(-58, base, rule) == OK          # 8dB 하락은 원래 정상
    assert level_for(-74, base, rule) == BAD         # 매우 나쁨은 -75 이하부터
    assert level_for(-75, base, rule) == VERY_BAD    # floor
    stats = {**NORMAL_STATS, "rssi_med": -66, "gw_rtt_p90": 25}
    status = evaluate(stats, {**BASE, "rssi_med": base}, CFG)
    assert diagnose(stats, status, CFG).label == WEAK_SIGNAL     # 신호 나쁨 + 공유기 나쁨


def test_rules_each_cause():
    assert run() == NORMAL
    assert run(gw_loss_pct=100) == DISCONNECTED
    assert run(connected=False) == DISCONNECTED
    assert run(rssi_med=-70, gw_rtt_p90=25) == WEAK_SIGNAL
    assert run(bg_mbps=15, gw_rtt_p90=25, ext_rtt_p90=120) == OWN_TRAFFIC
    assert run(gw_rtt_p90=48, gw_loss_pct=7, gw_jitter=14) == CONGESTION
    assert run(ext_rtt_p90=120) == ISP
    assert run(dns_med=300) == DNS


def test_high_traffic_alone_is_normal_and_busy():
    """다운로드 17Mbps 인데 RTT 는 평소 그대로 -> 정상 (빠른 회선이라 포화되지 않음)."""
    stats = {**NORMAL_STATS, "bg_mbps": 17}
    status = evaluate(stats, BASE, CFG)
    assert status["bg_mbps"]["level"] == VERY_BAD           # 지표 자체는 높다고 표시
    v = diagnose(stats, status, CFG)
    assert v.label == NORMAL and v.detail == {"busy": True}
    assert diagnose(NORMAL_STATS, evaluate(NORMAL_STATS, BASE, CFG), CFG).detail == {}


def test_high_traffic_with_rtt_bad_is_still_own_traffic():
    assert run(bg_mbps=17, gw_rtt_p90=25) == OWN_TRAFFIC
    assert run(bg_mbps=17, ext_rtt_p90=120) == OWN_TRAFFIC


CFG_RTT = {**CFG, "rules": {**CFG["rules"], "own_traffic_symptoms": "rtt"}}    # v1~v3 규칙


def test_uncertain_evidence_excludes_traffic():
    """복합·불확실의 근거에는 증상 지표만 (배경 트래픽은 빠짐). v1~v3 규칙(rtt)에서 트래픽 + TCP 만 나쁨."""
    stats = {**NORMAL_STATS, "bg_mbps": 17, "tcp_med": 200}    # TCP 만 나쁨 (외부 ping 은 정상)
    status = evaluate(stats, BASE, CFG_RTT)
    v = diagnose(stats, status, CFG_RTT)
    assert v.label == UNCERTAIN and v.evidence == ["tcp_med"]
    assert diagnose(stats, status, {**CFG, "rules": {k: v for k, v in CFG["rules"].items()
                                                     if k != "own_traffic_symptoms"}}).label == UNCERTAIN   # 칸 없음 = rtt


@pytest.mark.parametrize("over, old", [
    ({"dns_med": 116, "tcp_med": 145}, DNS),       # 세션 72 (도서관): ping 그대로, DNS·TCP 만 느려짐
    ({"ext_loss_pct": 13}, ISP),                   # 세션 77 (집): RTT 그대로, 외부 ping 만 끊김
    ({"tcp_med": 200}, UNCERTAIN),
    ({"gw_jitter": 30}, CONGESTION),
])
def test_v4_own_traffic_any_symptom(over, old):
    """config-v4: 노트북이 많이 쓰는 중에 성능 지표가 하나라도 나빠지면 '내 트래픽 포화' (v1~v3 는 RTT 만 봐서 다른 곳 탓)."""
    stats = {**NORMAL_STATS, "bg_mbps": 86, **over}
    status = evaluate(stats, BASE, CFG)
    v = diagnose(stats, status, CFG)
    assert CFG["rules"]["own_traffic_symptoms"] == "any"
    assert v.label == OWN_TRAFFIC and v.evidence[0] == "bg_mbps" and set(over) <= set(v.evidence)
    assert diagnose(stats, evaluate(stats, BASE, CFG_RTT), CFG_RTT).label == old


def test_v4_traffic_alone_is_still_normal_and_other_device_is_isp():
    status = evaluate({**NORMAL_STATS, "bg_mbps": 86}, BASE, CFG)
    v = diagnose({**NORMAL_STATS, "bg_mbps": 86}, status, CFG)
    assert v.label == NORMAL and v.detail.get("busy")            # 많이 쓰지만 아무것도 안 느려짐 = 정상(사용 중)
    stats = {**NORMAL_STATS, "bg_mbps": 0.4, "ext_loss_pct": 18}  # 다른 기기(휴대폰) 다운로드: 노트북 트래픽 낮음
    assert diagnose(stats, evaluate(stats, BASE, CFG), CFG).label == ISP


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


# ---------------------------------------------------------------- 상황 재현 확인 (측정값만)
from netdiag.analysis import reproduction as rp  # noqa: E402

HOME = {**BASE, "gw_rtt_p90": {"median": 12, "p90": 15}, "ext_rtt_p90": {"median": 47, "p90": 50},
        "tcp_med": {"median": 46, "p90": 50}, "rssi_med": {"median": -34, "p90": -34}}


def test_repro_weak_signal():
    assert rp.check("신호 약함", {"rssi_med": -71}, HOME, CFG)[0] == rp.REPRODUCED
    status, note = rp.check("신호 약함", {"rssi_med": -58}, HOME, CFG)      # 멀어졌지만 -65 아래로 안 내려감
    assert status == rp.NOT_REPRODUCED and "-58dBm" in note and "-65dBm" in note
    assert rp.check("신호 약함", {"rssi_med": -65}, HOME, CFG)[0] == rp.REPRODUCED   # 경계 포함
    assert rp.check("신호 약함", {}, HOME, CFG)[0] == rp.NO_DATA


def test_repro_own_traffic():
    # 업로드 20Mbps + 공유기 RTT 40ms (경계 max(15x2, 15+10)=30 이상) -> 재현
    status, note = rp.check("내 트래픽 포화", {"bg_mbps": 20, "gw_rtt_p90": 40, "ext_rtt_p90": 52}, HOME, CFG)
    assert status == rp.REPRODUCED and "나쁨 경계 30ms" in note
    # 업로드해도 공유기·외부 RTT 가 기준 p90 안 -> 재현 실패 (빠른 회선)
    assert rp.check("내 트래픽 포화", {"bg_mbps": 60, "gw_rtt_p90": 14, "ext_rtt_p90": 49},
                    HOME, CFG)[0] == rp.NOT_REPRODUCED
    # RTT 는 나쁜데 트래픽이 낮음 -> 내 트래픽 때문이 아님
    assert rp.check("내 트래픽 포화", {"bg_mbps": 1, "gw_rtt_p90": 40, "ext_rtt_p90": 52},
                    HOME, CFG)[0] == rp.NOT_REPRODUCED
    # 외부 RTT 만 나빠도 재현 (경계 max(50x1.5, 50+20)=75)
    assert rp.check("내 트래픽 포화", {"bg_mbps": 20, "gw_rtt_p90": 14, "ext_rtt_p90": 80},
                    HOME, CFG)[0] == rp.REPRODUCED


def test_repro_own_traffic_uses_tcp_when_ext_unknown():
    stats = {"bg_mbps": 20, "gw_rtt_p90": 14, "ext_rtt_p90": 500, "tcp_med": 140}
    status, note = rp.check("내 트래픽 포화", stats, HOME, CFG, {"gw": True, "ext": False})
    assert status == rp.REPRODUCED and "TCP 연결" in note and "외부 RTT" not in note
    stats["tcp_med"] = 48
    assert rp.check("내 트래픽 포화", stats, HOME, CFG, {"gw": True, "ext": False})[0] == rp.NOT_REPRODUCED


def test_repro_other_labels_not_checked_and_summarize():
    assert rp.check("정상", {"rssi_med": -40}, HOME, CFG)[0] == rp.NOT_CHECKED
    assert rp.check("신호 약함", {"rssi_med": -70}, None, CFG)[0] == rp.REPRODUCED   # 기준 없음 -> 일반 기준값
    s = rp.summarize([{"rssi_med": -70, "connected": True, "bg_mbps": None},
                      {"rssi_med": -72, "connected": True, "bg_mbps": 4.0},
                      {"rssi_med": -74, "connected": False, "bg_mbps": 6.0}])
    assert s["rssi_med"] == -72 and s["bg_mbps"] == 5.0 and s["connected"] is None


# ---------------------------------------------------------------- 신호는 맥락 지표 (1차 실험에서 발견)
B52 = {**BASE, "rssi_med": {"median": -52, "p90": -52}}     # 신호 % 환산 기준 (95% ≈ -52.5)


def _diag(**over):
    stats = {**NORMAL_STATS, **over}
    return diagnose(stats, evaluate(stats, B52, CFG), CFG)


def test_weak_signal_alone_is_normal_with_flag():
    v = _diag(rssi_med=-70)                                   # 18dB 하락, -65 이하 = '나쁨', RTT 정상
    assert v.label == NORMAL and v.detail == {"weak_signal": True}


def test_very_weak_signal_alone_is_weak_signal():
    assert _diag(rssi_med=-76).label == WEAK_SIGNAL           # -75 이하 = '매우 나쁨'은 단독으로도


def test_weak_signal_with_gw_bad_is_weak_signal():
    assert _diag(rssi_med=-70, gw_rtt_p90=25).label == WEAK_SIGNAL
    assert _diag(rssi_med=-70, bg_mbps=17).detail == {"weak_signal": True, "busy": True}


def test_window_stats_rssi_source():
    from netdiag.models import SlowSample
    stale = [SlowSample(ts=i, rssi_dbm=-39, signal_pct=60, rx_rate_mbps=r) for i, r in enumerate((324, 360, 432))]
    w = WindowData(0, 60, slow=stale)
    assert window_stats(w)["rssi_med"] == -70                     # 기본 = 신호 % 환산
    assert window_stats(w, "netsh_rssi")["rssi_med"] == -39       # 예전 방식 (멈춘 값)
    assert window_stats(w)["rx_rate_med"] == 360
    no_pct = WindowData(0, 60, slow=[SlowSample(ts=0, rssi_dbm=-60)])   # 시뮬레이션·예전 데이터
    assert window_stats(no_pct)["rssi_med"] == -60


def test_rssi_source_config_is_validated():
    from netdiag.analysis.stats import rssi_source
    assert rssi_source(CFG) == "signal_pct" and rssi_source({}) == "signal_pct"
    with pytest.raises(ValueError):
        rssi_source({"rssi_source": "bogus"})


def test_analyzer_adds_link_rate_to_weak_signal_detail():
    from netdiag.analysis.analyzer import Analyzer
    from netdiag.models import SlowSample
    base = {**B52, "rx_rate_med": {"median": 1201, "p90": 1201}}
    an = Analyzer({**CFG, "warmup_sec": 0}, base, {"gw": True, "ext": True})
    gw = [PingResult("gw", i, i, 3.0) for i in range(1, 61)]
    ext = [PingResult("ext", i, i, 40.0) for i in range(1, 61)]
    slow = [SlowSample(ts=i * 5, connected=True, rssi_dbm=-39, signal_pct=60, rx_rate_mbps=324,
                       dns_ms=15, dns_ok=True, tcp_ms=38, tcp_ok=True) for i in range(12)]
    r = an.step(WindowData(0, 60, gw=gw, ext=ext, slow=slow), 60)
    assert r.raw.label == NORMAL
    assert r.raw.detail == {"weak_signal": True, "rx_rate": 324, "rx_rate_base": 1201}


# ---------------------------------------------------------------- 트래픽 p90, 지터 계산 방식
def test_bg_mbps_is_p90_of_one_second_values():
    from netdiag.models import TrafficSample
    # 60초 중 앞 50초는 조용, 뒤 10초만 다운로드 20Mbps: 평균이면 3.3, p90 이면 다운로드를 바로 반영
    tr = [TrafficSample(i, 0.0, 0.0) for i in range(50)] + [TrafficSample(50 + i, 20000.0, 0.0) for i in range(10)]
    s = window_stats(WindowData(0, 60, traffic=tr))
    assert s["bg_mbps"] == pytest.approx(20.0)            # 위쪽 10% 안에 들어오면 바로 반영 (끝나는 쪽도 같은 방식)
    tr5 = [TrafficSample(i, 0.0, 0.0) for i in range(55)] + [TrafficSample(55 + i, 20000.0, 0.0) for i in range(5)]
    assert window_stats(WindowData(0, 60, traffic=tr5))["bg_mbps"] < 3     # 5초짜리 순간 트래픽은 아직 반영 안 됨
    quiet = window_stats(WindowData(0, 60, traffic=[TrafficSample(i, 100.0, 50.0) for i in range(60)]))
    assert quiet["bg_mbps"] == pytest.approx(0.15)


def test_jitter_methods_and_outlier():
    from netdiag.analysis.stats import jitter_of, stats_options
    rtts = [5.0, 6.0] * 30
    rtts[30] = 294.0                                       # 공유기 ping 하나가 튐 (세션 8)
    mean, med, trim = (jitter_of(rtts, m) for m in ("mean", "median", "trim10"))
    assert mean > 10 and med == 1.0 and trim == pytest.approx(1.0)
    assert jitter_of([5.0]) is None
    assert stats_options(CFG) == {"rssi_src": "signal_pct", "jitter": CFG["jitter_method"]}
    with pytest.raises(ValueError):
        stats_options({"jitter_method": "max"})
    w = WindowData(0, 60, gw=[PingResult("gw", i + 1, i, r) for i, r in enumerate(rtts)])
    assert window_stats(w, jitter="median")["gw_jitter"] == 1.0


def test_baseline_excludes_windows_by_traffic_p90():
    import dataclasses
    import time as _t

    from netdiag.baseline.service import compute_baseline
    from netdiag.models import TrafficSample
    from netdiag.probes.sim import generate
    items, _ = generate([("normal", 600)], _t.time() - 2000, seed=3)
    t0 = min(x.ts for x in items)
    # 5분 동안 10초에 한 번 1초짜리 20Mbps: 평균은 0.7 정도지만 p90 은 높지 않음 / 3분 연속 다운로드는 p90 이 높음
    bursty = [dataclasses.replace(x, rx_kbps=20000.0) if isinstance(x, TrafficSample) and 200 <= x.ts - t0 < 380
              else x for x in items]
    res = compute_baseline(bursty, CFG)
    assert res.windows_excluded > 0 and res.ok


# ---------------------------------------------------------------- config-v5 구간 비교 (2·4번 예외)
def diag(**over):
    stats = {**NORMAL_STATS, **over}
    return diagnose(stats, evaluate(stats, BASE, CFG), CFG)


def test_v5_isp_with_gw_spikes_is_isp_not_congestion():
    """3단계: 회선이 막히면 공유기 응답도 가끔 튀어 '나쁨'(16 ms 이상) → v4 는 혼잡. 바깥 증가가 압도적이면 회선."""
    v = diag(gw_rtt_p90=20, ext_rtt_p90=250)          # Wi-Fi +17, 바깥 (250-20)-(33-3) = +200
    assert v.label == ISP and v.detail["segment"] == {"wifi_ms": 17, "outside_ms": 200}
    assert v.evidence == ["ext_rtt_p90"]
    v4 = {**CFG, "rules": {k: x for k, x in CFG["rules"].items() if not k.startswith("segment")}}
    stats = {**NORMAL_STATS, "gw_rtt_p90": 20, "ext_rtt_p90": 250}
    assert diagnose(stats, evaluate(stats, BASE, v4), v4).label == CONGESTION    # 칸이 없으면 v4 그대로


def test_v5_real_congestion_stays_congestion():
    assert diag(gw_rtt_p90=454, gw_jitter=60, ext_rtt_p90=480).label == CONGESTION   # 바깥은 그대로 (+-4)
    assert diag(gw_rtt_p90=60, ext_rtt_p90=100).label == CONGESTION     # 둘 다 비슷하게: 바깥 +10 < 2 x 57
    assert diag(gw_rtt_p90=30).label == CONGESTION                     # 외부는 정상


def test_v5_gw_loss_bad_stays_congestion():
    assert diag(gw_rtt_p90=20, gw_loss_pct=8, ext_rtt_p90=250).label == CONGESTION   # 무선에서 사라짐


def test_v5_outside_must_be_large_enough():
    """외부 손실만 나쁘고 바깥 RTT 증가가 segment_min_ms 미만이면 예외 없음 (지금처럼 가까운 구간)."""
    assert diag(gw_jitter=30, ext_loss_pct=10).label == CONGESTION


def test_v5_weak_signal_with_outside_dominant_is_isp_with_warning():
    v = diag(rssi_med=-70, ext_rtt_p90=200)                # 신호 나쁨 + 공유기 정상 + 바깥만 크게
    assert v.label == ISP and v.detail.get("weak_signal") and v.detail["segment"]["outside_ms"] > 100
    assert diag(rssi_med=-70, gw_rtt_p90=25).label == WEAK_SIGNAL               # 공유기 쪽이 나쁨
    assert diag(rssi_med=-80, ext_rtt_p90=200).label == WEAK_SIGNAL             # 매우 나쁨은 그대로


def test_v5_unknown_ext_ping_has_no_exception():
    stats = {**NORMAL_STATS, "gw_rtt_p90": 20, "ext_rtt_p90": 250}
    status = evaluate(stats, BASE, CFG, {"gw": True, "ext": False})
    assert diagnose(stats, status, CFG, {"gw": True, "ext": False}).label == CONGESTION
