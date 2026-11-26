"""보고서용 표 (python -m netdiag report). 1차(조정용)와 동결 실험(2차 = config-v1, 3차 = config-v2)을 나눠서 만든다.

- 단계별 표: 세션·단계마다 실시간 판정 / 재생(개인 기준) / 재생(고정 기준) 정확도, 재현 여부
- 시나리오별 요약: 같은 시나리오·정답끼리 합친 정확도 (재현 실패 단계는 빼고, 개수는 따로)
- 정상 구간 오탐률, 혼동 행렬(기대 판정 x 실제 판정, 재생·개인 기준)
- 차수 구분: sessions.note 의 'N차(태그)' 표시 (experiment --phase N). 그 밖의 라벨 있는 진단 세션은 1차.
- 재생 설정: 1차는 지금 설정(조정용 데이터를 지금 규칙으로), 동결 실험은 그 세션이 실제로 쓴 설정
  (sessions.config_json). 기준값을 새 버전으로 고쳐도 이전 차수의 재생 결과가 바뀌지 않게 한다.
결과는 마크다운(report.md)과 CSV(steps.csv, summary.csv, confusion.csv)로 저장한다.
정확도 계산은 replay.accuracy 그대로 쓴다 (허용 판정, 재현 실패 제외, settle).
"""
import csv
import json
import os
from collections import defaultdict

from netdiag.analysis.reproduction import NOT_REPRODUCED
from netdiag.analysis.rules import METRIC_KO, METRIC_UNIT
from netdiag.config import _merge
from netdiag.tools.experiment import live_accuracy_rows, session_phase
from netdiag.tools.replay import replay_session

PHASE_KO = {1: "1차 (조정용)", 2: "2차 (동결 config-v1)", 3: "3차 (동결 config-v2)", 4: "4차 (동결 config-v5)"}
MODES = ("live", "personal", "fixed")
MODE_KO = {"live": "실시간", "personal": "재생·개인 기준", "fixed": "재생·고정 기준"}


def _plan_name(note):
    for part in (note or "").split(" / "):
        if part.startswith("실험: "):
            return part[len("실험: "):].strip()
    return "-"


MISMATCH = "다른 Wi-Fi 기준 사용 = 실험 조건 위반"
RESET_KO = {"network_change": "Wi-Fi 바뀜", "clock_jump": "시계 점프(절전 복귀 등)"}


def session_check(storage, s):
    """-> (제외 이유 또는 None, 표시 목록)

    제외: 동결 실험(2차·3차) 세션인데 진단한 Wi-Fi 와 기준을 잰 Wi-Fi 가 다름 (experiment --phase 2 는 이제 시작 전에 막는다).
          보고서에는 Wi-Fi 이름을 쓰지 않는다 (깃에 올라감).
    표시: Wi-Fi 바뀜·시계 점프로 실시간 판정이 처음부터 다시 시작된 적이 있음. 재생은 이 초기화를 따라 하지 않아서
          (측정값을 이어서 윈도우를 만듦) 그 근처에서 실시간과 재생 판정이 다를 수 있다 (정확도에서 빼지는 않음).
    """
    excluded = None
    if session_phase(s.get("note")) >= 2 and s.get("baseline_id") and s.get("ssid"):
        b = storage.get_baseline_by_id(s["baseline_id"])
        if b and b.get("ssid") and b["ssid"] != s["ssid"]:
            excluded = f"{MISMATCH} (기준 '{b['name']}' 은 다른 Wi-Fi 에서 잰 기준)"
    counts = defaultdict(int)
    for e in storage.list_events(s["id"]):
        if e["type"] in RESET_KO:
            counts[e["type"]] += 1
    flags = [f"{RESET_KO[t]} {n}번" for t, n in sorted(counts.items())]
    return excluded, flags


GAP_RATIO = 1.5          # 개인 기준 평소 범위(p90)가 일반 기준값과 이만큼 이상 다르면 요약에 적음 (설명용, 판정과 무관)


