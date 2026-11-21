"""끊김 없이 갈아타기 (wifi-switch --probe-iface): 순수 함수 + 순서 확인 (실제 네트워크 X)."""
import os
import threading
import time
import types

import pytest

from netdiag.experimental import cli as xcli
from netdiag.experimental import elevate
from netdiag.experimental import probe_live as pl


def test_bridge_metric_is_below_internal():
    assert elevate.bridge_metric([30, 500]) == 5
    assert elevate.bridge_metric([4]) == 3
    assert elevate.bridge_metric([2]) == 1
    assert elevate.bridge_metric([1, 30]) is None
    assert elevate.bridge_metric([]) is None


def test_metric_script_accepts_set_requests_while_waiting():
    s = elevate.metric_script("Wi-Fi 2", 500, 1234, r"C:\t\d")
    i_wait, i_set, i_restore = s.index("Get-Process"), s.index("TryParse"), s.index("AutomaticMetric Enabled")
    assert i_wait < i_set < i_restore
    assert "-ge 1 -and $v -le 9999" in s and 'set_${res}_$seq' in s


def _fake_helper(d, stop):
    """도우미 흉내: set 파일('순번,값')을 읽어 set_ok_<순번> 파일을 만든다 (결과는 이름으로만)."""
    while not stop.is_set():
        p = os.path.join(d, "set")
        if os.path.exists(p):
            seq, v = open(p).read().strip().split(",")
            os.remove(p)
            open(os.path.join(d, f"set_{'ok' if v != '777' else 'bad'}_{seq}"), "w").close()
        time.sleep(0.02)


def test_metric_guard_set_metric_roundtrip(tmp_path):
    g = elevate.MetricGuard("Wi-Fi 2", 500)
    assert g.set_metric(5) is False  # 도우미가 없으면 못 바꿈
    g.active, g.dir = True, str(tmp_path)
    stop = threading.Event()
    t = threading.Thread(target=_fake_helper, args=(str(tmp_path), stop), daemon=True)
    t.start()
    try:
        assert g.set_metric(5, timeout=3) is True
        assert g.set_metric(500, timeout=3) is True
        assert g.set_metric(777, timeout=3) is False and g.last_set == "다른 값"
    finally:
        stop.set()


class FakeGuard:
    def __init__(self, ok=True):
        self.active, self.metric, self.ok, self.calls = True, 500, ok, []

    def set_metric(self, m):
        self.calls.append(m)
        return self.ok


def _patch(monkeypatch, log, internal_ok=True, ext_ok=True):
    state = {"route": "Wi-Fi"}

    def connect(alias, prof, ssid, timeout, trace=None):
        log.append(("connect", alias, ssid))
        ok = ext_ok if alias == "Wi-Fi 2" else (internal_ok or ssid == "home")
        return ok, 1.0, ("10.0.0.2" if ok else None, "10.0.0.1", "10.0.0.1"), "" if ok else "안 됨"

    monkeypatch.setattr(pl, "connect", connect)
    monkeypatch.setattr(pl, "internet_ok", lambda ip, timeout=4.0: ip is not None)
    monkeypatch.setattr(pl, "default_route", lambda: state["route"])
    monkeypatch.setattr(pl, "wifi_state", lambda a: {"ssid": "cafe", "connected": True})
    monkeypatch.setattr(elevate, "current_metrics", lambda a: [{"af": 2, "metric": 30, "auto": "Enabled"}])
    return state


ARGS = types.SimpleNamespace(auto_portal=False, verbose=False)
CFG = {"probe": {"connect_timeout_sec": 5}}


def test_seamless_routes_to_probe_adapter_during_switch(monkeypatch):
    log = []
    state = _patch(monkeypatch, log)
    g = FakeGuard()
    orig_set = g.set_metric

    def set_metric(m):
        state["route"] = "Wi-Fi 2" if m < 30 else "Wi-Fi"
        log.append(("metric", m))
        return orig_set(m)

    g.set_metric = set_metric
    best = {"ssid": "cafe", "profile": "cafe", "open": False}
    switched, info = xcli._seamless_switch("Wi-Fi", "Wi-Fi 2", g, best, CFG, ARGS, [], ("home", "home"))
    assert switched and info["used"] and info["routed"]
    # 외장 연결 → 외장 우선 → 내장 갈아타기 → 다시 내장 우선
    assert log == [("connect", "Wi-Fi 2", "cafe"), ("metric", 5), ("connect", "Wi-Fi", "cafe"), ("metric", 500)]


def test_seamless_restores_original_while_bridged_when_switch_fails(monkeypatch):
    log = []
    _patch(monkeypatch, log, internal_ok=False)
    monkeypatch.setattr(pl, "wifi_state", lambda a: {"ssid": "x", "connected": True})
    g = FakeGuard()
    best = {"ssid": "cafe", "profile": "cafe", "open": False}
    switched, info = xcli._seamless_switch("Wi-Fi", "Wi-Fi 2", g, best, CFG, ARGS, [], ("home", "home"))
    assert not switched and info["used"]
    assert ("connect", "Wi-Fi", "home") in log  # 넘겨받은 채로 원래 네트워크에
    assert g.calls == [5, 500]  # 끝에는 꼭 다시 내장으로


def test_seamless_falls_back_without_guard_or_probe_internet(monkeypatch):
    log = []
    _patch(monkeypatch, log, ext_ok=False)
    best = {"ssid": "cafe", "profile": "cafe", "open": False}
    g = FakeGuard()
    switched, info = xcli._seamless_switch("Wi-Fi", "Wi-Fi 2", g, best, CFG, ARGS, [], ("home", "home"))
    assert switched and not info["used"] and g.calls == []
    log.clear()
    g.active = False
    switched, info = xcli._seamless_switch("Wi-Fi", "Wi-Fi 2", g, best, CFG, ARGS, [], ("home", "home"))
    assert switched and not info["used"] and log == [("connect", "Wi-Fi", "cafe")]
