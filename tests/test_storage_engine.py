import time

import pytest

from netdiag.baseline.service import compute_baseline
from netdiag.config import load_config
from netdiag.engine import Engine
from netdiag.probes.sim import SimProbeSet, generate
from netdiag.storage.db import Storage


def test_same_name_baseline_replaces_and_deletes_old():
    cfg = load_config()
    st = Storage(":memory:")
    for seed in (1, 2):
        sid = st.create_session("baseline", cfg, place="도서관")
        items, _ = generate([("normal", 600)], time.time() - 1000, seed=seed)
        st.insert_items(sid, items)
        res = compute_baseline(st.load_items(sid), cfg)
        assert res.ok
        st.finish_session(sid, "completed", availability=res.availability)
        bid = st.save_baseline("도서관-오후-평일", "도서관", "오후", "평일", "SIM", sid, res.stats, res.availability)
    sessions = [s for s in st.list_sessions("baseline") if s["baseline_id"] == bid]
    assert len(sessions) == 1 and sessions[0]["id"] == sid          # 이전 세션은 삭제
    n = st._one("SELECT COUNT(*) c FROM ping_results")["c"]
    assert n == 1200                                                  # 새 세션의 ping 600 x 2(gw, ext)만 남음


def test_blocked_gateway_ping_detected_in_baseline():
    cfg = load_config()
    items, _ = generate([("normal", 600)], time.time() - 1000, seed=5, block_gw=True)
    res = compute_baseline(items, cfg)
    assert res.availability["gw"] is False and res.availability["ext"] is True


@pytest.mark.slow
def test_engine_end_to_end_with_simulator():
    """실제 시간으로 도는 Engine 통합 테스트 (약 1분). 설정을 줄여서 빠르게."""
    cfg = load_config()
    cfg.update(window_sec=10, step_sec=1, warmup_sec=10, hysteresis_n=2)
    cfg["baseline"].update(duration_sec=30, min_windows=5)
    cfg["llm"]["provider"] = "none"
    st = Storage(":memory:")
    probes = SimProbeSet("normal", seed=1)
    eng = Engine(st, cfg, lambda: probes)

    r = eng.start_baseline("테스트")
    ev = _until(eng, "baseline_done", 60)
    assert ev.data["ok"], ev.data
    _until(eng, "stopped", 10)

    eng.start_diagnosis(r["name"])
    _until(eng, "window", 15)
    time.sleep(12)                       # 정상 판정 확정
    probes.set_scenario("congestion")
    eng.label_start("congestion", "Wi-Fi 혼잡·간섭")
    ev = _until(eng, "verdict_change", 30, lambda e: e.data["result"].verdict == "Wi-Fi 혼잡·간섭")
    assert ev.data["result"].verdict == "Wi-Fi 혼잡·간섭"
    exp = _until(eng, "explanation", 10)
    assert exp.data["ok"] is False and "혼잡" in exp.data["text"]      # LLM 없음 -> 기본 문구
    eng.stop()
    stop = _until(eng, "stopped", 10)
    assert st.get_labels(stop.data["session_id"])
    assert st.list_events(stop.data["session_id"])


def _until(eng, type_, timeout, pred=None):
    end = time.time() + timeout
    while time.time() < end:
        try:
            ev = eng.events.get(timeout=0.5)
        except Exception:
            continue
        if ev.type == "error":
            raise AssertionError(ev.data)
        if ev.type == type_ and (pred is None or pred(ev)):
            return ev
    raise AssertionError(f"timeout waiting for {type_}")


def test_demo_fast_config_extends_thresholds():
    import os
    from netdiag.config import ROOT
    base = load_config()
    fast = load_config(os.path.join(ROOT, "config", "demo_fast.json"))
    assert "_base" not in fast and fast["window_sec"] == 20 and fast["step_sec"] == 2
    assert fast["baseline"]["duration_sec"] == 90 and fast["llm"]["provider"] == "none"
    assert fast["metrics"] == base["metrics"] and fast["jitter_method"] == base["jitter_method"]   # 판정 기준은 그대로
    assert fast["baseline"]["exclude_bg_mbps"] == base["baseline"]["exclude_bg_mbps"]              # 안쪽 dict 도 합침


def test_finish_does_not_clear_a_newer_session():
    """정리 중인 세션이 끝나기 전에 새 세션이 시작됐으면, 끝나는 쪽이 새 _ctx·상태를 지우지 않는다."""
    from netdiag.engine import DIAGNOSIS
    st = Storage(":memory:")
    eng = Engine(st, load_config(), lambda: SimProbeSet())
    old = {"kind": "diagnosis", "session_id": st.create_session("diagnosis", load_config()),
           "analyzer": type("A", (), {"availability": {}})()}
    new = {"kind": "diagnosis", "session_id": 99}
    eng._ctx, eng.state = new, DIAGNOSIS            # 새 측정이 이미 시작된 상태
    eng._finish(old, "completed")
    assert eng._ctx is new and eng.state == DIAGNOSIS
