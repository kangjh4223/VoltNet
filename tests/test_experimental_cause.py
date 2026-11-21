"""진단 판정에 따라 갈아탈 후보 고르기 (실험, cause.py). 실제 네트워크 X."""
import sqlite3
import types

import pytest

from netdiag.analysis.rules import CONGESTION, DNS, ISP, NORMAL, OWN_TRAFFIC, UNCERTAIN, WEAK_SIGNAL
from netdiag.experimental import cause
from netdiag.experimental import cli as xcli
from netdiag.experimental.probe import choose_switch

R1 = "09:a5:0b:be:8"   # router_key 모양 (같은 공유기)
R2 = "11:22:33:44:5"


def test_policy_by_verdict():
    assert cause.policy_for(ISP)[0] == cause.OTHER_ROUTER
    assert cause.policy_for(DNS)[0] == cause.OTHER_ROUTER
    assert cause.policy_for(CONGESTION)[0] == cause.OTHER_RADIO
    assert cause.policy_for(WEAK_SIGNAL)[0] == cause.OTHER_RADIO
    assert cause.policy_for(OWN_TRAFFIC)[0] == cause.STAY
    assert cause.policy_for(NORMAL)[0] == cause.STAY
    assert cause.policy_for(UNCERTAIN)[0] == cause.OTHER_RADIO
    assert cause.policy_for(None) == cause.DEFAULT and cause.DEFAULT[0] == cause.OTHER_RADIO


def test_resolve_cause():
    assert cause.resolve_cause("회선") == ISP and cause.resolve_cause("DNS") == DNS
    assert cause.resolve_cause(CONGESTION) == CONGESTION and cause.resolve_cause("뭐지") is None


def test_exclusion_by_mode():
    ex = cause.exclusion
    # 회선 문제: 같은 공유기는 대역이 달라도 뺌, 다른 공유기는 남김
    assert ex(cause.OTHER_ROUTER, R1, {"2.4"}, R1, "5") == "같은 공유기"
    assert ex(cause.OTHER_ROUTER, R2, {"5"}, R1, "5") is None
    # 혼잡·신호·판정 없음: 같은 공유기라도 다른 대역은 남김, 같은 대역만 뺌
    assert ex(cause.OTHER_RADIO, R1, {"5"}, R1, "5") == "같은 공유기·같은 대역"
    assert ex(cause.OTHER_RADIO, R1, {"2.4"}, R1, "5") is None
    assert ex(cause.OTHER_RADIO, R1, {"2.4", "5"}, R1, "5") is None   # 듀얼 SSID 는 다른 대역에 붙을 수 있음
    assert ex(cause.OTHER_RADIO, R1, {"5"}, None, "5") is None          # 지금 공유기를 모르면 안 뺌


def _row(ssid, bssid, band, connected=False):
    return {"ssid": ssid, "connected": connected, "best": {"bssid": bssid},
            "bssids": [{"bssid": bssid, "band": band}]}


HOME = "04:09:a5:0b:be:87"
TARGETS = [_row("home", HOME, "5", True), _row("home_5G", "42:09:a5:0b:be:87", "5"),
           _row("home_2.4G", "42:09:a5:0b:be:86", "2.4"), _row("hotspot", "1a:fb:03:13:ef:6a", "5")]


def test_cause_targets_isp_keeps_only_other_routers():
    from netdiag.experimental.scan import router_key
    keep, out = xcli.cause_targets(TARGETS, cause.OTHER_ROUTER, router_key(HOME), "5")
    assert [r["ssid"] for r in keep] == ["home", "hotspot"]               # 지금 연결은 비교 기준이라 남음
    assert [(r["ssid"], w) for r, w in out] == [("home_5G", "같은 공유기"), ("home_2.4G", "같은 공유기")]


def test_cause_targets_congestion_keeps_other_band():
    from netdiag.experimental.scan import router_key
    keep, out = xcli.cause_targets(TARGETS, cause.OTHER_RADIO, router_key(HOME), "5")
    assert [r["ssid"] for r in keep] == ["home", "home_2.4G", "hotspot"]
    assert [r["ssid"] for r, _ in out] == ["home_5G"]                     # 11/21 헛갈아타기 대상


