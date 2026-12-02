import copy

from netdiag.experimental.probe import (split_netsh_interfaces, profile_is_metered, summarize, postscore,
                                        ping_summary, choose_switch)
from netdiag.experimental.scan import load_switch_config

NETSH_KO = """
시스템에 2개의 인터페이스가 있습니다.

    이름                   : Wi-Fi
    설명                   : Realtek 8852CE WiFi 6E PCI-E NIC
    상태                   : 연결됨
    SSID                   : home_5G
    밴드                   : 5GHz
    채널                : 149
    송수신 장치 종류       : 802.11ac
    수신 속도(Mbps)        : 866.7
    신호                   : 90%
    Rssi                   : -40

    이름                   : Wi-Fi 2
    설명                   : MediaTek Wi-Fi 6 MT7921 USB
    상태                   : 연결 끊김
"""


def test_split_netsh_interfaces_reads_each_block():
    a, b = split_netsh_interfaces(NETSH_KO)
    assert a["interface"] == "Wi-Fi" and a["connected"] and a["ssid"] == "home_5G"
    assert a["band"] == "5GHz" and a["radio_type"] == "802.11ac" and a["signal_pct"] == 90
    assert a["rx_rate_mbps"] == 866.7 and a["description"].startswith("Realtek")
    assert b["interface"] == "Wi-Fi 2" and not b["connected"] and "ssid" not in b


def test_profile_is_metered():
    assert profile_is_metered("비용 설정\n    비용                   : 제한 없음\n    비용 출처 : 기본값") is False
    assert profile_is_metered("    Cost                   : Fixed") is True
    assert profile_is_metered("no cost line") is None


def test_ping_summary_counts_loss_on_sent():
    s = ping_summary([(0, 2.0), (1, None), (2, 4.0), (3, 3.0)])
    assert s["n"] == 4 and s["loss_pct"] == 25.0 and s["p50"] == 3.0


def _raw(internet=True, ext_load=80.0):
    idle = [(i, 2.0 + (i % 3)) for i in range(60)]
    return {"internet": internet, "gw_idle": idle, "gw_load": [(i, 20.0) for i in range(40)],
            "ext_idle": [(i, 30.0) for i in range(12)], "ext_load": [(i, ext_load) for i in range(8)],
            "dns": [5.0, None, 7.0], "tcp": [40.0], "dl_mbps": 150.0, "wifi": {"signal_pct": 80}}


def test_summarize_bloat_and_dns_fail():
    m = summarize(_raw())
    assert m["ext_bloat_ms"] == 50.0 and m["gw_bloat_ms"] == 17.0
    assert m["dns_ms"] == 6.0 and round(m["dns_fail_pct"]) == 33


def test_postscore_prefers_less_bloat_and_none_without_internet():
    cfg = load_switch_config()
    good, _ = postscore(summarize(_raw(ext_load=35.0)), cfg)
    bad, _ = postscore(summarize(_raw(ext_load=200.0)), cfg)
    assert good > bad
    assert postscore(summarize(_raw(internet=False)), cfg) == (None, {})


SW = {"min_gain_pct": 10, "min_gain_abs": 5}


def _r(ssid, score, cur=False):
    return {"ssid": ssid, "postscore": score, "was_connected": cur}


def test_choose_switch_needs_clear_gain():
    assert choose_switch([_r("a", 64, True), _r("b", 71)], SW)["switch"]          # +11%, +7
    assert not choose_switch([_r("a", 64, True), _r("b", 68)], SW)["switch"]      # +6%
    assert not choose_switch([_r("a", 70, True), _r("b", 60)], SW)["switch"]      # 지금이 최고


def test_choose_switch_when_current_has_no_internet():
    d = choose_switch([_r("a", None, True), _r("b", 30), _r("c", None)], SW)
    assert d["switch"] and d["best"]["ssid"] == "b"
    assert not choose_switch([_r("a", None, True)], SW)["switch"]


