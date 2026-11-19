"""Windows API 측정 (config-v3). 순수 부분은 어디서나, 실제 API 호출은 Windows 에서만."""
import queue
import sys

import pytest

from netdiag.probes import live, winapi

win = pytest.mark.skipif(sys.platform != "win32", reason="Windows API")


def test_band_of_frequency():
    assert winapi.band_of(2437000) == "2.4 GHz"
    assert winapi.band_of(5745000) == "5 GHz"
    assert winapi.band_of(5975000) == "6 GHz"
    assert winapi.band_of(None, channel=6) == "2.4 GHz"     # 주파수를 모르면 채널로
    assert winapi.band_of(None, channel=149) == "5 GHz"
    assert winapi.band_of(None, None) is None


def _it(guid, state):
    return {"guid_str": guid, "state": state, "description": guid}


def test_pick_wlan_interface_prefers_route_adapter():
    ifaces = [_it("aaaa", winapi.WLAN_STATE_CONNECTED), _it("bbbb", winapi.WLAN_STATE_CONNECTED)]
    assert winapi.pick_wlan_interface(ifaces, "{BBBB}")["guid_str"] == "bbbb"   # 기본 경로 어댑터
    assert winapi.pick_wlan_interface(ifaces)["guid_str"] == "aaaa"


def test_pick_wlan_interface_falls_back_to_connected():
    ifaces = [_it("aaaa", 4), _it("bbbb", winapi.WLAN_STATE_CONNECTED)]
    assert winapi.pick_wlan_interface(ifaces, "cccc")["guid_str"] == "bbbb"     # 유선 등 무선이 아닌 경로
    assert winapi.pick_wlan_interface([_it("aaaa", 4)])["guid_str"] == "aaaa"
    assert winapi.pick_wlan_interface([]) is None


@win
def test_loopback_echo_is_sub_millisecond():
    p = winapi.Pinger("127.0.0.1")
    try:
        assert p.ok
        assert p.echo(1000) == 0.5          # ping.exe 의 '<1ms' 와 같은 값
    finally:
        p.close()


@win
def test_unresolvable_host_is_loss_not_exception():
    p = winapi.Pinger("no-such-host.invalid")
    try:
        assert p.echo(200) is None
    finally:
        p.close()


@win
def test_ping_stream_emits_results():
    q = queue.Queue()
    s = live.PingStream("gw", "127.0.0.1", q)
    s.start()
    first = q.get(timeout=3)
    s.stop()
    s.join(timeout=3)
    assert first.target == "gw" and first.seq == 1 and first.rtt_ms == 0.5


@win
def test_api_calls_do_not_raise():
    assert isinstance(winapi.default_route(), dict)
    assert isinstance(winapi.wifi_status(), dict)
    assert isinstance(winapi.adapters(), list)
