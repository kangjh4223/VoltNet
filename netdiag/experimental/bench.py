"""짧은 측정 vs 긴 측정 비교 (wifi-bench). 순수 함수.

긴 측정 원시값(probe_live.measure_long)의 앞부분만 잘라서 짧은 측정을 흉내 낸다. 같은 연결의 같은 시간대라
'측정 길이' 차이만 본다. 기준(정답 대신)은 그 연결의 긴 측정 전체.
"""
import statistics

from netdiag.experimental.probe import download_mixed, postscore, summarize, without_download

METRICS = [("dl_mbps", "다운로드", "Mbps"), ("ext_p50", "외부 응답", "ms"), ("gw_p90", "공유기 p90", "ms"),
           ("ext_bloat_ms", "사용 중 지연", "ms"), ("dns_ms", "DNS", "ms")]


def _cut(samples, a, b):
    return [(t, r) for t, r in samples if a <= t < b]


def slice_raw(raw, idle_sec=None, dl_sec=None):
    """긴 측정에서 처음 idle_sec 초(평소)와 다운로드 처음 dl_sec 초만 남긴 raw (summarize 입력).
    None 이면 전체."""
    inf = float("inf")
    t0 = raw["t0"]
    i_end = t0 + idle_sec if idle_sec else inf
    out = {"internet": raw.get("internet"), "wifi": raw.get("wifi", {}), "connect_sec": raw.get("connect_sec"),
           "gw_idle": _cut(raw["gw_idle"], t0, i_end), "ext_idle": _cut(raw["ext_idle"], t0, i_end),
           "dns": [ms for t, ms in raw["dns"] if t < i_end], "tcp": [ms for t, ms in raw["tcp"] if t < i_end],
           "dl_mbps": None, "gw_load": [], "ext_load": []}
    series = raw.get("dl_series") or []
    lim = dl_sec or inf
    pts = [(e, b) for e, b in series if e <= lim + 0.05]
    if pts and pts[-1][0] > 0:
        out["dl_mbps"] = pts[-1][1] * 8 / pts[-1][0] / 1e6
    if raw.get("t_load"):
        l_end = (raw["t_first"] + lim) if raw.get("t_first") else inf
        out["gw_load"] = _cut(raw["gw_load"], raw["t_load"], l_end)
        out["ext_load"] = _cut(raw["ext_load"], raw["t_load"], l_end)
    return out


def score_cut(raw, cfg, idle_sec=None, dl_sec=None):
    m = summarize(slice_raw(raw, idle_sec, dl_sec))
    s, _ = postscore(m, cfg)
    return s, m


def _mean(v):
    return statistics.fmean(v) if v else None


