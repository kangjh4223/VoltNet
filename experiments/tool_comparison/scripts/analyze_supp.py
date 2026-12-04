"""보충 실험 채점 (PROTOCOL.md '보충 실험'). 1단계 규칙(analyze.py) + Wireshark 는 2단계 규칙(analyze2.wireshark_cls).
python analyze_supp.py results_supp.jsonl → summary_supp.json, table_supp.md  (1단계 summary.json·table.md 는 안 건드림)
"""
import json, os, sqlite3, sys
from collections import Counter, defaultdict

HERE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.argv = sys.argv[:1] + (sys.argv[1:] or [os.path.join(HERE, "results_supp.jsonl")])
FILES = sys.argv[1:]
import analyze as A  # noqa: E402
from analyze2 import wireshark_cls  # noqa: E402
import re  # noqa: E402

CONDS = {"normal": "정상", "dns": "DNS 문제", "disconnect": "공유기 연결 끊김", "own_traffic": "내 트래픽 포화"}


def wireshark_warn(r):
    """사후 비교용(사전 등록 아님): 전문가 정보에 DNS 경고(질의 재전송 등)가 하나라도 있으면 DNS."""
    if re.search(r"\sDNS\s", r.get("out", "")):
        return "DNS 문제"
    return A.NOCAUSE

TOOLS = A.TOOLS + ["wireshark", "wireshark_warn"]
NAMES = {"ours": "우리 프로그램", "ndf": "Windows 네트워크 진단", "speedtest": "Speedtest", "pathping": "pathping",
         "wireshark": "Wireshark (사전 규칙)", "wireshark_warn": "Wireshark (DNS 경고 = DNS, 사후)"}


def main():
    db = sqlite3.connect(A.DB)
    recs = [json.loads(l) for f in FILES for l in open(f, encoding="utf-8") if l.strip()]
    per = defaultdict(lambda: defaultdict(list))
    excluded, trials = defaultdict(list), []
    for rec in recs:
        c = rec["cond"]
        o = rec.get("others", {})
        top, k, n = A.ours(rec, db)
        bg = rec.get("_bg_med")
        if c == "own_traffic" and (bg is None or bg < A.BG_LIMIT):
            excluded[c].append(("재현 실패", rec["trial"], bg)); continue
        if c != "own_traffic" and bg is not None and bg >= A.BG_LIMIT:
            excluded[c].append(("통제 실패", rec["trial"], bg)); continue
        per["ours"][c].append(top)
        per["ndf"][c].append(A.ndf_cls(o.get("ndf")))
        for t, f in (("speedtest", A.speedtest_cls), ("pathping", A.pathping_cls)):
            lab = f(o.get(t, {}))
            if lab == "정상" and c != "normal":
                lab = A.NOCAUSE
            per[t][c].append(lab)
        ws = wireshark_cls(o.get("wireshark", {}))
        per["wireshark"][c].append(ws)
        per["wireshark_warn"][c].append(wireshark_warn(o.get("wireshark", {})))
        trials.append({"cond": c, "trial": rec["trial"], "bg": bg, "ours": top, "ours_win": [k, n],
                       "ndf": per["ndf"][c][-1], "wireshark": ws})
    summary = {"n_trials": len(recs), "tools": {}, "excluded": excluded, "trials": trials}
    for t in TOOLS:
        for c, exp in CONDS.items():
            labs = per[t][c]
            kk = sum(l == exp for l in labs)
            nc = sum(l == A.NOCAUSE for l in labs)
            summary["tools"].setdefault(t, {})[c] = {"n": len(labs), "correct": kk, "nocause": nc,
                                                     "wrong": len(labs) - kk - nc, "ci": A.wilson(kk, len(labs)),
                                                     "labels": Counter(labs).most_common()}
    json.dump(summary, open(os.path.join(HERE, "summary_supp.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    lines = ["| 도구 | " + " | ".join(f"{c} ({e})" for c, e in CONDS.items()) + " |",
             "|---|" + "---:|" * len(CONDS)]
    for t in TOOLS:
        cells = []
        for c in CONDS:
            s = summary["tools"][t][c]
            cells.append(f"{s['correct']}/{s['n']}" if s["n"] else "-")
        lines.append(f"| {NAMES[t]} | " + " | ".join(cells) + " |")
    open(os.path.join(HERE, "table_supp.md"), "w", encoding="utf-8").write("\n".join(lines) + "\n")
    for t in trials:
        print(t)
    print("제외", dict(excluded))
    print("\n".join(lines))
    for t in TOOLS:
        print(t, {c: s["labels"] for c, s in summary["tools"][t].items()})


if __name__ == "__main__":
    main()
