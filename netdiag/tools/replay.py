"""재생(replay) 실험: 저장된 측정값으로 판정을 다시 돌린다.

- 판정 기준값(thresholds.json)을 바꿔서 같은 데이터로 다시 평가할 수 있다.
- mode='fixed' 이면 개인 기준 대신 일반 기준값(default_baseline)으로 판정한다.
  -> '고정 기준 vs 개인 기준' 비교 실험 (이 프로젝트의 핵심 주장)
- 실시간 진단과 같은 WindowBuilder / Analyzer 를 쓰므로 결과가 실시간과 같은 코드로 나온다.
"""
from netdiag.analysis.analyzer import Analyzer
from netdiag.analysis.reproduction import NO_DATA, NOT_CHECKED, NOT_REPRODUCED, REPRODUCED
from netdiag.analysis.rules import CONTEXT_FLAGS, LABELS, WARMUP
from netdiag.pipeline.window import iter_windows


REPRO_MARK = {REPRODUCED: "✔ 재현", NOT_REPRODUCED: "✘ 실패", NOT_CHECKED: "-", NO_DATA: "? 부족"}


def replay(items, cfg, baseline_stats=None, availability=None):
    """측정값 목록 -> WindowResult 목록. baseline_stats=None 이면 일반 기준값."""
    an = Analyzer(cfg, baseline_stats, availability)
    return [an.step(w, t) for t, w in iter_windows(items, cfg["window_sec"], cfg["step_sec"])]


# 허용 판정 목록(accept)에 쓸 수 있는 상세 플래그. "정상+weak_signal" = 확정 판정 정상 + 원판정 상세 weak_signal
ACCEPT_FLAGS = tuple(CONTEXT_FLAGS.values()) + ("internet_down",)


def parse_accept(token):
    """'정상+weak_signal' -> ('정상', 'weak_signal'), '신호 약함' -> ('신호 약함', None)."""
    label, _, flag = token.partition("+")
    return label.strip(), (flag.strip() or None)


def validate_accept(token):
    label, flag = parse_accept(token)
    if label not in LABELS:
        raise ValueError(f"허용 판정 '{token}' 의 판정은 다음 중 하나여야 해요: {', '.join(LABELS)}")
    if flag is not None and flag not in ACCEPT_FLAGS:
        raise ValueError(f"허용 판정 '{token}' 의 상세는 다음 중 하나여야 해요: {', '.join(ACCEPT_FLAGS)}")
    return token


def outcome(r):
    """판정 결과 하나 -> (확정 판정, 상세 플래그 튜플). 상세는 원판정이 확정 판정과 같을 때만 쓴다.
    r: WindowResult(재생) 또는 WindowVerdict(실시간 기록, detail 은 이미 같은 조건으로 걸러 둠)."""
    if hasattr(r, "raw"):
        detail = r.raw.detail if r.raw.label == r.verdict else {}
    else:
        detail = r.detail or {}
    return r.verdict, tuple(f for f in ACCEPT_FLAGS if detail.get(f))


def matches(token, verdict, flags):
    label, flag = parse_accept(token)
    return verdict == label and (flag is None or flag in flags)


def accuracy(results, labels):
    """labels: [(start_ts, end_ts, scenario, expected[, repro[, repro_note[, accept]]]), ...] -> 시나리오별 정확도 표.
    accept(허용 판정 목록)가 있으면 그중 하나면 정답, 없으면 expected 만 정답.
    repro == '재현 실패' 인 구간은 표에는 나오지만 전체 정확도에서 뺀다 (print_accuracy)."""
    rows = []
    for lab in labels:
        start, end, scenario, expected = lab[:4]
        repro = lab[4] if len(lab) > 4 else None
        repro_note = lab[5] if len(lab) > 5 else None
        accept = list(lab[6]) if len(lab) > 6 and lab[6] else [expected]
        rs = [r for r in results if start <= r.ts <= end and r.verdict != WARMUP]
        correct, confusion, wrong = 0, {}, {}
        for r in rs:
            verdict, flags = outcome(r)
            key = verdict + "".join(f"+{f}" for f in flags)
            confusion[key] = confusion.get(key, 0) + 1
            if any(matches(t, verdict, flags) for t in accept):
                correct += 1
            else:
                wrong[key] = wrong.get(key, 0) + 1
        rows.append({"scenario": scenario, "expected": expected, "accept": accept, "windows": len(rs),
                     "correct": correct, "accuracy": (correct / len(rs)) if rs else None,
                     "confusion": confusion, "wrong": wrong, "repro": repro, "repro_note": repro_note})
    return rows


