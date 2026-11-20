"""실험 단계의 '상황 재현' 여부 (순수 함수).

원칙 (CLAUDE.md 실험·평가 원칙): 판정 결과는 보지 않고 측정값만으로 정한다.
재현 확인 종류(kind). plan 단계의 repro 로 정하고, 없으면 기대 판정으로 정한다.
  - weak_signal   (신호 약함 기본)    : 단계 중 신호 중앙값 <= rssi_med.bad.limit (-65dBm)
  - own_traffic   (내 트래픽 포화 기본): 트래픽 >= bg_mbps.bad.value AND (공유기 RTT 또는 외부 RTT 가 기준 대비 '나쁨' 경계 이상)
                                       외부 ping 이 '모름'(차단·대상 불일치)이면 외부 대신 TCP 연결 시간
  - own_download  : 노트북 대용량 다운로드 단계 (config-v4). 노트북 트래픽 >= bg_mbps.bad.value 만 확인
                    (= 실험자가 정말 다운로드했는가). 느려졌는지는 정답 목록(accept: 내 트래픽 포화 / 정상+busy)이 나눔.
                    성능 지표를 넣으면 v4 판정 규칙과 같아져 순환 평가가 되므로 넣지 않는다.
  - other_traffic : 다른 기기 트래픽 단계. 노트북 트래픽 < bg_mbps.bad.value (내 트래픽이 아닌지)만 확인
  - none          (그 밖 기본)         : 확인 안 함 (정확도에 그대로 포함)
기준선은 판정 기준값(thresholds.json)을 그대로 쓴다. 따로 숫자를 두지 않는다.
"""
from statistics import median

from netdiag.analysis.rules import METRIC_KO, OWN_TRAFFIC, WEAK_SIGNAL
from netdiag.analysis.status import BAD, VERY_BAD, level_for

REPRODUCED, NOT_REPRODUCED, NOT_CHECKED, NO_DATA = "재현됨", "재현 실패", "확인 안 함", "측정값 부족"
KINDS = ("weak_signal", "own_traffic", "own_download", "other_traffic", "none")
DEFAULT_KIND = {WEAK_SIGNAL: "weak_signal", OWN_TRAFFIC: "own_traffic"}


def kind_for(expected, kind=None):
    if kind is not None and kind not in KINDS:
        raise ValueError(f"재현 확인 종류(repro)는 다음 중 하나여야 해요: {', '.join(KINDS)}")
    return kind or DEFAULT_KIND.get(expected, "none")


def summarize(stats_list):
    """윈도우 지표 목록 -> 지표별 중앙값 (None 은 빼고). 단계 하나를 대표하는 값."""
    keys = {k for s in stats_list for k in s}
    out = {}
    for k in keys:
        vals = [s[k] for s in stats_list if isinstance(s.get(k), (int, float)) and not isinstance(s.get(k), bool)]
        out[k] = median(vals) if vals else None
    return out


def bad_boundary(base, rule):
    """이 값 이상(dir=up)이면 '나쁨'이 되는 경계. 설명용."""
    if not base:
        return None
    t, mode = rule["bad"], rule.get("mode", "ratio")
    if mode == "absolute":
        return t["value"]
    if mode == "diff":
        return base.get("median") + t["abs"] if base.get("median") is not None else None
    ref = base.get("p90")
    return None if ref is None else max(ref * t["ratio"], ref + t["abs"])


def check(expected, stats, baseline, cfg, availability=None, kind=None):
    """-> (상태, 근거 문장). stats: summarize() 결과. baseline: {metric: {median, p90}} (None 이면 일반 기준값).
    kind: 재현 확인 종류 (None 이면 기대 판정으로 정함)."""
    kind = kind_for(expected, kind)
    availability = availability or {"gw": True, "ext": True}
    if baseline is None:
        baseline = {k: v for k, v in cfg["default_baseline"].items() if not k.startswith("_")}
    metrics = cfg["metrics"]

    if kind == "other_traffic":
        thr = metrics["bg_mbps"]["bad"]["value"]
        bg = stats.get("bg_mbps")
        if bg is None:
            return NO_DATA, "노트북 트래픽 측정값이 없어요."
        ok = bg < thr
        return (REPRODUCED if ok else NOT_REPRODUCED,
                f"노트북 트래픽 {bg:.1f}Mbps ({thr:g} 미만이어야 다른 기기 트래픽 단계로 인정"
                f"{'' if ok else ', 노트북에서도 데이터를 쓰고 있었어요'})")

    if kind == "own_download":
        thr = metrics["bg_mbps"]["bad"]["value"]
        bg = stats.get("bg_mbps")
        if bg is None:
            return NO_DATA, "노트북 트래픽 측정값이 없어요."
        ok = bg >= thr
        return (REPRODUCED if ok else NOT_REPRODUCED,
                f"노트북 트래픽 {bg:.1f}Mbps ({thr:g} 이상이어야 내 다운로드 단계로 인정"
                f"{'' if ok else ', 다운로드가 제대로 안 됐어요'})")

    if kind == "weak_signal":
        limit = metrics["rssi_med"]["bad"]["limit"]
        v = stats.get("rssi_med")
        if v is None:
            return NO_DATA, "신호 측정값이 없어요."
        ok = v <= limit
        return (REPRODUCED if ok else NOT_REPRODUCED,
                f"신호 중앙값 {v:.0f}dBm ({limit}dBm 이하여야 재현{'' if ok else ', 더 멀리 가야 해요'})")

    if kind == "own_traffic":
        thr = metrics["bg_mbps"]["bad"]["value"]
        bg = stats.get("bg_mbps")
        rtts = []
        if availability.get("gw", True):
            rtts.append("gw_rtt_p90")
        rtts.append("ext_rtt_p90" if availability.get("ext", True) else "tcp_med")
        if bg is None or all(stats.get(m) is None for m in rtts):
            return NO_DATA, "트래픽 또는 RTT 측정값이 없어요."
        parts, rtt_bad = [f"트래픽 {bg:.1f}Mbps (≥{thr:g} 필요)"], False
        for m in rtts:
            v, base = stats.get(m), baseline.get(m)
            if v is None:
                continue
            lv = level_for(v, base, metrics[m])
            rtt_bad = rtt_bad or lv in (BAD, VERY_BAD)
            b = bad_boundary(base, metrics[m])
            parts.append(f"{METRIC_KO[m]} {v:.0f}ms" + (f" (나쁨 경계 {b:.0f}ms)" if b is not None else ""))
        ok = bg >= thr and rtt_bad
        return REPRODUCED if ok else NOT_REPRODUCED, ", ".join(parts)

    return NOT_CHECKED, "이 기대 판정은 재현 확인 기준이 없어요."
