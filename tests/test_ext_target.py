"""외부 ping 대상(ext_target): 기준과 진단이 같은 대상을 쓰고, 달라지면 외부 ping 지표는 '모름'."""
import sqlite3
import time

from netdiag.analysis.analyzer import Analyzer
from netdiag.analysis.rules import ISP
from netdiag.analysis.status import UNKNOWN
from netdiag.baseline.service import compute_baseline
from netdiag.config import load_config
from netdiag.engine import Engine
from netdiag.models import PingResult, ProbeNote, SlowSample, WindowData
from netdiag.probes.sim import SimProbeSet, generate
from netdiag.storage.db import Storage
from netdiag.tools.replay import replay_session

CFG = load_config()
BASE = {
    "gw_rtt_p90": {"median": 3, "p90": 6}, "gw_loss_pct": {"median": 0, "p90": 0},
    "gw_jitter": {"median": 1, "p90": 2}, "ext_rtt_p90": {"median": 33, "p90": 48},
    "ext_loss_pct": {"median": 0, "p90": 0}, "rssi_med": {"median": -55, "p90": -53},
    "dns_med": {"median": 15, "p90": 22}, "tcp_med": {"median": 36, "p90": 45},
}


def _baseline(st, ext_target, name="집-오후-평일", seed=1):
    sid = st.create_session("baseline", CFG, place="집", ext_target=ext_target)
    items, _ = generate([("normal", 600)], time.time() - 2000, seed=seed)
    st.insert_items(sid, items)
    res = compute_baseline(st.load_items(sid), CFG)
    st.finish_session(sid, "completed", availability=res.availability)
    return st.save_baseline(name, "집", "오후", "평일", "SIM_WiFi", sid, res.stats, res.availability)


# ---------------------------------------------------------------- 저장

def test_migration_adds_ext_target_to_old_db(tmp_path):
    path = str(tmp_path / "old.db")
    st = Storage(path)
    st.conn.execute("ALTER TABLE baselines DROP COLUMN ext_target")    # 칸이 없던 예전 DB 흉내
    st.conn.execute("ALTER TABLE sessions DROP COLUMN ext_target")
    st.conn.execute("""INSERT INTO baselines(name, place, time_slot, day_type, created_at, updated_at)
                       VALUES ('집-새벽-주말', '집', '새벽', '주말', 0, 0)""")
    st.conn.commit()
    st.conn.close()

    st = Storage(path)
    assert st.get_baseline("집-새벽-주말")["ext_target"] == "8.8.8.8"
    cols = {r[1] for r in sqlite3.connect(path).execute("PRAGMA table_info(sessions)")}
    assert "ext_target" in cols
    Storage(path)                                      # 두 번 열어도 문제없음


def test_baseline_keeps_session_ext_target():
    st = Storage(":memory:")
    bid = _baseline(st, "1.1.1.1")
    assert st.get_baseline_by_id(bid)["ext_target"] == "1.1.1.1"
    bid2 = _baseline(st, "8.8.8.8", seed=2)            # 같은 이름으로 다시 측정 -> 교체
    assert bid2 == bid and st.get_baseline_by_id(bid)["ext_target"] == "8.8.8.8"


# ---------------------------------------------------------------- Engine

def test_diagnosis_starts_with_baseline_ext_target():
    st = Storage(":memory:")
    _baseline(st, "1.1.1.1")
    probes = SimProbeSet("normal", seed=1)
    cfg = {**CFG, "llm": {**CFG["llm"], "provider": "none"}}
    eng = Engine(st, cfg, lambda: probes)
    sid = eng.start_diagnosis("집-오후-평일")
    eng.stop()
    eng.wait(5)
    assert probes.ext_target == "1.1.1.1"
    assert st.get_session(sid)["ext_target"] == "1.1.1.1"


def _ctx(st, kind, baseline_target):
    sid = st.create_session(kind, CFG, ext_target=baseline_target)
    return {"session_id": sid, "kind": kind, "baseline": {"ext_target": baseline_target},
            "analyzer": Analyzer(CFG, BASE, {"gw": True, "ext": True})}


