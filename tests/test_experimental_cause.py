"""진단 판정에 따라 갈아탈 후보 고르기 (실험, cause.py). 실제 네트워크 X."""
import sqlite3
import time
import types

import pytest

from netdiag.analysis.rules import CONGESTION, DNS, ISP, NORMAL, OWN_TRAFFIC, UNCERTAIN, WEAK_SIGNAL
from netdiag.experimental import cause
from netdiag.experimental import cli as xcli
from netdiag.experimental.probe import choose_switch

R1 = "09:a5:0b:be:8"   # router_key 모양 (같은 공유기)
R2 = "11:22:33:44:5"


def test_policy_by_verdict():
    assert cause.policy_for(ISP)[0] == cause.OTHER_LINE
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
    assert xcli.mark_cause_exclusions(res, cause.OTHER_RADIO, rk, "5") == [("dual", "같은 공유기·같은 대역")]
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
    assert cz["verdict"] == ISP and cz["mode"] == cause.OTHER_LINE and "최근 진단" in cz["source"]
    cz = xcli._cause_setup(types.SimpleNamespace(cause="auto", db=str(tmp_path / "x.db")), "Wi-Fi")
    assert cz["verdict"] is None and cz["mode"] == cause.OTHER_RADIO and "--db" in cz["source"]
    assert xcli._cause_setup(types.SimpleNamespace(cause="혼잡", db=None), "Wi-Fi")["verdict"] == CONGESTION
    assert xcli._cause_setup(types.SimpleNamespace(cause="none", db=None), "Wi-Fi")["verdict"] is None
    with pytest.raises(SystemExit):
        xcli._cause_setup(types.SimpleNamespace(cause="뭐지", db=None), "Wi-Fi")


# ---------- 같은 회선 (공인 IP) ----------
def test_line_exclusion_only_for_isp():
    assert cause.line_exclusion(cause.OTHER_LINE, True) == "같은 회선 (공인 IP 가 지금과 같음)"
    assert cause.line_exclusion(cause.OTHER_LINE, False) is None
    assert cause.line_exclusion(cause.OTHER_LINE, None) is None          # 모르면 안 뺌
    assert cause.line_exclusion(cause.OTHER_ROUTER, True) is None        # DNS·끊김은 회선이 아니라 공유기 문제
    assert cause.line_exclusion(cause.OTHER_RADIO, True) is None         # 혼잡·신호는 같은 회선이어도 효과 있음
    assert cause.exclusion(cause.OTHER_LINE, R1, {"2.4"}, R1, "5") == "같은 공유기"


def test_isp_mode_drops_same_line_other_router_after_measurement():
    """11/19 집: 휴대폰이 집 Wi-Fi 를 공유하던 핫스팟은 공유기(BSSID)는 다른데 회선은 집과 같았다."""
    res = [{"ssid": "home", "was_connected": True, "postscore": 42.3, "line": {"same_as_current": True}},
           {"ssid": "hotspot(Wi-Fi 공유)", "postscore": 45.0, "radio": ("1a:fb:03:13:ef:6", "5"),
            "line": {"isp": "SK브로드밴드", "same_as_current": True}},
           {"ssid": "hotspot(데이터)", "postscore": 56.6, "radio": ("2b:fb:03:13:ef:6", "5"),
            "line": {"isp": "SK텔레콤", "same_as_current": False}}]
    out = xcli.mark_cause_exclusions(res, cause.OTHER_LINE, "09:a5:0b:be:8", "5")
    assert out == [("hotspot(Wi-Fi 공유)", "같은 회선 (공인 IP 가 지금과 같음)")]
    assert choose_switch(res, {"min_gain_pct": 0, "min_gain_abs": 0})["best"]["ssid"] == "hotspot(데이터)"


