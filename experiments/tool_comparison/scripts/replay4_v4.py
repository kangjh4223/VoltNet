"""4단계 보조 분석 (PROTOCOL 4단계 '보조'): 같은 세션·같은 측정값·같은 기준점으로
v5 설정 그대로 / v4 설정(rules.segment_ratio 칸 없음 → 구간 비교 예외 없음)으로 다시 판정해 비교한다.
python replay4_v4.py results4_normal.jsonl results4_cong.jsonl results4_isp_wifi.jsonl results4_isp_wired.jsonl → replay4_v4.json
- 판정 코드는 kwifi-v5(594fbaf). v4 설정은 v5 설정에서 segment_ratio·segment_min_ms 만 뺀 것
  (기준점 30분은 측정 방식이라 같은 기준점을 그대로 씀).
- 세션 판정: 정답 구간 안 창의 히스테리시스 뒤 판정 중 '판정 중'(None) 을 뺀 다수결 (analyze4 의 ours 와 같게, 먼저 저장된 판정과 맞는지 확인).
- 제외 시행은 summary4.json 의 excluded 를 그대로 따름."""
import collections, copy, json, os, sqlite3, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "kwifi-v5"))
from netdiag.analysis.hysteresis import Hysteresis  # noqa: E402
from netdiag.analysis.rules import diagnose          # noqa: E402
from netdiag.analysis.status import evaluate         # noqa: E402

AV = {"gw": True, "ext": True}


def replay(db, sid, cfg, base):
    rows = db.execute("select ts,stats_json,verdict from window_results where session_id=? order by ts", (sid,)).fetchall()
    gs, ge = db.execute("select start_ts,end_ts from ground_truth where session_id=?", (sid,)).fetchone()
    hy = Hysteresis(cfg["hysteresis_n"])
    new, old = [], []
    for ts, sj, stored in rows:
        s = json.loads(sj)
        st = evaluate(s, base, cfg, AV)
        v, _, _ = hy.update(diagnose(s, st, cfg, AV).label)
        if gs <= ts <= ge:
            new.append(v)
            old.append(stored)
    return new, old


def top(vs):
    c = collections.Counter(v for v in vs if v not in (None, "판정 중"))
    return (c.most_common(1)[0][0] if c else None), dict(c)


def main():
    db = sqlite3.connect(os.path.join(HERE, "exp4.db"))
    summ = json.load(open(os.path.join(HERE, "summary4.json"), encoding="utf-8"))
    excl = {(t["cond"], t["trial"]) for t in summ.get("trials", []) if t.get("excluded")}
    out, score = [], collections.defaultdict(lambda: {"v5": [0, 0], "v4": [0, 0]})
    expect = {"normal": "정상", "congestion": "Wi-Fi 혼잡·간섭", "isp_wifi": "회선(통신사) 문제", "isp_wired": "회선(통신사) 문제"}
    for f in sys.argv[1:]:
        g = "isp_wired" if "isp_wired" in f else "isp_wifi" if "isp_wifi" in f else None
        for l in open(f, encoding="utf-8"):
            if not l.strip():
                continue
            r = json.loads(l)
            c = g or r["cond"]
            sid = r["session_id"]
            conf, bid = db.execute("select config_json,baseline_id from sessions where id=?", (sid,)).fetchone()
            cfg5 = json.loads(conf)
            cfg4 = copy.deepcopy(cfg5)
            for k in ("segment_ratio", "segment_min_ms"):
                cfg4["rules"].pop(k, None)
            base = {m: {"n": n, "median": md, "p10": p10, "p90": p90, "max": mx} for m, n, md, p10, p90, mx in db.execute(
                "select metric,n,median,p10,p90,max from baseline_stats where baseline_id=?", (bid,))}
            n5, old = replay(db, sid, cfg5, base)
            n4, _ = replay(db, sid, cfg4, base)
            t5, t4, to = top(n5)[0], top(n4)[0], top(old)[0]
            same = sum(a == b for a, b in zip(n5, old)) / max(len(old), 1)
            ex = (r["cond"], r["trial"]) in excl or (c, r["trial"]) in excl
            row = {"cond": c, "trial": r["trial"], "session": sid, "stored": to, "v5_replay": t5, "v4_replay": t4,
                   "v5_vs_stored_window_match": round(same, 3), "v4_windows": top(n4)[1], "excluded": ex}
            out.append(row)
            if not ex:
                for k, t in (("v5", t5), ("v4", t4)):
                    score[c][k][0] += t == expect[c]
                    score[c][k][1] += 1
            print(row)
    for c, d in score.items():
        print(f"{c:11s} v5 {d['v5'][0]}/{d['v5'][1]}  v4 {d['v4'][0]}/{d['v4'][1]}")
    json.dump({"trials": out, "score": score}, open(os.path.join(HERE, "replay4_v4.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
