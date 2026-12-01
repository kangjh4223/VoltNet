"""외장 어댑터 오류 처리 (실험): 빠짐·드라이버 없음·무선 꺼짐·못 되돌린 설정 (실제 네트워크·관리자 권한 X)."""
import os

import pytest

from netdiag.experimental import cli as xcli
from netdiag.experimental import elevate, pending, wlanapi
from netdiag.experimental import probe_live as pl
from netdiag.experimental.probe import choose_switch, split_netsh_interfaces

ORIG = [{"af": 2, "metric": 25, "auto": "Enabled"}, {"af": 23, "metric": 25, "auto": "Enabled"}]


# ---------- pending 기록 ----------
def test_pending_metric_keeps_first_original(tmp_path):
    path = str(tmp_path / "p.json")
    assert pending.add_metric("{E0A1-AB}", "Wi-Fi 2", "MediaTek", ORIG, path)
    # 이미 못 되돌린 상태에서 다시 바꾸면 지금 값은 '원래 값'이 아니라서 처음 기록을 지킨다
    pending.add_metric("e0a1-ab", "Wi-Fi 2", "MediaTek", [{"af": 2, "metric": 500, "auto": "Disabled"}], path)
    m = pending.get_metric("E0A1-AB", path)
    assert m["guid"] == "e0a1-ab" and m["original"] == ORIG
    pending.drop_metric("{e0a1-ab}", path)
    assert pending.get_metric("e0a1-ab", path) is None


def test_pending_profiles_and_broken_file(tmp_path):
    path = str(tmp_path / "p.json")
    pending.add_profile("g1", "Wi-Fi 2", "home_5G", path)
    pending.add_profile("g1", "Wi-Fi 2", "home_5G", path)  # 같은 것은 한 번만
    pending.add_profile("g1", "Wi-Fi 2", "cafe", path)
    assert [p["name"] for p in pending.load(path)["profiles"]] == ["home_5G", "cafe"]
    pending.drop_profile("g1", "home_5G", path)
    assert [p["name"] for p in pending.load(path)["profiles"]] == ["cafe"]
    open(path, "w").write("{깨진")
    assert pending.load(path) == {"metrics": [], "profiles": []}
    assert pending.add_profile("", "Wi-Fi 2", "x", path) is False  # GUID 를 모르면 기록 안 함


def test_metrics_match():
    cur_auto = [{"af": 2, "metric": 35, "auto": "Enabled"}, {"af": 23, "metric": 35, "auto": "Enabled"}]
    assert pending.metrics_match(cur_auto, ORIG)          # 자동이면 값은 안 봄
    assert not pending.metrics_match([{"af": 2, "metric": 500, "auto": "Disabled"},
                                      {"af": 23, "metric": 500, "auto": "Disabled"}], ORIG)
    fixed = [{"af": 2, "metric": 10, "auto": "Disabled"}]
    assert pending.metrics_match([{"af": 2, "metric": 10, "auto": "Disabled"}], fixed)
    assert not pending.metrics_match([{"af": 2, "metric": 5, "auto": "Disabled"}], fixed)
    assert not pending.metrics_match([], fixed)            # 못 읽으면 같다고 하지 않음


# ---------- 도우미 스크립트 ----------
def test_metric_script_finds_adapter_by_guid_and_waits_before_restore():
    s = elevate.metric_script("Wi-Fi 2", 500, 1234, r"C:\t\d", guid="{E0A1-AB}", wait_sec=120)
    assert "$guid = 'e0a1-ab'" in s and "InterfaceGuid" in s and "$waitSec = 120" in s and "AddSeconds($waitSec)" in s
    i_loop, i_wait, i_restore = s.index("Get-Process -Id $ppid"), s.index("'wait_adapter'"), s.index('"done_$res"')
    assert i_loop < i_wait < i_restore
    assert "done_$res" in s and "elseif ([int]$i.InterfaceMetric -ne [int]$o.metric)" in s  # 되돌린 뒤 다시 읽어 확인


