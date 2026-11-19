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
    assert "'Wi-Fi 2''s'" in s and "-InterfaceMetric 500" in s and "Get-Process -Id 1234" in s
    i_save, i_set, i_wait, i_restore = (s.index("state.json"), s.index("-InterfaceMetric 500"),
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