def test_line_of_compares_public_ip_without_storing_it(monkeypatch):
    from netdiag import lineinfo
    ips = {"10.0.0.2": "203.0.113.7", "172.20.10.2": "198.51.100.9"}
    monkeypatch.setattr(lineinfo, "public_ip", lambda src=None, timeout=3.0: {"ip": ips[src]} if src in ips else {})
    calls = []
    monkeypatch.setattr(lineinfo, "isp_of", lambda ip, timeout=5.0: (calls.append(ip), ("KT" if ip.startswith("203") else "SK텔레콤", []))[1])
    cache = {}
    a = xcli._line_of("10.0.0.2", "203.0.113.7", cache)
    b = xcli._line_of("172.20.10.2", "203.0.113.7", cache)
    xcli._line_of("10.0.0.2", "203.0.113.7", cache)
    assert a == {"isp": "KT", "same_as_current": True, "line_id": None}
    assert b == {"isp": "SK텔레콤", "same_as_current": False, "line_id": None}
    assert len(calls) == 2                                              # 통신사 조회는 IP 마다 한 번
    assert "203.0.113.7" not in str(a) + str(b)                          # 결과(JSON)에 공인 IP 를 남기지 않음
    assert xcli._line_of(None, "203.0.113.7", cache) == {"isp": None, "same_as_current": None, "line_id": None}
    assert xcli._line_of("10.0.0.2", "203.0.113.7", cache, salt="s")["line_id"] == __import__("netdiag.experimental.netmemo", fromlist=["x"]).line_id("s", "203.0.113.7")


def test_main_db_path(tmp_path):
    here = tmp_path / "wt" / "data" / "netdiag.db"
    main_db = tmp_path / "main" / "data" / "netdiag.db"
    main_db.parent.mkdir(parents=True)
    main_db.write_bytes(b"")
    common = str(tmp_path / "main" / ".git")
    assert cause.main_db_path("given.db", str(here), common) == "given.db"
    assert cause.main_db_path(None, str(here), common) == str(main_db)          # worktree → 메인 체크아웃 DB
    here.parent.mkdir(parents=True)
    here.write_bytes(b"")
    assert cause.main_db_path(None, str(here), common) == str(here)             # 이 폴더에 있으면 그것
    assert cause.main_db_path(None, str(tmp_path / "x" / "n.db"), str(tmp_path / "none" / ".git")) == str(tmp_path / "x" / "n.db")


def _main_db(tmp_path, kind, status, started_s, last_ping_s=None, ext="8.8.8.8"):
    """실제 스키마로 메인 DB (Storage 가 만드는 것과 같음)."""
    from netdiag.storage.db import Storage
    import uuid
    p = str(tmp_path / f"main_{uuid.uuid4().hex[:8]}.db")
    Storage(p).conn.close()
    con = sqlite3.connect(p)
    con.execute("INSERT INTO sessions (id, kind, config_json, started_at, status, ext_target) VALUES (1, ?, '{}', ?, ?, ?)",
                (kind, int(started_s * 1000), status, ext))
    if last_ping_s is not None:
        con.execute("INSERT INTO ping_results VALUES (1, 'ext', 1, ?, 30.0)", (int(last_ping_s * 1000),))
    con.commit()
    con.close()
    return p


def test_main_activity(tmp_path):
    now = 10_000.0
    a = cause.main_activity(_main_db(tmp_path, "diagnosis", "running", now - 300, now - 2), now)
    assert a == {"kind": "diagnosis", "session_id": 1, "ext_target": "8.8.8.8", "live": True}
    assert cause.main_activity(_main_db(tmp_path, "baseline", "running", now - 5), now)["live"]     # 막 시작 (ping 아직)
    assert not cause.main_activity(_main_db(tmp_path, "diagnosis", "running", now - 900, now - 600), now)["live"]  # 비정상 종료
    assert not cause.main_activity(_main_db(tmp_path, "diagnosis", "completed", now - 300, now - 2), now)["live"]
    assert cause.main_activity(str(tmp_path / "none.db"), now) is None


def test_busy_reason_and_avoid_target():
    live = lambda kind: {"kind": kind, "live": True, "ext_target": "8.8.8.8"}
    assert "기준점" in cause.busy_reason(live("baseline"), uses_internal=False)                 # 기준점 측정 중엔 무엇이든 안 함
    assert "진단을 멈춘 뒤" in cause.busy_reason(live("diagnosis"), uses_internal=True)          # 내장으로 재면 진단이 흐트러짐
    assert cause.busy_reason(live("diagnosis"), uses_internal=False) is None                     # 외장은 됨
    assert cause.busy_reason(dict(live("baseline"), live=False), uses_internal=True) is None
    assert cause.busy_reason(None, True) is None
    assert cause.avoid_target("8.8.8.8", "8.8.8.8") == "1.1.1.1"
    assert cause.avoid_target("1.1.1.1", "1.1.1.1") == "8.8.8.8"
    assert cause.avoid_target("1.1.1.1", "8.8.8.8") == "1.1.1.1" and cause.avoid_target("8.8.8.8", None) == "8.8.8.8"


