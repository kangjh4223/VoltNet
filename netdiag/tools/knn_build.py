"""kNN 판정 모델 파일 만들기: 윈도우 CSV -> config/knn_model.json.

python -m netdiag knn-build --csv scratch/knn_data/model_windows.csv [--out config/knn_model.json]

CSV 형식은 scratch/knn_dataset.py 의 windows.csv 와 같음 (한 줄 = 윈도우, step·label·source·지표 16개·base_지표 16개).
파일의 모든 줄을 사례로 쓴다 (사례 고르기·개수 맞추기는 CSV 를 만들 때). 모델에는 변환·표준화한 벡터, 라벨, 단계 번호,
표준화 평균·표준편차, 무게, k 만 넣는다 (세션 번호·기준점 이름·Wi-Fi 이름은 넣지 않음).
"""
import csv
import datetime as dt
import json
import math
from collections import Counter

from netdiag.analysis.knn import relative

CLASSES = ["정상", "신호 약함", "내 트래픽 포화", "Wi-Fi 혼잡·간섭", "회선(통신사) 문제", "DNS 문제"]
METRICS = ["gw_rtt_p90", "gw_loss_pct", "gw_jitter", "ext_rtt_p90", "ext_loss_pct", "rssi_med", "dns_med",
           "dns_fail_pct", "tcp_med", "bg_mbps",
           "rx_rate_med", "isp_rtt_p90", "isp_loss_pct", "isp_dns_med", "peer_rtt_p90", "peer_loss_pct"]
# F16w: 같은 구간을 재는 지표는 묶음 무게 합이 1 (바깥 RTT 3개·바깥 손실 3개 각 1/3, DNS 2개 각 1/2)
WEIGHTS = {"ext_rtt_p90": 1 / 3, "isp_rtt_p90": 1 / 3, "peer_rtt_p90": 1 / 3,
           "ext_loss_pct": 1 / 3, "isp_loss_pct": 1 / 3, "peer_loss_pct": 1 / 3,
           "dns_med": 1 / 2, "isp_dns_med": 1 / 2}
K, DISTANCE, SCALE, CLIP = 7, "cos", "z", 10.0


def _num(x):
    return float(x) if x not in ("", None) else None


def build(csv_path, note=""):
    with open(csv_path, encoding="utf-8-sig") as f:
        return build_rows(list(csv.DictReader(f)), note)


def build_rows(rows, note=""):
    """rows: CSV 줄(dict) 목록 -> 모델 dict."""
    rel = [[relative(m, _num(r[m]), _num(r["base_" + m])) for m in METRICS] for r in rows]
    mean, std = [], []
    for j in range(len(METRICS)):
        v = [x[j] for x in rel if x[j] is not None]
        mu = sum(v) / len(v) if v else 0.0
        sd = math.sqrt(sum((a - mu) ** 2 for a in v) / len(v)) if v else 0.0
        mean.append(mu)
        std.append(sd if sd > 0 else 1.0)
    steps = {s: i for i, s in enumerate(dict.fromkeys(r["step"] for r in rows))}
    x = [[None if v is None else round(max(-CLIP, min(CLIP, (v - mean[j]) / std[j])), 6) for j, v in enumerate(xr)]
         for xr in rel]
    step_label = {}
    for r in rows:
        step_label[steps[r["step"]]] = CLASSES.index(r["label"])
    return {
        "version": 1,
        "created": dt.date.today().isoformat(),
        "note": note,
        "metrics": METRICS, "weights": [WEIGHTS.get(m, 1.0) for m in METRICS],
        "k": K, "distance": DISTANCE, "scale": SCALE, "clip": CLIP,
        "mean": mean, "std": std, "labels": CLASSES,
        "counts": dict(Counter(r["label"] for r in rows)),
        "sources": dict(Counter(r.get("source", "") for r in rows)),
        "step": [steps[r["step"]] for r in rows],
        "step_label": {str(k): v for k, v in step_label.items()},
        "x": x,
    }


def write(model, out_path):
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(model, f, ensure_ascii=False, separators=(",", ":"))
