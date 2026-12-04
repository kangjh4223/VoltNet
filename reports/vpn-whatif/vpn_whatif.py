"""bench 원본에 VPN 감시 방식을 입혀 본 가정 계산 (2026-12-04).

규칙·코드는 main(wifi-main) 그대로 import 해서 쓴다. 갈아타기·예비는 외장 보고서 5절의 시간 모델을 다시 구현하고
5절 숫자가 다시 나오는지로 검산한 뒤, 같은 라운드에 VPN 감시를 넣는다.
사용: python vpn_whatif.py <wifi-main 경로> <bench 폴더>
"""
import glob
import json
import os
import statistics
import sys

MAIN, BENCH_DIR = sys.argv[1], sys.argv[2]
sys.path.insert(0, MAIN)

from netdiag.config import load_config                       # noqa: E402
from netdiag.analysis.rules import CONGESTION, ISP, NORMAL, WEAK_SIGNAL   # noqa: E402
from netdiag.experimental import bench, cause, dual, vpnwatch  # noqa: E402
from netdiag.experimental.probe import (choose_switch, download_mixed, postscore, summarize,  # noqa: E402
                                        without_download)

MAIN_CFG = load_config(os.path.join(MAIN, "config", "thresholds.json"))

# ---- 시간 값 (5절 그대로) ----
CONFIRM = 75.0          # 문제 시작 → 메인 진단 확정
CONNECT, SHORT = 2.0, 5.0
GAP = 2.4               # 내장 한 번 옮길 때 끊김 (집 34번 평균)
DUAL_CONFIRM, DUAL_VERIFY, DUAL_READY = 10.0, 15.0, 10.0

# ---- VPN 감시 (실기 값, 계산 전에 정함) ----
VPN_SWITCH = 23.0       # 문제 시작 → 넘김. 실기 13·14·18·23·26·28·31초의 중앙값
VPN_VERIFY = 20.0       # 넘긴 뒤 확인 (vpnwatch.DEFAULT verify_sec), unsure 면 40초
VC = vpnwatch.DEFAULT
SERVERS = (("가까운 서버 +5ms (집 서버 실측 비용)", 5.0), ("국내 서버 +25ms (가정)", 25.0),
           ("오사카 서버 +90ms (실측 70~110)", 90.0))


def round_check(raw, verdict):
    """test 브랜치 bench.round_check 그대로 (main 에는 없음)."""
    want = {CONGESTION: CONGESTION, WEAK_SIGNAL: CONGESTION, ISP: ISP, NORMAL: NORMAL}.get(verdict)
    if want is None:
        return None
    t0, t1 = raw.get("t0"), raw.get("t_load")
    if t0 is None or t1 is None:
        return None
    win = t1 - t0 + 0.01
    gw = dual.light_stats(raw.get("gw_idle"), t1, win)
    ext = dual.light_stats(raw.get("ext_idle"), t1, win)
    got, _ = dual.fallback_verdict(gw, ext, None, MAIN_CFG)
    return got == want


def radio(raw):
    from netdiag.experimental.scan import router_key
    w = raw.get("wifi") or {}
    band = str(w.get("band") or "").replace("GHz", "").strip() or None
    return router_key(w.get("bssid")), band


def ext_stats(raw, sec=None):
    """평소 구간 외부 ping 통계 (sec 이면 처음 sec 초만)."""
    t0, t1 = raw["t0"], raw.get("t_load") or (raw["t0"] + 30)
    end = t0 + sec if sec else t1
    s = [(t, r) for t, r in raw.get("ext_idle") or [] if t0 <= t < end]
    return dual.light_stats(s, end, end - t0 + 0.01)


def with_overhead(m, d):
    """VPN 을 켜면 터널 밖으로 나가는 응답 시간에 서버까지 지연 d 가 붙는다고 봄. 공유기·다운로드는 그대로 (가정)."""
    m = dict(m)
    for k in ("ext_p50", "ext_p90", "ext_load_p50", "dns_ms"):
        if m.get(k) is not None:
            m[k] = m[k] + d
    return m


