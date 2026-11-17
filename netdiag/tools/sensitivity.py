"""기준값 민감도 분석 (python -m netdiag sensitivity). 보고서용 오프라인 분석이다.

저장된 실험 세션의 측정값을 '판정 기준값을 하나씩 바꾼 설정'으로 다시 재생해서, 정확도와 정상 구간 오탐이
얼마나 달라지는지 본다. 동결 규칙을 지키기 위해:
- config/thresholds.json 과 analysis/ 는 바꾸지 않는다. 바꾼 설정은 메모리 안의 사본(deepcopy)에만 있다.
- 평가 방식은 report 와 같다 (replay_session + replay.accuracy, 허용 판정, settle, 재현 실패 단계 제외).
- 평가 구간은 모든 변형에서 같게 둔다: settle 은 동결 설정(v1) 기준(윈도우 + 히스테리시스 = 75초),
  재현 여부는 DB 에 저장된 값(v1 로 측정값만 보고 정한 것)을 그대로 쓴다. 판정 기준값만 바뀐다.
- 이 결과로 기준값을 고르지 않는다 (2차 데이터로 고르면 순환 평가). '이 범위에서 결과가 안정적인가'를 보는 용도.

방법: 한 번에 하나만 바꾸기 (one-at-a-time) + '모든 기준을 함께 느슨/엄격하게' 몇 가지.
"""
import copy
import csv
import math
import os
from collections import Counter

from netdiag.analysis.reproduction import NOT_REPRODUCED
from netdiag.analysis.rules import METRIC_KO, WARMUP
from netdiag.tools.experiment import FREEZE_TAG, auto_settle, session_phase
from netdiag.tools.replay import replay, replay_session, session_baseline
from netdiag.tools.report import PHASE_KO, session_check

PINGS_PER_WINDOW = 59        # 60초 윈도우에 들어가는 ping 수 (실측 중앙값). 손실률 기준을 '몇 개 끊김'으로 읽을 때만 씀


# ---------------------------------------------------------------- 설정 변형 (순수 함수)
def set_rule(cfg, metric, level, key, value):
    """cfg 사본에서 metrics[metric][level][key] = value. '나쁨'이 '매우 나쁨'보다 엄격해지면
    '매우 나쁨'도 같은 값으로 올린다 (나쁨 경계 <= 매우 나쁨 경계 유지). -> 새 cfg"""
    c = copy.deepcopy(cfg)
    rule = c["metrics"][metric]
    rule[level][key] = value
    if level == "bad" and key in ("ratio", "abs", "value") and rule["very_bad"].get(key, value) < value:
        rule["very_bad"][key] = value
    return c


def set_top(cfg, key, value):
    c = copy.deepcopy(cfg)
    c[key] = value
    return c


def scale_all(cfg, f):
    """모든 판정 기준을 함께 느슨하게(f>1)/엄격하게(f<1). 배수는 1을 넘는 부분만 f 배 (2.0 -> 1+1.0f),
    최소 차이·절대값은 f 배. 신호 세기의 limit/floor(dBm 선)는 그대로 둔다. -> 새 cfg"""
    c = copy.deepcopy(cfg)
    for rule in c["metrics"].values():
        for level in ("bad", "very_bad"):
            t = rule[level]
            if "ratio" in t:
                t["ratio"] = round(1 + (t["ratio"] - 1) * f, 3)
            for k in ("abs", "value"):
                if k in t:
                    t[k] = round(t[k] * f, 3)
    return c


def lost_pings(abs_pct, sent=PINGS_PER_WINDOW):
    """손실률 차이 기준(%p, 평소 0%) -> 1분 윈도우에서 '나쁨'이 되려면 끊겨야 하는 ping 개수."""
    return max(1, math.ceil(abs_pct * sent / 100 - 1e-9))


