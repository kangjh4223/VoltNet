"""저장된 기준 측정 세션으로 기준 통계를 다시 계산한다 (python -m netdiag recompute-baselines).

측정 방식(예: rssi_source)이나 지표 계산을 고쳤을 때, 다시 10분 측정하지 않고 저장된 원래 측정값으로
기준 통계만 새로 만든다. 측정 세션은 그대로 두고 baseline_stats 만 바꾼다.
안정성 검사를 통과하지 못하면 기존 통계를 그대로 둔다 (설계 결정 3과 같은 원칙). 진단 데이터는 쓰지 않는다.
"""
from dataclasses import dataclass

from netdiag.baseline.service import compute_baseline


@dataclass
class RecomputeResult:
    name: str
    ok: bool
    message: str
    before: dict          # 바뀌기 전 {metric: median}
    after: dict


def recompute_baselines(storage, cfg, names=None):
    out = []
    for b in storage.list_baselines():
        if names and b["name"] not in names:
            continue
        before = {m: v["median"] for m, v in storage.get_baseline_stats(b["id"]).items()}
        s = storage.baseline_session(b["id"])
        if not s:
            out.append(RecomputeResult(b["name"], False, "기준 측정 세션이 없어서 그대로 두었습니다.", before, before))
            continue
        res = compute_baseline(storage.load_items(s["id"]), cfg)
        if not res.ok:
            out.append(RecomputeResult(b["name"], False, f"{res.message} 기존 기준은 그대로입니다.", before, before))
            continue
        storage.replace_baseline_stats(b["id"], res.stats, res.availability)
        out.append(RecomputeResult(b["name"], True, f"다시 계산했습니다 (세션 {s['id']}, 윈도우 {res.windows_used}개).",
                                   before, {m: v["median"] for m, v in res.stats.items()}))
    return out
