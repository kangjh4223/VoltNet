"""실험 기능 wifi-scan 의 순수 함수 (IE 파서, 후보 순위)."""
from netdiag.experimental.ies import parse_ies
from netdiag.experimental.scan import build_candidates, group_targets, load_comparable, merge_recent, router_key

CFG = {"min_rssi_dbm": -70, "client_streams": 2,
       "prescore": {"rssi_best": -50, "rssi_worst": -80, "w_signal": 50, "rate_ref_mbps": 1200, "w_rate": 20,
                    "w_util": 30, "w_stations": 0.5, "max_stations": 30, "w_cochannel": 3, "max_cochannel": 5}}


def ie(eid, data):
    return bytes([eid, len(data)]) + bytes(data)


def vht_cap(streams):
    m = 0xFFFF
    for k in range(streams):
        m &= ~(0x3 << (2 * k))           # 0 = MCS 0-7 지원
    return ie(191, [0, 0, 0, 0] + list(m.to_bytes(2, "little")) + [0] * 6)


def he_cap(streams):
    m = 0xFFFF
    for k in range(streams):
        m &= ~(0x3 << (2 * k))
    return ie(255, [35] + [0] * 6 + [0] * 11 + list(m.to_bytes(2, "little")) + [0, 0])


def test_parse_bss_load_and_ac_80():
    blob = (ie(0, b"cafe") + ie(11, [7, 0, 128, 0, 0]) + ie(45, [0] * 3 + [0xFF, 0xFF, 0, 0] + [0] * 19)
            + ie(61, [36, 0x05] + [0] * 20) + vht_cap(2) + ie(192, [1, 42, 0, 0, 0]))
    p = parse_ies(blob, "5")
    assert p["ssid"] == "cafe"
    assert p["station_count"] == 7 and p["channel_util_pct"] == 50.2
    assert (p["standard"], p["width_mhz"], p["streams"]) == ("ac", 80, 2)
    assert p["max_rate_mbps"] == 866.6


def test_parse_ax_160_and_truncated_ie():
    blob = he_cap(4) + ie(192, [1, 50, 58, 0, 0]) + bytes([11, 5, 1])   # 마지막 IE 는 잘림
    p = parse_ies(blob, "5")
    assert (p["standard"], p["width_mhz"], p["streams"]) == ("ax", 160, 4)
    assert p["station_count"] is None
    assert p["max_rate_mbps"] == 2402.0                                  # 노트북 2 스트림으로 제한


def test_24ghz_width_capped_and_legacy():
    assert parse_ies(ie(61, [6, 0x05]) + ie(192, [1, 0, 0]), "2.4")["width_mhz"] == 40
    assert parse_ies(b"", "2.4")["standard"] == "legacy"


def bss(ssid, bssid, rssi, band="5", ch=36, ies=b""):
    return {"ssid": ssid, "bssid": bssid, "rssi_dbm": rssi, "band": band, "channel": ch, "ies": ies}


def net(ssid, profile=True, connected=False, security=True):
    return {"ssid": ssid, "profile": ssid if profile else "", "connectable": True, "signal_pct": 80,
            "security": security, "auth": "rsna_psk", "connected": connected, "has_profile": profile}


def test_candidates_filter_and_order():
    bl = [bss("home", "aa:00:00:00:00:01", -50, ch=36),
          bss("good", "aa:00:00:00:00:02", -55, ch=149), bss("good", "aa:00:00:00:00:03", -65, ch=149),
          bss("busy", "bb:00:00:00:00:09", -55, ch=36, ies=ie(11, [30, 0, 230, 0, 0])),
          bss("far", "cc:00:00:00:00:01", -75), bss("nopw", "dd:00:00:00:00:01", -40),
          bss("open", "ee:00:00:00:00:01", -40)]
    nets = [net("home", connected=True), net("good"), net("busy"), net("far"), net("nopw", profile=False),
            net("open", profile=False, security=False)]
    rows = build_candidates(bl, nets, CFG)
    by = {r["ssid"]: r for r in rows}
    assert rows[0]["ssid"] == "home"
    # busy 만 BSS Load 가 있어서 BSS Load 는 모두 뺌 (load_comparable) → good·busy 는 신호·속도가 같아 순서 상관없음
    elig = [r["ssid"] for r in rows if r["eligible"] and not r["connected"]]
    assert elig[0] == "open" and set(elig[1:]) == {"good", "busy"}
    assert by["good"]["best"]["rssi_dbm"] == -55 and len(by["good"]["bssids"]) == 2
    assert by["busy"]["best"]["cochannel"] == 1                         # home 과 같은 채널
    assert by["good"]["best"]["cochannel"] == 1                         # 같은 SSID 라도 다른 공유기(메시)는 간섭
    assert by["far"]["reason"].startswith("신호 약함")
    assert by["nopw"]["reason"] == "저장된 비밀번호 없음"
    assert by["open"]["open"] and not by["good"]["open"]


