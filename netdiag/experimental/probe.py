"""② 연결 후 짧은 측정의 순수 함수: 원시 측정값 요약, 점수(postscore), netsh 출력 나누기.

측정 자체는 probe_live.py. 진단 판정(analysis/, 동결)과는 무관한 실험용 점수다.
"""
import math
import statistics

from netdiag.probes.parsers import parse_netsh_wlan


def split_netsh_interfaces(text):
    """`netsh wlan show interfaces` 를 인터페이스별 블록으로 나눠 각각 parse_netsh_wlan.
    (동결된 parse_netsh_wlan 은 첫 번째 인터페이스만 읽는다) 설명(Description) 줄도 붙인다."""
    blocks, cur = [], []
    for line in text.splitlines():
        key = line.split(":", 1)[0].strip().lower() if ":" in line else ""
        if key in ("name", "이름") and cur:
            blocks.append(cur)
            cur = []
        cur.append(line)
    if cur:
        blocks.append(cur)
    out = []
    for b in blocks:
        info = parse_netsh_wlan("\n".join(b))
        if "interface" not in info:
            continue
        for line in b:
            if ":" in line:
                k, v = line.split(":", 1)
                k, v = k.strip().lower(), v.strip()
                if k in ("description", "설명"):
                    info["description"] = v
                elif k in ("band", "밴드", "대역"):
                    info["band"] = v
                elif k in ("radio type", "송수신 장치 종류", "무선 종류"):
                    info["radio_type"] = v
                elif k in ("profile", "프로필"):
                    info["profile"] = v
                elif k == "guid":
                    info["guid"] = v.strip("{}").lower()
        out.append(info)
    return out


def profile_is_metered(text):
    """`netsh wlan show profile name=..` 의 Cost(비용) 줄. 제한 없음이 아니면 True, 줄이 없으면 None."""
    for line in text.splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        k, v = k.strip().lower(), v.strip().lower()
        if k in ("cost", "비용"):
            return v not in ("unrestricted", "default", "제한 없음", "기본값")
    return None


def parse_profile_names(text):
    """`netsh wlan show profiles interface=..` 의 프로필 이름들 (영어·한국어)."""
    names = []
    for line in text.splitlines():
        if " : " not in line:
            continue
        k, v = line.split(" : ", 1)
        if ("profile" in k.lower() or "프로필" in k) and v.strip() and v.strip() != "<None>":
            names.append(v.strip())
    return names


ENTERPRISE_NOTE = ("로그인하는 Wi-Fi(Enterprise)라 로그인 정보가 측정 어댑터로 안 옮겨져요 "
                   "(Windows Wi-Fi 설정에서 측정 어댑터로 한 번 직접 로그인하면 재요)")
UNSUPPORTED_NOTE = "측정 어댑터가 이 보안 방식({auth})을 지원하지 않아요"


def profile_copy_problem(xml):
    """내보낸 프로필 XML 을 보고 측정 어댑터로 복사해도 못 쓰는 이유 (순수 함수). 괜찮으면 None.
    Enterprise(802.1X) 는 아이디·비밀번호가 프로필 밖(사용자별 저장소)에 있어서 복사본으로는 인증을 못 한다
    (2026-11-19 학교: 복사는 되지만 20초 시간 초과)."""
    import re
    m = re.search(r"<useOneX>\s*true\s*</useOneX>", xml, re.I)
    return ENTERPRISE_NOTE if m else None


def add_profile_problem(out, xml=""):
    """`netsh wlan add profile` 출력에서 실패 이유 (순수 함수). 성공이면 None."""
    import re
    low = out.lower()
    if "added" in low or "추가" in out:
        return None
    if "not supported" in low or "지원하지 않" in out:
        a = re.search(r"<authentication>\s*(\w+)\s*</authentication>", xml)
        auth = {"WPA3ENT": "WPA3-Enterprise", "WPA3ENT192": "WPA3-Enterprise 192비트",
                "WPA3SAE": "WPA3-Personal"}.get(a.group(1), a.group(1)) if a else "?"
        return UNSUPPORTED_NOTE.format(auth=auth)
    return "측정 어댑터로 프로필을 복사하지 못함" + (f": {out.strip()[:60]}" if out.strip() else "")


