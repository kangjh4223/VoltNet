"""4단계 (자취방, config-v5) 채점. 규칙은 3단계와 같고 다른 점만 바꾼다.
python analyze4.py results4_normal.jsonl results4_cong.jsonl [results4_isp_wifi.jsonl results4_isp_wired.jsonl] → summary4.json
- DB 는 exp4.db. 재현 기준(normal 5회 Speedtest 중앙값의 절반 이하 다운로드 또는 2배 이상 지연)은 congestion·isp 모두에 적용 (PROTOCOL 4단계).
- isp 는 결과 파일 이름으로 isp_wifi / isp_wired 를 나눠 센다 (정답은 둘 다 '회선(통신사) 문제').
"""
import json, os, sqlite3, statistics as st, sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analyze2 as B
from analyze import NOCAUSE, ours, wilson, speedtest_cls, pathping_cls, EXPECTED  # noqa

HERE = os.path.dirname(os.path.abspath(__file__))
DB4 = os.path.join(HERE, "exp4.db")
EXPECTED.update(isp="회선(통신사) 문제", isp_wifi="회선(통신사) 문제", isp_wired="회선(통신사) 문제")


def group(path, cond):
    n = os.path.basename(path)
    return "isp_wired" if "isp_wired" in n else "isp_wifi" if "isp_wifi" in n else cond


def main():
    db = sqlite3.connect(DB4)
    recs = []
    for f in sys.argv[1:]:
        for l in open(f, encoding="utf-8"):
            if l.strip():
                r = json.loads(l)
                r["_g"] = group(f, r["cond"])
                recs.append(r)
    nums = [B.st_numbers(r.get("others", {}).get("speedtest")) for r in recs if r["cond"] == "normal"]
    nums = [x for x in nums if x[0] is not None]
    normal_dl = st.median(x[0] for x in nums) if nums else None
    normal_ping = st.median(x[1] for x in nums) if nums else None
    per = defaultdict(lambda: defaultdict(list))
    excluded, trials = defaultdict(list), []
    for rec in recs:
        c = rec["_g"]
        top, k, n = ours(rec, db)
        bg = rec.get("_bg_med")
        o = rec.get("others", {})
        dl, ping = B.st_numbers(o.get("speedtest"))
        why = None
        if rec.get("ssid") != "자취방":
            why = "통제 실패(다른 SSID)"
        elif bg is not None and bg >= 3.0:
            why = "통제 실패(노트북 트래픽)"
        elif c != "normal":
            if normal_dl is None:
                why = "재현 판단 불가(normal 기준 없음)"
            elif not (dl is not None and (dl <= normal_dl / 2 or ping >= normal_ping * 2)):
                why = "재현 실패"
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
    json.dump(summary, open(os.path.join(HERE, "summary4.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("normal Speedtest 중앙값", summary["normal_speedtest_median"])
    for t in trials:
        print(t)
    print("제외", dict(excluded))
    for tl in B.TOOLS:
        for c, s in summary["tools"].get(tl, {}).items():
            print(f"{tl:10s} {c:9s} {s['correct']}/{s['n']}  CI {s['ci'][0]*100:.0f}~{s['ci'][1]*100:.0f}  {s['labels']}")


if __name__ == "__main__":
    main()