def baseline_gaps(storage, s, cfg):
    """세션이 비교한 기준(개인)의 평소 범위(p90)가 일반 기준값(고정)과 크게 다른 지표와, 그래서 달라진 '나쁨' 경계.
    -> [(지표 이름, 개인 p90, 개인 경계, 고정 p90, 고정 경계, 단위)]. 개인 vs 고정 차이가 왜 났는지 읽는 데 쓴다.
    배수 방식(ratio) 지표만 본다: 경계 = max(p90 x ratio, p90 + abs) (analysis/status.py 와 같은 식, 설명용).
    손실률처럼 차이 방식인 지표는 평소값이 0~2% 라 배수 비교가 의미 없어서 뺀다."""
    if not s.get("baseline_id"):
        return []
    mine = storage.get_baseline_stats(s["baseline_id"])
    out = []
    for m, d in cfg.get("default_baseline", {}).items():
        rule = cfg.get("metrics", {}).get(m, {})
        if m.startswith("_") or m not in mine or rule.get("mode", "ratio") != "ratio":
            continue
        p, f = mine[m].get("p90"), d.get("p90")
        if p is None or not f or p <= 0 or max(p / f, f / p) < GAP_RATIO:
            continue
        bad = rule["bad"]
        edge = (lambda v: round(max(v * bad["ratio"], v + bad["abs"]), 1))
        out.append((METRIC_KO.get(m, m), round(p, 1), edge(p), f, edge(f), METRIC_UNIT.get(m, "")))
    return out


def personal_vs_fixed(summary):
    """개인 기준과 고정 기준의 재생 결과가 다른 단계 (실험 조건 위반·재현 실패 단계는 뺌)."""
    out = []
    for phase, d in summary.items():
        for r in d["rows"]:
            if r["repro"] == NOT_REPRODUCED or r["personal_c"] == r["fixed_c"]:
                continue
            out.append({**r, "phase": phase})
    return out


def _top(confusion, n=3):
    return ", ".join(f"{k} {v}" for k, v in sorted(confusion.items(), key=lambda kv: -kv[1])[:n]) or "-"


def replay_config(s, cfg):
    """재생에 쓸 설정. 동결 실험 세션은 그 세션이 실제로 쓴 설정(sessions.config_json, 없는 칸은 지금 설정),
    1차(조정용)는 지금 설정."""
    if session_phase(s.get("note")) >= 2 and s.get("config_json"):
        try:
            sess = json.loads(s["config_json"])
        except ValueError:
            return cfg
        merged = _merge(cfg, sess)
        if "own_traffic_symptoms" not in (sess.get("rules") or {}):
            # v1~v3 세션의 설정에는 이 칸이 없다 = '내 트래픽 포화'를 RTT 로만 보던 규칙 (지금 설정의 any 를 물려받지 않게)
            merged["rules"] = dict(merged.get("rules") or {}, own_traffic_symptoms="rtt")
        if "segment_ratio" not in (sess.get("rules") or {}):
            # v4 이하 세션의 설정에는 구간 비교 칸이 없다 = 2·4번 예외 없음 (지금 설정의 v5 예외를 물려받지 않게)
            merged["rules"] = {k: v for k, v in (merged.get("rules") or {}).items() if not k.startswith("segment")}
        return merged
    return cfg


