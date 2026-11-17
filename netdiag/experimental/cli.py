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


def add_parsers(sub):
    s = sub.add_parser("wifi-scan", help="(실험) 주변 Wi-Fi 연결 전 평가 · 후보 순위")
    s.add_argument("--interface", default=None, help="무선 인터페이스 (설명 일부, 외장 어댑터용)")
    s.add_argument("--min-rssi", type=int, default=None, help="후보 신호 기준 dBm (기본 설정 파일 값)")
    s.add_argument("--no-scan", action="store_true", help="새로 스캔하지 않고 Windows 의 최근 결과 사용")
    s.add_argument("--switch-config", default=None, help="실험 설정 파일 (기본 config/wifi_switch.json)")
    s.add_argument("--save", nargs="?", const="reports/experimental", default=None,
                   help="원본(BSS·IE 포함)을 JSON 으로 저장 (기본 reports/experimental)")
    s.add_argument("-v", "--verbose", action="store_true", help="점수 내역과 BSSID 별 정보")
    s.set_defaults(func=cmd_wifi_scan)