def test_restore_script_only_takes_numbers_and_enabled_disabled():
    s = elevate.restore_script("Wi-Fi 2", "g", [
        {"af": 2, "metric": 25, "auto": "Disabled"},
        {"af": 23, "metric": 0, "auto": "Enabled'; Remove-Item C:\\ -Recurse; '"},
        {"af": "x; evil", "metric": 1},
        {"af": 2, "metric": 0, "auto": "Disabled"}], r"C:	")
    assert "af = 2; auto = 'Disabled'; metric = 25" in s
    assert "af = 23; auto = 'Disabled'" not in s and "Remove-Item" not in s and "evil" not in s
    assert s.count("[pscustomobject]") == 1 + 0 and "AddSeconds(0)" in s


def test_done_state(tmp_path):
    d = str(tmp_path)
    assert elevate.done_state(d) is None
    open(os.path.join(d, "wait_adapter"), "w").close()
    assert elevate.done_state(d) == "waiting"
    open(os.path.join(d, "done_missing"), "w").close()
    assert elevate.done_state(d) == "missing"


# ---------- MetricGuard ----------
def _guard(tmp_path, monkeypatch, launch=(True, "")):
    path = str(tmp_path / "p.json")
    monkeypatch.setattr(elevate, "current_metrics", lambda a: [dict(o) for o in ORIG])
    monkeypatch.setattr(elevate, "_launch", lambda script, d: launch)
    return elevate.MetricGuard("Wi-Fi 2", 500, ready_timeout=0.3, guid="{G1}", description="MediaTek",
                               pending_path=path), path


def test_guard_records_original_and_drops_when_uac_cancelled(tmp_path, monkeypatch):
    g, path = _guard(tmp_path, monkeypatch, launch=(False, "관리자 권한을 받지 못했어요 (UAC 취소)"))
    g.__enter__()
    assert not g.active and "UAC" in g.note and pending.get_metric("g1", path) is None


def test_guard_keeps_record_when_helper_did_not_answer(tmp_path, monkeypatch):
    g, path = _guard(tmp_path, monkeypatch)
    g.__enter__()  # ready 파일이 안 생김 (늦게 뜬 도우미가 바꿨다 되돌릴 수 있음)
    assert not g.active and pending.get_metric("g1", path)["original"] == ORIG


@pytest.mark.parametrize("marker, restored, kept, word", [
    ("done_ok", True, False, None),
    ("wait_adapter", False, True, "다시 꽂으면"),
    ("done_missing", False, True, "다음에 실행할 때"),
    ("done_bad", False, True, "다음에 실행할 때"),
])
def test_guard_exit_states(tmp_path, monkeypatch, marker, restored, kept, word):
    g, path = _guard(tmp_path, monkeypatch)
    pending.add_metric("g1", "Wi-Fi 2", "MediaTek", ORIG, path)
    d = tmp_path / "helper"
    d.mkdir()
    g.active, g.dir = True, str(d)
    open(d / marker, "w").close()
    g.__exit__(None, None, None)
    assert g.restored is restored
    assert (pending.get_metric("g1", path) is not None) is kept
    if word:
        assert word in g.note


# ---------- 시작할 때 / 측정 뒤 확인 ----------
def test_radio_summary():
    on, off = wlanapi.DOT11_RADIO_ON, wlanapi.DOT11_RADIO_OFF
    assert wlanapi.radio_summary([(on, on)]) == "on"
    assert wlanapi.radio_summary([(off, on)]) == "software_off"
    assert wlanapi.radio_summary([(on, off)]) == "hardware_off"
    assert wlanapi.radio_summary([(off, off), (on, on)]) == "on"
    assert wlanapi.radio_summary([]) is None


def test_split_netsh_reads_guid():
    it, = split_netsh_interfaces("    이름 : Wi-Fi 2\n    설명 : MediaTek\n    GUID : E0A1543F-2EEA-4B3E\n    상태 : 연결 끊김\n")
    assert it["guid"] == "e0a1543f-2eea-4b3e"


def test_missing_adapter_message():
    m = xcli.missing_adapter_message("Wi-Fi 2", [("Wi-Fi 3", "MediaTek USB")], [])
    assert "'Wi-Fi 3' (MediaTek USB)" in m and "이름이 바뀔 수" in m
    m = xcli.missing_adapter_message("Wi-Fi 2", [], ["802.11ac WLAN Adapter"])
    assert "드라이버" in m and "802.11ac WLAN Adapter" in m
    assert "꽂혀 있는지" in xcli.missing_adapter_message("Wi-Fi 2", [], [])