def manual_profile_xml(xml):
    """내보낸 프로필 XML 을 수동 연결로 (임시 복사본이 나중에 자동으로 붙지 않게)."""
    import re
    if "<connectionMode>" in xml:
        return re.sub(r"<connectionMode>\s*\w+\s*</connectionMode>", "<connectionMode>manual</connectionMode>", xml)
    return xml.replace("</SSIDConfig>", "</SSIDConfig>\n\t<connectionMode>manual</connectionMode>", 1)


def _pct(vals, q):
    if not vals:
        return None
    s = sorted(vals)
    return s[min(len(s) - 1, int(round(q / 100 * (len(s) - 1))))]


def _jitter_trim10(rtts):
    d = sorted(abs(b - a) for a, b in zip(rtts, rtts[1:]))
    if not d:
        return None
    d = d[:max(1, int(len(d) * 0.9))]
    return sum(d) / len(d)


def ping_summary(samples):
    """samples: [(t, rtt_ms 또는 None)] -> {n, loss_pct, p50, p90, jitter}"""
    rtts = [r for _, r in samples if r is not None]
    n = len(samples)
    return {"n": n, "loss_pct": (100.0 * (n - len(rtts)) / n) if n else None,
            "p50": _pct(rtts, 50), "p90": _pct(rtts, 90), "jitter": _jitter_trim10(rtts)}


def _med(vals):
    v = [x for x in vals if x is not None]
    return statistics.median(v) if v else None


# ---------- 짧은 측정의 튐 막기 (2026-11-24) ----------
# 3초 평소 구간은 잠깐 튄 값(스캔 직후, 연결 직후, 옆 기기 트래픽)에 점수가 크게 흔들린다.
# ① 튐이 생기는 때를 피하고(settle_wait) ② 그래도 평소 구간이 의심스러우면 평소 구간을 한 번 더 잰다(idle_suspect).
# 연장 여부는 결과가 바뀔지가 아니라 측정값만 보고 정한다 (점수가 틀렸으면 '결과가 바뀔지'도 믿을 수 없어서).
EXTEND_DEFAULT = {"sec": 5, "spike_ratio": 3.0, "spike_min_ms": 20, "gw_loss_pct": 5, "ext_loss_n": 1,
                  "min_ext_frac": 0.5, "est_connect_sec": 10}


def extend_cfg(pc):
    return {**EXTEND_DEFAULT, **(pc.get("extend") or {})}


def settle_wait(now, last_scan_at, fresh, pc):
    """측정을 시작하기 전에 쉴 초. 스캔이 끝난 뒤 scan_settle_sec, 새로 연결했으면 connect_settle_sec 이 지나도록."""
    w = 0.0
    if last_scan_at is not None:
        w = max(w, last_scan_at + pc.get("scan_settle_sec", 2) - now)
    if fresh:
        w = max(w, pc.get("connect_settle_sec", 1))
    return max(0.0, w)


def _spike(samples, ec):
    rtts = [r for _, r in samples if r is not None]
    if len(rtts) < 5:
        return None
    p50, p90 = _pct(rtts, 50), _pct(rtts, 90)
    if p90 >= ec["spike_ratio"] * max(p50, 1) and p90 - p50 >= ec["spike_min_ms"]:
        return p50, p90
    return None


def idle_suspect(raw, pc):
    """평소 구간(gw_idle·ext_idle·dns)이 잠깐 튄 것처럼 보이면 이유 문구, 아니면 None (순수 함수).
    - 외부 ping 이 기대 개수의 절반도 안 옴 (응답 시간 초과가 몰림)
    - 외부 ping 손실 / 공유기 ping 손실 5% 이상
    - 몇 개만 튐: p90 이 p50 의 3배 이상이고 20ms 이상 차이
    - DNS 질의 실패"""
    ec = extend_cfg(pc)
    gw, ex = raw.get("gw_idle") or [], raw.get("ext_idle") or []
    expect = pc.get("idle_sec", 3) / pc["ext_interval_sec"] if pc.get("ext_interval_sec") else 0
    if expect and len(ex) < ec["min_ext_frac"] * expect:
        return f"외부 응답 {len(ex)}개뿐"
    lost = sum(r is None for _, r in ex)
    if lost >= ec["ext_loss_n"]:
        return f"외부 손실 {lost}/{len(ex)}"
    if gw and 100.0 * sum(r is None for _, r in gw) / len(gw) >= ec["gw_loss_pct"]:
        return f"공유기 손실 {sum(r is None for _, r in gw)}/{len(gw)}"
    for name, s in (("공유기", gw), ("외부", ex)):
        sp = _spike(s, ec)
        if sp:
            return f"{name} 응답 튐 (중앙값 {sp[0]:.0f} · p90 {sp[1]:.0f}ms)"
    if any(d is None for d in raw.get("dns") or []):
        return "DNS 실패"
    return None