def test_same_radio_multi_ssid_not_counted_as_cochannel():
    bl = [bss("a", "02:11:22:33:44:55", -50), bss("a-guest", "06:11:22:33:44:55", -50)]
    rows = build_candidates(bl, [net("a"), net("a-guest")], CFG)
    assert all(r["best"]["cochannel"] == 0 for r in rows)


def _row(ssid, bss, connected=False):
    b = [{"bssid": x, "band": band} for x, band in bss]
    return {"ssid": ssid, "connected": connected, "best": b[0], "bssids": b}


def test_router_key_same_box():
    assert router_key("04:09:a5:0b:be:87") == router_key("42:09:A5:0B:BE:85")
    assert router_key("04:09:a5:0b:be:87") != router_key("04:09:a5:0b:bf:87")


def test_group_targets_one_per_router_band():
    rows = [_row("r24", [("42:09:a5:0b:be:86", "2.4")], connected=True),
            _row("r5", [("42:09:a5:0b:be:87", "5")]),
            _row("dual", [("04:09:a5:0b:be:86", "2.4"), ("04:09:a5:0b:be:87", "5")]),
            _row("r5b", [("04:09:a5:0b:be:88", "5")]),
            _row("other", [("aa:bb:cc:dd:ee:01", "5")])]
    targets, skipped = group_targets(rows)
    assert [r["ssid"] for r in targets] == ["r24", "r5", "other"]
    assert {r["ssid"]: reps for r, reps in skipped} == {"dual": ["r24", "r5"], "r5b": ["r5"]}


def test_group_targets_dual_kept_when_band_uncovered():
    rows = [_row("r24", [("42:09:a5:0b:be:86", "2.4")]),
            _row("dual", [("04:09:a5:0b:be:86", "2.4"), ("04:09:a5:0b:be:87", "5")])]
    assert [r["ssid"] for r in group_targets(rows)[0]] == ["r24", "dual"]


def test_group_targets_connected_dual_uses_current_band():
    rows = [_row("dual", [("04:09:a5:0b:be:86", "2.4"), ("04:09:a5:0b:be:87", "5")], connected=True),
            _row("r5", [("42:09:a5:0b:be:87", "5")]),
            _row("r24", [("42:09:a5:0b:be:86", "2.4")])]
    targets, skipped = group_targets(rows, current_band="5")
    assert [r["ssid"] for r in targets] == ["dual", "r24"]
    assert [(r["ssid"], reps) for r, reps in skipped] == [("r5", ["dual"])]


# ---------- BSS Load 가 있는 공유기만 깎이지 않게 (2026-11-24) ----------
def test_bss_load_ignored_when_some_candidates_lack_it():
    # 학교 AP(알려 줌, 사용률 90%)와 핫스팟(안 알려 줌). 예전엔 학교만 -27 -10 깎였다
    bl = [bss("home", "aa:00:00:00:00:01", -50, ch=36),
          bss("school", "bb:00:00:00:00:01", -55, ch=149, ies=ie(11, [20, 0, 230, 0, 0])),
          bss("hotspot", "cc:00:00:00:00:01", -55, ch=44)]
    rows = build_candidates(bl, [net("home", connected=True), net("school"), net("hotspot")], CFG)
    by = {r["ssid"]: r for r in rows}
    assert not load_comparable(rows)
    assert "util" not in by["school"]["parts"] and "stations" not in by["school"]["parts"]
    assert by["school"]["prescore"] == by["hotspot"]["prescore"]


