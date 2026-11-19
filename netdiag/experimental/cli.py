"""실험 기능 CLI (python -m netdiag wifi-scan ...). 화면(ui/)에는 붙이지 않는다."""
import datetime as dt
import json
import os
import sys
import time
import unicodedata

from netdiag.experimental.scan import build_candidates, load_switch_config, group_targets, router_key


def _fmt(v, unit="", nd=0):
    return "-" if v is None else f"{v:.{nd}f}{unit}"


def _width(s):
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)


def _l(s, w):
    """한글(2칸)을 고려한 왼쪽 정렬, 넘치면 자름."""
    s = str(s)
    while _width(s) > w - 1:
        s = s[:-1]
    return s + " " * (w - _width(s))


def _r(s, w):
    s = str(s)
    return " " * max(w - _width(s), 0) + s


def cmd_wifi_scan(args):
    if sys.platform != "win32":
        sys.exit("wifi-scan 은 Windows 에서만 돼요.")
    from netdiag.experimental.wlanapi import Wlan, WlanError, ERROR_ACCESS_DENIED, pick_interface

    cfg = load_switch_config(args.switch_config)
    if args.min_rssi is not None:
        cfg["min_rssi_dbm"] = args.min_rssi
    try:
        with Wlan() as w:
            it = pick_interface(w.interfaces(), args.interface)
            if it is None:
                sys.exit("무선 인터페이스를 찾지 못했어요.")
            print(f"인터페이스: {it['description']} ({it['state']})")
            t0 = time.perf_counter()
            if not args.no_scan:
                ok = w.scan(it["guid"], cfg["scan_wait_sec"])
                print(f"새 스캔 {'완료' if ok else '요청 거절 (저장된 결과 사용)'} · {time.perf_counter() - t0:.1f}초")
            bss = w.bss_list(it["guid"])
            nets = w.available_networks(it["guid"])
    except WlanError as e:
        hint = " (Windows 설정 > 개인 정보 > 위치 에서 데스크톱 앱 위치 접근을 켜 주세요)" \
            if e.code == ERROR_ACCESS_DENIED else ""
        sys.exit(f"Wi-Fi 정보를 읽지 못했어요: {e}{hint}")

    rows = build_candidates(bss, nets, cfg)
    print(f"공유기(BSSID) {len(bss)}개 · 네트워크 {len(rows)}개 · 신호 기준 {cfg['min_rssi_dbm']}dBm\n")
    cols = [("SSID", 24, "l"), ("점수", 7, "r"), ("신호", 8, "r"), ("대역", 5, "r"), ("채널", 5, "r"),
            ("규격", 7, "r"), ("폭", 5, "r"), ("최대속도", 9, "r"), ("사용률", 7, "r"), ("기기", 5, "r"),
            ("같은채널", 9, "r")]

    def line(vals):
        return "".join(_l(v, w) if a == "l" else _r(v, w) for v, (_, w, a) in zip(vals, cols))

    print("  " + line([c[0] for c in cols]) + "  상태")
    for r in rows:
        b = r["best"] or {}
        mark = "*" if r["connected"] else ("○" if r["eligible"] else " ")
        state = "지금 연결됨" if r["connected"] else (
            ("후보 (열린 Wi-Fi, 암호화 안 됨)" if r["open"] else "후보") if r["eligible"] else r["reason"])
        print(_l(mark, 2) + line([r["ssid"], _fmt(r["prescore"], nd=1), _fmt(b.get("rssi_dbm"), "dBm"),
                                  b.get("band") or "-", _fmt(b.get("channel")), b.get("standard") or "-",
                                  _fmt(b.get("width_mhz")), _fmt(b.get("max_rate_mbps")),
                                  _fmt(b.get("channel_util_pct"), "%"), _fmt(b.get("station_count")),
                                  _fmt(b.get("cochannel"))]) + f"  {state}")
        if args.verbose:
            if r["parts"]:
                print(f"{'':4}점수 내역: " + ", ".join(f"{k} {v:+}" for k, v in r["parts"].items()))
            for e in r["bssids"]:
                print(f"{'':4}{e['bssid']} {e['rssi_dbm']}dBm {e['band']}GHz ch{e['channel']} "
                      f"{e['standard']} {e['width_mhz']}MHz x{e['streams']}")
    n_cand = sum(1 for r in rows if r["eligible"] and not r["connected"])
    print(f"\n* 지금 연결됨  ○ 후보 ({n_cand}개)")
    print("※ 점수는 연결 전 추정치예요. 인터넷이 되는지·실제 속도는 연결해서 재 봐야 알 수 있어요.")

    if args.save:
        os.makedirs(args.save, exist_ok=True)
        path = os.path.join(args.save, f"scan-{dt.datetime.now():%Y%m%d-%H%M%S}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"time": time.time(), "interface": it["description"], "config": cfg,
                       "bss": [{**b, "ies": b["ies"].hex()} for b in bss], "networks": nets,
                       "candidates": rows}, f, ensure_ascii=False, indent=1)
        print(f"저장했어요: {path}")