def extend_allowed(elapsed, n_left, pc):
    """연장해도 남은 후보를 잴 시간이 남는지 (순수 함수). n_left: 이 후보 뒤에 남은 후보 수."""
    ec = extend_cfg(pc)
    per = pc.get("idle_sec", 3) + pc.get("dl_sec", 2) + ec["est_connect_sec"]
    return pc.get("budget_sec", 120) - elapsed - n_left * per >= ec["sec"]


def summarize(raw):
    """probe_live.measure() 의 원시 결과 -> 지표 dict.
    idle = 다운로드 전 구간, load = 다운로드 중 구간. bloat = 다운로드 중 RTT 중앙값 - 평소 중앙값."""
    gw_i, gw_l = ping_summary(raw["gw_idle"]), ping_summary(raw["gw_load"])
    ex_i, ex_l = ping_summary(raw["ext_idle"]), ping_summary(raw["ext_load"])
    dns = raw.get("dns", [])

    def bloat(a, b):
        return None if a["p50"] is None or b["p50"] is None else b["p50"] - a["p50"]

    return {
        "internet": raw.get("internet"),
        "connect_sec": raw.get("connect_sec"),
        "gw_p50": gw_i["p50"], "gw_p90": gw_i["p90"], "gw_loss_pct": gw_i["loss_pct"],
        "gw_jitter": gw_i["jitter"], "gw_n": gw_i["n"],
        "ext_p50": ex_i["p50"], "ext_p90": ex_i["p90"], "ext_loss_pct": ex_i["loss_pct"], "ext_n": ex_i["n"],
        "dns_ms": _med(dns), "dns_fail_pct": (100.0 * sum(d is None for d in dns) / len(dns)) if dns else None,
        "tcp_ms": _med(raw.get("tcp", [])),
        "dl_mbps": raw.get("dl_mbps"), "dl_error": raw.get("dl_error"),
        "gw_bloat_ms": bloat(gw_i, gw_l), "ext_bloat_ms": bloat(ex_i, ex_l),
        "gw_load_p50": gw_l["p50"], "ext_load_p50": ex_l["p50"],
        "load_gw_loss_pct": gw_l["loss_pct"],
        "signal_pct": raw.get("wifi", {}).get("signal_pct"),
        "rx_rate_mbps": raw.get("wifi", {}).get("rx_rate_mbps"),
        "tx_rate_mbps": raw.get("wifi", {}).get("tx_rate_mbps"),
        "band": raw.get("wifi", {}).get("band"), "channel": raw.get("wifi", {}).get("channel"),
    }


def open_profile_xml(ssid):
    """열린 Wi-Fi(암호화 없음) 임시 프로필. connectionMode=manual 이라 Windows 가 나중에 혼자 붙지 않는다."""
    from xml.sax.saxutils import escape
    s = escape(ssid)
    return ('<?xml version="1.0"?>\n'
            '<WLANProfile xmlns="http://www.microsoft.com/networking/WLAN/profile/v1">'
            f'<name>{s}</name><SSIDConfig><SSID><name>{s}</name></SSID></SSIDConfig>'
            '<connectionType>ESS</connectionType><connectionMode>manual</connectionMode>'
            '<MSM><security><authEncryption><authentication>open</authentication>'
            '<encryption>none</encryption><useOneX>false</useOneX></authEncryption></security></MSM>'
            '</WLANProfile>')