def load_rounds():
    out = []
    for f in sorted(glob.glob(os.path.join(BENCH_DIR, "bench-*.json"))):
        d = json.load(open(f, encoding="utf-8"))
        p = d.get("policy")
        if not p or not d.get("policy_result"):
            continue
        verdict, mode, cur_ssid = p.get("verdict"), p.get("mode"), p.get("orig_ssid")
        cfg0 = d["config"]
        cuts = cfg0["bench"]["cuts"]
        for rnd in sorted({r["round"] for r in d["records"]}):
            recs = [r for r in d["records"] if r["round"] == rnd and (r.get("raw") or {}).get("internet")]
            cfg = cfg0
            if download_mixed([summarize(bench.slice_raw(r["raw"])) for r in recs]):
                cfg = without_download(cfg0)
            got = {}
            for r in recs:
                ls, lm = bench.score_cut(r["raw"], cfg)
                ss, sm = bench.score_cut(r["raw"], cfg, *cuts[0])
                if ls is None:
                    continue
                got[r["ssid"]] = {"ssid": r["ssid"], "long": ls, "short": ss, "m": lm, "raw": r["raw"],
                                  "radio": radio(r["raw"]), "line_same": r.get("line_same")}
            cur = got.get(cur_ssid)
            if cur is None:
                continue
            valid = round_check(cur["raw"], verdict)
            out.append({"file": os.path.basename(f), "round": rnd, "verdict": verdict, "mode": mode, "cfg": cfg,
                        "got": got, "cur": cur, "valid": valid})
    return out


def pick_ours(R):
    got, cur, mode = R["got"], R["cur"], R["mode"]
    if mode == cause.STAY:
        return cur
    cr, cb = cur["radio"]
    res = []
    for g in got.values():
        ex = None
        if g is not cur:
            rk, band = g["radio"]
            ex = cause.exclusion(mode, rk, {band}, cr, cb) or cause.line_exclusion(mode, g["line_same"])
        res.append({"ssid": g["ssid"], "postscore": g["short"], "was_connected": g is cur, "excluded": ex})
    dec = choose_switch(res, R["cfg"]["switch"])
    return got[dec["best"]["ssid"]] if dec.get("switch") and dec.get("best") else cur


def _dual_results(R):
    return [{"ssid": g["ssid"], "postscore": g["short"], "was_connected": g is R["cur"], "radio": g["radio"],
             "line": {"same_as_current": g["line_same"]}} for g in R["got"].values()]


def pick_dual(R, standby=False):
    """예비 후보 (choose_backup) → 원인에 맞고 확실히 나으면 그곳, 아니면 None."""
    cur = R["cur"]
    b = dual.choose_backup(_dual_results(R), cur["radio"], verdict=None if standby else R["verdict"], standby=standby)
    if b is None:
        return None
    g = R["got"][b["ssid"]]
    info = dual.backup_info({"radio": g["radio"], "line": {"same_as_current": g["line_same"]}}, cur["radio"])
    if not dual.backup_fits(R["mode"], info):
        return None
    ok, _ = dual.backup_better(ext_stats(cur["raw"]), ext_stats(g["raw"]))
    return g if ok else None


def vpn_backup(R):
    """VPN 감시의 예비 = 미리 붙여 둔 외장 하나. 실기처럼 다른 회선(핫스팟)이 있으면 그곳, 없으면 같은 공유기 다른 대역 (standby 규칙)."""
    cur = R["cur"]
    others = [g for g in R["got"].values() if g is not cur and g["radio"] != cur["radio"]]
    other_line = [g for g in others if g["line_same"] is False]
    if other_line:
        return max(other_line, key=lambda g: g["short"])
    b = dual.choose_backup(_dual_results(R), cur["radio"], standby=True)
    return R["got"][b["ssid"]] if b else None


# ---- 시간 모델: 구간 [(시작, 끝, 점수)] 을 만들고 창 평균 ----
def avg(segs, a, b):
    tot = 0.0
    for s, e, v in segs:
        lo, hi = max(s, a), min(e, b)
        if hi > lo:
            tot += (hi - lo) * v
    return tot / (b - a)


def segs_switch(R, pick, inner):
    """갈아타기: 확정 뒤 후보 k 개 재기(후보마다 연결+짧은 측정) + 연결. 내장만이면 끊김 (k+1) 번."""
    stay, k = R["cur"]["long"], len(R["got"]) - 1
    T = CONFIRM + k * (CONNECT + SHORT) + CONNECT
    gaps = (k + 1) * GAP if inner else 0.0
    # 끊김은 넘어가기 전 구간에서 0점으로 뺌 (5절과 같이 총량만 의미 있음)
    return [(0, T - gaps, stay), (T - gaps, T, 0.0), (T, 1e9, pick["long"])]


def segs_dual(R, ready):
    stay, k = R["cur"]["long"], len(R["got"]) - 1
    if ready:
        g = pick_dual(R, standby=True)
        if g is not None:
            return [(0, CONFIRM + DUAL_READY, stay), (CONFIRM + DUAL_READY, 1e9, g["long"])], g
        T = CONFIRM + DUAL_READY + DUAL_CONFIRM + k * (CONNECT + SHORT) + CONNECT + DUAL_VERIFY
    else:
        T = CONFIRM + DUAL_CONFIRM + k * (CONNECT + SHORT) + CONNECT + DUAL_VERIFY
    g = pick_dual(R)
    if g is None:
        return [(0, 1e9, stay)], R["cur"]
    return [(0, T, stay), (T, 1e9, g["long"])], g


