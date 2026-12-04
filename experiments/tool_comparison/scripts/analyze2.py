"""2단계 채점 (PROTOCOL.md 2단계 규칙). python analyze2.py results_weak.jsonl [results_isp.jsonl ...] → summary2.json"""
import json, os, re, sqlite3, statistics as st, sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from analyze import DB, NOCAUSE, ours, wilson, speedtest_cls, pathping_cls, DNS_WORDS, CONN_WORDS, EXPECTED  # noqa

EXPECTED.update(weak="신호 약함", isp="회선(통신사) 문제", congestion="Wi-Fi 혼잡·간섭")
SIGNAL_WORDS = ["신호", "signal"]
SETTLE = 75
NORMAL_DL, NORMAL_PING = 446.0, 7.7      # 1단계 정상 Speedtest 중앙값
TOOLS = ["ours", "ndf", "speedtest", "pathping", "wireshark"]


def ndf_cls(r):
    if not r or "error" in r or r.get("hr") != "0x00000000":
        return "실행 실패"
    causes = r.get("causes") or []
    if not causes:
        return "정상"
    t = " ".join(causes).lower()
    if any(w in t for w in SIGNAL_WORDS):
        return "신호 약함"
    if any(w in t for w in DNS_WORDS):
        return "DNS 문제"
    if any(w in t for w in CONN_WORDS):
        return "공유기 연결 끊김"
    return "기타: " + causes[0][:60]


def wireshark_cls(r):
    for line in r.get("out", "").splitlines():
        if re.search(r"\sDNS\s", line) and re.search(r"no such name|no response|error|refused", line, re.I):
            return "DNS 문제"
    return NOCAUSE


def st_numbers(r):
    for line in (r or {}).get("out", "").splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("type") == "result":
            return d["download"]["bandwidth"] * 8 / 1e6, d["ping"]["latency"]
    return None, None


def pct(v):
    m = re.search(r"\((\d+)\s*%\)", str(v)) or re.search(r"(\d+)\s*%", str(v))
    return int(m.group(1)) if m else None


def main():
    db = sqlite3.connect(DB)
    recs = [json.loads(l) for f in sys.argv[1:] for l in open(f, encoding="utf-8") if l.strip()]
    per = defaultdict(lambda: defaultdict(list))
    excluded, trials = defaultdict(list), []
    for rec in recs:
        c = rec["cond"]
        top, k, n = ours(rec, db)
        bg = rec.get("_bg_med")
        o = rec.get("others", {})
        lab0 = rec["label_ts"]
        smp = [s for s in rec.get("wifi_samples", []) if lab0 + SETTLE <= s["ts"] <= lab0 + 180]
        sig = [pct(s.get("Signal")) for s in smp if s.get("Signal")]
        util = [pct(s.get("chan_util")) for s in smp if s.get("chan_util")]
        sig_med = st.median(sig) if sig else None
        util_med = st.median(util) if util else None
        bands = Counter(s.get("Band") for s in smp)
        dl, ping = st_numbers(o.get("speedtest"))
        why = None
        if bg is not None and bg >= 3.0:
            why = "통제 실패(노트북 트래픽)"
        elif c == "weak" and (sig_med is None or sig_med > 70):
            why = "재현 실패(신호)"
        elif c in ("isp", "congestion"):
            if not (dl is not None and (dl <= NORMAL_DL / 2 or ping >= NORMAL_PING * 2)):
                why = "재현 실패(회선이 안 참)"
        t = {"cond": c, "trial": rec["trial"], "ours": top, "win": [k, n], "bg": bg, "sig_med": sig_med,
             "util_med": util_med, "bands": dict(bands), "st_dl": dl and round(dl), "st_ping": ping,
             "excluded": why, "ndf_raw": (o.get("ndf") or {}).get("causes")}
        trials.append(t)
        if why:
            excluded[c].append((why, rec["trial"]))
            continue
        per["ours"][c].append(top)
        per["ndf"][c].append(ndf_cls(o.get("ndf")))
        for name, f in (("speedtest", speedtest_cls), ("pathping", pathping_cls), ("wireshark", wireshark_cls)):
            lab = f(o.get(name, {}))
            per[name][c].append(NOCAUSE if lab == "정상" else lab)
    summary = {"tools": {}, "excluded": excluded, "trials": trials}
    for tl in TOOLS:
        for c, labs in per[tl].items():
            exp = EXPECTED[c]
            kk = sum(l == exp for l in labs)
            nc = sum(l == NOCAUSE for l in labs)
            summary["tools"].setdefault(tl, {})[c] = {"n": len(labs), "correct": kk, "nocause": nc,
                                                      "wrong": len(labs) - kk - nc, "ci": wilson(kk, len(labs)),
                                                      "labels": Counter(labs).most_common()}
    json.dump(summary, open(os.path.join(os.path.dirname(DB), "summary2.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    for t in trials:
        print(t)
    print("제외", dict(excluded))
    for tl in TOOLS:
        for c, s in summary["tools"].get(tl, {}).items():
            print(f"{tl:10s} {c:10s} {s['correct']}/{s['n']}  CI {s['ci'][0]*100:.0f}~{s['ci'][1]*100:.0f}  {s['labels']}")


if __name__ == "__main__":
    main()