def choose_switch(results, cfg):
    """측정 결과로 갈아탈지 정한다.
    best = 인터넷 되는 것 중 측정 점수 최고. 지금 네트워크가 최고가 아니면 갈아탄다
    (측정하는 동안 어차피 연결이 끊기므로 갈아타는 비용은 추가로 없음. 점수가 비슷하면 방금 나빴던
    지금 네트워크보다 다른 쪽이 낫다). 실험용으로 min_gain_pct / min_gain_abs 를 주면 그만큼 높을 때만.
    반환: {switch, best, current, reason}"""
    cur = next((r for r in results if r.get("was_connected")), None)
    bad = [r for r in results if r.get("invalid")]
    if bad:
        # 측정 어댑터가 빠지거나 측정 중 연결이 바뀌면 그 결과는 손실투성이라 점수가 억울하게 낮다.
        # 지금 네트워크가 그렇게 되면 '인터넷 안 됨 → 갈아타기'로 잘못 갈 수 있어서 아예 판단하지 않는다
        return {"switch": False, "best": None, "current": cur,
                "reason": f"측정이 중간에 잘못돼서({bad[0]['invalid']}) 비교를 믿을 수 없어요. 그대로 둬요"}
    # excluded = 진단 판정상 갈아타도 소용없는 후보 (cause.py). 지금 네트워크는 비교 기준이라 빠지지 않는다
    ok = [r for r in results if r.get("postscore") is not None and (not r.get("excluded") or r is cur)]
    if not ok:
        return {"switch": False, "best": None, "current": cur, "reason": "인터넷이 되는 후보가 없어요"}
    best = max(ok, key=lambda r: r["postscore"])
    if cur is best:
        return {"switch": False, "best": best, "current": cur,
                "reason": f"지금 네트워크({cur['ssid']}, {cur['postscore']}점)가 가장 좋아요"}
    if cur is None or cur.get("postscore") is None:
        why = "지금 연결이 없어요" if cur is None else "지금 네트워크는 인터넷이 안 돼요"
        return {"switch": True, "best": best, "current": cur,
                "reason": f"{why} → {best['ssid']}({best['postscore']}점)"}
    c, b = cur["postscore"], best["postscore"]
    gain_pct = 100.0 * (b - c) / c if c > 0 else float("inf")
    if gain_pct >= cfg.get("min_gain_pct", 0) and b - c >= cfg.get("min_gain_abs", 0):
        return {"switch": True, "best": best, "current": cur,
                "reason": f"{best['ssid']} {b}점이 지금 {cur['ssid']} {c}점보다 높아요 ({b - c:+.1f}점)"}
    return {"switch": False, "best": best, "current": cur,
            "reason": f"{best['ssid']} {b}점이 지금 {c}점보다 {gain_pct:.0f}% 높지만 기준"
                      f"({cfg['min_gain_pct']}% · {cfg['min_gain_abs']}점)에 못 미쳐서 그대로 둬요"}


def _lin(v, good, bad):
    """good 이면 1, bad 면 0, 사이는 선형. v 가 None 이면 None."""
    if v is None:
        return None
    if good == bad:
        return 1.0
    return max(0.0, min(1.0, (v - bad) / (good - bad)))


def _log(v, good, bad):
    """로그 눈금: bad 이하 0, good 이상 1, 사이는 log(v/bad)/log(good/bad). v 가 None 이면 None.
    다운로드처럼 '몇 배 차이'가 중요한 값용 (4 → 21Mbps 와 60 → 300Mbps 가 같은 만큼 오름)."""
    if v is None:
        return None
    if v <= bad:
        return 0.0
    if v >= good:
        return 1.0
    return math.log(v / bad) / math.log(good / bad)


def _dl_item(m, c):
    """다운로드 점수. dl_scale 'log'(2026-11-21~) 면 dl_bad_mbps~dl_good_mbps 로그 눈금, 없으면 예전 직선(0~good).
    직선은 저속 차이가 안 보였다: 4Mbps → 0.4점, 21Mbps → 2.1점 (30점 만점, 11/21 스팀 다운로드로 집 회선이 찼을 때)."""
    v = m.get("dl_mbps")
    if c.get("dl_scale") == "log":
        return _log(v, c["dl_good_mbps"], c.get("dl_bad_mbps", 1))
    return _lin(v, c["dl_good_mbps"], 0)