def analyze(records, cfg, cuts):
    """records: [{round, ssid, raw}] (인터넷 되는 것만 의미 있음). cuts: [(idle, dl)].
    반환: {long: [{round, ssid, score}], cuts: [{idle, dl, score_err_mean, score_err_max, metric_err{},
    rank_agree, rank_total, flips[]}], noise: {ssid: {n, min, max}}}"""
    note = None
    full = [summarize(slice_raw(rec["raw"])) for rec in records if rec["raw"].get("internet")]
    if download_mixed(full):
        cfg, note = without_download(cfg), "다운로드를 못 잰 측정이 섞여서 모든 점수를 다운로드 빼고 계산했어요"
    rows = []
    for rec in records:
        if not rec["raw"].get("internet"):
            continue
        ls, lm = score_cut(rec["raw"], cfg)
        shorts = [score_cut(rec["raw"], cfg, i, d) for i, d in cuts]
        rows.append({"round": rec["round"], "ssid": rec["ssid"], "long": (ls, lm), "short": shorts})

    out_cuts = []
    for k, (i, d) in enumerate(cuts):
        errs = [abs(r["short"][k][0] - r["long"][0]) for r in rows
                if r["short"][k][0] is not None and r["long"][0] is not None]
        merr = {}
        for key, _, _ in METRICS:
            e = [abs(r["short"][k][1][key] - r["long"][1][key]) for r in rows
                 if r["short"][k][1].get(key) is not None and r["long"][1].get(key) is not None]
            rel = [abs(r["short"][k][1][key] - r["long"][1][key]) / abs(r["long"][1][key]) for r in rows
                   if r["short"][k][1].get(key) is not None and r["long"][1].get(key)]
            merr[key] = {"abs": statistics.median(e) if e else None,
                         "rel_pct": 100 * statistics.median(rel) if rel else None}
        agree = total = 0
        flips = []
        for rnd in sorted({r["round"] for r in rows}):
            g = [r for r in rows if r["round"] == rnd and r["long"][0] is not None
                 and r["short"][k][0] is not None]
            if len(g) < 2:
                continue
            total += 1
            bl = max(g, key=lambda r: r["long"][0])
            bs = max(g, key=lambda r: r["short"][k][0])
            if bl is bs:
                agree += 1
            else:
                gap = bl["long"][0] - bs["long"][0]
                flips.append({"round": rnd, "long_best": bl["ssid"], "short_best": bs["ssid"],
                              "long_gap": round(gap, 1)})
        out_cuts.append({"idle": i, "dl": d, "score_err_mean": _mean(errs), "score_err_max": max(errs) if errs else None,
                         "metric_err": merr, "rank_agree": agree, "rank_total": total, "flips": flips})

    noise = {}
    for r in rows:
        if r["long"][0] is not None:
            noise.setdefault(r["ssid"], []).append(r["long"][0])
    return {"note": note,
            "long": [{"round": r["round"], "ssid": r["ssid"], "score": r["long"][0],
                      "shorts": [s for s, _ in r["short"]]} for r in rows],
            "cuts": out_cuts,
            "noise": {k: {"n": len(v), "min": min(v), "max": max(v)} for k, v in noise.items()}}


def format_report(res, cuts, long_idle, long_dl):
    def f(v, nd=1):
        return "-" if v is None else f"{v:.{nd}f}"

    lines = [f"기준: 긴 측정 {long_idle}+{long_dl}초 (같은 연결의 앞부분을 잘라 짧은 측정과 비교)"]
    if res.get("note"):
        lines.append(f"※ {res['note']}")
    lines += ["",
             "라운드별 점수 (긴 측정 | " + " · ".join(f"{i}+{d}초" for i, d in cuts) + ")"]
    for r in res["long"]:
        lines.append(f"  {r['round']}회 {r['ssid']:<24} {f(r['score']):>6} | "
                     + " · ".join(f"{f(s):>5}" for s in r["shorts"]))
    lines += ["", "측정 길이별 (긴 측정과의 차이)",
              "  길이      점수차 평균  최대   1등 일치  " + "  ".join(n for _, n, _ in METRICS) + " (중앙값 상대오차)"]
    for c in res["cuts"]:
        rk = f"{c['rank_agree']}/{c['rank_total']}" if c["rank_total"] else "-"
        lines.append(f"  {c['idle']:>2}+{c['dl']:<2}초  {f(c['score_err_mean']):>10} {f(c['score_err_max']):>6} "
                     f"{rk:>8}   " + "  ".join(f"{f(c['metric_err'][k]['rel_pct'], 0) + '%':>{len(n)}}"
                                               for k, n, _ in METRICS))
        for fl in c["flips"]:
            lines.append(f"      {fl['round']}회 뒤집힘: 짧게는 {fl['short_best']}, 길게는 {fl['long_best']} "
                         f"(긴 측정 점수차 {fl['long_gap']})")
    lines += ["", "긴 측정 점수의 라운드 간 범위 (평소 변동)"]
    for k, v in res["noise"].items():
        lines.append(f"  {k:<24} {v['n']}회 {f(v['min'])} ~ {f(v['max'])} (폭 {f(v['max'] - v['min'])})")
    return "\n".join(lines)