def test_measure_problem():
    assert xcli.measure_problem({}, "home") == "측정 어댑터가 사라짐 (빠졌거나 꺼짐)"
    assert "바뀜" in xcli.measure_problem({"connected": True, "ssid": "other"}, "home")
    assert "끊기거나" in xcli.measure_problem({"connected": False}, "home")
    assert xcli.measure_problem({"connected": True, "ssid": "home"}, "home") is None


def test_choose_switch_does_not_decide_on_broken_measurement():
    results = [{"ssid": "home", "was_connected": True, "postscore": None, "invalid": "측정 어댑터가 사라짐"},
               {"ssid": "cafe", "was_connected": False, "postscore": 70}]
    d = choose_switch(results, {"min_gain_pct": 0, "min_gain_abs": 0})
    assert d["switch"] is False and d["best"] is None and "믿을 수 없어요" in d["reason"]


def test_require_adapter_exits_with_reason(monkeypatch):
    monkeypatch.setattr(pl, "wifi_state", lambda a: {"interface": a, "description": "MediaTek"} if a == "Wi-Fi 2" else {})
    monkeypatch.setattr(pl, "wifi_interfaces", lambda: [{"interface": "Wi-Fi"}, {"interface": "Wi-Fi 2"}])
    monkeypatch.setattr(pl, "problem_net_devices", lambda: [])
    monkeypatch.setattr(pl, "radio_state", lambda d: "software_off")
    with pytest.raises(SystemExit) as e:
        xcli._require_adapter("Wi-Fi 2")
    assert "무선이 꺼져" in str(e.value)
    with pytest.raises(SystemExit) as e:
        xcli._require_adapter("Wi-Fi 3", exclude="Wi-Fi")
    assert "'Wi-Fi 2' (MediaTek)" in str(e.value) or "'Wi-Fi 2'" in str(e.value)


# ---------- 측정 도중 빠짐 ----------
class _Args:
    probe_iface, no_download, open, verbose = "Wi-Fi 2", True, False, False


def _targets():
    return [{"ssid": s, "profile": s, "open": False, "prescore": 50, "best": {}, "connected": s == "home"}
            for s in ("home", "cafe", "lib")]


def test_run_probes_stops_when_probe_adapter_disappears(monkeypatch):
    gone = {"now": False}
    state = {"Wi-Fi 2": {"interface": "Wi-Fi 2", "connected": True, "ssid": None, "guid": "g2"}}

    def wifi_state(a):
        if a == "Wi-Fi 2" and gone["now"]:
            return {}
        return state.get(a, {})

    def connect(a, prof, ssid, t, trace=None):
        state["Wi-Fi 2"]["ssid"] = ssid
        return True, 1.0, ("10.0.0.2", "10.0.0.1", "10.0.0.1"), ""

    def measure(ip, gw, dns, cfg, download=True, **kw):
        gone["now"] = True  # 첫 후보를 재는 도중에 뽑힘
        return {"internet": False, "gw_idle": [], "gw_load": [], "ext_idle": [], "ext_load": [], "dns": [],
                "tcp": [], "dl_mbps": None}

    monkeypatch.setattr(pl, "wifi_state", wifi_state)
    monkeypatch.setattr(pl, "profile_names", lambda a: ["home", "cafe", "lib"])
    monkeypatch.setattr(pl, "connect", connect)
    monkeypatch.setattr(pl, "is_metered", lambda p: False)
    monkeypatch.setattr(pl, "measure", measure)
    monkeypatch.setattr(pl, "ip_config", lambda a: (None, None, None))     # 공인 IP 조회 안 함 (네트워크 X)
    monkeypatch.setattr(xcli, "_try_portal", lambda *a: None)
    cfg = {"probe": {"budget_sec": 999, "connect_timeout_sec": 5}}
    res = xcli._run_probes("Wi-Fi", _targets(), cfg, _Args(), __import__("time").perf_counter(), [])
    assert len(res) == 1 and res[0]["invalid"].startswith("측정 어댑터가 사라짐") and res[0]["postscore"] is None
    assert choose_switch(res, {})["switch"] is False


def test_restore_when_adapter_missing(monkeypatch, capsys):
    monkeypatch.setattr(pl, "wifi_state", lambda a: {})
    assert xcli._restore("Wi-Fi 2", "home", "home", {"probe": {"connect_timeout_sec": 1}}) is False
    assert "어댑터가 없어서" in capsys.readouterr().out