def variants(cfg):
    """-> [(그룹, 변형 이름, cfg)]. 첫 항목은 지금 동결 설정 그대로."""
    out = [("동결 설정", f"{FREEZE_TAG} 그대로", copy.deepcopy(cfg))]
    m = cfg["metrics"]

    def rule(metric, key, values, fmt, level="bad"):
        group = f"{METRIC_KO.get(metric, metric)} · {_KEY_KO[key]}"
        cur = m[metric][level][key]
        for v in values:
            if v != cur:
                out.append((group, fmt(v), set_rule(cfg, metric, level, key, v)))

    rule("ext_loss_pct", "abs", [2, 4, 5, 7], lambda v: f"+{v}%p (1분에 {lost_pings(v)}개 이상 끊김)")
    rule("gw_loss_pct", "abs", [2, 5, 7], lambda v: f"+{v}%p (1분에 {lost_pings(v)}개 이상 끊김)")
    rule("gw_rtt_p90", "ratio", [1.5, 2.5, 3.0], lambda v: f"평소 p90 x{v}")
    rule("gw_rtt_p90", "abs", [5, 15, 20], lambda v: f"평소 p90 + {v}ms")
    rule("gw_jitter", "ratio", [1.5, 2.5, 3.0], lambda v: f"평소 p90 x{v}")
    rule("gw_jitter", "abs", [3, 8], lambda v: f"평소 p90 + {v}ms")
    rule("ext_rtt_p90", "ratio", [1.25, 2.0, 2.5], lambda v: f"평소 p90 x{v}")
    rule("ext_rtt_p90", "abs", [10, 30, 40], lambda v: f"평소 p90 + {v}ms")
    rule("dns_med", "ratio", [1.5, 3.0], lambda v: f"평소 p90 x{v}")
    rule("dns_fail_pct", "value", [10, 30], lambda v: f"{v}% 이상")
    rule("tcp_med", "ratio", [1.5, 3.0], lambda v: f"평소 p90 x{v}")
    rule("rssi_med", "abs", [5, 15], lambda v: f"평소보다 {v}dB 하락")
    rule("rssi_med", "limit", [-60, -70], lambda v: f"{v}dBm 이하")
    rule("rssi_med", "floor", [-70, -80], lambda v: f"매우 나쁨 {v}dBm 이하", level="very_bad")
    rule("bg_mbps", "value", [1, 5, 10], lambda v: f"{v}Mbps 이상")
    for n in (1, 2, 4, 5):
        if n != cfg["hysteresis_n"]:
            out.append(("히스테리시스 · 연속 횟수", f"{n}번 연속이면 확정", set_top(cfg, "hysteresis_n", n)))
    for f in (0.5, 0.75, 1.25, 1.5):
        out.append(("모든 기준 함께", f"{'엄격' if f < 1 else '느슨'} x{f}", scale_all(cfg, f)))
    return out


_KEY_KO = {"abs": "나쁨 최소 차이", "ratio": "나쁨 배수", "value": "나쁨 기준값", "limit": "나쁨 dBm 선",
           "floor": "매우 나쁨 dBm 선"}


# ---------------------------------------------------------------- 평가
def _sessions(storage, sessions=None):
    """라벨 있는 진단 세션 (실험 조건 위반으로 report 에서 빠지는 세션은 뺌) -> [(세션 dict, 차수)]"""
    out = []
    for s in sorted(storage.list_sessions("diagnosis"), key=lambda x: x["id"]):
        if (sessions and s["id"] not in sessions) or not storage.get_labels(s["id"]):
            continue
        excluded, _ = session_check(storage, s)
        if not excluded:
            out.append((s, session_phase(s.get("note"))))
    return out


