import pytest

from netdiag.experimental import vpn


def test_parse_status_exit_node_and_options():
    d = {"BackendState": "Running", "Self": {"TailscaleIPs": ["100.87.0.1", "fd7a::1"]},
         "Peer": {
             "a": {"DNSName": "sonserver.tail1234.ts.net.", "HostName": "sonserver", "TailscaleIPs": ["100.126.0.2"],
                   "Online": True, "ExitNodeOption": True, "ExitNode": True, "OS": "linux"},
             "b": {"DNSName": "nas.tail1234.ts.net.", "TailscaleIPs": ["100.1.1.1"], "Online": False,
                   "ExitNodeOption": True, "OS": "linux"},
             "c": {"DNSName": "phone.tail1234.ts.net.", "TailscaleIPs": ["100.2.2.2"], "Online": True, "OS": "android"}},
         "ExitNodeStatus": {"Online": True, "TailscaleIPs": ["100.126.0.2/32"]}}
    st = vpn.parse_status(d)
    assert st["running"] and st["self_ip"] == "100.87.0.1"
    assert st["exit_node"] == {"name": "sonserver", "ip": "100.126.0.2", "online": True, "os": "linux"}
    assert [o["name"] for o in st["options"]] == ["sonserver", "nas"]   # 온라인 먼저, exit node 아닌 기기는 빠짐


def test_parse_status_no_exit_node():
    st = vpn.parse_status({"BackendState": "Stopped"})
    assert not st["running"] and st["exit_node"] is None and st["options"] == []


def test_bypass_hosts_public_only_dedup():
    got = vpn.bypass_hosts(["8.8.8.8", "192.168.35.1", "100.100.100.100"], "8.8.8.8", ["1.1.1.1", "x; rm", None, "10.0.0.1"])
    assert got == ["8.8.8.8", "1.1.1.1"]


def test_measurement_targets_cover_main_probes_not_roam_ping():
    t = vpn.measurement_targets(["219.250.36.130", "192.168.35.1"], extra=["58.1.2.3"])
    for ip in ("8.8.8.8", "1.1.1.1", "168.126.63.1", "164.124.101.2", "219.250.36.130", "58.1.2.3"):
        assert ip in t
    assert "192.168.35.1" not in t
    assert "9.9.9.9" not in t        # 갈아타기 실험 ping 은 터널로 가야 함


def test_route_script_only_validated_values():
    s = vpn.route_script(["8.8.8.8", "1.1.1.1'; Remove-Item C:\\ -Recurse; '"], 9, "192.168.35.1", 1234, "C:\\t'mp")
    assert "@('8.8.8.8')" in s
    assert "Remove-Item C:" not in s
    assert "$idx = 9" in s and "$gw = '192.168.35.1'" in s and "'C:\\t''mp'" in s
    assert "ActiveStore" in s and "Remove-NetRoute" in s
    with pytest.raises(ValueError):
        vpn.route_script(["8.8.8.8"], 9, "192.168.35.1'; whoami; '", 1, "d")


def test_max_gap():
    assert vpn.max_gap([1, 2, 6, 7], 0, 8) == 4
    assert vpn.max_gap([], 10, 13) == 3
    assert vpn.max_gap([1, 20], 5, 10) == 5


def test_summarize_roam_survived():
    reads = [(t / 2, 16384) for t in range(0, 20)] + [(t / 2, 16384) for t in range(28, 80)]   # 10~14초 멈춤
    pings = [(t / 5, None if 50 <= t < 65 else 20) for t in range(0, 200)]
    sm = vpn.summarize_roam({"reads": reads, "error": None, "eof": None}, pings, t_switch=9.5, t_end=40)
    assert sm["survived"] and sm["error"] is None
    assert sm["stream_gap_sec"] == 4.5
    assert sm["ping_gap_sec"] == 3.2 and sm["ping_lost_after"] == 15


def test_summarize_roam_broken():
    reads = [(t / 2, 16384) for t in range(0, 20)]
    sm = vpn.summarize_roam({"reads": reads, "error": (21.0, "ConnectionResetError: x"), "eof": None},
                            [], t_switch=9.75, t_end=40)
    assert not sm["survived"] and sm["error_after_sec"] == 11.2 and sm["bytes_after"] == 0
