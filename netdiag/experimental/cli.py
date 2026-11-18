"""실험 기능 CLI (python -m netdiag wifi-scan ...). 화면(ui/)에는 붙이지 않는다."""
import datetime as dt
import json
import os
import sys
import time
import unicodedata

from netdiag.experimental.scan import build_candidates, load_switch_config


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
        state = "지금 연결됨" if r["connected"] else ("후보" if r["eligible"] else r["reason"])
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


def cmd_wifi_probe(args):
    """② 후보 네트워크에 차례로 연결해 짧게 재고 원래 네트워크로 돌아온다 (갈아타지는 않음)."""
    if sys.platform != "win32":
        sys.exit("wifi-probe 는 Windows 에서만 돼요.")
    from netdiag.experimental import probe_live as pl
    from netdiag.experimental.probe import summarize, postscore
    from netdiag.experimental.wlanapi import WlanError

    cfg = load_switch_config(args.switch_config)
    pc = cfg["probe"]
    alias = args.iface
    st0 = pl.wifi_state(alias)
    if not st0:
        sys.exit(f"무선 인터페이스 '{alias}' 를 찾지 못했어요. (netsh wlan show interfaces 의 이름)")
    orig_ssid = st0.get("ssid") if st0.get("connected") else None
    try:
        it, rows = _scan_rows(st0.get("description"), cfg, not args.no_scan)
    except WlanError as e:
        sys.exit(f"Wi-Fi 정보를 읽지 못했어요: {e}")
    by_profile = {r["profile"]: r for r in rows if r["profile"]}
    orig_profile = next((r["profile"] for r in rows if r["connected"]), None)

    if args.profile:
        targets = []
        for p in args.profile:
            r = by_profile.get(p)
            if r is None:
                print(f"  (건너뜀) '{p}': 저장된 프로필이 없거나 지금 안 보여요")
            else:
                targets.append(r)
    else:
        targets = [r for r in rows if r["eligible"]][:args.max or pc["max_networks"]]
    if not targets:
        sys.exit("잴 네트워크가 없어요. (wifi-scan 으로 후보를 확인해 주세요)")

    route = pl.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                    "(Get-NetRoute -DestinationPrefix 0.0.0.0/0 | Sort-Object RouteMetric,InterfaceMetric | "
                    "Select-Object -First 1).InterfaceAlias"]).strip()
    print(f"인터페이스: {alias} ({st0.get('description')}) · 지금 {orig_ssid or '연결 안 됨'}")
    if route == alias:
        print("※ 이 인터페이스가 기본 인터넷 경로예요. 재는 동안 인터넷이 잠깐씩 끊겨요.")
    print(f"잴 네트워크 {len(targets)}개 · 제한 {pc['budget_sec']}초 · 네트워크마다 측정 "
          f"{pc['idle_sec']}+{0 if args.no_download else pc['dl_sec']}초\n")

    results = []
    t_start = time.perf_counter()
    try:
        for r in targets:
            elapsed = time.perf_counter() - t_start
            if elapsed > pc["budget_sec"]:
                print(f"  {r['ssid']}: 시간 제한({pc['budget_sec']}초)으로 건너뜀")
                continue
            print(f"  {r['ssid']} 연결 중…", end="", flush=True)
            ok, csec, (ip, gw, dns), note = pl.connect(alias, r["profile"], r["ssid"], pc["connect_timeout_sec"])
            rec = {"ssid": r["ssid"], "profile": r["profile"], "prescore": r["prescore"],
                   "pre_best": {k: v for k, v in (r["best"] or {}).items() if k != "ies"},
                   "was_connected": r["connected"], "connect_ok": ok, "connect_sec": round(csec, 2), "note": note}
            if not ok:
                print(f" 실패 ({note}, {csec:.1f}초)")
                results.append(rec)
                continue
            metered = pl.is_metered(r["profile"])
            dl = not args.no_download and not metered
            t_m = time.perf_counter()
            raw = pl.measure(ip, gw, dns, cfg, download=dl)
            raw["wifi"] = pl.wifi_state(alias)
            raw["connect_sec"] = None if r["connected"] else round(csec, 2)
            m = summarize(raw)
            score, parts = postscore(m, cfg)
            rec.update(ip=ip, gateway=gw, dns=dns, metered=metered, measure_sec=round(time.perf_counter() - t_m, 2),
                       metrics=m, postscore=score, parts=parts, raw=raw)
            results.append(rec)
            if not m["internet"]:
                print(f" 인터넷 안 됨 (캡티브 포털이거나 인터넷 없음)")
            else:
                print(f" {'이미 연결' if r['connected'] else f'{csec:.1f}초'} · 점수 {score} · "
                      f"다운 {_fmt(m['dl_mbps'], 'Mbps')} · 외부 {_fmt(m['ext_p50'], 'ms')} · "
                      f"공유기 p90 {_fmt(m['gw_p90'], 'ms', 1)} · 사용 중 +{_fmt(m['ext_bloat_ms'], 'ms')}")
    except KeyboardInterrupt:
        print("\n중단했어요.")
    finally:
        cur = pl.wifi_state(alias)
        if orig_profile and cur.get("ssid") != orig_ssid:
            print(f"\n원래 네트워크({orig_ssid})로 돌아가는 중…", end="", flush=True)
            ok, csec, _, note = pl.connect(alias, orig_profile, orig_ssid, pc["connect_timeout_sec"])
            print(f" {'완료' if ok else '실패: ' + note} ({csec:.1f}초)")
    total = time.perf_counter() - t_start

    print(f"\n결과 (총 {total:.0f}초)")
    cols = [("SSID", 24, "l"), ("사전점수", 9, "r"), ("측정점수", 9, "r"), ("대역", 5, "r"), ("링크", 7, "r"),
            ("다운", 8, "r"), ("외부", 7, "r"), ("공유기90", 9, "r"), ("손실", 6, "r"), ("사용중+", 8, "r"),
            ("DNS", 6, "r")]

    def line(vals):
        return "".join(_l(v, w) if a == "l" else _r(v, w) for v, (_, w, a) in zip(vals, cols))

    print("  " + line([c[0] for c in cols]))
    ranked = sorted(results, key=lambda x: -(x.get("postscore") or -1))
    for x in ranked:
        m = x.get("metrics") or {}
        w = (x.get("raw") or {}).get("wifi") or {}
        loss = max(m.get("gw_loss_pct") or 0, m.get("ext_loss_pct") or 0) if m else None
        print(_l("*" if x["was_connected"] else "", 2) + line([
            x["ssid"], _fmt(x["prescore"], nd=1), _fmt(x.get("postscore"), nd=1),
            (w.get("band") or "-").replace("GHz", "").strip(), _fmt(w.get("rx_rate_mbps")),
            _fmt(m.get("dl_mbps")), _fmt(m.get("ext_p50"), "ms"), _fmt(m.get("gw_p90"), "ms"),
            _fmt(loss, "%"), _fmt(m.get("ext_bloat_ms")), _fmt(m.get("dns_ms"))]))
        if args.verbose and x.get("parts"):
            print(f"{'':4}점수 내역: " + ", ".join(f"{k} {v}" for k, v in x["parts"].items()))
    print("\n* 측정 시작 때 연결돼 있던 네트워크. 갈아타지는 않았어요 (wifi-probe 는 재기만 해요).")

    if args.save:
        os.makedirs(args.save, exist_ok=True)
        path = os.path.join(args.save, f"probe-{dt.datetime.now():%Y%m%d-%H%M%S}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"time": time.time(), "interface": alias, "default_route": route, "config": cfg,
                       "total_sec": total, "results": results}, f, ensure_ascii=False, indent=1, default=str)
        print(f"저장했어요: {path}")


