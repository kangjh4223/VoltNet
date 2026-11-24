"""네트워크 기억 (실험, netmemo.py): 잘 안 바뀌는 정보만 저장해 연결 전에 후보 거르기. 실제 네트워크 X."""
import json
import time

from netdiag.experimental import cli as xcli
from netdiag.experimental import netmemo
from netdiag.experimental import probe_live as pl

NOW = 2_000_000_000.0


def test_line_id_hides_ip_and_depends_on_salt():
    a = netmemo.line_id("s1", "203.0.113.7")
    assert a == netmemo.line_id("s1", "203.0.113.7") and len(a) == 16 and "203" not in a
    assert a != netmemo.line_id("s2", "203.0.113.7") and a != netmemo.line_id("s1", "198.51.100.9")
    assert netmemo.line_id("s1", None) is None


def test_load_save_roundtrip_keeps_salt(tmp_path):
    p = str(tmp_path / "m.json")
    d = netmemo.load(p)
    netmemo.remember_line(d, "home", "r1", "abc", "SK브로드밴드", NOW)
    assert netmemo.save(d, p)
    d2 = netmemo.load(p)
    assert d2["salt"] == d["salt"] and netmemo.known_line(d2, "home", "r1", NOW + 10) == ("abc", "SK브로드밴드", 10)
    assert "203." not in open(p, encoding="utf-8").read()
    open(p, "w").write("깨짐")
    assert netmemo.load(p)["networks"] == {}


def test_ttls():
    d = netmemo.load("없는 파일")
    netmemo.remember_line(d, "home", "r1", "abc", None, NOW)
    assert netmemo.known_line(d, "home", "r1", NOW + netmemo.LINE_TTL + 1) is None       # 일주일 지나면 다시 확인
    netmemo.remember_unconnectable(d, "Smart-CAU", "r9", "MediaTek USB", "WPA3-Enterprise 미지원", NOW)
    assert netmemo.known_unconnectable(d, "Smart-CAU", "r9", "MediaTek USB", NOW + 60) == "WPA3-Enterprise 미지원"
    assert netmemo.known_unconnectable(d, "Smart-CAU", "r9", "Realtek", NOW + 60) is None    # 어댑터마다 따로
    assert netmemo.known_unconnectable(d, "Smart-CAU", "r9", "MediaTek USB", NOW + netmemo.UNCONNECTABLE_TTL + 1) is None
    netmemo.forget_unconnectable(d, "Smart-CAU", "r9", "MediaTek USB")
    assert netmemo.known_unconnectable(d, "Smart-CAU", "r9", "MediaTek USB", NOW) is None


def _row(ssid, bssid, connected=False):
    return {"ssid": ssid, "connected": connected, "best": {"bssid": bssid}, "bssids": [{"bssid": bssid, "band": "5"}]}


def test_memo_line_only_reorders_never_drops():
    """회선은 바뀔 수 있어서(핫스팟 Wi-Fi 공유를 껐다 켬) 기억으로 빼지 않고 재는 순서만: 다른 회선 → 모름 → 같은 회선."""
    from netdiag.experimental.scan import router_key
    d = netmemo.load("없는 파일")
    cur = "LIDHOME"
    targets = [_row("home", "04:09:a5:0b:be:87", True), _row("hotspot", "1a:fb:03:13:ef:6a"),
               _row("new", "33:22:33:44:55:66"), _row("cafe", "22:22:33:44:55:66")]
    netmemo.remember_line(d, "hotspot", router_key("1a:fb:03:13:ef:6a"), cur, "SK브로드밴드", NOW - 3 * 86400)
    netmemo.remember_line(d, "cafe", router_key("22:22:33:44:55:66"), "LIDOTHER", "KT", NOW - 3600)
    order, hints = xcli.memo_line_order(targets, d, "Wi-Fi", cur_lid=cur, now=NOW)
    assert [r["ssid"] for r in order] == ["home", "cafe", "new", "hotspot"]    # 모두 남고 순서만
    assert hints["hotspot"] == "지난번엔 지금과 같은 회선이었어요 (SK브로드밴드, 3일 전) → 뒤에 재요"
    assert hints["cafe"].startswith("지난번엔 지금과 다른 회선") and "new" not in hints
    assert xcli.memo_line_order(targets, None, "Wi-Fi", cur_lid=cur) == (targets, {})   # --no-memo