def evaluate(storage, cfg, settle_sec, sessions):
    """한 설정 -> {차수: {personal, fixed, normal_fp, abnormal: [정답, 윈도우]}, ..., 'all': ...}"""
    acc = {}
    for s, phase in sessions:
        for mode in ("personal", "fixed"):
            _, rows = replay_session(storage, s["id"], cfg, mode, settle_sec)
            for key in (phase, "all"):
                d = acc.setdefault(key, {k: [0, 0] for k in ("personal", "fixed", "normal_fp", "abnormal")})
                for r in rows:
                    if r["repro"] == NOT_REPRODUCED:
                        continue
                    d[mode][0] += r["correct"]
                    d[mode][1] += r["windows"]
                    if mode != "personal":
                        continue
                    if r["accept"] == ["정상"]:
                        d["normal_fp"][0] += r["windows"] - r["correct"]
                        d["normal_fp"][1] += r["windows"]
                    else:
                        d["abnormal"][0] += r["correct"]
                        d["abnormal"][1] += r["windows"]
    return acc


def watch_counts(storage, cfg, session_id):
    """라벨 없는 세션: 확정 판정별 윈도우 수 (정상·판정 중 제외). 실사용 중 경고가 얼마나 뜨는지 보는 용도."""
    s = storage.get_session(session_id)
    stats, avail = session_baseline(storage, s, "personal")
    res = replay(storage.load_items(session_id), cfg, stats, avail)
    return Counter(r.verdict for r in res if r.verdict not in ("정상", WARMUP))


def run(storage, cfg, settle_sec=None, sessions=None, watch=()):
    """-> (결과 행 목록, 평가에 쓴 세션 [(id, 차수)])"""
    settle = auto_settle(cfg) if settle_sec is None else settle_sec
    ss = _sessions(storage, sessions)
    rows = []
    for group, name, vcfg in variants(cfg):
        rows.append({"group": group, "name": name, "acc": evaluate(storage, vcfg, settle, ss),
                     "watch": {sid: watch_counts(storage, vcfg, sid) for sid in watch}})
    return rows, [(s["id"], p) for s, p in ss]


# ---------------------------------------------------------------- 출력
def _pct(cw):
    c, w = cw
    return f"{c / w * 100:.1f}%" if w else "-"


def _delta(cw, base):
    if not cw[1] or not base[1]:
        return ""
    d = (cw[0] / cw[1] - base[0] / base[1]) * 100
    return "" if abs(d) < 0.05 else f" ({d:+.1f})"


def _watch_txt(counts):
    return ", ".join(f"{k} {v}" for k, v in counts.most_common()) or "없음"


