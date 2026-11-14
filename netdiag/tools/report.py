"""보고서용 표 (python -m netdiag report). 1차(조정용)와 2차(동결 버전)를 나눠서 만든다.

- 단계별 표: 세션·단계마다 실시간 판정 / 재생(개인 기준) / 재생(고정 기준) 정확도, 재현 여부
- 시나리오별 요약: 같은 시나리오·정답끼리 합친 정확도 (재현 실패 단계는 빼고, 개수는 따로)
- 정상 구간 오탐률, 혼동 행렬(기대 판정 x 실제 판정, 재생·개인 기준)
- 1차/2차 구분: sessions.note 의 '2차(' 표시 (experiment --phase 2). 그 밖의 라벨 있는 진단 세션은 1차.
결과는 마크다운(report.md)과 CSV(steps.csv, summary.csv, confusion.csv)로 저장한다.
정확도 계산은 replay.accuracy 그대로 쓴다 (허용 판정, 재현 실패 제외, settle).
"""
import csv
import os
from collections import defaultdict

from netdiag.analysis.reproduction import NOT_REPRODUCED
from netdiag.tools.experiment import live_accuracy_rows, session_phase
from netdiag.tools.replay import replay_session

PHASE_KO = {1: "1차 (조정용)", 2: "2차 (동결 버전)"}
MODES = ("live", "personal", "fixed")
MODE_KO = {"live": "실시간", "personal": "재생·개인 기준", "fixed": "재생·고정 기준"}


def _plan_name(note):
    for part in (note or "").split(" / "):
        if part.startswith("실험: "):
            return part[len("실험: "):].strip()
    return "-"


def collect(storage, cfg, settle_sec=0, sessions=None):
    """-> 단계 행 목록 [{phase, session, plan, scenario, expected, accept, repro, repro_note,
                      live_w, live_c, personal_w, personal_c, fixed_w, fixed_c, personal_confusion}]"""
    rows = []
    for s in sorted(storage.list_sessions("diagnosis"), key=lambda x: x["id"]):
        sid = s["id"]
        if sessions and sid not in sessions:
            continue
        if not storage.get_labels(sid):
            continue
        by_mode = {"live": live_accuracy_rows(storage, sid, settle_sec),
                   "personal": replay_session(storage, sid, cfg, "personal", settle_sec)[1],
                   "fixed": replay_session(storage, sid, cfg, "fixed", settle_sec)[1]}
        for i, base in enumerate(by_mode["personal"]):
            row = {"phase": session_phase(s.get("note")), "session": sid, "plan": _plan_name(s.get("note")),
                   "scenario": base["scenario"], "expected": base["expected"], "accept": base["accept"],
                   "repro": base["repro"], "repro_note": base["repro_note"],
                   "personal_confusion": base["confusion"]}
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
        pr = [r for r in rows if r["phase"] == phase]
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
                      "sessions": sorted({r["session"] for r in pr})}
    return out


def to_markdown(summary, settle_sec):
    lines = ["# 실험 결과", "",
             f"- 정확도 = 정답 윈도우 / 평가 윈도우. 단계 시작 후 {settle_sec:.0f}초 제외, 재현 실패 단계는 정확도에서 제외(개수는 따로).",
             "- 정답은 허용 판정 목록 기준(예: '신호 약함 / 정상+weak_signal'). 재생은 지금 설정(thresholds.json)으로 다시 판정한 결과.",
             "- **보고 기준**: 1차는 규칙 변경 전 실시간 판정이 섞여 있어 **재생 결과**를 기준으로 보고, "
             "2차는 동결 버전(config-v1)으로 돌렸으므로 **실시간 결과**로 본다.", ""]
    for phase, d in summary.items():
        lines += [f"## {PHASE_KO[phase]} — 세션 {', '.join(map(str, d['sessions']))}", ""]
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
              + [f"{m}_{x}" for m in MODES for x in ("correct", "windows")],
              [[r["phase"], r["session"], r["plan"], r["scenario"], _accept_txt(r), r["repro"] or ""]
               + [r[f"{m}_{x}"] for m in MODES for x in ("c", "w")] for r in rows])
    write_csv("summary.csv", ["phase", "scenario", "accept", "steps"] + [f"{m}_{x}" for m in MODES for x in ("correct", "windows")],
              [[p, sc, acc, g["steps"]] + [g[m][i] for m in MODES for i in (0, 1)]
               for p, d in summary.items() for (sc, acc), g in d["groups"].items()])
    write_csv("confusion.csv", ["phase", "accept", "verdict", "windows"],
              [[p, acc, k, v] for p, d in summary.items() for acc, row in d["confusion"].items() for k, v in row.items()])
    return summary, files