def session_baseline(storage, session, mode="personal"):
    """진단 세션이 비교한 기준 -> (baseline_stats 또는 None(일반 기준값), availability 또는 None)."""
    if mode != "personal" or not session.get("baseline_id"):
        return None, None
    stats = storage.get_baseline_stats(session["baseline_id"])
    b = storage.get_baseline_by_id(session["baseline_id"])
    avail = {"gw": bool(b["gw_ping_ok"]), "ext": bool(b["ext_ping_ok"]), "isp": bool(b.get("isp_ping_ok", 1))}
    # 진단 중 외부 ping 대상이 기준과 달라졌으면 실시간과 똑같이 외부 ping 지표는 '모름'
    # (대상 교체는 처음 15개 실패 직후, 즉 첫 판정 전에만 일어나므로 처음부터 '모름'으로 봐도 같다)
    if (session.get("ext_target") or b["ext_target"]) != b["ext_target"]:
        avail["ext"] = False
    # config-v5: 통신사 구간 대상도 기준점과 다르면 '모름' (실시간과 같음)
    if b.get("isp_target") and session.get("isp_target") and session["isp_target"] != b["isp_target"]:
        avail["isp"] = False
    return stats, avail


def label_tuples(storage, session_id, settle_sec=0):
    """ground_truth -> accuracy() 에 넣을 (시작+settle, 끝, 시나리오, 기대 판정, 재현 여부, 재현 근거, 허용 판정)."""
    return [(l["start_ts"] + settle_sec, l["end_ts"], l["scenario"], l["expected"], l.get("repro"),
             l.get("repro_note"), l.get("accept")) for l in storage.get_labels(session_id)]


def replay_session(storage, session_id, cfg, mode="personal", settle_sec=0):
    """DB 의 진단 세션을 다시 돌린다. mode: 'personal' | 'fixed'
    settle_sec: 정답 구간이 시작된 직후 이만큼은 평가에서 뺀다 (윈도우가 새 상황으로 차는 동안)."""
    s = storage.get_session(session_id)
    items = storage.load_items(session_id)
    stats, avail = session_baseline(storage, s, mode)
    results = replay(items, cfg, stats, avail)
    return results, accuracy(results, label_tuples(storage, session_id, settle_sec))


def summarize_accuracy(rows):
    """전체 정확도. 재현 실패 구간은 뺀다. -> (윈도우 수, 정답 수, 재현 실패 구간 수)"""
    used = [r for r in rows if r.get("repro") != NOT_REPRODUCED]
    return (sum(r["windows"] for r in used), sum(r["correct"] for r in used),
            sum(1 for r in rows if r.get("repro") == NOT_REPRODUCED))


def print_accuracy(rows, title=""):
    if title:
        print(f"\n== {title} ==")
    total_w, total_c, n_fail = summarize_accuracy(rows)
    show_repro = any(r.get("repro") for r in rows)
    repro_head = f"{'   재현':<10}" if show_repro else ""
    print(f"{'시나리오':<14}{'기대 판정':<16}{'윈도우':>6}{'정답':>6}{'정확도':>8}{repro_head}   오답 내역")
    for r in rows:
        acc = "-" if r["accuracy"] is None else f"{r['accuracy'] * 100:.0f}%"
        wrong = r.get("wrong")
        if wrong is None:
            wrong = {k: v for k, v in r["confusion"].items() if k != r["expected"]}
        repro = f"   {REPRO_MARK.get(r.get('repro'), '-'):<7}" if show_repro else ""
        accept = r.get("accept") or [r["expected"]]
        exp = r["expected"] if accept == [r["expected"]] else "|".join(accept)
        print(f"{r['scenario']:<14}{exp:<16}{r['windows']:>6}{r['correct']:>6}{acc:>8}{repro}   {wrong or ''}")
    if total_w:
        print(f"{'전체':<30}{total_w:>6}{total_c:>6}{total_c / total_w * 100:>7.0f}%"
              + ("   (재현 실패 구간 제외)" if n_fail else ""))
    if n_fail:
        print(f"재현 실패 {n_fail}구간 (정확도에서 제외):")
        for r in rows:
            if r.get("repro") == NOT_REPRODUCED:
                print(f"  · {r['scenario']} ({r['expected']}): {r.get('repro_note') or '-'}")
