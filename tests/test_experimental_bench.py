import json

from netdiag.experimental.bench import analyze, slice_raw


def _cfg():
    with open("config/wifi_switch.json", encoding="utf-8") as f:
        return json.load(f)


def _raw(gw_ms, dl_mbps_early, dl_mbps_late, t0=1000.0):
    """30초 평소 + 10초 다운로드. 다운로드는 앞 2초 속도와 이후 속도가 다름."""
    gw = [(t0 + i * 0.05, gw_ms) for i in range(600)]
    ext = [(t0 + i * 0.25, 30.0) for i in range(120)]
    dns = [(t0 + i, 10.0) for i in range(30)]
    tl, tf = t0 + 30, t0 + 30.2
    series, got = [], 0
    for k in range(1, 101):
        e = k * 0.1
        got += (dl_mbps_early if e <= 2 else dl_mbps_late) * 1e6 / 8 * 0.1
        series.append((round(e, 3), got))
    load = [(tl + i * 0.05, gw_ms + (5 if i < 40 else 50)) for i in range(205)]
    return {"internet": True, "t0": t0, "t_load": tl, "t_first": tf, "dl_series": series,
            "gw_idle": gw, "ext_idle": ext, "dns": dns, "tcp": dns, "gw_load": load,
            "ext_load": [(tl + i * 0.25, 40.0) for i in range(41)], "wifi": {}}


def test_slice_raw_keeps_prefix_only():
    raw = _raw(3.0, 100, 200)
    s = slice_raw(raw, 3, 2)
    assert len(s["gw_idle"]) == 60 and len(s["dns"]) == 3
    assert abs(s["dl_mbps"] - 100) < 1
    assert all(t < raw["t_first"] + 2 for t, _ in s["gw_load"])
    full = slice_raw(raw)
    assert len(full["gw_idle"]) == 600 and full["dl_mbps"] > 150


def test_analyze_detects_rank_flip_from_short_download():
    # A: 처음 2초만 빠르고 이후 느림 / B: 처음 느리고 이후 빠름 → 짧게는 A, 길게는 B
    recs = [{"round": 1, "ssid": "A", "raw": _raw(3.0, 300, 20)},
            {"round": 1, "ssid": "B", "raw": _raw(3.0, 20, 300)}]
    res = analyze(recs, _cfg(), [(3, 2), (20, 10)])
    short, longish = res["cuts"]
    assert short["rank_total"] == 1 and short["rank_agree"] == 0
    assert short["flips"][0]["long_best"] == "B" and short["flips"][0]["short_best"] == "A"
    assert longish["rank_agree"] == 1
    assert short["metric_err"]["dl_mbps"]["rel_pct"] > 50