def test_line_changes_counted():
    d = netmemo.load("없는 파일")
    netmemo.remember_line(d, "hotspot", "r1", "LIDHOME", "SK브로드밴드", NOW)
    netmemo.remember_line(d, "hotspot", "r1", "LIDHOME", "SK브로드밴드", NOW + 60)
    netmemo.remember_line(d, "hotspot", "r1", "LIDLTE", "LG유플러스", NOW + 120)    # 휴대폰 Wi-Fi 끔
    n = d["networks"][netmemo.key("hotspot", "r1")]
    assert n["line_changes"] == 1 and n["isp"] == "LG유플러스"


class _Args:
    probe_iface, no_download, open, verbose, no_memo = "Wi-Fi 2", True, False, False, False


def test_run_probes_skips_known_unconnectable_and_remembers(monkeypatch):
    from netdiag.experimental.scan import router_key
    d = netmemo.load()
    netmemo.remember_unconnectable(d, "Smart-CAU", router_key("44:22:33:44:55:66"), "MediaTek USB", "WPA3-Enterprise 미지원")
    netmemo.save(d)
    state = {"Wi-Fi 2": {"interface": "Wi-Fi 2", "connected": True, "ssid": None, "description": "MediaTek USB",
                         "bssid": "1a:fb:03:13:ef:6a", "band": "5GHz"}}
    tried = []

    def connect(a, prof, ssid, t, trace=None):
        tried.append(ssid)
        state["Wi-Fi 2"]["ssid"] = ssid
        return True, 1.0, ("172.20.10.2", "172.20.10.1", "172.20.10.1"), ""

    def measure(ip, gw, dns, cfg, download=True, **kw):
        return {"internet": True, "gw_idle": [(0, 3.0)], "gw_load": [], "ext_idle": [(0, 40.0)], "ext_load": [],
                "dns": [3.0], "tcp": [30.0], "dl_mbps": None}

    monkeypatch.setattr(pl, "wifi_state", lambda a: state.get(a, {}))
    monkeypatch.setattr(pl, "profile_names", lambda a: ["hotspot", "Smart-CAU"])
    monkeypatch.setattr(pl, "connect", connect)
    monkeypatch.setattr(pl, "is_metered", lambda p: False)
    monkeypatch.setattr(pl, "measure", measure)
    monkeypatch.setattr(pl, "ip_config", lambda a: (None, None, None))
    monkeypatch.setattr(xcli, "_try_portal", lambda *a: None)
    monkeypatch.setattr(xcli, "_line_of", lambda ip, ref, cache, salt=None: {"isp": "LG유플러스", "same_as_current": False,
                                                                             "line_id": "LIDHOT"})
    targets = [{"ssid": s, "profile": s, "open": False, "prescore": 50, "connected": False, "best": {"bssid": b}}
               for s, b in (("Smart-CAU", "44:22:33:44:55:66"), ("hotspot", "1a:fb:03:13:ef:6a"))]
    from netdiag.experimental.scan import load_switch_config
    res = xcli._run_probes("Wi-Fi", targets, load_switch_config(), _Args(), time.perf_counter(), [])
    assert tried == ["hotspot"]                                              # 못 붙는다고 기억한 곳은 시도 안 함
    assert res[0]["from_memo"] and res[0]["connect_ok"] is False
    saved = netmemo.load()
    k = netmemo.known_line(saved, "hotspot", router_key("1a:fb:03:13:ef:6a"))
    assert k[0] == "LIDHOT" and k[1] == "LG유플러스"                         # 측정한 회선은 기억
    assert saved["networks"][netmemo.key("hotspot", router_key("1a:fb:03:13:ef:6a"))]["last_score"] is not None
    assert json.dumps(saved).count("172.20") == 0                            # IP 는 안 남김


