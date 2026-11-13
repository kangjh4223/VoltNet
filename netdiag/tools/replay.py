"""재생(replay) 실험: 저장된 측정값으로 판정을 다시 돌린다.

- 판정 기준값(thresholds.json)을 바꿔서 같은 데이터로 다시 평가할 수 있다.
- mode='fixed' 이면 개인 기준 대신 일반 기준값(default_baseline)으로 판정한다.
  -> '고정 기준 vs 개인 기준' 비교 실험 (이 프로젝트의 핵심 주장)
- 실시간 진단과 같은 WindowBuilder / Analyzer 를 쓰므로 결과가 실시간과 같은 코드로 나온다.
"""
from netdiag.analysis.analyzer import Analyzer
from netdiag.analysis.rules import WARMUP
from netdiag.pipeline.window import iter_windows


def replay(items, cfg, baseline_stats=None, availability=None):
    """측정값 목록 -> WindowResult 목록. baseline_stats=None 이면 일반 기준값."""
    an = Analyzer(cfg, baseline_stats, availability)
    return [an.step(w, t) for t, w in iter_windows(items, cfg["window_sec"], cfg["step_sec"])]


def accuracy(results, labels):
    """labels: [(start_ts, end_ts, scenario, expected), ...] -> 시나리오별 정확도 표."""
    rows = []
    for start, end, scenario, expected in labels:
        rs = [r for r in results if start <= r.ts <= end and r.verdict != WARMUP]
        correct = sum(1 for r in rs if r.verdict == expected)
        confusion = {}
        for r in rs:
            confusion[r.verdict] = confusion.get(r.verdict, 0) + 1
        rows.append({"scenario": scenario, "expected": expected, "windows": len(rs),
                     "correct": correct, "accuracy": (correct / len(rs)) if rs else None,
                     "confusion": confusion})
    return rows


def replay_session(storage, session_id, cfg, mode="personal", settle_sec=0):
    """DB 의 진단 세션을 다시 돌린다. mode: 'personal' | 'fixed'
    settle_sec: 정답 구간이 시작된 직후 이만큼은 평가에서 뺀다 (윈도우가 새 상황으로 차는 동안)."""
    s = storage.get_session(session_id)
    items = storage.load_items(session_id)
    stats, avail = None, None
    if mode == "personal" and s.get("baseline_id"):
        stats = storage.get_baseline_stats(s["baseline_id"])
        b = storage.get_baseline_by_id(s["baseline_id"])
        avail = {"gw": bool(b["gw_ping_ok"]), "ext": bool(b["ext_ping_ok"])}
        # 진단 중 외부 ping 대상이 기준과 달라졌으면 실시간과 똑같이 외부 ping 지표는 '모름'
        # (대상 교체는 처음 15개 실패 직후, 즉 첫 판정 전에만 일어나므로 처음부터 '모름'으로 봐도 같다)
        if (s.get("ext_target") or b["ext_target"]) != b["ext_target"]:
            avail["ext"] = False
    results = replay(items, cfg, stats, avail)
    labels = [(l["start_ts"] + settle_sec, l["end_ts"], l["scenario"], l["expected"])
              for l in storage.get_labels(session_id)]
    return results, accuracy(results, labels)


def print_accuracy(rows, title=""):
    if title:
        print(f"\n== {title} ==")
    total_w = sum(r["windows"] for r in rows)
    total_c = sum(r["correct"] for r in rows)
    print(f"{'시나리오':<14}{'기대 판정':<16}{'윈도우':>6}{'정답':>6}{'정확도':>8}   오답 내역")
    for r in rows:
        acc = "-" if r["accuracy"] is None else f"{r['accuracy'] * 100:.0f}%"
        wrong = {k: v for k, v in r["confusion"].items() if k != r["expected"]}
        print(f"{r['scenario']:<14}{r['expected']:<16}{r['windows']:>6}{r['correct']:>6}{acc:>8}   {wrong or ''}")
    if total_w:
        print(f"{'전체':<30}{total_w:>6}{total_c:>6}{total_c / total_w * 100:>7.0f}%")
