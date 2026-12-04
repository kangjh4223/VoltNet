"""5단계 (자취방, WAN 10M 재측정 + 겹친 원인) 채점. PROTOCOL '5단계' 그대로 (측정 전에 작성, 11-27).
python analyze5.py results5_isp_wired.jsonl results5_own_isp.jsonl results5_isp_wifi.jsonl results5_weak_cong.jsonl → summary5.json
  [--db exp5.db] [--out summary5.json]   (--db·--out 은 시험용. 본 채점은 기본값)
- isp 는 결과 파일 이름으로 isp_wifi / isp_wired 를 나눈다 (실행기 상황 이름은 둘 다 'isp').
- 재현 확인 (판정은 안 보고 측정값만):
    모든 상황: SSID 자취방
    isp_wired·isp_wifi·own_isp: Speedtest 지연 ≥ 8.75 ms (4단계 normal 중앙값 4.37 의 2배). 숫자가 없으면 재현 실패
    배경 트래픽(평가 구간 bg_mbps 중앙값): own_isp ≥ 3, 나머지 < 3
    weak_cong: 실행기 wifi_samples 신호 % 의 평가 구간 중앙값 ≤ 70
- 채점: 판정이 정답 집합(겹친 상황은 두 원인 중 하나)에 들면 맞음. 다른 도구도 같은 정답 집합.
- 끝에 llm_eval 의 --exclude 에 넣을 세션 번호(재현 실패·통제 실패)를 출력한다.
"""
import argparse, json, os, sqlite3, statistics as st, sys
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import analyze2 as B
from analyze import NOCAUSE, SETTLE, ours, wilson, speedtest_cls, pathping_cls, EXPECTED  # noqa

ISP, OWN, WEAK, CONG = "회선(통신사) 문제", "내 트래픽 포화", "신호 약함", "Wi-Fi 혼잡·간섭"
ACCEPT = {"isp_wired": {ISP}, "isp_wifi": {ISP}, "own_isp": {OWN, ISP}, "weak_cong": {WEAK, CONG}}
EXPECTED.update(isp=ISP, isp_wifi=ISP, isp_wired=ISP, own_isp=OWN, weak_cong=WEAK)
PING_MIN = 8.75
SIGNAL_MAX = 70


def group(path, cond):
    n = os.path.basename(path)
    return "isp_wired" if "isp_wired" in n else "isp_wifi" if "isp_wifi" in n else cond


def signal_median(rec, db):
    """평가 구간(정답 구간, 앞 SETTLE 초 빼고) 안 wifi_samples 의 신호 % 중앙값."""
    sid = rec.get("session_id")
    gt = sid and db.execute("SELECT start_ts, end_ts FROM ground_truth WHERE session_id=? ORDER BY id DESC LIMIT 1",
                            (sid,)).fetchone()
    if not gt:
        return None
    s, e = gt
    unit = 1000 if s > 1e11 else 1
    s, e = s / unit + SETTLE, e / unit
    vals = []
    for row in rec.get("wifi_samples") or []:
        sig = str(row.get("Signal", "")).rstrip("%").strip()
        if s <= row["ts"] <= e and sig.isdigit():
            vals.append(int(sig))
    return st.median(vals) if vals else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--db", default=os.path.join(HERE, "exp5.db"))
    ap.add_argument("--out", default=os.path.join(HERE, "summary5.json"))
    a = ap.parse_args()
    db = sqlite3.connect(a.db)
    recs = []
    for f in a.files:
        for l in open(f, encoding="utf-8"):
            if l.strip():
                r = json.loads(l)
                r["_g"] = group(f, r["cond"])
                recs.append(r)
    per = defaultdict(lambda: defaultdict(list))
    excluded, trials, excl_sessions = defaultdict(list), [], []
    for rec in recs:
        c = rec["_g"]
        ok = ACCEPT[c]
        top, k, n = ours(rec, db)
        bg = rec.get("_bg_med")
        sig = signal_median(rec, db)
        o = rec.get("others", {})
        dl, ping = B.st_numbers(o.get("speedtest"))
        why = None
        if "error" in rec:
            why = "실행 오류"
        elif rec.get("ssid") != "자취방":
            why = "통제 실패(다른 SSID)"
        elif bg is None:
            why = "재현 판단 불가(배경 트래픽 없음)"
        elif c == "own_isp" and bg < 3.0:
            why = "재현 실패(노트북 트래픽 < 3)"
        elif c != "own_isp" and bg >= 3.0:
            why = "통제 실패(노트북 트래픽)"
        elif c in ("isp_wired", "isp_wifi", "own_isp") and (ping is None or ping < PING_MIN):
            why = "재현 실패(Speedtest 지연)" if ping is not None else "재현 실패(Speedtest 숫자 없음)"
        elif c == "weak_cong" and (sig is None or sig > SIGNAL_MAX):
            why = "재현 실패(신호)"
        t = {"cond": c, "trial": rec["trial"], "session": rec.get("session_id"), "ours": top, "ours_ok": top in ok,
             "win": [k, n], "bg": bg and round(bg, 2), "signal_med": sig, "st_dl": dl and round(dl, 1),
             "st_ping": ping and round(ping, 1), "excluded": why, "ndf_raw": (o.get("ndf") or {}).get("causes")}
        trials.append(t)
        if why:
            excluded[c].append((why, rec["trial"]))
            if rec.get("session_id"):
                excl_sessions.append(rec["session_id"])
            continue
        per["ours"][c].append(top)
        per["ndf"][c].append(B.ndf_cls(o.get("ndf")))
        for name, f in (("speedtest", speedtest_cls), ("pathping", pathping_cls), ("wireshark", B.wireshark_cls)):
            lab = f(o.get(name, {}))
            if lab == "정상":
                lab = NOCAUSE
            per[name][c].append(lab)
    summary = {"ping_min_ms": PING_MIN, "signal_max_pct": SIGNAL_MAX,
               "accept": {c: sorted(v) for c, v in ACCEPT.items()}, "tools": {}, "excluded": excluded,
               "excluded_sessions": sorted(excl_sessions), "trials": trials}
    for tl in B.TOOLS:
        for c, labs in per[tl].items():
            kk = sum(l in ACCEPT[c] for l in labs)
            nc = sum(l == NOCAUSE for l in labs)
            summary["tools"].setdefault(tl, {})[c] = {"n": len(labs), "correct": kk, "nocause": nc,
                                                      "wrong": len(labs) - kk - nc, "ci": wilson(kk, len(labs)),
                                                      "labels": Counter(labs).most_common()}
    json.dump(summary, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    for t in trials:
        print(t)
    print("제외", dict(excluded))
    for tl in B.TOOLS:
        for c, s in summary["tools"].get(tl, {}).items():
            print(f"{tl:10s} {c:9s} {s['correct']}/{s['n']}  CI {s['ci'][0]*100:.0f}~{s['ci'][1]*100:.0f}  {s['labels']}")
    print("llm_eval --exclude", ",".join(map(str, sorted(excl_sessions))))


if __name__ == "__main__":
    main()
