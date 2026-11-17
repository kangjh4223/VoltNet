"""① 연결 전 평가: BSS 목록 + 저장된 프로필 → 후보 순위 (순수 함수).

후보 조건 (사용자 결정): 연결할 수 있고(저장된 프로필이 있어 비밀번호 없이), 신호가 일정 이상.
인터넷 제공 여부는 연결해 봐야 알 수 있으므로 ② 에서 확인한다.
"""
import json
import os

from netdiag.experimental.ies import max_rate, parse_ies

DEFAULT_CONFIG_PATH = os.path.join(os.path.dirname(__file__), "..", "..", "config", "wifi_switch.json")


def load_switch_config(path=None):
    with open(path or DEFAULT_CONFIG_PATH, encoding="utf-8") as f:
        return json.load(f)


def radio_key(bssid):
    """같은 공유기 라디오가 SSID 여러 개를 내보내면 BSSID 앞 바이트만 다르다 (로컬 관리 비트 등).
    같은 채널 간섭을 셀 때 같은 라디오는 하나로 본다."""
    return bssid[3:] if bssid else bssid


def _overlaps(a, b):
    if a["band"] != b["band"] or a["channel"] is None or b["channel"] is None:
        return False
    if a["band"] == "2.4":
        return abs(a["channel"] - b["channel"]) < 5
    return a["channel"] == b["channel"]


def enrich_bss(bss_list, client_streams=2):
    """BSS 마다 IE 해석 + 같은 채널(겹치는 채널)의 다른 라디오 수."""
    out = []
    for b in bss_list:
        info = parse_ies(b.get("ies") or b"", b.get("band"))
        info["max_rate_mbps"] = max_rate(info["standard"], info["width_mhz"], info["streams"], client_streams)
        e = {k: v for k, v in b.items() if k != "ies"}
        e.update({k: info[k] for k in ("station_count", "channel_util_pct", "standard", "width_mhz",
                                       "streams", "max_rate_mbps")})
        out.append(e)
    for e in out:
        others = {radio_key(o["bssid"]) for o in out
                  if radio_key(o["bssid"]) != radio_key(e["bssid"]) and _overlaps(e, o)}
        e["cochannel"] = len(others)
    return out


def prescore(e, cfg):
    """연결 전 점수와 항목별 기여(설명용)."""
    p = cfg["prescore"]
    span = p["rssi_best"] - p["rssi_worst"]
    sig = min(max((e["rssi_dbm"] - p["rssi_worst"]) / span, 0.0), 1.0) * p["w_signal"]
    rate = min(e["max_rate_mbps"] / p["rate_ref_mbps"], 1.0) * p["w_rate"]
    util = -(e["channel_util_pct"] or 0) / 100 * p["w_util"]
    sta = -min(e["station_count"] or 0, p["max_stations"]) * p["w_stations"]
    co = -min(e["cochannel"], p["max_cochannel"]) * p["w_cochannel"]
    parts = {"signal": sig, "rate": rate, "util": util, "stations": sta, "cochannel": co}
    return round(sum(parts.values()), 1), {k: round(v, 1) for k, v in parts.items()}


def build_candidates(bss_list, networks, cfg):
    """SSID 마다 한 줄. Windows 가 SSID 안에서 어느 BSSID 에 붙을지는 고를 수 없으므로
    (netsh/WlanConnect 기본) 가장 강한 BSSID 를 대표로 쓰고, 나머지는 bssids 에 남긴다.

    반환: [{ssid, profile, connected, eligible, reason, prescore, parts, best(BSS), bssids[]}],
          eligible 먼저, 점수 높은 순.
    """
    enriched = enrich_bss(bss_list, cfg.get("client_streams", 2))
    by_ssid = {}
    for e in enriched:
        if e["ssid"]:
            by_ssid.setdefault(e["ssid"], []).append(e)

    nets_by_ssid = {}
    for n in networks:
        if not n["ssid"]:
            continue
        cur = nets_by_ssid.get(n["ssid"])
        # 프로필이 있는 줄을 우선
        if cur is None or (n["has_profile"] and not cur["has_profile"]) or n["connected"]:
            nets_by_ssid[n["ssid"]] = n

    rows = []
    for ssid in set(by_ssid) | set(nets_by_ssid):
        n = nets_by_ssid.get(ssid, {})
        bsss = sorted(by_ssid.get(ssid, []), key=lambda e: -e["rssi_dbm"])
        best = bsss[0] if bsss else None
        row = {"ssid": ssid, "profile": n.get("profile") or None, "connected": bool(n.get("connected")),
               "auth": n.get("auth"), "best": best, "bssids": bsss, "prescore": None, "parts": None}
        if best:
            row["prescore"], row["parts"] = prescore(best, cfg)
        row["reason"] = _ineligible_reason(row, n, cfg)
        row["eligible"] = row["reason"] is None
        rows.append(row)
    rows.sort(key=lambda r: (not r["connected"], not r["eligible"], -(r["prescore"] or -999)))
    return rows


def _ineligible_reason(row, n, cfg):
    if row["connected"]:
        return None
    if not n.get("has_profile"):
        return "열린 Wi-Fi (아직 지원 안 함)" if n and not n.get("security") else "저장된 비밀번호 없음"
    if not n.get("connectable", True):
        return "연결할 수 없음"
    if row["best"] is None:
        return "신호 정보 없음"
    if row["best"]["rssi_dbm"] < cfg["min_rssi_dbm"]:
        return f"신호 약함 ({row['best']['rssi_dbm']}dBm < {cfg['min_rssi_dbm']})"
    return None