def collect(storage, cfg, settle_sec=0, sessions=None):
    """-> 단계 행 목록 [{phase, session, plan, scenario, expected, accept, repro, repro_note,
                      live_w, live_c, personal_w, personal_c, fixed_w, fixed_c, personal_confusion,
                      excluded(제외 이유 또는 None), flags(실시간 초기화 표시)}]"""
    rows = []
    for s in sorted(storage.list_sessions("diagnosis"), key=lambda x: x["id"]):
        sid = s["id"]
        if sessions and sid not in sessions:
            continue
        if not storage.get_labels(sid):
            continue
        excluded, flags = session_check(storage, s)
        rcfg = replay_config(s, cfg)
        gaps = baseline_gaps(storage, s, rcfg)
        by_mode = {"live": live_accuracy_rows(storage, sid, settle_sec),
                   "personal": replay_session(storage, sid, rcfg, "personal", settle_sec)[1],
                   "fixed": replay_session(storage, sid, rcfg, "fixed", settle_sec)[1]}
        for i, base in enumerate(by_mode["personal"]):
            row = {"phase": session_phase(s.get("note")), "session": sid, "plan": _plan_name(s.get("note")),
                   "scenario": base["scenario"], "expected": base["expected"], "accept": base["accept"],
                   "repro": base["repro"], "repro_note": base["repro_note"],
                   "personal_confusion": base["confusion"], "fixed_confusion": by_mode["fixed"][i]["confusion"],
                   "excluded": excluded, "flags": flags, "baseline_gap": gaps}
            for m in MODES:
                r = by_mode[m][i]
                row[f"{m}_w"], row[f"{m}_c"] = r["windows"], r["correct"]
            rows.append(row)
    return rows


def _acc(c, w):
    return f"{c / w * 100:.0f}%" if w else "-"


def _accept_txt(r):
    return r["expected"] if r["accept"] == [r["expected"]] else " / ".join(r["accept"])   # '|' 는 마크다운 표를 깨서 안 씀


def summarize(rows):
    """단계 행 -> 1차/2차별 요약 dict."""
    out = {}
    for phase in sorted({r["phase"] for r in rows}):
        all_rows = [r for r in rows if r["phase"] == phase]
        pr = [r for r in all_rows if not r.get("excluded")]        # 실험 조건 위반 세션은 통째로 뺀다
        used = [r for r in pr if r["repro"] != NOT_REPRODUCED]
        groups = defaultdict(lambda: {m: [0, 0] for m in MODES} | {"steps": 0, "sessions": set()})
        for r in used:
            g = groups[(r["scenario"], _accept_txt(r))]
            g["steps"] += 1
            g["sessions"].add(r["session"])
            for m in MODES:
                g[m][0] += r[f"{m}_c"]
                g[m][1] += r[f"{m}_w"]
        total = {m: [sum(r[f"{m}_c"] for r in used), sum(r[f"{m}_w"] for r in used)] for m in MODES}
        normal = [r for r in used if r["accept"] == ["정상"]]
        fp = {m: [sum(r[f"{m}_w"] - r[f"{m}_c"] for r in normal), sum(r[f"{m}_w"] for r in normal)] for m in MODES}
        confusion = defaultdict(lambda: defaultdict(int))
        for r in used:
            for k, v in r["personal_confusion"].items():
                confusion[_accept_txt(r)][k] += v
        out[phase] = {"rows": pr, "groups": dict(groups), "total": total, "fp": fp, "confusion": confusion,
                      "repro_fail": [r for r in pr if r["repro"] == NOT_REPRODUCED],
                      "sessions": sorted({r["session"] for r in pr}),
                      "excluded": {r["session"]: r["excluded"] for r in all_rows if r.get("excluded")},
                      "flags": {r["session"]: r["flags"] for r in pr if r.get("flags")}}
    return out


