"""VPN 감시 정확도 실험 보고서 (wifi-vpn-exp-report), 판정 기준 태그(판)마다 따로 센다 (2026-12-03).

왜 따로 모듈: vpn_exp.py 는 판정 기준 고정 태그(vpnwatch-v1·v2)의 비교 대상이라, 보고서 모양만 바꿔도 다음 실험이
'태그와 다름' 경고를 띄운다. 정확도 계산(evaluate·totals)은 vpn_exp 의 것을 그대로 쓰고, 여기서는 묶고 표로 쓰기만 한다.
cli.py 가 wifi-vpn-exp-report 명령을 이 모듈의 cmd_report 로 연결한다.

판마다 나누는 이유: 2판(vpnwatch-v2)은 1판 결과를 보고 정한 판이라 1판 결과와 섞어 세면 안 된다 (1판 결과는 그대로 보고).
"""
import csv
import glob
import json
import os

from netdiag.experimental import vpnwatch as vw
from netdiag.experimental.vpn_exp import evaluate, totals

METHOD = [
    "## 방법", "",
    "- VPN(테일스케일 출구 서버)을 켠 채 감시의 판단만 기록 (넘기지 않음). 출구 서버의 바깥 어댑터에 지연·손실을 넣어 상황을 만듦",
    "- '서버 쪽'(서버 → 인터넷) 문제는 넘기지 않아야 정답, '노트북~서버 길'(터널) 문제는 넘겨야 정답. 터널 쪽은 집 회선 문제의 흉내",
    "- 확정 = 같은 판단 3번 연속. 단계 시작 뒤 75초와 평소를 재는 처음 2분(+15초)은 평가에서 뺌",
    "- 재현 확인은 노트북 판정을 안 봄: 서버가 직접 잰 값, 스팀(집 회선 포화) 단계는 집 안 기기의 ping, "
    "노트북 다운로드 단계는 노트북 트래픽 중앙값 10Mbps 이상. 재현 실패 단계는 정확도에서 빼고 수를 따로 적음",
    "- 판정 기준은 메인 진단의 외부 응답 시간·손실 규칙 그대로 (평소의 1.5배 AND +20ms, 손실 +4%p)",
    "- 2판(vpnwatch-v2): 하나라도 나쁜데 내 기기 트래픽(터널, 1초 값 p90)이 10Mbps 이상이면 '내 사용량 때문일 수 있음' "
    "(넘기지 않음). 1판 결과를 보고 정한 판이라 **판마다 따로 센다**", "",
]


def _pct(a, n):
    return f"{a}/{n} ({100 * a / n:.0f}%)" if n else "-"


def tag_of(rec):
    return (rec.get("freeze") or {}).get("tag") or "태그 없음"


def section(rows, tag):
    """한 판의 단계 결과 → 상황별 표 + 합계 줄 (순수 함수)."""
    lines = ["", f"## 상황별: {tag} (그 판의 실행 합계, 재현 실패 단계 뺌)", "",
             "| 상황 | 정답 | 단계 수 | 네 갈래 | 넘길지 | 확정 판단 내역 |", "|---|---|---|---|---|---|"]
    by = {}
    for row in rows:
        if row["repro"] is False:
            continue
        b = by.setdefault(row["scenario"], {"accept": row.get("accept") or [row["expected"]], "k": 0, "n": 0, "c": 0,
                                            "s": 0, "counts": {}})
        b["k"] += 1
        b["n"] += row["n"]
        b["c"] += row["correct"]
        b["s"] += row["correct_switch"]
        for k, v in row["counts"].items():
            b["counts"][k] = b["counts"].get(k, 0) + v
    for sc, b in by.items():
        cnt = ", ".join(f"{vw.KIND_KO.get(k, k)} {v}" for k, v in sorted(b["counts"].items(), key=lambda x: -x[1]))
        want = " 또는 ".join(vw.KIND_KO.get(a, a) for a in b["accept"])
        lines.append(f"| {sc} | {want} | {b['k']} | {_pct(b['c'], b['n'])} | {_pct(b['s'], b['n'])} | {cnt} |")
    t = totals(rows)
    if t["n"]:
        lines += ["", f"**{tag} 합계**: 네 갈래 {t['correct']}/{t['n']} = {100 * t['correct'] / t['n']:.1f}%, "
                      f"넘길지 {t['correct_switch']}/{t['n']} = {100 * t['correct_switch'] / t['n']:.1f}%, "
                      f"재현 실패 {t['failed_steps']}단계 (뺌)"]
    return lines


def build(recs, src):
    """[(파일 이름, 기록)] → (summary.md 줄, steps.csv 줄) (순수 함수)."""
    lines = ["# VPN 감시 정확도 실험", "",
             "만든 명령: `python -m netdiag wifi-vpn-exp-report` (기록 `" + src + "/vpn-exp-*.json`)", ""] + METHOD
    lines += ["## 실행별", "", "| 기록 | 시각 | 판 | 기준 고정 | 연결 | 네 갈래 | 넘길지 | 재현 실패 단계 |",
              "|---|---|---|---|---|---|---|---|"]
    allrows, csv_rows = [], []
    for name, r in recs:
        rows = evaluate(r)
        tot = totals(rows)
        tag = tag_of(r)
        allrows += [dict(row, tag=tag) for row in rows]
        paths = sorted({x.get("path") or "?" for x in r.get("paths") or []})
        lines.append(f"| {name} | {r.get('time')} | {tag} | {(r.get('freeze') or {}).get('note', '-')} | {', '.join(paths)} | "
                     f"{_pct(tot['correct'], tot['n'])} | {_pct(tot['correct_switch'], tot['n'])} | {tot['failed_steps']} |")
        for row in rows:
            csv_rows.append({"file": name, "tag": tag,
                             **{k: row[k] for k in ("i", "scenario", "expected", "repro", "n", "correct", "correct_switch")},
                             "repro_note": row["repro_note"], "counts": json.dumps(row["counts"], ensure_ascii=False)})
    for tag in dict.fromkeys(row["tag"] for row in allrows):
        lines += section([row for row in allrows if row["tag"] == tag], tag)
    return lines, csv_rows


def cmd_report(args):
    recs = []
    for f in sorted(glob.glob(os.path.join(args.src, "vpn-exp-*.json"))):
        with open(f, encoding="utf-8") as fh:
            r = json.load(fh)
        if not r.get("exclude"):
            recs.append((os.path.basename(f), r))
    lines, csv_rows = build(recs, args.src)
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "summary.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    with open(os.path.join(args.out, "steps.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["file", "tag", "i", "scenario", "expected", "repro", "repro_note", "n", "correct",
                                          "correct_switch", "counts"])
        w.writeheader()
        w.writerows(csv_rows)
    print(f"보고서: {os.path.join(args.out, 'summary.md')} (실행 {len(recs)}개)")
    return 0
