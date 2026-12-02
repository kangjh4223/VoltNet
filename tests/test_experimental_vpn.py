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
    assert st["exit_node"] == {"name": "sonserver", "ip": "100.126.0.2", "online": True, "os": "linux",
                               "path": None, "rx": None, "tx": None}
    assert [o["name"] for o in st["options"]] == ["sonserver", "nas"]   # 온라인 먼저, exit node 아닌 기기는 빠짐


def test_peer_path_kinds():
    assert vpn.peer_path({"CurAddr": "192.168.35.201:41641", "Relay": "tok"}) == "lan"
    assert vpn.peer_path({"CurAddr": "175.1.2.3:41641", "Relay": "tok"}) == "direct"
    assert vpn.peer_path({"CurAddr": "[2600:1700::1]:41641"}) == "direct"
    assert vpn.peer_path({"CurAddr": "", "Relay": "tok"}) == "relay:tok"
    assert vpn.peer_path({}) is None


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


# ---------------------------------------------------------------- wifi-vpn-report

from netdiag.experimental import vpn_report as vr


def _rec(vpn_on, survived, frm="HOME", to="PHONE", labels=None, rcvbuf=32768):
    return {"kind": "vpn-roam", "time": "2026-12-02 15:00:00", "vpn_on": vpn_on, "exit_node": "srv" if vpn_on else None,
            "from_ssid": frm, "to_ssid": to, "labels": labels or {}, "connect_ok": True, "connect_sec": 2.0,
            "other_adapters": [{"name": "Wi-Fi 2", "connected": True}],
            "tunnel": {"before": {"path": "lan"}, "after": {"path": "relay:tok"}} if vpn_on else None,
            "download": {"rcvbuf": rcvbuf, "bytes_total": 100, "error": None if survived else [10.8, "ConnectionResetError: x"]},
            "summary": {"survived": survived, "error": None if survived else "ConnectionResetError: x",
                        "error_after_sec": None if survived else 0.8, "stream_gap_sec": 1.5, "ping_gap_sec": 0.4,
                        "ping_lost_after": 2, "bytes_after": 6_000_000 if survived else 0},
            "t": {"switch": 10.0, "connected": 12.0, "end": 42.0},
            "routes": [(0.0, "Wi-Fi"), (10.4, "Wi-Fi 2")], "reads": [(1.0, 100)], "pings": [(1.1, 20), (10.5, None)]}


def test_label_map_uses_labels_then_letters():
    recs = [_rec(False, False), _rec(True, True, labels={"from": "집 2.4G", "to": "핫스팟"}), _rec(True, True, to="CAFE")]
    assert vr.label_map(recs) == {"HOME": "집 2.4G", "PHONE": "핫스팟", "CAFE": "네트워크 A"}


def test_report_rows_stats_and_md_hide_ssid():
    recs = [_rec(False, False), _rec(True, True), _rec(True, True, rcvbuf=None)]
    labels = vr.label_map(recs)
    rows = [vr.run_row(str(i), r, labels) for i, r in enumerate(recs)]
    assert rows[1]["tunnel_before"] == "lan" and rows[1]["tunnel_after"] == "relay:tok"
    assert rows[2]["stream_gap_sec"] is None        # 버퍼 고정 전 기록은 멈춤 시간을 안 씀
    st = vr.group_stats(rows)
    assert st["끔"] == {"runs": 1, "survived": 0, "stream_gap_med": None, "ping_gap_med": 0.4, "connect_med": 2.0,
                       "error_after_med": 0.8}
    assert st["켬 · tailscale"]["survived"] == 2 and st["켬 · tailscale"]["stream_gap_med"] == 1.5
    md = vr.render_md(rows, st)
    assert "HOME" not in md and "PHONE" not in md and "네트워크 A → 네트워크 B" in md
    assert "| 켬 · tailscale | 2 | 2/2 |" in md


