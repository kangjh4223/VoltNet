"""야간 정상 장시간 측정 채점 (PROTOCOL '야간 정상 장시간 측정'). python analyze_overnight.py [세션번호=158]
→ summary_overnight.json. 평가 창: 정답 구간 안, 판정 중(첫 60초) 제외, bg_mbps ≥ 3 은 통제 실패로 빼고 셈."""
import datetime, json, os, sqlite3, statistics as st, sys
from collections import Counter, defaultdict

HERE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
DB = os.path.join(HERE, "exp.db")
NORMAL = "정상"


def hh(ts):
    return datetime.datetime.fromtimestamp(ts / 1000).strftime("%H")


def hms(ts):
    return datetime.datetime.fromtimestamp(ts / 1000).strftime("%H:%M:%S")


def med(xs):
    xs = [x for x in xs if x is not None]
    return round(st.median(xs), 1) if xs else None


def main():
    sid = int(sys.argv[1]) if len(sys.argv) > 1 else 158
    db = sqlite3.connect(DB)
    gs, ge = db.execute("select start_ts,end_ts from ground_truth where session_id=?", (sid,)).fetchone()
    start, conf = db.execute("select started_at,config_json from sessions where id=?", (sid,)).fetchone()
    warm = json.loads(conf).get("warmup_sec", 60) * 1000
    rows = db.execute("select ts,stats_json,status_json,raw_verdict,verdict from window_results "
                      "where session_id=? order by ts", (sid,)).fetchall()
    n = excl = 0
    conf_c, raw_c, cause = Counter(), Counter(), Counter()
    hour = defaultdict(lambda: {"n": 0, "confirmed_alarm": 0, "raw_alarm": 0, "gw": [], "ext": [], "dns": []})
    gw_all, runs, cur = [], [], None
    for ts, sj, stj, rv, v in rows:
        if ts < gs or ts > ge or ts < start + warm:
            continue
        s, S = json.loads(sj), json.loads(stj)
        if (s.get("bg_mbps") or 0) >= 3:
            excl += 1
            continue
        n += 1
        conf_c[v] += 1
        raw_c[rv] += 1
        h = hour[hh(ts)]
        h["n"] += 1
        h["confirmed_alarm"] += v != NORMAL
        h["raw_alarm"] += rv != NORMAL
        h["gw"].append(s.get("gw_rtt_p90")); h["ext"].append(s.get("ext_rtt_p90")); h["dns"].append(s.get("dns_med"))
        gw_all.append(s.get("gw_rtt_p90"))
        if rv != NORMAL:
            cause[f"{rv} <- {'+'.join(k for k, x in S.items() if x['level'] != 'ok') or '-'}"] += 1
        if cur and cur[0] == v:
            cur[2] = ts
        else:
            if cur:
                runs.append(cur)
            cur = [v, ts, ts]
    runs.append(cur)
    alarms = [{"verdict": v, "start": hms(a), "sec": round((b - a) / 1000 + 5)} for v, a, b in runs if v != NORMAL]
    by_v = defaultdict(list)
    for a in alarms:
        by_v[a["verdict"]].append(a["sec"])
    q = sorted(x for x in gw_all if x is not None)
    base = dict((m, (md, p90)) for m, md, p90 in db.execute(
        "select metric,median,p90 from baseline_stats where baseline_id=(select baseline_id from sessions where id=?)", (sid,)))
    out = {
        "session": sid, "eval_windows": n, "excluded_bg_ge_3mbps": excl,
        "false_alarm_rate_confirmed": round(1 - conf_c[NORMAL] / n, 4),
        "false_alarm_rate_raw": round(1 - raw_c[NORMAL] / n, 4),
        "confirmed": dict(conf_c), "raw": dict(raw_c),
        "alarm_count": len(alarms),
        "alarms_by_verdict": {v: {"count": len(d), "median_sec": st.median(d), "max_sec": max(d)} for v, d in by_v.items()},
        "long_alarms_ge_120s": [a for a in alarms if a["sec"] >= 120],
        "raw_alarm_causes": dict(cause.most_common()),
        "by_hour": {k: {"n": h["n"], "confirmed_alarm": h["confirmed_alarm"], "raw_alarm": h["raw_alarm"],
                        "gw_rtt_p90_med": med(h["gw"]), "ext_rtt_p90_med": med(h["ext"]), "dns_med": med(h["dns"])}
                    for k, h in sorted(hour.items())},
        "gw_rtt_p90_pct": {p: q[int(len(q) * p / 100)] for p in (10, 25, 50, 75, 90, 95, 99)},
        "baseline_median_p90": {k: [round(x, 1) if x is not None else None for x in v] for k, v in base.items()},
        "alarms": alarms,
    }
    json.dump(out, open(os.path.join(HERE, "summary_overnight.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"평가 창 {n} (bg 제외 {excl}) 확정 오경보율 {out['false_alarm_rate_confirmed']:.1%} "
          f"원판정 {out['false_alarm_rate_raw']:.1%} 경보 {len(alarms)}회")


if __name__ == "__main__":
    main()
