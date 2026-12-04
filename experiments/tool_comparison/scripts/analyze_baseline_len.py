"""탐색 분석 (사후, v4 는 바꾸지 않음): 야간 세션의 같은 창들을 '기준점만 바꿔서' v4 판정·히스테리시스로 다시 돌려
기준점 길이·시간대에 따라 정상 상태 오경보율이 어떻게 달라지는지 본다.
python analyze_baseline_len.py [세션=158] → summary_baseline_len.json
- 기준점 후보는 이 밤의 창(bg ≤ 3 Mbps)으로 만든다 (compute_baseline 과 같은 summarize_windows).
- 평가 창: 정답 구간 안, 판정 중 제외, bg < 3 Mbps, 그리고 기준점으로 쓴 구간(+앞뒤 60초)은 뺀다.
- 히스테리시스는 세션 전체 창을 순서대로 넣고, 평가 창만 센다 (실제 실행과 같게).
- 한계: 하룻밤·한 장소. 기준점과 평가가 같은 밤이라 실제(다른 날 측정한 기준점)보다 유리할 수 있다."""
import datetime, json, os, sqlite3, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", ".."))
from netdiag.analysis.hysteresis import Hysteresis          # noqa: E402
from netdiag.analysis.rules import diagnose                  # noqa: E402
from netdiag.analysis.stats import summarize_windows         # noqa: E402
from netdiag.analysis.status import evaluate                 # noqa: E402

DB = os.path.join(HERE, "..", "data", "exp.db")
NORMAL, MIN = "정상", 60_000


def main():
    sid = int(sys.argv[1]) if len(sys.argv) > 1 else 158
    db = sqlite3.connect(DB)
    gs, ge = db.execute("select start_ts,end_ts from ground_truth where session_id=?", (sid,)).fetchone()
    start, conf, bid = db.execute("select started_at,config_json,baseline_id from sessions where id=?", (sid,)).fetchone()
    cfg = json.loads(conf)
    rows = [(ts, json.loads(s)) for ts, s in db.execute(
        "select ts,stats_json from window_results where session_id=? order by ts", (sid,))]
    rows = [(ts, s) for ts, s in rows if ts >= start + cfg["warmup_sec"] * 1000]
    day = datetime.datetime.fromtimestamp(rows[0][0] / 1000).date()

    def at(hhmm):
        h, m = map(int, hhmm.split(":"))
        return int(datetime.datetime.combine(day, datetime.time(h, m)).timestamp() * 1000)

    stored = {}
    for m, n, md, p10, p90, mx in db.execute(
            "select metric,n,median,p10,p90,max from baseline_stats where baseline_id=?", (bid,)):
        stored[m] = {"n": n, "median": md, "p10": p10, "p90": p90, "max": mx}

    def spans(*parts):
        return [(at(a), at(a) + mins * MIN) for a, mins in parts]

    cands = [("자취방 (11-23 저녁 10분, 실제 쓴 것)", None, [])]
    for h in range(1, 7):
        cands.append((f"밤 10분 0{h}:10", None, spans((f"0{h}:10", 10))))
    for h in (1, 3, 5):
        cands.append((f"밤 30분 0{h}:10", None, spans((f"0{h}:10", 30))))
    cands.append(("밤 60분 01:10", None, spans(("01:10", 60))))
    cands.append(("밤 120분 01:10", None, spans(("01:10", 120))))
    cands.append(("10분×3 (01:10, 03:40, 06:10)", None, spans(("01:10", 10), ("03:40", 10), ("06:10", 10))))
    cands.append(("10분×6 (매시 :10, 01~06시)", None, spans(*[(f"0{h}:10", 10) for h in range(1, 7)])))

    out = []
    for name, _, sp in cands:
        if sp:
            used = [s for ts, s in rows if any(a <= ts < b for a, b in sp) and (s.get("bg_mbps") or 0) <= cfg["baseline"]["exclude_bg_mbps"]]
            base = summarize_windows(used)
        else:
            used, base = None, stored
        hy = Hysteresis(cfg["hysteresis_n"])
        cnt = {"all": [0, 0], "01-06": [0, 0], "07": [0, 0]}
        alarms, prev = 0, None
        for ts, s in rows:
            st = evaluate(s, base, cfg, {"gw": True, "ext": True})
            v, _, _ = hy.update(diagnose(s, st, cfg, {"gw": True, "ext": True}).label)
            if ts < gs or ts > ge or (s.get("bg_mbps") or 0) >= 3 or any(a - MIN <= ts < b + MIN for a, b in sp):
                continue
            h = datetime.datetime.fromtimestamp(ts / 1000).hour
            for k in ("all", "07" if h >= 7 else "01-06"):
                cnt[k][0] += 1
                cnt[k][1] += v not in (NORMAL, None)
            if v not in (NORMAL, None) and prev in (NORMAL, None):
                alarms += 1
            prev = v
        hours = cnt["all"][0] * 5 / 3600
        g = base.get("gw_rtt_p90", {})
        r = {"baseline": name, "windows_in_baseline": len(used) if used is not None else stored.get("gw_rtt_p90", {}).get("n"),
             "gw_rtt_p90_base_median": round(g.get("median"), 1), "gw_rtt_p90_base_p90": round(g.get("p90"), 1),
             "gw_bad_threshold_ms": round(max(g["p90"] * 2, g["p90"] + 10), 1),
             "eval_windows": cnt["all"][0],
             **{f"fa_{k}": round(c[1] / c[0], 4) if c[0] else None for k, c in cnt.items()},
             "alarms": alarms, "alarms_per_hour": round(alarms / hours, 1)}
        out.append(r)
        print(f"{name:34s} gw p90 기준 {r['gw_rtt_p90_base_p90']:5.1f} 문턱 {r['gw_bad_threshold_ms']:5.1f} | "
              f"오경보 전체 {r['fa_all']:.1%} 01~06시 {r['fa_01-06']:.1%} 07시 {r['fa_07']:.1%} | 경보 {alarms}회 ({r['alarms_per_hour']}/시간)")
    json.dump(out, open(os.path.join(HERE, "..", "data", "summary_baseline_len.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
