"""통신사 구간 측정 (2026-11-26) — 대상 고르기(순수), 값 계산·저장·재생. 판정에는 아직 안 씀 (판정 담당 팀원 몫)."""
import queue

from netdiag.analysis.analyzer import Analyzer
from netdiag.analysis.rules import DNS, ISP, NORMAL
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
    monkeypatch.setattr(ps, "_start_peers", lambda: started.append(("peers", None)))     # 실제 ping 안 보냄
    ps._pick_isp()
    assert started == [("isp", "61.78.1.1"), ("peers", None)] and (ps.isp_target, ps.isp_kind) == ("61.78.1.1", "hop")
    note = ps.out.get_nowait()
    assert isinstance(note, ProbeNote) and note.isp_target == "61.78.1.1" and note.isp_kind == "hop"
    assert "통신사 입구" in note.message


# ---------------------------------------------------------------- 값은 재서 저장, 판정에는 안 씀
ISP_KEYS = ("isp_rtt_p90", "isp_loss_pct", "isp_dns_med")


def _baseline():
    items, _ = generate([("normal", 600)], 0, seed=3)
    return compute_baseline(items, CFG)


def _last(scenario, base):
    items, _ = generate([(scenario, 150)], 10000, seed=5)
    an = Analyzer(CFG, base.stats, base.availability)
    return [an.step(w, t) for t, w in iter_windows(items, 60, 5)][-1]


def test_isp_values_go_to_baseline_stats_as_info_only():
    base = _baseline()
    assert set(ISP_KEYS) <= set(base.stats)                         # 기준점 통계에 저장 (설명용 지표)
    assert base.availability["isp"] is True
    assert not any(k in CFG["metrics"] for k in ISP_KEYS)           # 판정 기준값은 없음
    r = _last("outside", base)
    assert r.stats["isp_rtt_p90"] is not None and r.stats["isp_dns_med"] is not None   # 윈도우마다 값은 계산
    assert not any(k in r.status for k in ISP_KEYS)                 # 지표 상태(판정)에는 안 들어감


def test_verdicts_unchanged_by_isp_measurement():
    """통신사 구간이 나쁘든(isp) 멀쩡하든(outside) 판정은 예전과 같고 위치 상세도 없음 (판정은 나중에 팀원이)."""
    base = _baseline()
    for scenario, label in (("isp", ISP), ("outside", ISP), ("dns", DNS), ("normal", NORMAL)):
        r = _last(scenario, base)
        assert r.verdict == label, scenario
        assert not any(k in r.raw.detail for k in ("isp_network", "outside_isp", "current_dns", "isp_dns"))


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


# ---------------------------------------------------------------- 다른 통신사 DNS (5초 간격 ping, 측정·저장만)
def test_peer_targets_exclude_own_isp():
    assert P.peer_targets("SK브로드밴드") == [("KT", "168.126.63.1"), ("LG유플러스", "164.124.101.2")]
    assert len(P.peer_targets(None)) == 3                                     # 내 통신사를 모르면 세 곳
    assert P.isp_of_dns("210.220.163.82") == "SK브로드밴드" and P.isp_of_dns("192.168.0.1") is None


def test_peer_values_aggregated_stored_and_not_judged():
    from netdiag.storage.db import Storage
    items, _ = generate([("normal", 70)], 0, seed=1)
    w = list(iter_windows(items, 60, 5))[-1][1]
    from netdiag.analysis.stats import INFO_METRICS, window_stats
    s = window_stats(w)
    assert s["peer_sent"] == 24 and s["peer_loss_pct"] == 0 and s["peer_rtt_p90"] is not None   # 1분에 2곳 x 12번
    assert {"peer_rtt_p90", "peer_loss_pct"} <= set(INFO_METRICS)
    assert not any(k.startswith("peer") for k in CFG["metrics"])               # 판정 기준값 없음
    st = Storage(":memory:")
    sid = st.create_session("diagnosis", CFG)
    st.insert_items(sid, items)
    st.set_session_peers(sid, "KT=168.126.63.1,LG유플러스=164.124.101.2")
    back = [x for x in st.load_items(sid) if getattr(x, "target", "").startswith("peer:")]
    assert {x.target for x in back} == {"peer:KT", "peer:LG유플러스"} and len(back) == 28
    assert st.get_session(sid)["peer_targets"].startswith("KT=")


def test_live_peer_loop_pings_each_peer(monkeypatch):
    from netdiag.probes import live

    class FakePinger:
        ok = True

        def __init__(self, ip):
            self.ip = ip

        def echo(self, timeout_ms=1000):
            return 6.0

        def close(self):
            pass

    ps = live.LiveProbeSet()
    ps.out = queue.Queue()
    monkeypatch.setattr(live.winapi, "Pinger", FakePinger)
    monkeypatch.setattr(ps._stop_evt, "wait", lambda t=None: ps._stop_evt.set())   # 한 바퀴만
    ps._peer_loop([("KT", "168.126.63.1"), ("LG유플러스", "164.124.101.2")])
    got = [ps.out.get_nowait() for _ in range(ps.out.qsize())]
    assert [(x.target, x.seq, x.rtt_ms) for x in got] == [("peer:KT", 1, 6.0), ("peer:LG유플러스", 1, 6.0)]