def _load_item(m, c):
    """다운로드 중 응답 점수. load_mode 'loaded'(2026-11-21~) 면 다운로드 중 외부 응답 시간 자체(load_good_ms~load_bad_ms),
    없으면 예전 '평소보다 늘어난 만큼'(bloat). bloat 는 회선이 평소부터 꽉 차 있으면 0 이라 만점이 됐다
    (11/21: 집 외부 115ms 인데 사용 중 +0ms → 15점 만점, 핫스팟 73ms +18ms → 12점)."""
    if c.get("load_mode") == "loaded":
        v = m.get("ext_load_p50")
        return _lin(v, c["load_good_ms"], c["load_bad_ms"])
    v = m.get("ext_bloat_ms") if m.get("ext_bloat_ms") is not None else m.get("gw_bloat_ms")
    return _lin(v, 0, c["bloat_bad_ms"])


def without_download(cfg):
    """다운로드 항목을 뺀 설정 사본 (가중치 0)."""
    import copy
    c = copy.deepcopy(cfg)
    c["postscore"]["w_dl"] = 0
    return c


def download_mixed(metrics_list):
    """인터넷 되는 후보 중 다운로드를 잰 것과 못 잰 것이 섞였는지 (순수 함수).
    점수는 못 잰 항목을 빼고 나머지로 100점 환산하므로, 섞이면 못 잰 쪽이 오히려 높게 나온다
    (11/21 집: 다운로드 서버가 집 IP 를 막아 집이 다운로드 없이 96점, 평소엔 90점대)."""
    have = [m.get("dl_mbps") is not None for m in metrics_list if m and m.get("internet")]
    return any(have) and not all(have)


def align_download(results, cfg):
    """후보끼리 다운로드 측정 여부가 다르면 모두 다운로드를 빼고 다시 매긴다 (공정하게 비교).
    바뀌면 원래 점수는 postscore_with_dl 에 남기고 안내 문구를 돌려준다. 아니면 None."""
    scored = [r for r in results if r.get("metrics") and r.get("postscore") is not None and not r.get("invalid")]
    if not download_mixed([r["metrics"] for r in scored]):
        return None
    c = without_download(cfg)
    for r in scored:
        r["postscore_with_dl"] = r["postscore"]
        r["postscore"], r["parts"] = postscore(r["metrics"], c)
    missing = [r["ssid"] for r in scored if r["metrics"].get("dl_mbps") is None]
    return (f"다운로드를 못 잰 후보가 있어서({', '.join(missing)}) 모든 후보를 다운로드 빼고 비교해요")


def postscore(m, cfg):
    """연결 후 점수 (0~100). 인터넷이 안 되면 None.
    항목별 0~1 점수 x 가중치. 측정 못 한 항목(None)은 가중치에서 빼고 나머지로 100 점 환산."""
    if not m.get("internet"):
        return None, {}
    c = cfg["postscore"]
    items = {
        "다운로드": (_dl_item(m, c), c["w_dl"]),
        "외부 응답": (_lin(m.get("ext_p50"), c["ext_good_ms"], c["ext_bad_ms"]), c["w_ext"]),
        "공유기 응답": (_lin(m.get("gw_p90"), c["gw_good_ms"], c["gw_bad_ms"]), c["w_gw"]),
        "손실": (_lin(max(m.get("gw_loss_pct") or 0, m.get("ext_loss_pct") or 0), 0, c["loss_bad_pct"]),
                 c["w_loss"]),
        ("사용 중 응답" if c.get("load_mode") == "loaded" else "사용 중 지연"): (_load_item(m, c), c["w_bloat"]),
        "DNS": (_lin(m.get("dns_ms"), c["dns_good_ms"], c["dns_bad_ms"]), c["w_dns"]),
    }
    used = {k: (s, w) for k, (s, w) in items.items() if s is not None}
    total_w = sum(w for _, w in used.values())
    if not total_w:
        return None, {}
    parts = {k: round(100 * s * w / total_w, 1) for k, (s, w) in used.items()}
    return round(sum(parts.values()), 1), parts