def to_markdown(rows, used, settle, watch=()):
    phases = sorted({p for _, p in used})
    base = rows[0]["acc"]
    lines = ["# 기준값 민감도 분석", "",
             "`python -m netdiag sensitivity` 로 만든 표. 저장된 실험 세션의 측정값을 판정 기준값을 **하나씩** 바꾼 설정으로 "
             "다시 재생해서 정확도가 얼마나 달라지는지 본다.", "",
             f"- 평가 세션: " + ", ".join(f"{sid}({p}차)" for sid, p in used) + " (실험 조건 위반 세션 제외, report 와 같음)",
             f"- 평가 방식: report 와 같음 (재생, 허용 판정, 재현 실패 단계 제외, 단계 시작 후 {settle:.0f}초 제외). "
             "평가 구간은 모든 변형에서 같다: 제외 시간은 동결 설정 기준, 재현 여부는 DB 에 저장된 값 그대로.",
             f"- **동결 설정({FREEZE_TAG})은 바꾸지 않았다.** 바꾼 설정은 이 분석 안에서만 쓰였고, 이 결과로 기준값을 다시 고르지 않는다 "
             "(2차 데이터로 고르면 순환 평가가 된다). 목적은 '기준값을 조금 바꿔도 결과가 유지되는가'를 보는 것.",
             "- 정상 오탐 = 정상 단계에서 정상이 아닌 판정이 나온 윈도우 비율. 이상 단계 = 정상이 아닌 상황을 만든 단계의 정확도. "
             "괄호 안은 동결 설정 대비 차이(%p).", ""]
    # 요약: 2차(없으면 전체) 개인 기준 정확도 범위와 가장 민감한 변형
    key = 2 if 2 in phases else "all"
    vals = [(r["acc"].get(key, {}).get("personal", [0, 0]), r) for r in rows]
    vals = [(c / w * 100, r) for (c, w), r in vals if w]
    if vals:
        lo, hi = min(vals, key=lambda x: x[0]), max(vals, key=lambda x: x[0])
        b = base.get(key, {}).get("personal", [0, 0])
        bacc = b[0] / b[1] * 100 if b[1] else 0
        within = sum(1 for v, _ in vals if abs(v - bacc) <= 2.0)
        label = PHASE_KO.get(key, "전체")
        lines += ["## 요약", "",
                  f"- {label} 재생·개인 기준 정확도: 동결 설정 **{bacc:.1f}%**, 변형 {len(vals)}개 범위 "
                  f"{lo[0]:.1f}% ({lo[1]['group']}: {lo[1]['name']}) ~ {hi[0]:.1f}% ({hi[1]['group']}: {hi[1]['name']})",
                  f"- 동결 설정과 ±2%p 안에 든 변형: {within}/{len(vals)}개", ""]
        worst = sorted(vals, key=lambda x: x[0])[:5]
        lines += ["가장 크게 떨어진 변형:", ""]
        lines += [f"- {r['group']}: {r['name']} → {v:.1f}% ({v - bacc:+.1f}%p)" for v, r in worst]
        lines.append("")
    head = ["그룹", "변형"]
    for p in phases:
        head += [f"{p}차 개인", f"{p}차 고정", f"{p}차 정상 오탐", f"{p}차 이상 단계"]
    head += [f"세션 {sid} 경고" for sid in watch]
    lines += ["## 변형별 결과", "", "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in rows:
        cells = [r["group"], r["name"]]
        for p in phases:
            a, b0 = r["acc"].get(p, {}), base.get(p, {})
            for k in ("personal", "fixed", "normal_fp", "abnormal"):
                cw, bw = a.get(k, [0, 0]), b0.get(k, [0, 0])
                cells.append(f"{_pct(cw)} ({cw[0]}/{cw[1]}){_delta(cw, bw)}")
        cells += [_watch_txt(r["watch"].get(sid, Counter())) for sid in watch]
        lines.append("| " + " | ".join(cells) + " |")
    if watch:
        lines += ["", "'세션 N 경고' = 정답 라벨이 없는 세션을 같은 설정으로 재생했을 때 정상이 아닌 확정 판정 윈도우 수 "
                  "(실사용 중 경고가 얼마나 뜨는지 참고용, 정답이 없으므로 정확도는 아님)."]
    return "\n".join(lines) + "\n"


def write(storage, cfg, out_dir, settle_sec=None, sessions=None, watch=()):
    settle = auto_settle(cfg) if settle_sec is None else settle_sec
    rows, used = run(storage, cfg, settle, sessions, watch)
    if not used:
        return rows, used, []
    os.makedirs(out_dir, exist_ok=True)
    md = os.path.join(out_dir, "sensitivity.md")
    with open(md, "w", encoding="utf-8", newline="\n") as f:
        f.write(to_markdown(rows, used, settle, watch))
    path = os.path.join(out_dir, "sensitivity.csv")
    phases = sorted({p for _, p in used}) + ["all"]
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["group", "variant", "phase", "personal_c", "personal_w", "fixed_c", "fixed_w",
                    "normal_fp_wrong", "normal_w", "abnormal_c", "abnormal_w"])
        for r in rows:
            for p in phases:
                a = r["acc"].get(p)
                if a:
                    w.writerow([r["group"], r["name"], p, *a["personal"], *a["fixed"], *a["normal_fp"], *a["abnormal"]])
    return rows, used, [md, path]
