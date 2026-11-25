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


def router_key(bssid):
    """같은 공유기(본체)인지 추정. 공유기는 라디오·SSID 마다 BSSID 를 첫 바이트(로컬 관리 비트 등)와
    마지막 바이트 아래 4비트만 바꿔 만드는 경우가 많다 (예: 04/42:09:a5:0b:be:85~87).
    제조사마다 달라서 추정일 뿐이고, 연결 뒤 실제 BSSID·대역으로 다시 확인한다."""
    if not bssid or len(bssid) < 17:
        return bssid
    return bssid[3:15].lower() + bssid[15].lower()


def _row_router_bands(row, current_band=None):
    best = row.get("best")
    if not best:
        return None, set()
    rk = router_key(best["bssid"])
    if row.get("connected") and current_band:
        return rk, {current_band}
    return rk, {e["band"] for e in row["bssids"] if router_key(e["bssid"]) == rk and e.get("band")}


def group_targets(rows, current_band=None):
    """같은 공유기·같은 대역의 SSID 는 하나만 잰다 (같은 라디오라 결과가 같고, 둘 다 재면 측정 오차로
    순위만 뒤바뀜). rows 는 build_candidates 순서(연결된 것 먼저, 사전 점수 높은 순).
    - 단일 대역 SSID: (공유기, 대역) 그룹에서 처음(연결된 것 또는 사전 점수 최고)만
    - 여러 대역 SSID(듀얼): 그 공유기의 모든 대역이 이미 다른 SSID 로 재지면 건너뜀
      (어느 대역에 붙을지는 Windows 가 정함). 아니면 재고, 남은 대역을 맡음
    - 지금 연결된 네트워크는 항상 잰다 (갈아탈지 비교 기준). current_band(지금 붙은 대역, '2.4'/'5')를
      주면 듀얼이어도 그 대역 하나로 본다
    반환: (targets, skipped=[(row, 대표 SSID 목록)])"""
    covered, targets, skipped, multi = {}, [], [], []
    for r in rows:
        rk, bands = _row_router_bands(r, current_band)
        if len(bands) > 1:
            multi.append((r, rk, bands))
            continue
        key = (rk, next(iter(bands), None))
        if key in covered and not r["connected"]:
            skipped.append((r, [covered[key]["ssid"]]))
            continue
        covered.setdefault(key, r)
        targets.append(r)
    for r, rk, bands in multi:
        reps = [covered[(rk, b)] for b in sorted(bands) if (rk, b) in covered]
        if len(reps) == len(bands) and not r["connected"]:
            skipped.append((r, [x["ssid"] for x in reps]))
            continue
        for b in bands:
            covered.setdefault((rk, b), r)
        targets.append(r)
    targets.sort(key=lambda r: rows.index(r))
    return targets, skipped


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


def has_load(e):
    """공유기가 BSS Load(접속 기기 수·채널 사용률)를 알려 줬는지."""
    return e is not None and e.get("channel_util_pct") is not None


def prescore(e, cfg, use_load=True):
    """연결 전 점수와 항목별 기여(설명용).
    use_load=False 거나 BSS Load 가 없으면 채널 사용률·기기 수 항목을 뺀다 (parts 에도 없음)."""
    p = cfg["prescore"]
    span = p["rssi_best"] - p["rssi_worst"]
    sig = min(max((e["rssi_dbm"] - p["rssi_worst"]) / span, 0.0), 1.0) * p["w_signal"]
    rate = min(e["max_rate_mbps"] / p["rate_ref_mbps"], 1.0) * p["w_rate"]
    co = -min(e["cochannel"], p["max_cochannel"]) * p["w_cochannel"]
    parts = {"signal": sig, "rate": rate}
    if use_load and has_load(e):
        parts["util"] = -e["channel_util_pct"] / 100 * p["w_util"]
        parts["stations"] = -min(e["station_count"] or 0, p["max_stations"]) * p["w_stations"]
    parts["cochannel"] = co
    return round(sum(parts.values()), 1), {k: round(v, 1) for k, v in parts.items()}