def to_markdown(summary, settle_sec):
    lines = ["# 실험 결과", "",
             f"- 정확도 = 정답 윈도우 / 평가 윈도우. 단계 시작 후 {settle_sec:.0f}초 제외, 재현 실패 단계는 정확도에서 제외(개수는 따로).",
             "- 정답은 허용 판정 목록 기준(예: '신호 약함 / 정상+weak_signal'). 재생은 1차는 지금 설정(thresholds.json), "
             "2차·3차는 그 세션이 실제로 쓴 동결 설정으로 다시 판정한 결과.",
             "- **보고 기준**: 1차는 규칙 변경 전 실시간 판정이 섞여 있어 **재생 결과**를 기준으로 보고, "
             "2차(config-v1)·3차(config-v2)는 동결 버전으로 돌렸으므로 **실시간 결과**로 본다. "
             "3차는 2차 뒤 기준값 하나(외부 손실률)를 고친 버전, 4차(config-v5)는 측정을 Windows API 로 바꾸고(v3) '내 트래픽 포화'의 두 번째 조건을 RTT 에서 성능 지표 전체로 넓히고(v4) 통신사 구간 측정으로 '회선 문제'·'DNS 문제'의 위치 상세를 더한(v5) 버전의 확인 실험이다 (v4 는 라벨 없는 실사용 세션 72·77 을 보고 고쳤으므로 4차로만 평가. v3·v4 는 따로 실험하지 않은 중간 버전). 2차 결과는 고치지 않고 그대로 둔다.", ""]
    lines += _diff_section(summary)
    for phase, d in summary.items():
        lines += [f"## {PHASE_KO[phase]} — 세션 {', '.join(map(str, d['sessions']))}", ""]
        if d.get("excluded"):
            lines += ["**제외한 세션** (정확도·표에 넣지 않음):"]
            lines += [f"- 세션 {sid}: {why}" for sid, why in sorted(d["excluded"].items())] + [""]
        if d.get("flags"):
            lines += ["**실시간 판정이 처음부터 다시 시작된 세션** (재생은 이 초기화를 따라 하지 않아 그 근처에서 "
                      "실시간과 재생이 다를 수 있음. 정확도에서는 빼지 않음):"]
            lines += [f"- 세션 {sid}: {', '.join(f)}" for sid, f in sorted(d["flags"].items())] + [""]
        t, fp = d["total"], d["fp"]
        lines += ["| | " + " | ".join(MODE_KO[m] for m in MODES) + " |", "|---|" + "---:|" * len(MODES),
                  "| 전체 정확도 | " + " | ".join(f"{_acc(*t[m])} ({t[m][0]}/{t[m][1]})" for m in MODES) + " |",
                  "| 정상 구간 오탐률 | " + " | ".join(f"{_acc(*fp[m])} ({fp[m][0]}/{fp[m][1]})" for m in MODES) + " |",
                  f"| 재현 실패 단계 | {len(d['repro_fail'])}개 (정확도에서 제외) | | |", ""]
        lines += ["### 시나리오별", "", "| 시나리오 | 정답 | 단계 | " + " | ".join(MODE_KO[m] for m in MODES) + " |",
                  "|---|---|---:|" + "---:|" * len(MODES)]
        for (sc, acc), g in d["groups"].items():
            lines.append(f"| {sc} | {acc} | {g['steps']} | " + " | ".join(f"{_acc(*g[m])} ({g[m][0]}/{g[m][1]})" for m in MODES) + " |")
        lines += ["", "### 혼동 행렬 (재생·개인 기준, 윈도우 수)", ""]
        cols = sorted({k for row in d["confusion"].values() for k in row})
        lines += ["| 정답 \\ 판정 | " + " | ".join(cols) + " |", "|---|" + "---:|" * len(cols)]
        for acc, row in d["confusion"].items():
            lines.append(f"| {acc} | " + " | ".join(str(row.get(c, 0)) for c in cols) + " |")
        lines += ["", "### 단계별", "", "| 세션 | 실험 | 시나리오 | 정답 | 재현 | " + " | ".join(MODE_KO[m] for m in MODES) + " |",
                  "|---:|---|---|---|---|" + "---:|" * len(MODES)]
        for r in d["rows"]:
            lines.append(f"| {r['session']} | {r['plan']} | {r['scenario']} | {_accept_txt(r)} | {r['repro'] or '-'} | "
                         + " | ".join(f"{_acc(r[f'{m}_c'], r[f'{m}_w'])} ({r[f'{m}_c']}/{r[f'{m}_w']})" for m in MODES) + " |")
        if d["repro_fail"]:
            lines += ["", "재현 실패 단계:"] + [f"- 세션 {r['session']} {r['scenario']}: {r['repro_note']}" for r in d["repro_fail"]]
        lines.append("")
    return "\n".join(lines)