def test_main_conflict_switches_probe_target(capsys):
    args = types.SimpleNamespace(probe_iface="Wi-Fi 2", db=None)
    cfg = {"probe": {"ext_host": "8.8.8.8"}}
    assert xcli.main_conflict(args, cfg, act={"kind": "diagnosis", "live": True, "ext_target": "8.8.8.8"}) is None
    assert cfg["probe"]["ext_host"] == "1.1.1.1" and "1.1.1.1 로 재요" in capsys.readouterr().out
    cfg = {"probe": {"ext_host": "8.8.8.8"}}
    assert xcli.main_conflict(args, cfg, act={"kind": "diagnosis", "live": False, "ext_target": "8.8.8.8"}) is None
    assert cfg["probe"]["ext_host"] == "8.8.8.8"                                                 # 진단이 꺼져 있으면 그대로
    args.probe_iface = None
    assert xcli.main_conflict(args, cfg, act={"kind": "diagnosis", "live": True, "ext_target": "8.8.8.8"})


def test_live_experiment(tmp_path):
    """실험 세션 보호 (11-23): 메모가 '실험: …'/'N차(config-…)' 이고 진행 중(최근 ping)인 진단 세션만."""
    now = time.time()
    assert cause.is_experiment_note("실험: own_download / 4차(config-v4) @ abc")
    assert cause.is_experiment_note("4차(config-v4) @ abc") and not cause.is_experiment_note("비정상 종료")
    assert not cause.is_experiment_note(None)
    p = _main_db(tmp_path, "diagnosis", "running", now - 300, now - 2)
    assert cause.live_experiment(p, now) is None                                  # 메모 없음 = 보통 진단
    con = sqlite3.connect(p)
    con.execute("UPDATE sessions SET note = '실험: home_congestion / 4차(config-v4) @ abc' WHERE id = 1")
    con.execute("INSERT INTO sessions (id, kind, config_json, started_at, status) VALUES (2, 'diagnosis', '{}', ?, "
                "'running')", (int((now - 10) * 1000),))                            # 화면에서 나중에 켠 보통 진단
    con.commit()
    con.close()
    assert cause.live_experiment(p, now) == 1                                     # 가장 최근 세션이 아니어도 찾음
    assert cause.live_experiment(p, now + 600) is None                            # 비정상 종료로 남은 것은 빠짐
    assert cause.live_experiment(str(tmp_path / "none.db"), now) is None


def test_main_conflict_refuses_during_experiment(monkeypatch):
    args = types.SimpleNamespace(probe_iface="Wi-Fi 2", db=None)
    monkeypatch.setattr(cause, "live_experiment", lambda db, now=None, fresh_sec=30: 7)
    assert xcli.main_conflict(args, {"probe": {"ext_host": "8.8.8.8"}}, act=None) == cause.EXPERIMENT_BUSY
    monkeypatch.setattr(cause, "live_experiment", lambda db, now=None, fresh_sec=30: None)
    assert xcli.main_conflict(args, {"probe": {"ext_host": "8.8.8.8"}}, act={"live": False}) is None


def test_heartbeat(tmp_path):
    from netdiag.experimental import heartbeat
    p = str(tmp_path / "hb.json")
    assert not heartbeat.fresh(p)
    heartbeat._last["t"] = 0
    heartbeat.beat(p, now=1000.0)
    assert heartbeat.fresh(p, now=1010.0) and not heartbeat.fresh(p, now=1100.0)
    heartbeat.beat(p, now=1002.0)                                                 # 5초 안에는 다시 안 씀
    assert heartbeat.fresh(p, now=1029.0) and not heartbeat.fresh(p, now=1031.0)