def _scan_rows(wlan_desc, cfg, do_scan=True):
    from netdiag.experimental.wlanapi import Wlan, pick_interface
    with Wlan() as w:
        it = pick_interface(w.interfaces(), wlan_desc)
        if it is None:
            return None, []
        if do_scan:
            w.scan(it["guid"], cfg["scan_wait_sec"])
        return it, build_candidates(w.bss_list(it["guid"]), w.available_networks(it["guid"]), cfg)


def _ask_open(opens):
    names = ", ".join(r["ssid"] for r in opens)
    print(f"열린 Wi-Fi(비밀번호 없음, 암호화 안 됨) {len(opens)}개: {names}")
    if not sys.stdin.isatty():
        print("  → 물어볼 수 없어서 빼고 재요 (같이 재려면 --open)")
        return False
    try:
        a = input("  같이 잴까요? 로그인 페이지의 동의 버튼은 자동으로 눌러요. 가장 좋으면 이 Wi-Fi 로 갈아탈 수 있어요 [y/N] ").strip().lower()
    except EOFError:
        print("\n  → 입력이 없어서 빼고 재요")
        return False
    return a in ("y", "yes", "ㅛ", "예", "네")


def _prepare(args, cfg):
    """인터페이스·후보 목록. (alias, orig_ssid, orig_profile, targets, route)"""
    from netdiag.experimental import probe_live as pl
    from netdiag.experimental.wlanapi import WlanError
    pc = cfg["probe"]
    alias = args.iface
    st0 = pl.wifi_state(alias)
    if not st0:
        sys.exit(f"무선 인터페이스 '{alias}' 를 찾지 못했어요. (netsh wlan show interfaces 의 이름)")
    orig_ssid = st0.get("ssid") if st0.get("connected") else None
    try:
        _, rows = _scan_rows(st0.get("description"), cfg, not args.no_scan)
    except WlanError as e:
        sys.exit(f"Wi-Fi 정보를 읽지 못했어요: {e}")
    by_profile = {r["profile"]: r for r in rows if r["profile"]}
    orig_profile = next((r["profile"] for r in rows if r["connected"]), None)
    skipped = []
    if args.profile:
        targets = [r for r in rows if r["connected"]]
        for p in args.profile:
            r = by_profile.get(p)
            if r is None:
                print(f"  (건너뜀) '{p}': 저장된 프로필이 없거나 지금 안 보여요")
            elif r not in targets:
                targets.append(r)
    else:
        targets = [r for r in rows if r["eligible"]]
        opens = [r for r in targets if r["open"]]
        if opens and args.open is None:
            args.open = _ask_open(opens)
        if not args.open:
            targets = [r for r in targets if not r["open"]]
        targets.sort(key=lambda r: r["open"])  # 같은 공유기·대역이면 비밀번호 있는 쪽을 대표로
        if not args.no_group:
            targets, skipped = group_targets(
                targets, (st0.get("band") or "").replace("GHz", "").strip() if orig_ssid else None)
        targets = targets[:args.max or pc["max_networks"]]
    if not targets:
        sys.exit("잴 네트워크가 없어요. (wifi-scan 으로 후보를 확인해 주세요)")
    route = pl.default_route()
    print(f"인터페이스: {alias} ({st0.get('description')}) · 지금 {orig_ssid or '연결 안 됨'}")
    if args.probe_iface:
        ps = pl.wifi_state(args.probe_iface)
        if not ps:
            sys.exit(f"측정용 무선 인터페이스 '{args.probe_iface}' 를 찾지 못했어요.")
        if args.probe_iface == alias:
            sys.exit("--probe-iface 는 --iface 와 다른 어댑터여야 해요.")
        print(f"측정 어댑터: {args.probe_iface} ({ps.get('description')}) · 지금 "
              f"{ps.get('ssid') if ps.get('connected') else '연결 안 됨'} → {alias} 연결은 끊지 않고 재요")
    elif route == alias:
        print("※ 이 인터페이스가 기본 인터넷 경로예요. 재는 동안 인터넷이 잠깐씩 끊겨요.")
    for r, reps in skipped:
        print(f"  (건너뜀) {r['ssid']}: 같은 공유기·대역이라 {', '.join(reps)} 결과로 대신해요")
    print(f"잴 네트워크 {len(targets)}개 · 제한 {pc['budget_sec']}초 · 네트워크마다 측정 "
          f"{pc['idle_sec']}+{0 if args.no_download else pc['dl_sec']}초\n")
    return alias, orig_ssid, orig_profile, targets, route


