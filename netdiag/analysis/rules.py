"""2단계 판정: 지표 상태 조합 -> 원인 8가지 중 하나.

규칙은 위에서부터 차례로 확인하고, 처음 맞는 것을 고른다.
앞 구간이 망가지면 뒤 구간도 같이 나빠지기 때문이다.
"""
from dataclasses import dataclass, field

from netdiag.analysis.status import EXT_METRICS, GW_METRICS, LEVEL_KO, is_bad, is_very_bad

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

    # 2. 신호 약함
    if is_very_bad(status, "rssi_med") or (bad("rssi_med") and (gw_bad or ext_bad)):
        return _make(WEAK_SIGNAL, status, ["rssi_med"] + gw_bad)

    # 3. 내 트래픽 포화 (내 트래픽도 공유기 RTT를 올리므로 혼잡보다 먼저)
    if bad("bg_mbps") and (bad("gw_rtt_p90") or bad("ext_rtt_p90")):
        return _make(OWN_TRAFFIC, status, ["bg_mbps", "gw_rtt_p90", "ext_rtt_p90"])

    # 4. Wi-Fi 혼잡·간섭
    if not bad("rssi_med") and gw_bad:
        return _make(CONGESTION, status, gw_bad)

    # 5. 회선(통신사) 문제
    if not gw_bad and ext_bad:
        ext_loss = stats.get("ext_loss_pct")
        down = (availability.get("ext", True) and ext_loss is not None
                and ext_loss >= rules["internet_down_loss_pct"])     # 외부 ping 이 '모름'이면 손실률로 단정하지 않음
        return _make(ISP, status, ext_bad, internet_down=down)

    # 6. DNS 문제
    if not gw_bad and not ext_bad and (bad("dns_med") or bad("dns_fail_pct")):
        return _make(DNS, status, ["dns_med", "dns_fail_pct"])

    # 7. 정상
    if not any(bad(m) for m in status):
        return Verdict(NORMAL, None, [])

    # 8. 그 밖의 조합
    return _make(UNCERTAIN, status, [m for m in status if bad(m)])