def test_choose_switch_default_takes_best():
    assert choose_switch([_r("a", 70.0, True), _r("b", 70.4)], {"min_gain_pct": 0, "min_gain_abs": 0})["switch"]


def test_open_profile_xml_escapes_ssid():
    import xml.etree.ElementTree as ET
    from netdiag.experimental.probe import open_profile_xml
    root = ET.fromstring(open_profile_xml("카페 & <free>"))
    ns = "{http://www.microsoft.com/networking/WLAN/profile/v1}"
    assert root.find(f"{ns}name").text == "카페 & <free>"
    assert root.find(f".//{ns}authentication").text == "open"


def test_parse_profile_names_and_manual_xml():
    from netdiag.experimental.probe import parse_profile_names, manual_profile_xml
    text = ("Profiles on interface Wi-Fi 2:\n\nUser profiles\n-------------\n"
            "    All User Profile     : A_5G\n    Current User Profile : 카페 와이파이\n"
            "Wi-Fi 인터페이스의 프로필:\n    모든 사용자 프로필 : B\n    <None>\n")
    assert parse_profile_names(text) == ["A_5G", "카페 와이파이", "B"]
    xml = "<SSIDConfig><SSID/></SSIDConfig>\n<connectionMode>auto</connectionMode>"
    assert "<connectionMode>manual</connectionMode>" in manual_profile_xml(xml)
    assert "auto" not in manual_profile_xml(xml)
    assert "<connectionMode>manual</connectionMode>" in manual_profile_xml("<SSIDConfig></SSIDConfig>")


def test_metric_script_saves_sets_waits_and_restores():
    from netdiag.experimental.elevate import metric_script
    s = metric_script("Wi-Fi 2's", 500, 1234, r"C:\t\d")
    assert "'Wi-Fi 2''s'" in s and "$metric = 500" in s and "$ppid = 1234" in s and "Get-Process -Id $ppid" in s
    i_save, i_set, i_wait, i_restore = (s.index("state.json"), s.index("-InterfaceMetric $metric"),
                                        s.index("Get-Process"), s.index("AutomaticMetric Enabled"))
    assert i_save < i_set < i_wait < i_restore and s.rstrip().endswith("'ok'")


def test_profile_copy_problem_detects_enterprise():
    from netdiag.experimental.probe import profile_copy_problem, ENTERPRISE_NOTE
    assert profile_copy_problem("<security><useOneX>true</useOneX></security>") == ENTERPRISE_NOTE
    assert profile_copy_problem("<useOneX>false</useOneX><sharedKey>..</sharedKey>") is None


def test_add_profile_problem_reads_netsh_output():
    from netdiag.experimental.probe import add_profile_problem
    xml = "<authentication>WPA3ENT</authentication>"
    assert add_profile_problem('Profile Smart-CAU is added on interface Wi-Fi 2.', xml) is None
    assert add_profile_problem("프로필이 인터페이스에 추가되었습니다.", xml) is None
    msg = ('The security or connectivity setting in profile "Smart-CAU" is not supported '
           'by wireless adapter "Wi-Fi 2".')
    assert "WPA3-Enterprise" in add_profile_problem(msg, xml)
    assert "WPA3-Enterprise" in add_profile_problem("무선 어댑터에서 지원하지 않습니다.", xml)
    assert add_profile_problem("", xml).startswith("측정 어댑터로 프로필을 복사하지 못함")


def test_log_scale():
    from netdiag.experimental.probe import _log
    assert _log(None, 300, 1) is None and _log(0.5, 300, 1) == 0.0 and _log(500, 300, 1) == 1.0
    # 4 → 21Mbps 는 '5배' 차이라 60 → 300Mbps 와 비슷하게 오른다 (직선이면 0.01 vs 0.8)
    assert abs((_log(21, 300, 1) - _log(4, 300, 1)) - (_log(300, 300, 1) - _log(60, 300, 1))) < 0.05