def test_group_stats_by_provider():
    recs = [_rec(True, True), dict(_rec(True, False), vpn_provider="warp"), _rec(False, False)]
    rows = [vr.run_row(str(i), r, vr.label_map(recs)) for i, r in enumerate(recs)]
    st = vr.group_stats(rows)
    assert list(st) == ["끔", "켬 · tailscale", "켬 · warp"]
    assert st["켬 · warp"]["survived"] == 0


def test_excluded_runs_shown_not_counted():
    recs = [_rec(False, False), dict(_rec(False, True), exclude="VPN 상태 불명")]
    rows = [vr.run_row(str(i), r, vr.label_map(recs)) for i, r in enumerate(recs)]
    st = vr.group_stats(rows)
    assert st["끔"]["runs"] == 1 and st["끔"]["survived"] == 0
    assert "집계 제외: VPN 상태 불명" in vr.render_md(rows, st)


def test_active_tunnel_any_vpn():
    ads = [{"name": "Wi-Fi", "description": "Realtek 8852CE WiFi 6E", "wireless": True},
           {"name": "wg0", "description": "WireGuard Tunnel", "wireless": False},
           {"name": "CloudflareWARP", "description": "Cloudflare WARP Interface Tunnel", "wireless": False},
           {"name": "이더넷", "description": "Realtek PCIe GbE", "wireless": False}]
    assert vpn.active_tunnel({"interface": "wg0"}, ads) == {"adapter": "wg0", "kind": "wireguard"}
    assert vpn.active_tunnel({"interface": "CloudflareWARP"}, ads)["kind"] == "warp"
    assert vpn.active_tunnel({"interface": "Wi-Fi"}, ads) is None
    assert vpn.active_tunnel({"interface": "이더넷"}, ads) is None
    assert vpn.active_tunnel({}, ads) is None


def test_timeline_rows_sorted_with_events():
    ev = vr.timeline_rows(_rec(False, False))
    kinds = [e[1] for e in ev]
    assert kinds == ["route", "read", "ping", "switch", "route", "ping_lost", "error", "connected", "end"]


def test_server_rtt_verdict_limit():
    from netdiag.experimental import vpn
    assert vpn.server_rtt_verdict([6, 7, 6, None, 8], 30)["ok"] is True              # 집 서버
    v = vpn.server_rtt_verdict([73, 70, 75, 181, 72], 30)                            # 오라클 오사카
    assert v["ok"] is False and v["median"] == 73 and "30ms" in v["reason"]
    assert vpn.server_rtt_verdict([None, None, None], 30)["ok"] is False
    assert vpn.server_rtt_verdict([5, None, None, None], 30)["ok"] is False           # 75% 손실
    assert vpn.server_rtt_verdict([30, 30, 30], 30)["ok"] is True                      # 기준 이하는 됨


def test_vpn_limits_from_config():
    from netdiag.experimental import vpn
    assert vpn.vpn_limits(None) == {"max_ms": 30.0, "pings": 10}
    assert vpn.vpn_limits({"vpn": {"max_server_rtt_ms": 20, "check_pings": 5}}) == {"max_ms": 20.0, "pings": 5}


def test_report_splits_by_exit_node():
    """출구 서버별 표: 칸이 없는 예전 Tailscale 기록은 집 서버, 새 기록은 그 출구 이름표 (12-02 오라클 서버 추가)."""
    old = _rec(True, True)
    old.pop("exit_node", None)
    oracle = dict(_rec(True, True), exit_node="measurement-central")
    recs = [_rec(False, False), old, oracle]
    rows = [vr.run_row(str(i), r, vr.label_map(recs)) for i, r in enumerate(recs)]
    assert rows[1]["exit_node"] == "sonserver" and rows[2]["exit_node"] == "measurement-central"
    assert rows[0]["exit_node"] == ""
    md = vr.render_md(rows, vr.group_stats(rows))
    assert "### 출구 서버별" in md
    assert "켬 · tailscale · 집 서버 (같은 집 회선) | 1 | 1/1" in md
    assert "켬 · tailscale · 오라클 오사카 (다른 회선) | 1 | 1/1" in md
    assert "| 켬 · tailscale | 2 | 2/2 |" in md                 # 기존 요약은 그대로
