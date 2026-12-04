"""3-B단계 (자취방, 유선으로 회선 채우기) 채점. analyze3.py 와 같은 규칙, 결과만 summary3b.json 으로.
python analyze3b.py results3_normal.jsonl results3b_isp.jsonl → summary3b.json (재현 기준은 3단계 normal 5회의 Speedtest 중앙값)
- normal: 숫자만 보여 주는 도구가 오류 없이 끝나면 '정상' = 정답 (1단계·보충과 같음). Wireshark 는 원인 제시 없음.
- isp 재현 기준: 자취방 normal 5회의 Speedtest 중앙값 (본가 값 아님).
"""
import json, os, sqlite3, statistics as st, sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analyze2 as B
from analyze import DB, NOCAUSE, ours, wilson, speedtest_cls, pathping_cls, EXPECTED  # noqa

EXPECTED.update(isp="회선(통신사) 문제")
HERE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")


def main():
    db = sqlite3.connect(DB)
    recs = [json.loads(l) for f in sys.argv[1:] for l in open(f, encoding="utf-8") if l.strip()]
    nums = [B.st_numbers(r.get("others", {}).get("speedtest")) for r in recs if r["cond"] == "normal"]
    nums = [x for x in nums if x[0] is not None]
    normal_dl = st.median(x[0] for x in nums) if nums else None
    normal_ping = st.median(x[1] for x in nums) if nums else None
    per = defaultdict(lambda: defaultdict(list))
    excluded, trials = defaultdict(list), []
    for rec in recs:
        c = rec["cond"]
        top, k, n = ours(rec, db)
        bg = rec.get("_bg_med")
        o = rec.get("others", {})
        dl, ping = B.st_numbers(o.get("speedtest"))
        why = None
        if rec.get("ssid") != "자취방":
            why = "통제 실패(다른 SSID)"
        elif bg is not None and bg >= 3.0:
            why = "통제 실패(노트북 트래픽)"
        elif c == "isp":
            if normal_dl is None:
                why = "재현 판단 불가(normal 기준 없음)"
            elif not (dl is not None and (dl <= normal_dl / 2 or ping >= normal_ping * 2)):
                why = "재현 실패(회선이 안 참)"
        t = {"cond": c, "trial": rec["trial"], "session": rec.get("session_id"), "ours": top, "win": [k, n],
             "bg": bg and round(bg, 2), "st_dl": dl and round(dl, 1), "st_ping": ping and round(ping, 1),
             "excluded": why, "ndf_raw": (o.get("ndf") or {}).get("causes")}
        trials.append(t)
        if why:
            excluded[c].append((why, rec["trial"]))
            continue
        per["ours"][c].append(top)
        per["ndf"][c].append(B.ndf_cls(o.get("ndf")))
        for name, f in (("speedtest", speedtest_cls), ("pathping", pathping_cls), ("wireshark", B.wireshark_cls)):
            lab = f(o.get(name, {}))
            if lab == "정상" and c != "normal":
                lab = NOCAUSE
            per[name][c].append(lab)
    summary = {"normal_speedtest_median": {"dl_mbps": normal_dl, "ping_ms": normal_ping},
               "tools": {}, "excluded": excluded, "trials": trials}
    for tl in B.TOOLS:
        for c, labs in per[tl].items():
            exp = EXPECTED[c]
            kk = sum(l == exp for l in labs)
            nc = sum(l == NOCAUSE for l in labs)
            summary["tools"].setdefault(tl, {})[c] = {"n": len(labs), "correct": kk, "nocause": nc,
                                                      "wrong": len(labs) - kk - nc, "ci": wilson(kk, len(labs)),
                                                      "labels": Counter(labs).most_common()}
    json.dump(summary, open(os.path.join(HERE, "summary3b.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("normal Speedtest 중앙값", summary["normal_speedtest_median"])
    for t in trials:
        print(t)
    print("제외", dict(excluded))
    for tl in B.TOOLS:
        for c, s in summary["tools"].get(tl, {}).items():
            print(f"{tl:10s} {c:8s} {s['correct']}/{s['n']}  CI {s['ci'][0]*100:.0f}~{s['ci'][1]*100:.0f}  {s['labels']}")


if __name__ == "__main__":
    main()
