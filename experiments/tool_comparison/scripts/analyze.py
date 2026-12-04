"""results.jsonl + exp.db → 도구별·상황별 정확도 (PROTOCOL.md 의 채점 규칙). summary.json, table.md 출력."""
import json, math, os, re, sqlite3, sys
from collections import Counter, defaultdict

HERE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
RES = sys.argv[1:] or [os.path.join(HERE, "results.jsonl")]
DB = os.path.join(HERE, "exp.db")
EXPECTED = {"normal": "정상", "dns": "DNS 문제", "disconnect": "공유기 연결 끊김", "own_traffic": "내 트래픽 포화"}
DNS_WORDS = ["dns", "호스트를 찾을 수 없", "host not found", "could not be found", "name resolution"]
NOCAUSE = "원인 제시 없음"
TOOLS = ["ours", "ndf", "speedtest", "pathping"]
SETTLE = 75
BG_LIMIT = 3.0

CONN_WORDS = ["네트워크 연결 문제가 발생", "network connectivity problem", "wi-fi", "무선", "어댑터", "게이트웨이", "연결되어 있지", "wireless", "adapter", "gateway", "not connected"]


def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    r = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return ((c - r) / d, (c + r) / d)


def ours(rec, db):
    sid = rec.get("session_id")
    if sid is None:
        return "실행 실패", 0, 0
    gt = db.execute("SELECT start_ts, end_ts FROM ground_truth WHERE session_id=? ORDER BY id DESC LIMIT 1",
                    (sid,)).fetchone()
    if not gt:
        return "실행 실패", 0, 0
    s, e = gt
    unit = 1000 if s > 1e11 else 1
    rows = db.execute("SELECT verdict, stats_json FROM window_results WHERE session_id=? AND ts>=? AND ts<=?",
                      (sid, s + SETTLE * unit, e)).fetchall()
    vs = [r[0] for r in rows]
    bgs = sorted(json.loads(r[1]).get("bg_mbps") or 0 for r in rows)
    rec["_bg_med"] = bgs[len(bgs) // 2] if bgs else None
    if not vs:
        return "판정 없음", 0, 0
    top = Counter(vs).most_common(1)[0][0]
    exp = EXPECTED[rec["cond"]]
    return top, sum(v == exp for v in vs), len(vs)


def ndf_cls(r):
    if not r or "error" in r or r.get("hr") != "0x00000000":
        return "실행 실패"
    causes = r.get("causes") or []
    if not causes:
        return "정상"
    t = " ".join(causes).lower()
    if any(w in t for w in DNS_WORDS):
        return "DNS 문제"
    if any(w in t for w in CONN_WORDS):
        return "공유기 연결 끊김"
    return "기타: " + causes[0][:60]


def speedtest_cls(r):
    out = r.get("out", "")
    for line in out.splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("type") == "result":
            return "정상"
    if re.search(r"resolve|dns", out, re.I):
        return "DNS 문제"
    return NOCAUSE


def pathping_cls(r):
    out = r.get("out", "")
    if re.search(r"확인할 수 없|unable to resolve", out, re.I):
        return "DNS 문제"
    if r.get("rc") == 0 and re.search(r"\d+\s+\d+ms", out):
        return "정상"
    return NOCAUSE


def main():
    db = sqlite3.connect(DB)
    recs = [json.loads(l) for f in RES for l in open(f, encoding="utf-8") if l.strip()]
    per = defaultdict(lambda: defaultdict(list))   # tool -> cond -> [label]
    win = defaultdict(lambda: [0, 0])
    raw_ndf = Counter()
    excluded = defaultdict(list)
    summary_trials = []
    for rec in recs:
        c = rec["cond"]
        o = rec.get("others", {})
        top, k, n = ours(rec, db)
        bg = rec.get("_bg_med")
        # 통제 확인 (판정은 안 보고 측정값만): 배경 트래픽 3Mbps 가 기준 (원 프로젝트 bg_mbps.bad)
        if c == "own_traffic" and (bg is None or bg < BG_LIMIT):
            excluded[c].append(("재현 실패", rec["trial"], bg)); continue
        if c != "own_traffic" and bg is not None and bg >= BG_LIMIT:
            excluded[c].append(("통제 실패", rec["trial"], bg)); continue
        per["ours"][c].append(top)
        summary_trials.append({"cond": c, "trial": rec["trial"], "bg": bg, "ours": top, "ours_win": [k, n]})
        win[c][0] += k; win[c][1] += n
        per["ndf"][c].append(ndf_cls(o.get("ndf")))
        for t, f in (("speedtest", speedtest_cls), ("pathping", pathping_cls)):
            lab = f(o.get(t, {}))
            if lab == "정상" and c != "normal":   # 숫자만 보여 주고 끝남 = 원인 제시 없음
                lab = NOCAUSE
            per[t][c].append(lab)
        for cs in (o.get("ndf") or {}).get("causes") or []:
            raw_ndf[(c, cs)] += 1
    summary = {"n_trials": len(recs), "tools": {}, "ours_windows": {}, "ndf_raw": [], "breakdown": {}}
    for t in TOOLS:
        summary["tools"][t] = {}
        for c, exp in EXPECTED.items():
            labs = per[t][c]
            k = sum(l == exp for l in labs)
            nc = sum(l == NOCAUSE for l in labs)
            lo, hi = wilson(k, len(labs))
            summary["tools"][t][c] = {"n": len(labs), "correct": k, "nocause": nc, "wrong": len(labs) - k - nc,
                                      "acc": k / len(labs) if labs else None, "ci": [lo, hi]}
            summary["breakdown"].setdefault(t, {})[c] = Counter(labs).most_common()
    for c, (k, n) in win.items():
        summary["ours_windows"][c] = {"correct": k, "n": n}
    summary["ndf_raw"] = [[c, s, n] for (c, s), n in raw_ndf.most_common()]
    summary["excluded"] = excluded
    summary["trials"] = summary_trials
    print("제외", dict(excluded))
    json.dump(summary, open(os.path.join(HERE, "summary.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    names = {"ours": "우리 프로그램", "ndf": "Windows 네트워크 진단", "speedtest": "Speedtest", "pathping": "pathping"}
    lines = ["| 도구 | " + " | ".join(f"{c} ({e})" for c, e in EXPECTED.items()) + " |", "|---|" + "---:|" * len(EXPECTED)]
    for t in TOOLS:
        cells = []
        for c in EXPECTED:
            s = summary["tools"][t][c]
            cells.append(f"{s['correct']}/{s['n']} ({s['acc']*100:.0f}%, CI {s['ci'][0]*100:.0f}~{s['ci'][1]*100:.0f})"
                         if s["n"] else "-")
        lines.append(f"| {names[t]} | " + " | ".join(cells) + " |")
    open(os.path.join(HERE, "table.md"), "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print("\n".join(lines))
    for t in TOOLS:
        print(t, dict(summary["breakdown"][t]))
    print("ours windows", dict(summary["ours_windows"]))
    for row in summary["ndf_raw"]:
        print("NDF", row)


if __name__ == "__main__":
    main()