def _m(dl, ext, load, loss=0.0):
    return {"internet": True, "dl_mbps": dl, "ext_p50": ext, "gw_p90": 3.0, "gw_loss_pct": 0.0, "ext_loss_pct": loss,
            "ext_bloat_ms": load - ext, "ext_load_p50": load, "dns_ms": 3.0}


def test_postscore_separates_saturated_line_from_hotspot():
    """11/21 집 실측: 스팀으로 회선이 꽉 찬 집(4Mbps, 외부 115ms, 사용 중 115ms = 평소부터 막혀서 늘어난 게 0)
    vs 핫스팟(21Mbps, 73ms, 사용 중 90ms). 예전 점수는 5점 차이(집이 '사용 중 지연' 만점)라 흔들림과 구분이 안 됐다."""
    cfg = load_switch_config()
    old = copy.deepcopy(cfg)
    for k in ("dl_scale", "load_mode"):
        old["postscore"].pop(k)
    home, hot = _m(4, 115, 115), _m(21, 73, 90)
    gap_old = postscore(hot, old)[0] - postscore(home, old)[0]
    gap_new = postscore(hot, cfg)[0] - postscore(home, cfg)[0]
    assert gap_old < 7 and gap_new > 12
    assert "사용 중 응답" in postscore(hot, cfg)[1] and "사용 중 지연" in postscore(hot, old)[1]
    # 조용한 집(94Mbps, 33ms, 사용 중 39ms)은 여전히 핫스팟보다 확실히 높다
    assert postscore(_m(94, 33, 39), cfg)[0] - postscore(_m(21, 78, 135), cfg)[0] > 15


def test_summarize_keeps_loaded_rtt():
    m = summarize(_raw(ext_load=200.0))
    assert m["ext_load_p50"] == 200.0


def test_dl_fail_text():
    from netdiag.experimental.probe_live import dl_fail_text
    assert dl_fail_text(429, "3035") == "다운로드 서버가 막음 (많이 받아서, 약 51분 뒤 풀림)"
    assert dl_fail_text(429, None) == "다운로드 서버가 막음 (많이 받아서)"
    assert dl_fail_text(503) == "다운로드 서버 응답 503"
    assert dl_fail_text(exc=True).startswith("다운로드 실패")


def test_align_download_compares_without_download_when_mixed():
    """11/21 집: 다운로드 서버가 집 IP 를 막아(429) 집은 다운로드 없이 환산돼 96점, 핫스팟은 다운로드 포함 74점.
    섞이면 모두 다운로드를 빼고 비교한다."""
    from netdiag.experimental.probe import align_download, download_mixed
    cfg = load_switch_config()
    home = dict(_m(90, 33, 40), dl_mbps=None, dl_error="다운로드 서버가 막음")
    hot = _m(30, 70, 95)
    res = [{"ssid": "home", "was_connected": True, "metrics": home, "postscore": postscore(home, cfg)[0]},
           {"ssid": "hot", "metrics": hot, "postscore": postscore(hot, cfg)[0]}]
    assert download_mixed([home, hot]) and not download_mixed([hot, hot]) and not download_mixed([home, home])
    note = align_download(res, cfg)
    assert "home" in note and "다운로드 빼고" in note
    assert res[1]["postscore_with_dl"] != res[1]["postscore"] and "다운로드" not in [k for k, v in res[1]["parts"].items() if v]
    assert align_download([res[1]], cfg) is None  # 하나뿐이면 그대로


def test_bench_analyze_drops_download_when_mixed():
    from netdiag.experimental import bench
    cfg = load_switch_config()
    base = dict(_raw(), t0=0, dns=[(0, 5.0), (1, 7.0)], tcp=[(0, 40.0)], t_load=None, t_first=None)
    a = dict(base, dl_series=[(1.0, 10_000_000), (2.0, 20_000_000)])
    b = dict(base, dl_series=[])
    res = bench.analyze([{"round": 1, "ssid": "a", "raw": a}, {"round": 1, "ssid": "b", "raw": b}], cfg, [(3, 2)])
    assert res["note"] and "다운로드 빼고" in bench.format_report(res, [(3, 2)], 30, 10)
    res2 = bench.analyze([{"round": 1, "ssid": "a", "raw": a}], cfg, [(3, 2)])
    assert res2["note"] is None


