"""1단계 판정: 지표 하나하나가 평소 대비 정상/나쁨/매우 나쁨인지.

원칙: '상대 기준(배수)'과 '최소 절대 차이'를 둘 다 만족해야 나쁨.
"""
OK, BAD, VERY_BAD, UNKNOWN = "ok", "bad", "very_bad", "unknown"
LEVEL_KO = {OK: "정상", BAD: "나쁨", VERY_BAD: "매우 나쁨", UNKNOWN: "모름"}

GW_METRICS = ("gw_rtt_p90", "gw_loss_pct", "gw_jitter")
EXT_METRICS = ("ext_rtt_p90", "ext_loss_pct")
ISP_PING_METRICS = ("isp_rtt_p90", "isp_loss_pct")   # config-v5: 통신사 구간 ping (막히면 '모름')


def _hit(value, ref, t, mode, direction):
    if mode == "absolute":
        return value >= t["value"]
    if mode == "diff":
        delta = (value - ref) if direction == "up" else (ref - value)
        hit = "abs" in t and delta >= t["abs"]       # abs 가 없으면 상대 조건 없음 (floor 만)
    else:
        # ratio: 기준 p90의 배수 이상 AND 기준 p90 + abs 이상
        hit = value >= ref * t["ratio"] and value >= ref + t["abs"]
    # limit: 값 자체도 이 선을 넘어야 나쁨 (예: 신호가 평소보다 10dB 떨어져도 -65dBm 보다 좋으면 정상)
    limit = t.get("limit")
    if hit and limit is not None:
        hit = value <= limit if direction == "down" else value >= limit
    return hit


def level_for(value, base, rule):
    if value is None:
        return UNKNOWN
    mode = rule.get("mode", "ratio")
    direction = rule.get("dir", "up")
    very, bad = rule["very_bad"], rule["bad"]

    floor = very.get("floor")
    if floor is not None and direction == "down" and value <= floor:
        return VERY_BAD

    if mode == "absolute":
        ref = None
    else:
        if not base:
            return UNKNOWN
        ref = base.get("median") if mode == "diff" else base.get("p90")
        if ref is None:
            return UNKNOWN

    if _hit(value, ref, very, mode, direction):
        return VERY_BAD
    if _hit(value, ref, bad, mode, direction):
        return BAD
    return OK


def evaluate(stats, baseline, cfg, availability=None):
    """지표별 {value, base_median, base_p90, level}.

    availability: {'gw': bool, 'ext': bool}. ping이 막힌 네트워크면 해당 지표는 '모름'.
    """
    availability = availability or {"gw": True, "ext": True}
    out = {}
    for m, rule in cfg["metrics"].items():
        base = (baseline or {}).get(m)
        value = stats.get(m)
        if (m in GW_METRICS and not availability.get("gw", True)) or \
           (m in EXT_METRICS and not availability.get("ext", True)) or \
           (m in ISP_PING_METRICS and not availability.get("isp", True)):
            level = UNKNOWN
        else:
            level = level_for(value, base, rule)
        out[m] = {
            "value": value,
            "base_median": base.get("median") if base else None,
            "base_p90": base.get("p90") if base else None,
            "level": level,
        }
    return out


def is_bad(status, m):
    return status.get(m, {}).get("level") in (BAD, VERY_BAD)


def is_very_bad(status, m):
    return status.get(m, {}).get("level") == VERY_BAD
