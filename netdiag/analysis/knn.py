"""kNN 판정 (2026-11-30 사용자 결정: 판정을 규칙 → kNN). 순수 함수만 (파일·네트워크·시계 접근 금지).

윈도우 하나의 지표 16개(F16w)를 기준점 대비로 바꿔 저장된 사례(모델 파일의 윈도우들)와 비교하고,
가까운 사례 k 개의 투표로 원인을 고른다. 모델 파일은 netdiag/knn_model.py 가 읽어서 cfg["_knn_model"] 로 넘긴다.

계산은 scratch/knn_compare.py 에서 검증한 것과 같다:
- 1단계 기준점 대비 변환 (b = 기준점 중앙값)
    응답 시간 계열: ln((x+1)/(b+1)), 손실·실패율: x - b, 신호 세기: b - x, 수신 링크 속도: ln(x/b),
    내 기기 트래픽: log2(x+1) (기준 대비 아님). 값이 없으면 '모름'(None)
- 2단계 표준화: (값 - 평균) / 표준편차 (모델 파일의 값), ±clip 에서 자름
- 거리: 지표 무게(F16w)를 넣은 코사인 거리. 두 윈도우 모두 값이 있는 칸만 쓰고, 그 칸 무게 합이 전체의 절반 미만이면 비교 안 함
- 단계 단위 이웃: 같은 단계(시행)의 윈도우는 가장 가까운 하나만 이웃으로 셈
- 가까운 k 개 단계의 거리 반비례(1/(d+1e-6)) 가중 투표. 표가 같으면 라벨 목록 앞쪽, 표가 없으면 정상
"""
import math

RTT_LOG = {"gw_rtt_p90", "gw_jitter", "ext_rtt_p90", "dns_med", "tcp_med", "isp_rtt_p90", "isp_dns_med", "peer_rtt_p90"}
GW = ("gw_rtt_p90", "gw_loss_pct", "gw_jitter")
EXT = ("ext_rtt_p90", "ext_loss_pct")
ISP = ("isp_rtt_p90", "isp_loss_pct", "isp_dns_med")


def relative(metric, x, b):
    """1단계 변환. 계산할 수 없으면 None."""
    if x is None:
        return None
    if metric == "bg_mbps":
        return math.log2(1 + max(x, 0))
    if b is None:
        return None
    if metric in RTT_LOG:
        return math.log((x + 1) / (b + 1)) if x > -1 and b > -1 else None
    if metric == "rx_rate_med":
        return math.log(x / b) if x > 0 and b > 0 else None
    if metric == "rssi_med":
        return b - x
    return x - b


def masked_metrics(availability):
    """측정할 수 없는 구간(ping 막힘, 대상이 기준점과 다름)의 지표 -> '모름'으로 둘 지표 이름 집합."""
    a = availability or {}
    out = set()
    if a.get("gw") is False:
        out |= set(GW)
    if a.get("ext") is False:
        out |= set(EXT)
    if a.get("isp") is False:
        out |= set(ISP)
    return out


def vector(model, stats, baseline, availability=None):
    """윈도우 지표 + 기준점 -> 표준화한 벡터 (None = 모름).
    baseline: {metric: {median, ...}} (Analyzer.baseline 과 같은 모양)."""
    mask = masked_metrics(availability)
    out = []
    for j, m in enumerate(model["metrics"]):
        b = (baseline.get(m) or {}).get("median") if isinstance(baseline.get(m), dict) else baseline.get(m)
        v = None if m in mask else relative(m, stats.get(m), b)
        if v is not None:
            c = model["clip"]
            v = max(-c, min(c, (v - model["mean"][j]) / model["std"][j]))
        out.append(v)
    return out


def cosine_distance(q, t, w, wsum):
    dot = nq = nt = wc = 0.0
    for a, b, wi in zip(q, t, w):
        if a is None or b is None:
            continue
        dot += a * b * wi
        nq += a * a * wi
        nt += b * b * wi
        wc += wi
    if wc < wsum / 2:
        return math.inf
    if nq <= 0 or nt <= 0:
        return 1.0
    return 1.0 - dot / math.sqrt(nq * nt)


def classify(model, vec, exclude_step=None):
    """-> (라벨, {라벨: 표 비율}). exclude_step: 이 단계 번호의 사례는 빼고 (검증용)."""
    w, wsum = model["weights"], sum(model["weights"])
    best = {}                                     # 단계 번호 -> 가장 가까운 거리
    for x, s in zip(model["x"], model["step"]):
        if s == exclude_step:
            continue
        d = cosine_distance(vec, x, w, wsum)
        if d < best.get(s, math.inf):
            best[s] = d
    near = sorted(best.items(), key=lambda kv: (kv[1], kv[0]))[:model["k"]]
    labels = model["labels"]
    score = [0.0] * len(labels)
    for s, d in near:
        if math.isfinite(d):
            score[model["step_label"][s]] += 1.0 / (d + 1e-6)
    total = sum(score)
    if total == 0:
        return labels[model["labels"].index("정상")] if "정상" in labels else labels[0], {}
    i = max(range(len(labels)), key=lambda c: (score[c], -c))
    return labels[i], {labels[c]: score[c] / total for c in range(len(labels)) if score[c] > 0}


def confidence(share, cfg_knn):
    """1등 라벨 표 비율 -> '높음' | '보통' | '낮음' (화면의 '근거 충분/보통/적음')."""
    c = (cfg_knn or {}).get("confidence") or {}
    if share >= c.get("high", 0.8):
        return "높음"
    return "보통" if share >= c.get("medium", 0.6) else "낮음"