def test_default_min_gain_blocks_noise_but_keeps_real_switch():
    """2026-11-22 min_gain_abs 10: 11/21 브라우저 다운로드 때 +1.8~2.1점 헛갈아타기는 막고, 스팀 때 핫스팟 +16점은 통과."""
    sw = load_switch_config()["switch"]
    assert sw["min_gain_abs"] == 10
    assert choose_switch([_r("home", 70.5, True), _r("hotspot", 72.8)], sw)["switch"] is False
    assert choose_switch([_r("home", 57.3, True), _r("hotspot", 73.3)], sw)["switch"] is True


# ---------- 짧은 측정의 튐 막기 (2026-11-24) ----------
from netdiag.experimental.probe import extend_allowed, idle_suspect, settle_wait  # noqa: E402


def _pc():
    return load_switch_config()["probe"]


def _pings(vals, step=0.05):
    return [(i * step, v) for i, v in enumerate(vals)]


def _idle(gw=None, ext=None, dns=None):
    return {"gw_idle": _pings(gw if gw is not None else [3.0] * 60),
            "ext_idle": _pings(ext if ext is not None else [30.0] * 12, 0.25),
            "dns": dns if dns is not None else [10.0, 11.0, 9.0]}


def test_idle_suspect_quiet_is_none():
    assert idle_suspect(_idle(), _pc()) is None


def test_idle_suspect_catches_scan_like_gateway_spike():
    # 11/23 실측과 비슷: 평소 3ms 인데 몇 개만 100~246ms
    gw = [3.0] * 50 + [120.0, 246.0, 90.0, 150.0, 80.0, 60.0, 40.0, 70.0, 3.0, 3.0]
    why = idle_suspect(_idle(gw=gw), _pc())
    assert why and why.startswith("공유기 응답 튐")


def test_idle_suspect_small_ms_spread_is_not_spike():
    # 1 → 4ms 는 배수로는 크지만 절대 차이가 작아서 튐이 아님
    gw = [1.0] * 50 + [4.0] * 10
    assert idle_suspect(_idle(gw=gw), _pc()) is None


def test_idle_suspect_loss_and_few_replies_and_dns():
    pc = _pc()
    assert idle_suspect(_idle(ext=[30.0] * 10 + [None, None]), pc).startswith("외부 손실")
    assert idle_suspect(_idle(ext=[30.0] * 4), pc).startswith("외부 응답 4개")
    assert idle_suspect(_idle(gw=[3.0] * 55 + [None] * 5), pc).startswith("공유기 손실")
    assert idle_suspect(_idle(dns=[10.0, None, 9.0]), pc) == "DNS 실패"


def test_settle_wait_after_scan_and_connect():
    pc = {"scan_settle_sec": 2, "connect_settle_sec": 1}
    assert settle_wait(100.0, None, False, pc) == 0.0
    assert settle_wait(100.0, 99.5, False, pc) == 1.5          # 스캔 끝나고 0.5초 → 1.5초 더
    assert settle_wait(100.0, 90.0, False, pc) == 0.0          # 오래전 스캔
    assert settle_wait(100.0, 90.0, True, pc) == 1.0           # 방금 연결
    assert abs(settle_wait(100.0, 99.9, True, pc) - 1.9) < 1e-9


def test_extend_allowed_keeps_time_for_remaining_candidates():
    pc = _pc()   # budget 120, 후보마다 3 + 2 + 10 = 15초, 연장 5초
    assert extend_allowed(0, 4, pc)                 # 120 - 60 >= 5
    assert extend_allowed(100, 0, pc)               # 마지막 후보, 20초 남음
    assert extend_allowed(100, 1, pc)               # 20 - 15 = 5 → 딱 됨
    assert not extend_allowed(101, 1, pc)           # 19 - 15 = 4 < 5