def add_parsers(sub):
    s = sub.add_parser("wifi-probe", help="(실험) 후보 Wi-Fi 에 차례로 연결해 짧게 재고 원래대로 돌아오기")
    s.add_argument("--iface", default="Wi-Fi", help="잴 무선 인터페이스 이름 (netsh 의 이름, 기본 Wi-Fi)")
    s.add_argument("--profile", action="append", help="잴 프로필 (여러 번). 없으면 wifi-scan 후보 순서대로")
    s.add_argument("--max", type=int, default=None, help="잴 네트워크 최대 개수 (기본 설정 파일 값)")
    s.add_argument("--no-download", action="store_true", help="다운로드 측정 빼기")
    s.add_argument("--no-scan", action="store_true", help="새로 스캔하지 않음")
    s.add_argument("--switch-config", default=None)
    s.add_argument("--save", nargs="?", const="reports/experimental", default="reports/experimental",
                   help="결과 JSON 저장 폴더 (기본 reports/experimental)")
    s.add_argument("-v", "--verbose", action="store_true")
    s.set_defaults(func=cmd_wifi_probe)

    s = sub.add_parser("wifi-scan", help="(실험) 주변 Wi-Fi 연결 전 평가 · 후보 순위")
    s.add_argument("--interface", default=None, help="무선 인터페이스 (설명 일부, 외장 어댑터용)")
    s.add_argument("--min-rssi", type=int, default=None, help="후보 신호 기준 dBm (기본 설정 파일 값)")
    s.add_argument("--no-scan", action="store_true", help="새로 스캔하지 않고 Windows 의 최근 결과 사용")
    s.add_argument("--switch-config", default=None, help="실험 설정 파일 (기본 config/wifi_switch.json)")
    s.add_argument("--save", nargs="?", const="reports/experimental", default=None,
                   help="원본(BSS·IE 포함)을 JSON 으로 저장 (기본 reports/experimental)")
    s.add_argument("-v", "--verbose", action="store_true", help="점수 내역과 BSSID 별 정보")
    s.set_defaults(func=cmd_wifi_scan)