PORTAL_DEFAULT = {"max_steps": 6, "timeout_sec": 5, "recheck": 3}


def _try_portal(ip, cfg, args):
    """로그인 페이지가 있으면 (허용된 경우) 동의 버튼을 자동으로 누른다. 포털이 없으면 None."""
    from netdiag.experimental import probe_live as pl
    state, url = pl.connectivity(ip)
    if state != "portal":
        return None
    rec = {"url": url, "auto": bool(args.auto_portal), "login": False, "steps": []}
    if not args.auto_portal:
        print(" [로그인 페이지]", end="", flush=True)
        return rec
    print(" [로그인 페이지 → 동의 자동 제출…", end="", flush=True)
    rec["login"], rec["steps"] = pl.portal_login(ip, url, cfg.get("portal", PORTAL_DEFAULT))
    why = next((s["result"] for s in rec["steps"] if s.get("result")), "")
    print(f" {'성공' if rec['login'] else '실패' + (': ' + why if why else '')}]", end="", flush=True)
    return rec


def _run_probes(alias, targets, cfg, args, t_start, created):
    """후보마다 연결 → 측정. 원래 네트워크로 돌아가는 건 부르는 쪽에서.
    열린 Wi-Fi 는 임시 프로필을 만들고 created 에 넣는다 (부르는 쪽에서 지움)."""
    from netdiag.experimental import probe_live as pl
    from netdiag.experimental.probe import summarize, postscore
    pc = cfg["probe"]
    meas = args.probe_iface or alias
    have = set(pl.profile_names(meas)) if meas != alias else None
    results = []
    for r in targets:
        if time.perf_counter() - t_start > pc["budget_sec"]:
            print(f"  {r['ssid']}: 시간 제한({pc['budget_sec']}초)으로 건너뜀")
            continue
        print(f"  {r['ssid']}{' (열린 Wi-Fi)' if r['open'] else ''} 연결 중…", end="", flush=True)
        prof, note = r["profile"], ""
        if r["open"] and not prof:
            prof = pl.add_open_profile(meas, r["ssid"])
            if prof:
                created.append((meas, prof))
            else:
                note = "임시 프로필을 못 만듦"
        elif have is not None and prof not in have:
            copied, why = pl.copy_profile(alias, meas, prof)
            if copied:
                created.append((meas, prof))
                have.add(prof)
            else:
                prof, note = None, why or "측정 어댑터로 프로필을 복사하지 못함"
        already = pl.wifi_state(meas).get("ssid") == r["ssid"]
        if not prof:
            ok, csec, (ip, gw, dns) = False, 0.0, (None, None, None)
        else:
            ok, csec, (ip, gw, dns), note = pl.connect(meas, prof, r["ssid"], pc["connect_timeout_sec"])
        rec = {"ssid": r["ssid"], "profile": prof if meas == alias else r["profile"], "open": r["open"],
               "prescore": r["prescore"],
               "pre_best": {k: v for k, v in (r["best"] or {}).items() if k != "ies"}, "measured_on": meas,
               "was_connected": r["connected"], "connect_ok": ok, "connect_sec": round(csec, 2), "note": note}
        results.append(rec)
        if not ok:
            print(f" 건너뜀 ({note})" if not prof else f" 실패 ({note}, {csec:.1f}초)")
            continue
        metered = pl.is_metered(prof)
        t_m = time.perf_counter()
        portal = _try_portal(ip, cfg, args)
        raw = pl.measure(ip, gw, dns, cfg, download=not args.no_download and not metered)
        raw["wifi"] = pl.wifi_state(meas)
        raw["connect_sec"] = None if already else round(csec, 2)
        m = summarize(raw)
        score, parts = postscore(m, cfg)
        w = raw["wifi"] or {}
        radio = (router_key(w.get("bssid")), (w.get("band") or "").replace("GHz", "").strip())
        same = next((x["ssid"] for x in results if x.get("radio") == radio), None) if radio[0] else None
        rec.update(ip=ip, gateway=gw, dns=dns, metered=metered, measure_sec=round(time.perf_counter() - t_m, 2),
                   metrics=m, postscore=score, parts=parts, raw=raw, radio=radio, same_radio_as=same, portal=portal)
        if not m["internet"]:
            print(" 로그인 필요 (자동 동의 못 함, 공유기 구간만 참고)" if portal
                  else " 인터넷 안 됨")
        else:
            print(f" {'이미 연결' if already else f'{csec:.1f}초'} · 점수 {score} · "
                  f"다운 {_fmt(m['dl_mbps'], 'Mbps')} · 외부 {_fmt(m['ext_p50'], 'ms')} · "
                  f"공유기 p90 {_fmt(m['gw_p90'], 'ms', 1)} · 사용 중 +{_fmt(m['ext_bloat_ms'], 'ms')}")
        if same:
            print(f"    ※ {same} 와 같은 공유기·대역이었어요")
    return results