def test_mark_after_measurement_and_choose_switch_skips_excluded():
    from netdiag.experimental.scan import router_key
    rk = router_key(HOME)
    res = [{"ssid": "home", "was_connected": True, "postscore": 57.7, "radio": (rk, "5")},
           {"ssid": "dual", "postscore": 59.8, "radio": (rk, "5")},       # 듀얼 SSID 가 지금과 같은 대역에 붙음
           {"ssid": "hotspot", "postscore": 59.5, "radio": ("1a:fb:03:13:ef:6", "5")}]
    assert xcli.mark_cause_exclusions(res, cause.OTHER_RADIO, rk, "5") == ["dual"]
    d = choose_switch(res, {"min_gain_pct": 0, "min_gain_abs": 0})
    assert d["switch"] and d["best"]["ssid"] == "hotspot"                  # 같은 전파의 '더 높은 점수'는 무시
    res[2]["postscore"] = 50
    assert choose_switch(res, {"min_gain_pct": 0, "min_gain_abs": 0})["switch"] is False


def _db(tmp_path, ssid, ts_ms, verdict, status="completed"):
    p = str(tmp_path / "netdiag.db")
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE sessions (id INTEGER PRIMARY KEY, kind TEXT, status TEXT, ssid TEXT, started_at INTEGER)")
    con.execute("CREATE TABLE window_results (session_id INTEGER, ts INTEGER, verdict TEXT)")
    con.execute("INSERT INTO sessions VALUES (1, 'diagnosis', 'completed', 'old', 1)")
    con.execute("INSERT INTO sessions VALUES (2, 'baseline', 'completed', ?, 5)", (ssid,))
    con.execute("INSERT INTO sessions VALUES (3, 'diagnosis', ?, ?, 2)", (status, ssid))
    con.executemany("INSERT INTO window_results VALUES (3, ?, ?)", [(ts_ms - 5000, NORMAL), (ts_ms, verdict)])
    con.commit()
    con.close()
    return p


def test_latest_diagnosis_reads_last_window_verdict(tmp_path):
    p = _db(tmp_path, "home", 1_000_000_000, ISP, status="running")
    d = cause.latest_diagnosis(p)
    assert d == {"session_id": 3, "running": True, "ssid": "home", "verdict": ISP, "ts": 1_000_000.0}
    assert cause.latest_diagnosis(str(tmp_path / "없음.db")) is None


def test_usable_diagnosis():
    d = {"session_id": 3, "running": False, "ssid": "home", "verdict": ISP, "ts": 1000.0}
    assert cause.usable_diagnosis(d, "home", 1060)[0] == ISP
    assert cause.usable_diagnosis(d, "cafe", 1060)[0] is None             # 다른 Wi-Fi 진단은 안 씀
    v, why = cause.usable_diagnosis(d, "home", 1000 + 600)
    assert v is None and "10분 전" in why
    assert cause.usable_diagnosis(None, "home", 0)[0] is None


def test_cause_setup(tmp_path, monkeypatch):
    monkeypatch.setattr(xcli, "os", __import__("os"))
    from netdiag.experimental import probe_live as pl
    monkeypatch.setattr(pl, "wifi_state", lambda a: {"ssid": "home"})
    monkeypatch.setattr(cause, "now", lambda: 1_000_030.0)
    p = _db(tmp_path, "home", 1_000_000_000, ISP)
    cz = xcli._cause_setup(types.SimpleNamespace(cause="auto", db=p), "Wi-Fi")
    assert cz["verdict"] == ISP and cz["mode"] == cause.OTHER_ROUTER and "최근 진단" in cz["source"]
    cz = xcli._cause_setup(types.SimpleNamespace(cause="auto", db=str(tmp_path / "x.db")), "Wi-Fi")
    assert cz["verdict"] is None and cz["mode"] == cause.OTHER_RADIO and "--db" in cz["source"]
    assert xcli._cause_setup(types.SimpleNamespace(cause="혼잡", db=None), "Wi-Fi")["verdict"] == CONGESTION
    assert xcli._cause_setup(types.SimpleNamespace(cause="none", db=None), "Wi-Fi")["verdict"] is None
    with pytest.raises(SystemExit):
        xcli._cause_setup(types.SimpleNamespace(cause="뭐지", db=None), "Wi-Fi")
