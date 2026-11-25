"""config-v5 (2026-11-26): 통신사 구간 측정 — 대상 고르기(순수), 위치 상세(판정 이름은 그대로), 저장·재생."""
import queue

from netdiag.analysis.analyzer import Analyzer
from netdiag.analysis.rules import ISP, DNS, NORMAL, diagnose, dns_location, isp_location
from netdiag.analysis.status import evaluate
from netdiag.baseline.service import compute_baseline
from netdiag.config import load_config
from netdiag.pipeline.window import iter_windows
from netdiag.probes import isp as P
from netdiag.probes.sim import generate

CFG = load_config()


# ---------------------------------------------------------------- 대상 고르기
def test_public_ipv4():
    assert P.is_public_ipv4("219.250.36.130") and P.is_public_ipv4("175.125.124.1")
    for ip in ("192.168.35.1", "10.45.251.30", "172.16.0.1", "100.80.58.21", "127.0.0.1", "169.254.1.1",
               "224.0.0.1", "0.0.0.0", "nope", "", None):
        assert not P.is_public_ipv4(ip), ip


def test_choose_isp_target_order():
    hops = [(1, "192.168.35.1", 1), (2, None, None), (3, "175.125.124.1", 2), (4, "100.80.58.21", 2),
            (8, "72.14.203.90", 33)]           # 11-26 실측 경로 (SK브로드밴드)
    assert P.first_public_hop(hops) == "175.125.124.1"
    # 1. 어댑터가 통신사 DNS 를 바로 받음
    assert P.choose_isp_target(["210.220.163.82", "219.250.36.130"], "SK브로드밴드", hops) == ("210.220.163.82", "dns")
    # 2. 공유기가 DNS 를 대신 줌 → 통신사 이름으로 알려진 DNS
    assert P.choose_isp_target(["192.168.35.1"], "KT", hops) == ("168.126.63.1", "known_dns")
    # 3. 통신사도 모름 → 경로 찾기의 통신사 입구 (DNS 질의는 안 함)
    assert P.choose_isp_target(["192.168.35.1"], None, hops) == ("175.125.124.1", "hop")
    # 공용 DNS(8.8.8.8 등)를 직접 넣어 둔 경우는 통신사 DNS 로 보지 않음
    assert P.choose_isp_target(["8.8.8.8", "1.1.1.1"], None, hops) == ("175.125.124.1", "hop")
    assert P.choose_isp_target([], None, None) == (None, None)
    assert P.sends_dns("dns") and P.sends_dns("known_dns") and not P.sends_dns("hop")


def test_live_pick_isp_without_network(monkeypatch):
    """실제 측정: 어댑터 DNS 가 사설이고 통신사도 모르면 경로 찾기로 통신사 입구를 고르고, 대상을 ProbeNote 로 알림."""
    from netdiag.models import ProbeNote
    from netdiag.probes import live
    started = []
    ps = live.LiveProbeSet()
    ps.out = queue.Queue()
    ps._dns_servers = ["192.168.0.1"]
    monkeypatch.setattr(live.winapi, "trace_route", lambda dest, max_hops=10: [(1, "192.168.0.1", 1), (2, "61.78.1.1", 3)])
    monkeypatch.setattr(ps, "_start_stream", lambda target, host: started.append((target, host)))
    ps._pick_isp()
    assert started == [("isp", "61.78.1.1")] and (ps.isp_target, ps.isp_kind) == ("61.78.1.1", "hop")
    note = ps.out.get_nowait()
    assert isinstance(note, ProbeNote) and note.isp_target == "61.78.1.1" and note.isp_kind == "hop"
    assert "통신사 입구" in note.message


# ---------------------------------------------------------------- 위치 상세 (판정 이름은 그대로)
def _status(**levels):
    return {m: {"level": lv} for m, lv in levels.items()}


def test_isp_and_dns_location():
    assert isp_location(_status(isp_rtt_p90="bad", isp_loss_pct="ok")) == {"isp_network": True}
    assert isp_location(_status(isp_rtt_p90="ok", isp_loss_pct="ok")) == {"outside_isp": True}
    assert isp_location(_status(isp_rtt_p90="unknown", isp_loss_pct="ok")) == {}
    assert isp_location({}) == {}                                  # 예전 기준점·설정 (통신사 지표 없음)
    assert dns_location(_status(isp_dns_med="ok")) == {"current_dns": True}
    assert dns_location(_status(isp_dns_med="very_bad")) == {"isp_dns": True}
    assert dns_location(_status(isp_dns_med="unknown")) == {}


def _baseline():
    items, _ = generate([("normal", 600)], 0, seed=3)
    return compute_baseline(items, CFG)


def _last(scenario, base, cfg=CFG):
    items, _ = generate([(scenario, 150)], 10000, seed=5)
    an = Analyzer(cfg, base.stats, base.availability)
    return [an.step(w, t) for t, w in iter_windows(items, 60, 5)][-1]