# ---------- 임시 프로필 · 다음 실행 정리 ----------
def test_cleanup_keeps_record_when_adapter_missing(tmp_path, monkeypatch, capsys):
    path = str(tmp_path / "p.json")
    monkeypatch.setattr(pending, "default_path", lambda: path)
    present = {"Wi-Fi": {"guid": "g1"}}
    monkeypatch.setattr(pl, "wifi_state", lambda a: present.get(a, {}))
    names = {"Wi-Fi": {"cafe"}}
    monkeypatch.setattr(pl, "profile_names", lambda a: sorted(names.get(a, set())))
    monkeypatch.setattr(pl, "delete_profile", lambda a, n: names.get(a, set()).discard(n))
    pending.add_profile("g1", "Wi-Fi", "cafe", path)
    pending.add_profile("g2", "Wi-Fi 2", "home", path)
    xcli._cleanup([("Wi-Fi", "cafe"), ("Wi-Fi 2", "home")])
    out = capsys.readouterr().out
    assert "1개를 지웠어요" in out and "1개는 못 지웠어요" in out
    assert [p["name"] for p in pending.load(path)["profiles"]] == ["home"]


def test_cleanup_leftovers(tmp_path, monkeypatch, capsys):
    path = str(tmp_path / "p.json")
    pending.add_metric("g-missing", "Wi-Fi 3", "Old USB", ORIG, path)
    pending.add_metric("g-same", "Wi-Fi 2", "MediaTek", ORIG, path)
    pending.add_metric("g-diff", "Wi-Fi 4", "Other", ORIG, path)
    pending.add_profile("g-same", "Wi-Fi 2", "cafe", path)
    pending.add_profile("g-missing", "Wi-Fi 3", "lib", path)
    alias = {"g-same": "Wi-Fi 2", "g-diff": "Wi-Fi 5"}
    monkeypatch.setattr(pl, "alias_of_guid", lambda g: alias.get(g))
    monkeypatch.setattr(elevate, "current_metrics",
                        lambda a: ORIG if a == "Wi-Fi 2" else [{"af": 2, "metric": 5, "auto": "Disabled"}])
    calls = []
    monkeypatch.setattr(elevate, "restore_metrics", lambda a, g, o: (calls.append((a, g)), (True, "원래대로 돌렸어요"))[1])
    names = {"Wi-Fi 2": {"cafe"}}
    monkeypatch.setattr(pl, "profile_names", lambda a: sorted(names.get(a, set())))
    monkeypatch.setattr(pl, "delete_profile", lambda a, n: names[a].discard(n))
    xcli.cleanup_leftovers(path)
    out = capsys.readouterr().out
    assert calls == [("Wi-Fi 5", "g-diff")]           # 값이 다른 것만 되돌림 (이름이 바뀌어도 GUID 로 찾음)
    left = pending.load(path)
    assert [m["guid"] for m in left["metrics"]] == ["g-missing"]  # 안 꽂힌 어댑터는 기록 유지
    assert [p["name"] for p in left["profiles"]] == ["lib"]
    assert "Old USB" in out and "임시 프로필 1개" in out


# ---------- 연결: 다른 네트워크에 붙으면 다시 요청 ----------
class _Clock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += s


def _fake_connect_env(monkeypatch, seq):
    """seq: 요청 번호(0, 1, 2…)별로 요청 뒤 몇 초부터 무엇에 붙는지 [(초, ssid)]."""
    clk, st = _Clock(), {"req": -1, "t_req": 0.0}
    monkeypatch.setattr(pl.time, "perf_counter", clk.now)
    monkeypatch.setattr(pl.time, "sleep", clk.sleep)

    def run(cmd, timeout=15):
        st["req"] += 1
        st["t_req"] = clk.t
        clk.t += 0.3
        return "연결 요청이 완료되었습니다."

    def wifi_state(alias):
        if st["req"] < 0:
            return {"interface": alias, "connected": True, "ssid": "home_5G"}
        ssid = "home_5G"
        for after, s in seq[min(st["req"], len(seq) - 1)]:
            if clk.t - st["t_req"] >= after:
                ssid = s
        return {"interface": alias, "connected": ssid is not None, "ssid": ssid}

    monkeypatch.setattr(pl, "run", run)
    monkeypatch.setattr(pl, "wifi_state", wifi_state)
    monkeypatch.setattr(pl, "ip_config", lambda a: ("172.20.10.2", "172.20.10.1", "172.20.10.1"))
    return st