def _restore(alias, orig_profile, orig_ssid, cfg):
    """alias 를 원래 네트워크로. 원래 연결이 없었으면(측정 어댑터) 연결을 끊는다."""
    from netdiag.experimental import probe_live as pl
    cur = pl.wifi_state(alias)
    if orig_profile and cur.get("ssid") != orig_ssid:
        print(f"{alias}: 원래 네트워크({orig_ssid})로 돌아가는 중…", end="", flush=True)
        ok, csec, _, note = pl.connect(alias, orig_profile, orig_ssid, cfg["probe"]["connect_timeout_sec"])
        print(f" {'완료' if ok else '실패: ' + note} ({csec:.1f}초)")
        return ok
    if not orig_ssid and cur.get("connected"):
        pl.disconnect(alias)
        print(f"{alias}: 연결을 끊었어요 (원래 연결 안 됨)")
    return True


def _cleanup(created, keep=None):
    """created: [(인터페이스, 프로필)] 임시 프로필. keep 은 남길 (인터페이스, 프로필)."""
    from netdiag.experimental import probe_live as pl
    gone = [c for c in created if c != keep]
    for iface, p in gone:
        pl.delete_profile(iface, p)
    if gone:
        print(f"임시 프로필 {len(gone)}개를 지웠어요.")


def _print_results(results, total, verbose):
    print(f"\n결과 (총 {total:.0f}초)")
    cols = [("SSID", 24, "l"), ("사전점수", 9, "r"), ("측정점수", 9, "r"), ("대역", 5, "r"), ("링크", 7, "r"),
            ("다운", 8, "r"), ("외부", 7, "r"), ("공유기90", 9, "r"), ("손실", 6, "r"), ("사용중+", 8, "r"),
            ("DNS", 6, "r")]

    def line(vals):
        return "".join(_l(v, w) if a == "l" else _r(v, w) for v, (_, w, a) in zip(vals, cols))

    print("  " + line([c[0] for c in cols]))
    for x in sorted(results, key=lambda x: -(x.get("postscore") or -1)):
        m = x.get("metrics") or {}
        w = (x.get("raw") or {}).get("wifi") or {}
        loss = max(m.get("gw_loss_pct") or 0, m.get("ext_loss_pct") or 0) if m else None
        print(_l("*" if x["was_connected"] else "", 2) + line([
            x["ssid"], _fmt(x["prescore"], nd=1), _fmt(x.get("postscore"), nd=1),
            (w.get("band") or "-").replace("GHz", "").strip(), _fmt(w.get("rx_rate_mbps")),
            _fmt(m.get("dl_mbps")), _fmt(m.get("ext_p50"), "ms"), _fmt(m.get("gw_p90"), "ms"),
            _fmt(loss, "%"), _fmt(m.get("ext_bloat_ms")), _fmt(m.get("dns_ms"))]))
        if verbose and x.get("parts"):
            print(f"{'':4}점수 내역: " + ", ".join(f"{k} {v}" for k, v in x["parts"].items()))
    print("\n* 측정 시작 때 연결돼 있던 네트워크")


