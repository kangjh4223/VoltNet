"""2단계 판정: 지표 상태 조합 -> 원인 8가지 중 하나.

규칙은 위에서부터 차례로 확인하고, 처음 맞는 것을 고른다.
앞 구간이 망가지면 뒤 구간도 같이 나빠지기 때문이다.
"""
from dataclasses import dataclass, field

from netdiag.analysis.status import EXT_METRICS, GW_METRICS, LEVEL_KO, UNKNOWN, is_bad, is_very_bad

NORMAL = "정상"
DISCONNECTED = "공유기 연결 끊김"
WEAK_SIGNAL = "신호 약함"
OWN_TRAFFIC = "내 트래픽 포화"
CONGESTION = "Wi-Fi 혼잡·간섭"
ISP = "회선(통신사) 문제"
DNS = "DNS 문제"
UNCERTAIN = "복합·불확실"
WARMUP = "판정 중"

LABELS = [DISCONNECTED, WEAK_SIGNAL, OWN_TRAFFIC, CONGESTION, ISP, DNS, NORMAL, UNCERTAIN]

METRIC_KO = {
    "gw_rtt_p90": "공유기 RTT(p90)", "gw_loss_pct": "공유기 손실률", "gw_jitter": "공유기 지터",
    "ext_rtt_p90": "외부 RTT(p90)", "ext_loss_pct": "외부 손실률", "rssi_med": "신호 세기",
    "dns_med": "DNS 응답", "dns_fail_pct": "DNS 실패율", "tcp_med": "TCP 연결", "bg_mbps": "배경 트래픽",
}
METRIC_UNIT = {
    "gw_rtt_p90": "ms", "gw_loss_pct": "%", "gw_jitter": "ms", "ext_rtt_p90": "ms", "ext_loss_pct": "%",
    "rssi_med": "dBm", "dns_med": "ms", "dns_fail_pct": "%", "tcp_med": "ms", "bg_mbps": "Mbps",
}
# 원인 후보(맥락) 지표: 혼자 나쁘다고 문제는 아니다. 다른 지표(공유기·외부)가 나쁠 때 원인을 고르는 데만 쓰고,
# 정상/복합·불확실을 가를 때는 빼고 본다.
#   bg_mbps : 빠른 회선에서 다운로드만 하고 있으면 정상 (detail.busy)
#   rssi_med: 신호가 '나쁨'이어도 RTT·손실이 정상이면 정상 (detail.weak_signal). '매우 나쁨'은 단독으로도 신호 약함
CONTEXT_METRICS = ("bg_mbps", "rssi_med")
CONTEXT_FLAGS = {"bg_mbps": "busy", "rssi_med": "weak_signal"}


@dataclass
class Verdict:
    label: str
    confidence: str = None          # '높음' | '보통' | '낮음'
    evidence: list = field(default_factory=list)   # 근거가 된 지표 이름
    detail: dict = field(default_factory=dict)     # 예: {'internet_down': True}

    def reasons(self, status):
        out = []
        for m in self.evidence:
            s = status.get(m, {})
            out.append(f"{METRIC_KO.get(m, m)} {LEVEL_KO.get(s.get('level'), '')}: "
                       f"현재 {_fmt(s.get('value'))} / 평소 {_fmt(s.get('base_median'))}")
        return out


def _fmt(v):
    return "-" if v is None else (f"{v:.0f}" if abs(v) >= 10 else f"{v:.1f}")


def _confidence(status, evidence):
    if any(is_very_bad(status, m) for m in evidence) or len(evidence) >= 3:
        return "높음"
    return "보통" if len(evidence) == 2 else "낮음"


def _make(label, status, evidence, **detail):
    evidence = [m for m in evidence if is_bad(status, m)] or list(evidence)
    return Verdict(label, _confidence(status, evidence), evidence, detail)


def segment_increase(status):
    """구간별로 평소보다 늘어난 시간 (config-v5). -> (Wi-Fi 구간 증가 ms, 공유기 바깥 증가 ms) 또는 None.
    Wi-Fi 구간 = 공유기 RTT, 공유기 바깥 = 외부 RTT - 공유기 RTT. 둘 다 '느린 10%'(p90) 값과 기준점 중앙값으로 계산.
    3단계(회선을 같은 Wi-Fi 휴대폰으로 채움): Wi-Fi +1 ms vs 바깥 +205 ms. 실제 혼잡은 반대 (바깥은 그대로)."""
    gw, ext = status.get("gw_rtt_p90") or {}, status.get("ext_rtt_p90") or {}
    if UNKNOWN in (gw.get("level"), ext.get("level")):
        return None
    vals = (gw.get("value"), gw.get("base_median"), ext.get("value"), ext.get("base_median"))
    if any(v is None for v in vals):
        return None
    g, gb, e, eb = vals
    return g - gb, (e - g) - (eb - gb)


def _outside_dominant(stats, status, rules, ext_bad):
    """config-v5 구간 비교 예외 (2·4번): Wi-Fi 쪽 규칙에 걸렸어도 공유기 바깥이 압도적으로 늘었으면 회선 문제.
    조건: 외부 지표 나쁨 + 공유기 손실 정상 + 바깥 증가 >= segment_min_ms + 바깥 증가 >= segment_ratio x Wi-Fi 증가(최소 1 ms).
    비슷하게 늘었으면 None (지금처럼 가까운 구간 먼저). 공유기 손실이 나쁘면 무선 문제라 None.
    rules.segment_ratio 칸이 없으면(v4 이하 설정) 예외 없음."""
    k = rules.get("segment_ratio")
    if not k or not ext_bad or is_bad(status, "gw_loss_pct"):
        return None
    inc = segment_increase(status)
    if inc is None:
        return None
    wifi, outside = inc
    if outside >= rules.get("segment_min_ms", 0) and outside >= k * max(wifi, 1.0):
        return {"wifi_ms": round(wifi, 1), "outside_ms": round(outside, 1)}
    return None