def vpn_segs(R, d, home_server=False):
    """VPN 감시. 모든 시간에 서버 지연 d 가 붙음. 반환 (구간, 예비, 머묾 여부, 이유)."""
    cfg = R["cfg"]
    cur = R["cur"]
    s_cur = postscore(with_overhead(cur["m"], d), cfg)[0]
    if home_server and R["verdict"] == ISP:
        return [(0, 1e9, s_cur)], None, False, "집 서버: 집 회선 문제는 '서버 쪽'으로 보여 넘기지 않음"
    g = vpn_backup(R)
    if g is None:
        return [(0, 1e9, s_cur)], None, False, "붙여 둘 예비 없음"
    s_bk = postscore(with_overhead(g["m"], d), cfg)[0]
    verdict, why = vpnwatch.compare(ext_stats(cur["raw"]), ext_stats(g["raw"], VPN_VERIFY))
    if verdict == "unsure":
        verdict, why = vpnwatch.compare(ext_stats(cur["raw"]), ext_stats(g["raw"], 40))
        ver = 40.0
        verdict = "yes" if verdict == "yes" else "no"
    else:
        ver = VPN_VERIFY
    segs, t = [(0, VPN_SWITCH, s_cur)], VPN_SWITCH
    if verdict == "yes":
        # 머묾. min_backup 뒤 돌아가 봄(20초 원래) → 아직 나쁨 → 다시 예비, retry_return 마다 반복
        nxt = t + VC["min_backup_sec"]
        while t < 2000:
            segs.append((t, nxt, s_bk))
            segs.append((nxt, nxt + VC["verify_sec"], s_cur))
            t = nxt + VC["verify_sec"]
            nxt = t + VC["retry_return_sec"]
        return segs, g, True, why
    # 낫지 않음: 확인 동안만 예비, 되돌린 뒤 cooldown + 확정 3번(15초) 지나 다시 넘겨 봄
    while t < 2000:
        segs.append((t, t + ver, s_bk))
        t += ver
        segs.append((t, t + VC["cooldown_sec"] + 15, s_cur))
        t += VC["cooldown_sec"] + 15
    return segs, g, False, why


# ---- 열린 연결 (12-04 추가, 계산 전에 정함) ----
# 이미 열려 있던 연결 하나(통화·다운로드)의 점수. 옮겨 갈 때 끊기면 '끊김 + 앱이 다시 연결하는 시간 R' 동안 0점.
# R 은 잰 적이 없어 세 경우: 10초, 30초, 끊기면 끝(이어받기가 안 되는 다운로드 등, None).
# - 갈아타기·내장만: 후보를 재러 옮길 때마다 + 마지막에 옮길 때(원래로 돌아와도) 끊김 (② 실측 0/9 와 같은 이유)
# - 갈아타기·외장: 내장이 실제로 다른 곳으로 옮길 때 한 번 (② 실측: 외장이 붙어 있어도 0/9)
# - 예비: 열린 연결은 원래 어댑터에 남음 (안 잼, 가정) → 끊기지 않지만 계속 '그대로' 점수
# - VPN: 끊기지 않음 (② 13/13). 터널이 옮길 때마다 데이터 멈춤 0.3초 (실측 중앙값 0.2~0.3초)
OPEN_R = ((10.0, "다시 연결 10초"), (30.0, "다시 연결 30초"), (None, "끊기면 끝"))
VPN_STALL = 0.3


def overlay(segs, downs):
    """segs 위에 0점 구간들(downs)을 덮어씀."""
    out = []
    for s, e, v in segs:
        cuts = sorted((max(s, a), min(e, b)) for a, b in downs if min(e, b) > max(s, a))
        t = s
        for a, b in cuts:
            if a > t:
                out.append((t, a, v))
            t = max(t, b)
        if t < e:
            out.append((t, e, v))
    return out + [(a, b, 0.0) for a, b in downs]


def _downs(breaks, hold, R):
    """끊긴 시각들 → 0점 구간. hold = 그 끊김 자체 길이, R = 다시 연결 (None 이면 끝까지)."""
    if not breaks:
        return []
    if R is None:
        return [(breaks[0], 1e9)]
    return [(b, b + hold + R) for b in breaks]