def _save(args, kind, payload):
    if not args.save:
        return
    os.makedirs(args.save, exist_ok=True)
    path = os.path.join(args.save, f"{kind}-{dt.datetime.now():%Y%m%d-%H%M%S}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1, default=str)
    print(f"저장했어요: {path}")


def _measure_phase(alias, targets, cfg, args, t_start, created, then=None):
    """측정 단계. --probe-iface 면 그 어댑터로 재고(메트릭 보호 → 끝나면 그 어댑터만 원래대로),
    아니면 alias 로 잰다 (alias 복구는 부르는 쪽).
    then(results, ctx): 측정 직후, 측정 어댑터를 정리하기 전에 부른다 (갈아타기).
    ctx = {"meas", "guard"} (--probe-iface 일 때) 또는 None."""
    if not args.probe_iface:
        results = _run_probes(alias, targets, cfg, args, t_start, created)
        if then:
            then(results, None)
        return results
    from netdiag.experimental import probe_live as pl
    from netdiag.experimental.elevate import MetricGuard
    meas = args.probe_iface
    ps = pl.wifi_state(meas)
    p_ssid = ps.get("ssid") if ps.get("connected") else None
    p_prof = ps.get("profile") if p_ssid else None
    results = []
    guard = MetricGuard(meas, cfg.get("probe_iface_metric", 500)) if not args.no_metric_guard else None
    if guard:
        print("측정 어댑터 우선순위를 낮추려고 관리자 권한을 요청해요 (UAC)…", flush=True)
        guard.__enter__()
        print(f"  {guard.note}")
        if not guard.active and "이미" not in guard.note:
            print("  ※ 재는 동안 인터넷 트래픽 일부가 측정 어댑터로 갈 수 있어요")
    try:
        # 시간 제한은 UAC 를 기다린 뒤부터 (UAC 창을 늦게 누르면 후보를 다 건너뛰던 문제, 2026-11-19 집)
        results = _run_probes(alias, targets, cfg, args, time.perf_counter(), created)
        if then:
            then(results, {"meas": meas, "guard": guard})
    finally:
        print()
        _restore(meas, p_prof, p_ssid, cfg)
        if guard:
            guard.__exit__(None, None, None)
            if guard.active:
                print(f"{meas}: 우선순위를 원래대로 돌렸어요" if "확인하지" not in guard.note else f"  {guard.note}")
    return results


def cmd_wifi_probe(args):
    """② 후보 네트워크에 차례로 연결해 짧게 재고 원래 네트워크로 돌아온다 (갈아타지는 않음)."""
    if sys.platform != "win32":
        sys.exit("wifi-probe 는 Windows 에서만 돼요.")
    cfg = load_switch_config(args.switch_config)
    alias, orig_ssid, orig_profile, targets, route = _prepare(args, cfg)
    t_start = time.perf_counter()
    results, created = [], []
    try:
        results = _measure_phase(alias, targets, cfg, args, t_start, created)
    except KeyboardInterrupt:
        print("\n중단했어요.")
    finally:
        print()
        _restore(alias, orig_profile, orig_ssid, cfg)
        _cleanup(created)
    total = time.perf_counter() - t_start
    _print_results(results, total, args.verbose)
    print("wifi-probe 는 재기만 하고 갈아타지 않아요.")
    _save(args, "probe", {"time": time.time(), "interface": alias, "probe_interface": args.probe_iface,
                          "default_route": route, "config": cfg, "total_sec": total, "results": results})


def cmd_wifi_switch(args):
    """③ 후보를 재고, 지금 네트워크보다 확실히 좋으면 갈아탄다. 아니면 원래대로."""
    if sys.platform != "win32":
        sys.exit("wifi-switch 는 Windows 에서만 돼요.")
    from netdiag.experimental import probe_live as pl
    from netdiag.experimental.probe import choose_switch
    cfg = load_switch_config(args.switch_config)
    if args.min_gain is not None:
        cfg["switch"]["min_gain_pct"] = args.min_gain
    alias, orig_ssid, orig_profile, targets, route = _prepare(args, cfg)
    t_start = time.perf_counter()
    st = {"results": [], "decision": None, "switched": False, "seamless": None}
    final, created = {}, []

    def then(results, ctx):
        st["results"] = results
        decision = st["decision"] = choose_switch(results, cfg["switch"])
        best = decision["best"]
        print(f"\n판단: {decision['reason']}")
        if decision["switch"] and not args.dry_run:
            if ctx and not args.no_seamless:
                st["switched"], st["seamless"] = _seamless_switch(
                    alias, ctx["meas"], ctx["guard"], best, cfg, args, created, (orig_profile, orig_ssid))
            else:
                st["switched"] = _switch_internal(alias, best, cfg, args, created)
        elif decision["switch"]:
            print("(--dry-run) 갈아타지 않고 원래대로 돌아가요.")

    try:
        _measure_phase(alias, targets, cfg, args, t_start, created, then=then)
    except KeyboardInterrupt:
        print("\n중단했어요.")
    finally:
        switched, decision = st["switched"], st["decision"]
        if not switched:
            _restore(alias, orig_profile, orig_ssid, cfg)
        _cleanup(created, keep=(alias, decision["best"]["profile"]) if switched else None)
        final = pl.wifi_state(alias)
    results = st["results"]
    total = time.perf_counter() - t_start
    _print_results(results, total, args.verbose)
    print(f"지금 연결: {final.get('ssid') or '연결 안 됨'}"
          + (f" (갈아탐: {orig_ssid} → {final.get('ssid')})" if switched else " (그대로)"))
    if switched:
        print("※ Windows 자동 연결 우선순위는 바꾸지 않았어요. 나중에 Windows 가 원래 네트워크로 돌아갈 수 있어요.")
        if decision["best"].get("open"):
            print("※ 열린 Wi-Fi 라 주고받는 내용이 암호화되지 않아요. 중요한 작업은 피해 주세요.")
    _save(args, "switch", {"time": time.time(), "interface": alias, "default_route": route, "config": cfg,
                           "total_sec": total, "orig_ssid": orig_ssid, "dry_run": args.dry_run,
                           "decision": {k: (v["ssid"] if isinstance(v, dict) else v)
                                        for k, v in (decision or {}).items()},
                           "switched": switched, "seamless": st["seamless"], "final_ssid": final.get("ssid"),
                           "results": results})


def _switch_internal(alias, best, cfg, args, created):
    """내장(alias)을 best 로 연결하고 인터넷까지 확인. 성공하면 True."""
    from netdiag.experimental import probe_live as pl
    print(f"{alias}: {best['ssid']} 로 갈아타는 중…", end="", flush=True)
    if not best["profile"] and best.get("open"):
        best["profile"] = pl.add_open_profile(alias, best["ssid"])
        if best["profile"]:
            created.append((alias, best["profile"]))
    if not best["profile"]:
        print(" 실패: 프로필이 없어요")
        return False
    ok, csec, (ip, _, _), note = pl.connect(alias, best["profile"], best["ssid"],
                                            cfg["probe"]["connect_timeout_sec"])
    net = ok and pl.internet_ok(ip)
    if ok and not net and (best.get("portal") or {}).get("login"):
        _try_portal(ip, cfg, args)
        net = pl.internet_ok(ip)
    print(f" {'완료' if net else '실패: ' + (note or '인터넷 확인 실패')} ({csec:.1f}초)")
    return net


def _seamless_switch(alias, meas, guard, best, cfg, args, created, orig):
    """끊김 없이 갈아타기: 측정 어댑터(meas)를 best 에 붙여 인터넷을 잠깐 그쪽으로 보내고 →
    내장(alias)을 best 로 갈아탐 (실패하면 원래 네트워크로) → 인터넷을 다시 내장으로.
    외장 쪽 준비가 안 되면 보통 방식(잠깐 끊김)으로. 반환: (switched, {"used", "note"})."""
    from netdiag.experimental import probe_live as pl
    from netdiag.experimental.elevate import bridge_metric, current_metrics

    def fallback(why):
        print(f"  끊김 없이 갈아타기 못 함 ({why}) → 보통 방식으로 (몇 초 끊길 수 있어요)")
        return _switch_internal(alias, best, cfg, args, created), {"used": False, "note": why}

    if not (guard and guard.active):
        return fallback("측정 어댑터 우선순위를 바꿀 권한이 없음")
    ext_prof = best["profile"] or (best["ssid"] if best.get("open") else None)
    if not ext_prof:
        return fallback("측정 어댑터용 프로필이 없음")
    print(f"{meas}: {best['ssid']} 에 붙여서 잠깐 인터넷을 넘겨받아요…", end="", flush=True)
    ok, csec, (ip, _, _), note = pl.connect(meas, ext_prof, best["ssid"], cfg["probe"]["connect_timeout_sec"])
    if not ok or not pl.internet_ok(ip):
        print(" 실패")
        return fallback(note or "측정 어댑터로 인터넷이 안 됨")
    m = bridge_metric([c["metric"] for c in current_metrics(alias)])
    if m is None or not guard.set_metric(m):
        got = getattr(guard, "last_set", None)
        print(" 실패")
        guard.set_metric(guard.metric)
        return fallback(f"측정 어댑터 우선순위를 높이지 못함: 목표 {m}, 도우미 응답 {got}")
    t0 = time.perf_counter()
    while pl.default_route() != meas and time.perf_counter() - t0 < 5:
        time.sleep(0.5)
    routed = pl.default_route() == meas
    print(" 완료" if routed else " 우선순위는 바꿨는데 기본 경로가 안 바뀌었어요")
    try:
        switched = _switch_internal(alias, best, cfg, args, created)
        if not switched:
            _restore(alias, *orig, cfg)  # 넘겨받은 채로 원래 네트워크에 다시 붙임
    finally:
        back = guard.set_metric(guard.metric)
        print(f"{meas}: 인터넷을 다시 {alias} 로 돌려요" + ("" if back else " (확인 못 함, 끝나면 원래대로 돌아가요)"))
    return switched, {"used": True, "routed": routed, "note": "" if routed else "기본 경로 안 바뀜"}


def cmd_wifi_bench(args):
    """④ 짧은 측정이 긴 측정과 얼마나 같은지. 네트워크마다 길게 재고, 앞부분만 잘라 짧은 측정 점수와 비교.
    라운드마다 순서를 뒤집어 반복 (먼저 잰 쪽이 유리한 효과를 줄임)."""
    from netdiag.experimental import bench
    cfg = load_switch_config(args.switch_config)
    bc = cfg.get("bench", BENCH_DEFAULT)
    cuts = [tuple(c) for c in bc["cuts"]]
    if args.analyze:
        with open(args.analyze, encoding="utf-8") as f:
            data = json.load(f)
        bc = data.get("bench", bc)
        cuts = [tuple(c) for c in bc["cuts"]]
        res = bench.analyze(data["records"], data.get("config", cfg), cuts)
        print(bench.format_report(res, cuts, bc["idle_sec"], bc["dl_sec"]))
        return
    if sys.platform != "win32":
        sys.exit("wifi-bench 는 Windows 에서만 돼요.")
    from netdiag.experimental import probe_live as pl
    args.probe_iface, args.no_download, args.open = None, False, False
    rounds = args.rounds or bc["rounds"]
    alias, orig_ssid, orig_profile, targets, route = _prepare(args, cfg)
    per = bc["idle_sec"] + bc["dl_sec"] + 12
    print(f"wifi-bench: {len(targets)}개 x {rounds}회, 네트워크마다 {bc['idle_sec']}+{bc['dl_sec']}초 "
          f"(예상 약 {len(targets) * rounds * per / 60:.0f}분). 짧은 측정 흉내: "
          + ", ".join(f"{i}+{d}초" for i, d in cuts) + "\n")
    records = []
    t_start = time.perf_counter()
    try:
        for rnd in range(1, rounds + 1):
            order = targets if rnd % 2 else list(reversed(targets))
            print(f"[{rnd}/{rounds}회]")
            for r in order:
                print(f"  {r['ssid']} 연결 중…", end="", flush=True)
                already = pl.wifi_state(alias).get("ssid") == r["ssid"]
                ok, csec, (ip, gw, dns), note = pl.connect(alias, r["profile"], r["ssid"],
                                                           cfg["probe"]["connect_timeout_sec"])
                rec = {"round": rnd, "ssid": r["ssid"], "connect_ok": ok, "connect_sec": round(csec, 2),
                       "note": note, "time": time.time()}
                records.append(rec)
                if not ok:
                    rec["raw"] = {"internet": False}
                    print(f" 실패 ({note})")
                    continue
                print(f" {'이미 연결' if already else f'{csec:.1f}초'} · {bc['idle_sec'] + bc['dl_sec']}초 재는 중…",
                      end="", flush=True)
                raw = pl.measure_long(ip, gw, dns, cfg, bc["idle_sec"], bc["dl_sec"], bc.get("dl_path"),
                                      download=not pl.is_metered(r["profile"]))
                raw["wifi"] = pl.wifi_state(alias)
                raw["connect_sec"] = None if already else round(csec, 2)
                rec["raw"] = raw
                ls, lm = bench.score_cut(raw, cfg)
                ss, _ = bench.score_cut(raw, cfg, *cuts[0])
                print(f" 긴 {_fmt(ls, nd=1)} · 짧은({cuts[0][0]}+{cuts[0][1]}초) {_fmt(ss, nd=1)} · "
                      f"다운 {_fmt(lm['dl_mbps'], 'Mbps')} · 외부 {_fmt(lm['ext_p50'], 'ms')}")
            if rnd < rounds and args.gap:
                # 쉬는 동안만 원래 네트워크로. gap 이 없으면 바로 다음 라운드라 돌아갈 필요가 없다
                # (점수에 연결 시간은 안 들어가서, 다음 라운드 첫 네트워크가 '이미 연결'이어도 결과는 같다)
                _restore(alias, orig_profile, orig_ssid, cfg)
                print(f"  {args.gap}초 쉬어요…")
                time.sleep(args.gap)
    except KeyboardInterrupt:
        print("\n중단했어요. 지금까지 잰 것만 정리해요.")
    finally:
        print()
        _restore(alias, orig_profile, orig_ssid, cfg)
    res = bench.analyze(records, cfg, cuts)
    text = bench.format_report(res, cuts, bc["idle_sec"], bc["dl_sec"])
    print(f"\n결과 (총 {(time.perf_counter() - t_start) / 60:.1f}분)\n" + text)
    _save(args, "bench", {"time": time.time(), "interface": alias, "default_route": route, "config": cfg,
                          "bench": bc, "orig_ssid": orig_ssid, "records": records, "analysis": res})


BENCH_DEFAULT = {"idle_sec": 30, "dl_sec": 10, "dl_path": "/__down?bytes=90000000", "rounds": 3,
                 "cuts": [[3, 2], [5, 2], [5, 5], [10, 5], [20, 10]]}


def _common_args(s):
    s.add_argument("--iface", default="Wi-Fi", help="무선 인터페이스 이름 (netsh 의 이름, 기본 Wi-Fi)")
    s.add_argument("--probe-iface", default=None,
                   help="측정용 어댑터 (예: 'Wi-Fi 2'). 이걸로 재고 --iface 연결은 끊지 않음 (갈아타기는 --iface)")
    s.add_argument("--no-metric-guard", action="store_true",
                   help="측정 어댑터 우선순위를 낮추지 않음 (관리자 권한 요청 안 함)")
    s.add_argument("--profile", action="append", help="잴 프로필 (여러 번). 없으면 wifi-scan 후보 순서대로")
    s.add_argument("--max", type=int, default=None, help="잴 네트워크 최대 개수 (기본 설정 파일 값)")
    s.add_argument("--no-download", action="store_true", help="다운로드 측정 빼기")
    s.add_argument("--no-scan", action="store_true", help="새로 스캔하지 않음")
    s.add_argument("--no-group", action="store_true", help="같은 공유기·대역도 묶지 않고 전부 재기")
    s.add_argument("--open", dest="open", action="store_const", const=True, default=None,
                   help="열린 Wi-Fi(비밀번호 없음)도 묻지 않고 같이 재기")
    s.add_argument("--no-open", dest="open", action="store_const", const=False, help="열린 Wi-Fi 빼기")
    s.add_argument("--no-auto-portal", dest="auto_portal", action="store_false",
                   help="로그인 페이지(캡티브 포털)의 동의 버튼을 자동으로 누르지 않기")
    s.add_argument("--switch-config", default=None)
    s.add_argument("--save", nargs="?", const="reports/experimental", default="reports/experimental",
                   help="결과 JSON 저장 폴더 (기본 reports/experimental)")
    s.add_argument("-v", "--verbose", action="store_true")


def add_parsers(sub):
    s = sub.add_parser("wifi-probe", help="(실험) 후보 Wi-Fi 에 차례로 연결해 짧게 재고 원래대로 돌아오기")
    _common_args(s)
    s.set_defaults(func=cmd_wifi_probe)

    s = sub.add_parser("wifi-switch", help="(실험) 후보를 재고 지금보다 확실히 좋으면 갈아타기")
    _common_args(s)
    s.add_argument("--dry-run", action="store_true", help="판단만 하고 갈아타지 않음")
    s.add_argument("--no-seamless", action="store_true",
                   help="--probe-iface 여도 끊김 없이 갈아타기를 쓰지 않음 (내장만 바로 갈아탐)")
    s.add_argument("--min-gain", type=float, default=None,
                   help="(실험) 지금보다 이 %% 이상 높을 때만 갈아타기 (기본 0 = 점수 최고로)")
    s.set_defaults(func=cmd_wifi_switch)

    s = sub.add_parser("wifi-bench", help="(실험) 짧은 측정 vs 긴 측정 비교 (내장 어댑터로, 라운드 반복)")
    s.add_argument("--iface", default="Wi-Fi")
    s.add_argument("--profile", action="append", help="잴 프로필 (여러 번). 없으면 wifi-scan 후보")
    s.add_argument("--max", type=int, default=None)
    s.add_argument("--no-scan", action="store_true")
    s.add_argument("--no-group", action="store_true")
    s.add_argument("--rounds", type=int, default=None, help="반복 횟수 (기본 설정 파일 bench.rounds)")
    s.add_argument("--gap", type=int, default=0, help="라운드 사이 쉬는 초 (그동안 원래 네트워크로 돌아가 있음. 0 이면 안 돌아가고 바로 다음 라운드)")
    s.add_argument("--analyze", default=None, help="저장된 bench JSON 을 다시 분석만")
    s.add_argument("--switch-config", default=None)
    s.add_argument("--save", nargs="?", const="reports/experimental", default="reports/experimental")
    s.set_defaults(func=cmd_wifi_bench)

    s = sub.add_parser("wifi-scan", help="(실험) 주변 Wi-Fi 연결 전 평가 · 후보 순위")
    s.add_argument("--interface", default=None, help="무선 인터페이스 (설명 일부, 외장 어댑터용)")
    s.add_argument("--min-rssi", type=int, default=None, help="후보 신호 기준 dBm (기본 설정 파일 값)")
    s.add_argument("--no-scan", action="store_true", help="새로 스캔하지 않고 Windows 의 최근 결과 사용")
    s.add_argument("--switch-config", default=None, help="실험 설정 파일 (기본 config/wifi_switch.json)")
    s.add_argument("--save", nargs="?", const="reports/experimental", default=None,
                   help="원본(BSS·IE 포함)을 JSON 으로 저장 (기본 reports/experimental)")
    s.add_argument("-v", "--verbose", action="store_true", help="점수 내역과 BSSID 별 정보")
    s.set_defaults(func=cmd_wifi_scan)