def _diff_section(summary):
    """맨 위 요약: 개인 기준 vs 고정 기준 결과가 갈린 곳 (어디서, 무엇이 달랐는지)."""
    diffs = personal_vs_fixed(summary)
    lines = ["## 개인 기준 vs 고정 기준: 결과가 갈린 곳", ""]
    if not diffs:
        return lines + ["두 방식의 재생 결과가 다른 단계가 없습니다.", ""]
    for phase in sorted({r["phase"] for r in diffs}):
        t = summary[phase]["total"]
        lines.append(f"- **{PHASE_KO[phase]}** 전체: 개인 {_acc(*t['personal'])} ({t['personal'][0]}/{t['personal'][1]}) "
                     f"vs 고정 {_acc(*t['fixed'])} ({t['fixed'][0]}/{t['fixed'][1]})")
    lines += ["", "| 차수 | 세션 | 실험 | 단계 | 정답 | 개인 기준 | 고정 기준 | 고정 기준이 내린 판정 |",
              "|---|---:|---|---|---|---:|---:|---|"]
    for r in diffs:
        lines.append(f"| {r['phase']}차 | {r['session']} | {r['plan']} | {r['scenario']} | {_accept_txt(r)} | "
                     f"{_acc(r['personal_c'], r['personal_w'])} ({r['personal_c']}/{r['personal_w']}) | "
                     f"{_acc(r['fixed_c'], r['fixed_w'])} ({r['fixed_c']}/{r['fixed_w']}) | {_top(r['fixed_confusion'])} |")
    lines += ["", f"세션별로 평소 범위(기준 p90)가 일반 기준값과 {GAP_RATIO}배 이상 다른 지표와 '나쁨' 경계 "
                  "(개인 기준 ↔ 고정 기준. 경계 = max(p90 x 배수, p90 + 최소 차이)):"]
    seen = set()
    for r in diffs:
        if r["session"] in seen:
            continue
        seen.add(r["session"])
        g = "; ".join(f"{name} 평소 {p}{u}(나쁨 경계 {pe}{u}) ↔ 일반 {f}{u}(경계 {fe}{u})"
                      for name, p, pe, f, fe, u in r["baseline_gap"]) or "큰 차이 없음"
        lines.append(f"- 세션 {r['session']}: {g}")
    return lines + [""]


def write_report(storage, cfg, out_dir, settle_sec=0, sessions=None):
    """-> (요약, 저장한 파일 목록)"""
    rows = collect(storage, cfg, settle_sec, sessions)
    summary = summarize(rows)
    os.makedirs(out_dir, exist_ok=True)
    files = []
    md = os.path.join(out_dir, "report.md")
    with open(md, "w", encoding="utf-8") as f:
        f.write(to_markdown(summary, settle_sec))
    files.append(md)

    def write_csv(name, header, data):
        p = os.path.join(out_dir, name)
        with open(p, "w", encoding="utf-8-sig", newline="") as f:        # utf-8-sig: 엑셀에서 한글이 안 깨지게
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(data)
        files.append(p)

    write_csv("steps.csv", ["phase", "session", "plan", "scenario", "accept", "repro"]
              + [f"{m}_{x}" for m in MODES for x in ("correct", "windows")] + ["excluded", "flags"],
              [[r["phase"], r["session"], r["plan"], r["scenario"], _accept_txt(r), r["repro"] or ""]
               + [r[f"{m}_{x}"] for m in MODES for x in ("c", "w")]
               + [r.get("excluded") or "", "; ".join(r.get("flags") or [])] for r in rows])
    write_csv("summary.csv", ["phase", "scenario", "accept", "steps"] + [f"{m}_{x}" for m in MODES for x in ("correct", "windows")],
              [[p, sc, acc, g["steps"]] + [g[m][i] for m in MODES for i in (0, 1)]
               for p, d in summary.items() for (sc, acc), g in d["groups"].items()])
    write_csv("confusion.csv", ["phase", "accept", "verdict", "windows"],
              [[p, acc, k, v] for p, d in summary.items() for acc, row in d["confusion"].items() for k, v in row.items()])
    return summary, files