def _isp(stats, status, rules, availability, ext_bad, **detail):
    ext_loss = stats.get("ext_loss_pct")
    down = (availability.get("ext", True) and ext_loss is not None
            and ext_loss >= rules["internet_down_loss_pct"])     # 외부 ping 이 '모름'이면 손실률로 단정하지 않음
    return _make(ISP, status, ext_bad, internet_down=down, **detail)


def diagnose(stats, status, cfg, availability=None):
    availability = availability or {"gw": True, "ext": True}
    rules = cfg["rules"]
    bad = lambda m: is_bad(status, m)

    gw_bad = [m for m in GW_METRICS if bad(m)]
    ext_bad = [m for m in EXT_METRICS if bad(m)]
    if not availability.get("ext", True) and bad("tcp_med"):
        ext_bad.append("tcp_med")          # 외부 ping이 막힌 네트워크: TCP 연결 시간으로 대신

    # 1. 공유기 연결 끊김
    gw_loss = stats.get("gw_loss_pct")
    if stats.get("connected") is False or (
            availability.get("gw", True) and gw_loss is not None and gw_loss >= rules["disconnect_loss_pct"]):
        return Verdict(DISCONNECTED, "높음", ["gw_loss_pct"])

    # 2. 신호 약함 (매우 나쁨은 단독으로도)
    #    config-v5: 신호 '나쁨'이어도 공유기 바깥이 압도적으로 늘었으면 회선 문제 (신호 경고는 detail.weak_signal 로 같이)
    if is_very_bad(status, "rssi_med"):
        return _make(WEAK_SIGNAL, status, ["rssi_med"] + gw_bad)
    if bad("rssi_med") and (gw_bad or ext_bad):
        seg = _outside_dominant(stats, status, rules, ext_bad)
        if seg:
            return _isp(stats, status, rules, availability, ext_bad, segment=seg, weak_signal=True)
        return _make(WEAK_SIGNAL, status, ["rssi_med"] + gw_bad)

    # 3. 내 트래픽 포화 (내 트래픽도 공유기 RTT를 올리므로 혼잡보다 먼저)
    #    rules.own_traffic_symptoms = any (config-v4): 노트북이 많이 쓰는 중에 성능 지표가 하나라도 나빠지면 내 트래픽 탓.
    #    실측(세션 72·77): 다운로드 중 ping RTT 는 그대로인데 DNS·TCP 만 느려지거나(→ 'DNS 문제'), 외부 ping 만 끊겨서
    #    (→ '회선 문제') 다른 곳 탓을 했다. 트래픽만 많고 아무것도 안 느려지면 그대로 7번 '정상'(busy).
    #    rtt (v1~v3, 칸이 없을 때): 공유기 또는 외부 RTT 나쁨만.
    if rules.get("own_traffic_symptoms", "rtt") == "any":
        symptoms3 = gw_bad + ext_bad + [m for m in ("dns_med", "dns_fail_pct", "tcp_med") if bad(m) and m not in ext_bad]
        if bad("bg_mbps") and symptoms3:
            return _make(OWN_TRAFFIC, status, ["bg_mbps"] + symptoms3)
    elif bad("bg_mbps") and (bad("gw_rtt_p90") or bad("ext_rtt_p90")):
        return _make(OWN_TRAFFIC, status, ["bg_mbps", "gw_rtt_p90", "ext_rtt_p90"])

    # 4. Wi-Fi 혼잡·간섭
    #    config-v5: 공유기 지표가 나빠도 공유기 바깥이 압도적으로 늘었으면 회선 문제 (3단계 0/14 의 원인:
    #    회선이 막히면 공유기 응답도 가끔 튀어서 '나쁨' 경계를 넘고, 4번이 5번보다 먼저 걸렸음)
    if not bad("rssi_med") and gw_bad:
        seg = _outside_dominant(stats, status, rules, ext_bad)
        if seg:
            return _isp(stats, status, rules, availability, ext_bad, segment=seg)
        return _make(CONGESTION, status, gw_bad)

    # 5. 회선(통신사) 문제
    if not gw_bad and ext_bad:
        return _isp(stats, status, rules, availability, ext_bad)

    # 6. DNS 문제
    if not gw_bad and not ext_bad and (bad("dns_med") or bad("dns_fail_pct")):
        return _make(DNS, status, ["dns_med", "dns_fail_pct"])

    # 7. 정상 (맥락 지표만 나쁘면 정상. 다운로드 중·신호 약함이라는 사실은 detail 로 남긴다)
    symptoms = [m for m in status if m not in CONTEXT_METRICS and bad(m)]
    context = {flag: True for m, flag in CONTEXT_FLAGS.items() if bad(m)}
    if not symptoms:
        return Verdict(NORMAL, None, [], context)

    # 8. 그 밖의 조합 (근거도 증상 지표만)
    v = _make(UNCERTAIN, status, symptoms)
    v.detail.update(context)
    return v