# ---------- 스캔할 때 바로 기억, 진단할 때 기억 ----------
def test_remember_scan_rows_keeps_only_switchable_networks():
    from netdiag.experimental.scan import router_key
    d = netmemo.load("없는 파일")
    rows = [{"ssid": "home", "profile": "home", "connected": True, "open": False, "auth": "rsna_psk",
             "best": {"bssid": "04:09:a5:0b:be:87"},
             "bssids": [{"bssid": "04:09:a5:0b:be:87", "band": "5"}, {"bssid": "42:09:a5:0b:be:86", "band": "2.4"}]},
            {"ssid": "free", "profile": None, "connected": False, "open": True, "auth": "open",
             "best": {"bssid": "22:22:33:44:55:66"}, "bssids": [{"bssid": "22:22:33:44:55:66", "band": "2.4"}]},
            {"ssid": "neighbor", "profile": None, "connected": False, "open": False, "auth": "rsna_psk",
             "best": {"bssid": "33:22:33:44:55:66"}, "bssids": [{"bssid": "33:22:33:44:55:66", "band": "5"}]}]
    assert netmemo.remember_scan_rows(d, rows, NOW) == 2                     # 이웃 공유기(프로필 없음)는 안 남김
    home = d["networks"][netmemo.key("home", router_key("04:09:a5:0b:be:87"))]
    assert home["seen"] == {"at": NOW, "bands": ["2.4", "5"], "auth": "rsna_psk", "profile": True, "open": False}
    assert d["networks"][netmemo.key("free", router_key("22:22:33:44:55:66"))]["seen"]["open"] is True


def test_prune_drops_long_unseen():
    d = netmemo.load("없는 파일")
    netmemo.remember_seen(d, "old", "r1", {"5"}, None, True, False, NOW - netmemo.SEEN_KEEP - 10)
    netmemo.remember_seen(d, "new", "r2", {"5"}, None, True, False, NOW - 10)
    netmemo.remember_line(d, "old2", "r3", "LID", "KT", NOW - 10)
    assert netmemo.prune(d, NOW) == 1 and sorted(n["ssid"] for n in d["networks"].values()) == ["new", "old2"]


def test_wrap_line_lookup_remembers_current_network(tmp_path):
    p = str(tmp_path / "m.json")
    info = {"public_ip": "203.0.113.7", "isp": "SK브로드밴드"}
    f = netmemo.wrap_line_lookup(lambda: info, path=p, current=lambda: ("home", "r1"))
    assert f() is info                                                        # 메인 조회 결과는 그대로
    d = netmemo.load(p)
    lid, isp, _ = netmemo.known_line(d, "home", "r1")
    assert lid == netmemo.line_id(d["salt"], "203.0.113.7") and isp == "SK브로드밴드"
    assert "203.0.113.7" not in open(p, encoding="utf-8").read()
    # 유선·연결 없음이면 안 남기고, 기억이 망가져도 조회 결과는 그대로
    g = netmemo.wrap_line_lookup(lambda: info, path=p, current=lambda: None)
    assert g() is info
    h = netmemo.wrap_line_lookup(lambda: info, path=p, current=lambda: 1 / 0)
    assert h() is info
    assert netmemo.wrap_line_lookup(lambda: {}, path=p, current=lambda: ("x", "y"))() == {}


def test_make_engine_wraps_line_lookup_when_live(monkeypatch):
    import sys
    import types
    from netdiag import cli as main_cli
    monkeypatch.setattr(main_cli, "_probe_factory", lambda args: (lambda: None))
    eng, _ = main_cli._make_engine(types.SimpleNamespace(config=None, db=":memory:", sim=None))
    assert eng.line_lookup is not None and eng.line_lookup.__name__ == "wrapped"
    eng2, _ = main_cli._make_engine(types.SimpleNamespace(config=None, db=":memory:", sim="normal"))
    assert eng2.line_lookup is None