def load_comparable(rows):
    """후보끼리 BSS Load 를 공정하게 비교할 수 있는지 (순수 함수, 2026-11-24).
    BSS Load 는 공유기가 알려 줄 때만 온다 (기업·학교 AP 는 보내고 가정용·핫스팟은 안 보내는 경우가 많음).
    예전엔 없으면 사용률 0%·기기 0대로 계산해서, 알려 준 공유기만 최대 45점 깎여 오히려 불리했다.
    → 비교 대상(갈 수 있는 후보 + 지금 연결) 모두에 있을 때만 쓰고, 하나라도 없으면 모두 뺀다 (probe.align_download 와 같은 방식)."""
    have = [has_load(r["best"]) for r in rows if r["best"] is not None and r["eligible"]]
    return bool(have) and all(have)


def merge_recent(cache, bss_list, networks, now, keep_sec):
    """이번 스캔에 없지만 최근 keep_sec 안에 본 공유기·네트워크를 다시 넣는다 (순수 함수, 2026-11-25).
    스캔 한 번(4초)은 일부 공유기를 놓친다: 카페 5G(DFS 채널 128)가 연속 스캔 4번 중 1번만 잡힘. DFS 채널은 공유기 비콘을
    들을 때까지 기다려야 하고, 연결된 채로 다른 채널을 잠깐씩만 둘러봐서. Windows Wi-Fi 창은 여러 번 본 결과를 모아서 늘 보임.
    cache: {"bss": {bssid: (본 시각, 항목)}, "nets": {ssid: (본 시각, [항목들])}} 를 고쳐 쓴다.
    네트워크 목록은 같은 SSID 가 여러 줄(저장된 프로필 줄 + 프로필 없는 줄)이라 SSID 마다 그 스캔의 줄을 모두 기억한다
    (하나만 기억하면 프로필 없는 줄이 덮어써서 저장된 Wi-Fi 가 '비밀번호 없음'으로 보였음, 11/25 카페).
    다시 넣은 항목에는 stale_sec(마지막으로 본 뒤 지난 초)를 붙이고, 네트워크는 connected=False 로 (지금 연결은 이번 스캔 것만).
    반환: (합친 bss_list, 합친 networks)"""
    bc, nc = cache.setdefault("bss", {}), cache.setdefault("nets", {})
    for b in bss_list:
        if b.get("bssid"):
            bc[b["bssid"].lower()] = (now, b)
    seen_ssid = {n["ssid"] for n in networks if n.get("ssid")}
    for ssid in seen_ssid:
        nc[ssid] = (now, [n for n in networks if n.get("ssid") == ssid])
    for k in [k for k, (t, _) in bc.items() if now - t > keep_sec]:
        del bc[k]
    for k in [k for k, (t, _) in nc.items() if now - t > keep_sec]:
        del nc[k]
    fresh = {(b.get("bssid") or "").lower() for b in bss_list}
    bss = list(bss_list) + [{**b, "stale_sec": round(now - t)} for k, (t, b) in bc.items() if k not in fresh]
    nets = list(networks) + [{**n, "connected": False, "stale_sec": round(now - t)}
                             for k, (t, ns) in nc.items() if k not in seen_ssid for n in ns]
    return bss, nets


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
        row["reason"] = _ineligible_reason(row, n, cfg)
        row["eligible"] = row["reason"] is None
        row["open"] = bool(n) and not n.get("has_profile") and not n.get("security") and not row["connected"]
        rows.append(row)
    use_load = load_comparable(rows)
    for row in rows:
        if row["best"]:
            row["prescore"], row["parts"] = prescore(row["best"], cfg, use_load)
    rows.sort(key=lambda r: (not r["connected"], not r["eligible"], -(r["prescore"] or -999)))
    return rows


def _ineligible_reason(row, n, cfg):
    if row["connected"]:
        return None
    if not n.get("has_profile") and n.get("security"):
        return "저장된 비밀번호 없음"
    if not n:
        return "연결할 수 없음"
    if not n.get("connectable", True):
        return "연결할 수 없음"
    if row["best"] is None:
        return "신호 정보 없음"
    if row["best"]["rssi_dbm"] < cfg["min_rssi_dbm"]:
        return f"신호 약함 ({row['best']['rssi_dbm']}dBm < {cfg['min_rssi_dbm']})"
    return None