def open_cases(R, ours, vsegs):
    """방식별 (품질 구간, 열린 연결이 끊기는 시각, 끊김 자체 길이)."""
    stay, k = R["cur"]["long"], len(R["got"]) - 1
    T = CONFIRM + k * (CONNECT + SHORT) + CONNECT
    q = [(0, T, stay), (T, 1e9, ours["long"])]
    moved = ours is not R["cur"]
    inner = [CONFIRM + i * (CONNECT + SHORT) for i in range(k + 1)]
    cases = {"그대로": ([(0, 1e9, stay)], [], 0.0),
             "갈아타기·내장만": (q, inner, GAP),
             "갈아타기·외장": (q, [T] if moved else [], 0.0),
             "예비 (문제 때만·미리 붙여 둠)": ([(0, 1e9, stay)], [], 0.0)}
    for name, (segs, _) in vsegs.items():
        cases[name] = (segs, None, 0.0)
    return cases


def main():
    rounds = [R for R in load_rounds() if R["valid"]]
    groups = {}
    for R in rounds:
        key = "혼잡" if R["verdict"] in (CONGESTION, WEAK_SIGNAL) else (
            "회선·다른 회선 있음" if any(g["line_same"] is False for g in R["got"].values()) else "회선·갈 곳 없음") \
            if R["verdict"] != NORMAL else "정상"
        if R["verdict"] == ISP:
            key = "회선·다른 회선 있음" if any(g["line_same"] is False for g in R["got"].values()) else "회선·갈 곳 없음"
        groups.setdefault(key, []).append(R)

    out = {"groups": {}, "rounds": []}
    out_open, breaks_cnt = {}, {}
    for key, rs in groups.items():
        if key == "정상":
            continue
        rows = {}
        for R in rs:
            ours = pick_ours(R)
            m = {"그대로": [(0, 1e9, R["cur"]["long"])],
                 "갈아타기·내장만": segs_switch(R, ours, True),
                 "갈아타기·외장": segs_switch(R, ours, False),
                 "예비·문제 때만": segs_dual(R, False)[0],
                 "예비·미리 붙여 둠": segs_dual(R, True)[0]}
            info = {}
            for name, d in SERVERS:
                segs, g, stay, why = vpn_segs(R, d)
                m["VPN·" + name] = segs
                info[name] = (g["ssid"] if g else None, stay, why)
            segs, _, _, why = vpn_segs(R, 5.0, home_server=True)
            m["VPN·집 서버(집 안)"] = segs
            vsegs = {k: (v, None) for k, v in m.items() if k.startswith("VPN")}
            for rv, rname in OPEN_R:
                for name, (q, breaks, hold) in open_cases(R, ours, vsegs).items():
                    if breaks is None:      # VPN: 터널이 옮기는 시각마다 멈춤만
                        downs = [(s, s + VPN_STALL) for s, _, _ in q[1:]]
                        nb = 0
                    else:
                        downs = _downs(breaks, hold, rv)
                        nb = len(breaks)
                    segs_o = overlay(q, downs)
                    slot = out_open.setdefault(key, {}).setdefault(rname, {}).setdefault(name, {})
                    for H in (60, 180, 600):
                        slot.setdefault(H, []).append(avg(segs_o, 0, H))
                    breaks_cnt.setdefault(key, {}).setdefault(name, []).append(nb)
            for name, segs in m.items():
                rows.setdefault(name, {"confirm": {}, "start": {}})
                for H in (60, 180, 600):
                    rows[name]["confirm"].setdefault(H, []).append(avg(segs, CONFIRM, CONFIRM + H))
                    rows[name]["start"].setdefault(H, []).append(avg(segs, 0, H))
            out["rounds"].append({"file": R["file"], "round": R["round"], "group": key,
                                  "stay": R["cur"]["long"], "ours": ours["ssid"] == R["cur"]["ssid"],
                                  "vpn": {k: [v[0] is not None and v[0] != R["cur"]["ssid"], v[1], v[2]] for k, v in info.items()},
                                  "vpn_backup_long": next((R["got"][v[0]]["long"] for v in info.values() if v[0]), None)})
        out["groups"][key] = {"n": len(rs), "rows": {k: {fr: {H: statistics.fmean(v) for H, v in d.items()}
                                                        for fr, d in r.items()} for k, r in rows.items()}}
    out["open"] = {key: {rn: {name: {H: statistics.fmean(v) for H, v in d.items()} for name, d in r.items()}
                         for rn, r in g.items()} for key, g in out_open.items()}
    # 라운드마다 같은 값이 R 세 경우만큼 들어가 있으므로 평균은 그대로
    out["open_breaks"] = {key: {name: statistics.fmean(v) for name, v in g.items()} for key, g in breaks_cnt.items()}
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