def test_connect_retries_when_windows_joins_another_network(monkeypatch):
    # 1번째 요청: 끊긴 뒤 3초에 자동 연결 프로필(home)에 붙음 / 2번째 요청: 9초 걸려 핫스팟에 붙음
    st = _fake_connect_env(monkeypatch, [[(1, None), (3, "home")], [(1, None), (9, "hotspot")]])
    trace = []
    ok, sec, cfg, note = pl.connect("Wi-Fi", "hotspot", "hotspot", timeout=30, trace=trace)
    assert ok and note == "다시 요청 1번" and st["req"] == 1
    assert [e for _, _, e in trace].count("요청") == 2
    assert "home" in xcli._trace_text(trace) and "요청" in xcli._trace_text(trace)


def test_connect_gives_up_after_retries(monkeypatch):
    st = _fake_connect_env(monkeypatch, [[(1, None), (3, "home")]])
    ok, sec, cfg, note = pl.connect("Wi-Fi", "hotspot", "hotspot", timeout=60, retries=2)
    assert not ok and note == "다른 네트워크(home)에 붙음, 다시 요청 2번" and st["req"] == 2


def test_connect_does_not_count_old_network_right_after_request(monkeypatch):
    # 요청 직후 3초 동안은 아직 예전 네트워크(home_5G)가 보여도 다시 요청하지 않는다
    st = _fake_connect_env(monkeypatch, [[(3.5, "hotspot")]])
    ok, sec, cfg, note = pl.connect("Wi-Fi", "hotspot", "hotspot", timeout=30)
    assert ok and note == "" and st["req"] == 0


def test_connect_reports_missing_adapter(monkeypatch):
    monkeypatch.setattr(pl, "wifi_state", lambda a: {})
    assert pl.connect("Wi-Fi 2", "x", "x")[3].startswith("어댑터가 사라짐")


def test_connect_rescans_when_request_is_refused(monkeypatch):
    """요청이 바로 거절되면('프로필에 지정된 네트워크에 연결할 수 없습니다') 스캔하고 한 번 더 요청 (11-29 bench 복귀 실패)."""
    clk, st = _Clock(), {"req": 0, "scans": 0, "ok_after": 0.0}
    monkeypatch.setattr(pl.time, "perf_counter", clk.now)
    monkeypatch.setattr(pl.time, "sleep", clk.sleep)

    def run(cmd, timeout=15):
        st["req"] += 1
        if st["scans"] == 0:
            return '"home_2.4G" 프로필에 지정된 네트워크에 연결할 수 없습니다.'
        st["ok_after"] = clk.t
        return "연결 요청을 완료했습니다."

    def rescan(alias, wait_sec=4.0):
        st["scans"] += 1
        clk.t += wait_sec
        return True

    def wifi_state(alias):
        joined = st["scans"] and clk.t - st["ok_after"] >= 2
        return {"interface": alias, "connected": True, "ssid": "home_2.4G" if joined else "home_5G"}

    monkeypatch.setattr(pl, "run", run)
    monkeypatch.setattr(pl, "rescan", rescan)
    monkeypatch.setattr(pl, "wifi_state", wifi_state)
    monkeypatch.setattr(pl, "ip_config", lambda a: ("192.168.35.133", "192.168.35.1", "192.168.35.1"))
    trace = []
    ok, sec, cfg, note = pl.connect("Wi-Fi", "home_2.4G", "home_2.4G", timeout=30, trace=trace)
    assert ok and st == {**st, "req": 2, "scans": 1}
    assert [e for _, _, e in trace if e] == ["요청", "스캔", "요청"]


def test_connect_still_fails_when_rescan_unavailable(monkeypatch):
    calls = []
    monkeypatch.setattr(pl, "run", lambda cmd, timeout=15: calls.append(cmd) or "연결할 수 없습니다.")
    monkeypatch.setattr(pl, "rescan", lambda alias, wait_sec=4.0: False)
    monkeypatch.setattr(pl, "wifi_state", lambda a: {"interface": a, "connected": True, "ssid": "home_5G"})
    ok, _, _, note = pl.connect("Wi-Fi", "home_2.4G", "home_2.4G")
    assert not ok and note.startswith("연결 요청 실패") and len(calls) == 1