def test_sim_scenarios_get_location_detail_with_same_labels():
    base = _baseline()
    assert {k for k in base.stats if k.startswith("isp")} == {"isp_rtt_p90", "isp_loss_pct", "isp_dns_med"}
    assert base.availability["isp"] is True
    r = _last("isp", base)                                         # 통신사 망·집 회선
    assert r.verdict == ISP and r.raw.detail.get("isp_network") and not r.raw.detail.get("outside_isp")
    r = _last("outside", base)                                     # 통신사 바깥 (통신사 구간은 멀쩡)
    assert r.verdict == ISP and r.raw.detail.get("outside_isp")
    r = _last("dns", base)                                         # 지금 쓰는 DNS 만 느림
    assert r.verdict == DNS and r.raw.detail.get("current_dns")
    assert _last("normal", base).verdict == NORMAL


def test_isp_metrics_never_change_the_label():
    """위치 지표만 나빠도(통신사 장비가 ping 을 미룸) 판정은 정상 — 증상으로 세지 않음."""
    stats = {"isp_rtt_p90": 400.0, "isp_loss_pct": 30.0, "isp_dns_med": 900.0, "connected": True}
    base = {"isp_rtt_p90": {"median": 5, "p90": 9}, "isp_loss_pct": {"median": 0, "p90": 0},
            "isp_dns_med": {"median": 10, "p90": 15}}
    status = evaluate(stats, base, CFG)
    assert status["isp_rtt_p90"]["level"] == "very_bad"
    assert diagnose(stats, status, CFG).label == NORMAL


def test_isp_unknown_when_ping_blocked_or_target_differs():
    base = _baseline()
    an = Analyzer(CFG, base.stats, {"gw": True, "ext": True, "isp": False})      # 기준점에서 통신사 ping 막힘
    items, _ = generate([("isp", 150)], 10000, seed=5)
    r = [an.step(w, t) for t, w in iter_windows(items, 60, 5)][-1]
    assert r.status["isp_rtt_p90"]["level"] == "unknown" and r.verdict == ISP
    assert "isp_network" not in r.raw.detail and "outside_isp" not in r.raw.detail
    an = Analyzer(CFG, base.stats, base.availability)
    an.mark_unavailable("isp")                                     # 진단 중 대상이 기준점과 달라짐
    r = [an.step(w, t) for t, w in iter_windows(items, 60, 5)][-1]
    assert r.status["isp_loss_pct"]["level"] == "unknown"


def test_old_config_without_isp_metrics_replays_unchanged():
    """v4 이하 세션 설정(통신사 지표 없음)으로 재생하면 위치 상세 없이 예전과 같다."""
    import copy
    old = copy.deepcopy(CFG)
    for m in ("isp_rtt_p90", "isp_loss_pct", "isp_dns_med"):
        old["metrics"].pop(m)
    r = _last("isp", _baseline(), old)
    assert r.verdict == ISP and not any(k in r.raw.detail for k in ("isp_network", "outside_isp"))


# ---------------------------------------------------------------- 저장·재생
def test_storage_roundtrip_and_baseline_keeps_isp_target():
    from netdiag.storage.db import Storage
    st = Storage(":memory:")
    sid = st.create_session("baseline", CFG)
    st.set_session_isp_target(sid, "219.250.36.130", "dns")
    items, _ = generate([("normal", 30)], 1000.0, seed=2)
    st.insert_items(sid, items)
    back = st.load_items(sid)
    assert sum(1 for x in back if getattr(x, "target", None) == "isp") == 30
    assert any(getattr(x, "isp_dns_ms", None) for x in back)
    bid = st.save_baseline("집", "집", "오후", "주말", "SIM", sid, {}, {"gw": True, "ext": True, "isp": False})
    b = st.get_baseline_by_id(bid)
    assert (b["isp_target"], b["isp_kind"], b["isp_ping_ok"]) == ("219.250.36.130", "dns", 0)


def test_replay_marks_isp_unknown_when_target_differs():
    from netdiag.storage.db import Storage
    from netdiag.tools.replay import session_baseline as baseline_for
    st = Storage(":memory:")
    bsid = st.create_session("baseline", CFG, isp_target="219.250.36.130", isp_kind="dns")
    bid = st.save_baseline("집", "집", "오후", "주말", "SIM", bsid, {}, {"gw": True, "ext": True})
    same = st.create_session("diagnosis", CFG, baseline_id=bid, isp_target="219.250.36.130", isp_kind="dns")
    other = st.create_session("diagnosis", CFG, baseline_id=bid, isp_target="175.125.124.1", isp_kind="hop")
    assert baseline_for(st, st.get_session(same))[1]["isp"] is True
    assert baseline_for(st, st.get_session(other))[1]["isp"] is False