def test_bss_load_used_when_all_candidates_have_it():
    bl = [bss("home", "aa:00:00:00:00:01", -50, ch=36, ies=ie(11, [2, 0, 25, 0, 0])),
          bss("busy", "bb:00:00:00:00:01", -55, ch=149, ies=ie(11, [20, 0, 230, 0, 0])),
          bss("calm", "cc:00:00:00:00:01", -55, ch=44, ies=ie(11, [1, 0, 10, 0, 0])),
          bss("far", "dd:00:00:00:00:01", -78, ch=100)]           # 갈 수 없는 후보(신호 약함)는 비교에 안 셈
    rows = build_candidates(bl, [net("home", connected=True), net("busy"), net("calm"), net("far")], CFG)
    by = {r["ssid"]: r for r in rows}
    assert load_comparable(rows)
    assert by["busy"]["parts"]["util"] < by["calm"]["parts"]["util"] < 0
    assert by["calm"]["prescore"] > by["busy"]["prescore"]


# ---------- 최근 스캔 합치기 (2026-11-25, 카페 5G 가 스캔 4번 중 1번만 잡힘) ----------
def _cafe_scan(with_5g):
    bl = [bss("CAFE", "58:86:94:0c:35:ec", -34, band="2.4", ch=2)]
    nets = [net("CAFE", connected=True)]
    if with_5g:
        bl.append(bss("CAFE_5G", "5a:86:94:4c:35:ec", -31, ch=128))
        nets.append(net("CAFE_5G", profile=False))
    return bl, nets


def test_merge_recent_keeps_network_missed_by_one_scan():
    cache = {}
    merge_recent(cache, *_cafe_scan(True), now=100.0, keep_sec=90)
    bl, nets = merge_recent(cache, *_cafe_scan(False), now=130.0, keep_sec=90)
    rows = {r["ssid"]: r for r in build_candidates(bl, nets, CFG)}
    assert "CAFE_5G" in rows
    assert rows["CAFE_5G"]["reason"] == "저장된 비밀번호 없음"      # 네트워크 정보도 남아서 비밀번호 입력·복사 후보 그대로
    assert rows["CAFE_5G"]["best"]["stale_sec"] == 30
    assert rows["CAFE"]["connected"] and "stale_sec" not in rows["CAFE"]["best"]


def test_merge_recent_drops_old_and_never_keeps_stale_connected():
    cache = {}
    merge_recent(cache, *_cafe_scan(True), now=100.0, keep_sec=90)
    # 다른 Wi-Fi 로 옮긴 뒤: 예전 CAFE 는 남지만 '지금 연결' 이 아님
    bl, nets = merge_recent(cache, [bss("HOME", "aa:00:00:00:00:01", -40)], [net("HOME", connected=True)],
                            now=150.0, keep_sec=90)
    rows = {r["ssid"]: r for r in build_candidates(bl, nets, CFG)}
    assert rows["HOME"]["connected"] and not rows["CAFE"]["connected"]
    bl, nets = merge_recent(cache, [bss("HOME", "aa:00:00:00:00:01", -40)], [net("HOME", connected=True)],
                            now=200.0, keep_sec=90)
    assert {r["ssid"] for r in build_candidates(bl, nets, CFG)} == {"HOME"}   # 100초 지난 것은 빠짐


def test_merge_recent_keeps_every_row_of_a_network():
    # Windows 목록은 같은 SSID 가 '저장된 프로필 줄' + '프로필 없는 줄' 두 줄. 둘 다 남아야 저장된 Wi-Fi 로 보임
    cache = {}
    bl = [bss("CAFE", "58:86:94:0c:35:ec", -34, band="2.4", ch=2), bss("CAFE_5G", "5a:86:94:4c:35:ec", -31, ch=128)]
    nets = [net("CAFE", connected=True), net("CAFE_5G"), net("CAFE_5G", profile=False)]
    merge_recent(cache, bl, nets, now=100.0, keep_sec=90)
    bl, nets = merge_recent(cache, *_cafe_scan(False), now=110.0, keep_sec=90)
    rows = {r["ssid"]: r for r in build_candidates(bl, nets, CFG)}
    assert rows["CAFE_5G"]["profile"] == "CAFE_5G" and rows["CAFE_5G"]["eligible"]