def test_copy_profile_enterprise_checked_before_add(monkeypatch):
    """로그인하는 Wi-Fi(Enterprise)는 측정 어댑터로 복사하기 전에 이유를 돌려준다 (12-02 학교: 먼저 복사하면 외장이
    WPA3-Enterprise 를 지원하지 않아 '어댑터 미지원'으로 잘못 끝났음. 실제로는 외장으로 한 번 로그인하면 WPA2 로 붙음)."""
    import os
    from netdiag.experimental import probe_live as pl
    from netdiag.experimental.probe import ENTERPRISE_NOTE
    calls = []
    ent = ('<?xml version="1.0"?><WLANProfile><name>School</name><SSIDConfig><SSID><name>School</name></SSID>'
           '</SSIDConfig><MSM><security><authEncryption><authentication>WPA3ENT</authentication>'
           '<useOneX>true</useOneX></authEncryption></security></MSM></WLANProfile>')

    def fake_run(cmd, *a, **k):
        calls.append(cmd[2])
        if cmd[2] == "export":
            folder = next(x for x in cmd if x.startswith("folder="))[7:]
            with open(os.path.join(folder, "p.xml"), "w", encoding="utf-8") as f:
                f.write(ent)
            return ""
        return "The security or connectivity setting in profile is not supported"
    monkeypatch.setattr(pl, "run", fake_run)
    assert pl.copy_profile("Wi-Fi", "Wi-Fi 2", "School") == (None, ENTERPRISE_NOTE)
    assert calls == ["export"]                       # add·delete 를 부르지 않음

    calls.clear()                                    # 비밀번호 Wi-Fi 는 그대로 복사, 어댑터 미지원이면 그 이유
    ent = ent.replace("WPA3ENT", "WPA3SAE").replace("<useOneX>true", "<useOneX>false")
    name, why = pl.copy_profile("Wi-Fi", "Wi-Fi 2", "School")
    assert name is None and "WPA3-Personal" in why and calls == ["export", "add"]


def test_ip_config_fast_path(monkeypatch):
    """ip_config 는 IP Helper API + psutil 로 (PowerShell 4.5초 → 수 ms, 12-02). 못 쓰면 PowerShell 로."""
    import socket
    import types
    from netdiag.experimental import probe_live as pl
    from netdiag.probes import winapi
    ps = []
    monkeypatch.setattr(pl, "_ps_ip_config", lambda a: (ps.append(a), ("ps", "ps", "ps"))[1])
    monkeypatch.setattr(winapi, "adapters", lambda: [{"name": "Wi-Fi 2", "gateways": ["10.0.0.1"], "dns": ["10.0.0.53", "8.8.8.8"]},
                                                     {"name": "Wi-Fi", "gateways": [], "dns": []}])
    addr = lambda a: types.SimpleNamespace(family=socket.AF_INET, address=a)
    fake = types.SimpleNamespace(net_if_addrs=lambda: {"Wi-Fi 2": [addr("169.254.1.2"), addr("10.0.0.7")],
                                                       "Wi-Fi": [addr("169.254.9.9")]})
    monkeypatch.setitem(__import__("sys").modules, "psutil", fake)
    assert pl.ip_config("Wi-Fi 2") == ("10.0.0.7", "10.0.0.1", "10.0.0.53")
    assert pl.ip_config("Wi-Fi") == (None, None, None)              # 아직 IP·게이트웨이 없음 (connect 가 기다림)
    assert ps == []
    assert pl.ip_config("Ethernet") == ("ps", "ps", "ps") and ps == ["Ethernet"]   # 그 이름 어댑터를 못 찾으면 예전 길
    monkeypatch.setattr(winapi, "default_route", lambda: {"interface": "Wi-Fi 2"})
    assert pl.default_route() == "Wi-Fi 2"
    monkeypatch.setattr(winapi, "default_route", lambda: {})
    assert pl.default_route() == ""                                  # 기본 경로 없음
