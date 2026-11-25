"""Engine 읽기 전용 조회 (화면용). 측정·판정 동작은 바꾸지 않는다."""
import queue
import time

from netdiag.baseline.service import compute_baseline
from netdiag.config import day_type, load_config, time_slot
from netdiag.engine import IDLE, Engine
from netdiag.models import NetworkInfo
from netdiag.probes.sim import SimProbeSet, generate
from netdiag.storage.db import Storage

CFG = {**load_config(), "llm": {"provider": "none"}}


def _until(eng, type_, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        try:
            ev = eng.events.get(timeout=0.2)
        except queue.Empty:
            continue
        if ev.type == type_:
            return ev
    raise AssertionError(f"{type_} 이벤트가 오지 않았어요")


def _baseline(st, name, ssid="SIM_WiFi", slot=None, day=None):
    sid = st.create_session("baseline", CFG, place=name.split("-")[0])
    items, _ = generate([("normal", 600)], time.time() - 3000, seed=1)
    st.insert_items(sid, items)
    res = compute_baseline(st.load_items(sid), CFG)
    st.finish_session(sid, "completed", availability=res.availability)
    now = time.time()
    return st.save_baseline(name, name.split("-")[0], slot or time_slot(now), day or day_type(now), ssid, sid,
                            res.stats, res.availability)


def test_request_network_info_is_async_and_uses_session_when_running():
    st = Storage(":memory:")
    eng = Engine(st, CFG, lambda: SimProbeSet("normal", seed=1))
    t0 = time.perf_counter()
    eng.request_network_info()
    assert time.perf_counter() - t0 < 0.5                     # 화면이 멈추지 않게 바로 돌아옴
    ev = _until(eng, "network_info")
    assert ev.data["info"].ssid == "SIM_WiFi" and ev.data["from_session"] is False and ev.data["wifi"] is None

    eng.start_diagnosis()
    eng.request_network_info()
    ev = _until(eng, "network_info")
    assert ev.data["from_session"] is True and ev.data["info"].ssid == "SIM_WiFi"
    eng.stop()
    _until(eng, "stopped")


def test_network_info_error_is_reported():
    def broken():
        raise RuntimeError("netsh 없음")
    eng = Engine(Storage(":memory:"), CFG, broken)
    eng.request_network_info()
    ev = _until(eng, "network_info")
    assert ev.data["info"] is None and "netsh" in ev.data["error"]


def test_baseline_overview_and_match():
    st = Storage(":memory:")
    _baseline(st, "카페-오전-평일", ssid="Cafe", slot="오전", day="평일")
    _baseline(st, "집-지금", ssid="SIM_WiFi")
    _baseline(st, "집-다른시간", ssid="SIM_WiFi", slot="새벽" if time_slot(time.time()) != "새벽" else "오후")
    eng = Engine(st, CFG, None)
    ov = {b["name"]: b for b in eng.baseline_overview()}
    assert set(ov) == {"카페-오전-평일", "집-지금", "집-다른시간"}
    b = ov["집-지금"]
    assert b["measured_at"] > 0 and b["duration_sec"] is not None and b["ext_target"] == "8.8.8.8"
    assert "gw_rtt_p90" in b["stats"] and "median" in b["stats"]["gw_rtt_p90"]

    m = eng.match_baseline(NetworkInfo(ssid="SIM_WiFi"))
    assert m["baseline"]["name"] == "집-지금" and m["exact"] is True
    m = eng.match_baseline(NetworkInfo(ssid="Cafe"), now=time.mktime((2026, 11, 14, 22, 0, 0, 0, 0, -1)))
    assert m["baseline"]["name"] == "카페-오전-평일" and m["exact"] is False      # 시간대는 다름
    assert eng.match_baseline(NetworkInfo(ssid="없는망"))["baseline"] is None
    assert eng.match_baseline(None)["baseline"] is None


def test_session_info_and_recent_diagnosis():
    st = Storage(":memory:")
    _baseline(st, "집-지금")
    eng = Engine(st, CFG, lambda: SimProbeSet("normal", seed=1))
    assert eng.session_info() is None and eng.recent_diagnosis() is None
    sid = eng.start_diagnosis()
    info = eng.session_info()
    assert info["kind"] == "diagnosis" and info["session_id"] == sid and info["baseline_name"] == "집-지금"
    assert info["ext_target"] == "8.8.8.8" and info["uses_default"] is False
    assert info["availability"] == {"gw": True, "ext": True, "isp": True} and info["verdict"] is None   # config-v5: 통신사 구간
    assert "gw_rtt_p90" in info["baseline_stats"]
    eng.stop()
    _until(eng, "stopped")
    assert eng.state == IDLE and eng.session_info() is None
    rd = eng.recent_diagnosis()
    assert rd["session_id"] == sid and rd["place"] == "집"


def test_baseline_session_info():
    eng = Engine(Storage(":memory:"), CFG, lambda: SimProbeSet("normal", seed=1))
    r = eng.start_baseline("테스트", duration_sec=30)
    info = eng.session_info()
    assert info["kind"] == "baseline" and info["name"] == r["name"] and info["duration"] == 30
    eng.stop()
    _until(eng, "stopped")