def test_switch_during_diagnosis_marks_ext_unknown():
    st = Storage(":memory:")
    eng = Engine(st, CFG, probe_factory=None)
    ctx = _ctx(st, "diagnosis", "8.8.8.8")
    eng._take_notes(ctx, [ProbeNote(time.time(), "외부 ping 대상을 1.1.1.1 로 바꿨어요.", ext_target="1.1.1.1")])
    assert ctx["analyzer"].forced_unknown == {"ext"}
    s = st.get_session(ctx["session_id"])
    assert s["ext_target"] == "1.1.1.1" and "모름" in s["note"] and "TCP" in s["note"]


def test_switch_back_to_baseline_target_or_in_baseline_is_not_unknown():
    st = Storage(":memory:")
    eng = Engine(st, CFG, probe_factory=None)
    ctx = _ctx(st, "diagnosis", "1.1.1.1")             # 기준과 같은 대상으로 바뀜
    eng._take_notes(ctx, [ProbeNote(time.time(), "바꿨어요.", ext_target="1.1.1.1")])
    assert not ctx["analyzer"].forced_unknown
    ctx = _ctx(st, "baseline", None)                    # 기준 측정 중에는 대상만 기록
    ctx["baseline"] = None
    eng._take_notes(ctx, [ProbeNote(time.time(), "바꿨어요.", ext_target="1.1.1.1")])
    assert st.get_session(ctx["session_id"])["ext_target"] == "1.1.1.1"


# ---------------------------------------------------------------- Analyzer

def _window(ext_rtt, tcp_ms):
    gw = [PingResult("gw", i, i, 3.0) for i in range(1, 61)]
    ext = [PingResult("ext", i, i, ext_rtt) for i in range(1, 61)]
    slow = [SlowSample(ts=i * 5, connected=True, rssi_dbm=-55, dns_ms=15, dns_ok=True, tcp_ms=tcp_ms, tcp_ok=True)
            for i in range(12)]
    return WindowData(0, 60, gw=gw, ext=ext, slow=slow)


def test_analyzer_ext_unknown_uses_tcp_instead():
    an = Analyzer({**CFG, "warmup_sec": 0}, BASE, {"gw": True, "ext": True})
    r = an.step(_window(ext_rtt=200, tcp_ms=40), 60)
    assert r.raw.label == ISP and "ext_rtt_p90" in r.raw.evidence

    an.mark_unavailable("ext")                          # 대상이 바뀜 -> 200ms 는 비교 불가
    r = an.step(_window(ext_rtt=200, tcp_ms=40), 65)
    assert r.status["ext_rtt_p90"]["level"] == UNKNOWN and r.status["ext_loss_pct"]["level"] == UNKNOWN
    assert r.raw.label == "정상"                        # TCP 는 평소와 같으니 정상

    r = an.step(_window(ext_rtt=200, tcp_ms=300), 70)   # TCP 가 나빠지면 회선 문제
    assert r.raw.label == ISP and r.raw.evidence == ["tcp_med"]
    an.reset()
    assert an.forced_unknown == {"ext"}                 # 절전 복귀 등으로 초기화해도 유지


# ---------------------------------------------------------------- 재생

def test_replay_matches_live_when_ext_target_differs():
    st = Storage(":memory:")
    bid = _baseline(st, "8.8.8.8")
    t0 = time.time() - 1000
    for target, expect_unknown in (("1.1.1.1", True), ("8.8.8.8", False)):
        sid = st.create_session("diagnosis", CFG, baseline_id=bid, ext_target=target)
        items, _ = generate([("normal", 120)], t0, seed=3)
        st.insert_items(sid, items)
        results, _ = replay_session(st, sid, CFG)
        judged = [r for r in results if r.status]
        assert judged
        assert all((r.status["ext_rtt_p90"]["level"] == UNKNOWN) == expect_unknown for r in judged)
