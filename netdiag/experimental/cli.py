"""실험 기능 CLI (python -m netdiag wifi-scan ...). 화면(ui/)에는 붙이지 않는다."""
import datetime as dt
import json
import os
import sys
import time
import unicodedata

from netdiag.experimental.scan import build_candidates, load_switch_config, group_targets, merge_recent, router_key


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
    remember_scan(args, rows)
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


_SCAN_CACHE = {}   # 어댑터(guid)마다 최근 본 공유기·네트워크 (scan.merge_recent). 화면·probe·switch 처럼 한 프로세스에서 여러 번 스캔할 때


def _recent(it, bss, nets, cfg):
    """이번 스캔 + 최근 scan_keep_sec 안에 본 것 (0 이면 이번 스캔만)."""
    keep = cfg.get("scan_keep_sec", 90)
    if not keep:
        return bss, nets
    return merge_recent(_SCAN_CACHE.setdefault(it.get("guid_str") or str(it["guid"]), {}), bss, nets, time.time(), keep)


def _scan_rows(wlan_desc, cfg, do_scan=True):
    from netdiag.experimental.wlanapi import Wlan, pick_interface
    with Wlan() as w:
        it = pick_interface(w.interfaces(), wlan_desc)
        if it is None:
            return None, []
        if do_scan:
            w.scan(it["guid"], cfg["scan_wait_sec"])
        bss, nets = _recent(it, w.bss_list(it["guid"]), w.available_networks(it["guid"]), cfg)
        return it, build_candidates(bss, nets, cfg)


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


def missing_adapter_message(name, others, problems):
    """어댑터를 못 찾았을 때 안내 (순수 함수). others: [(이름, 설명)] 지금 보이는 다른 무선 어댑터,
    problems: 드라이버가 없거나 문제가 있는 장치 이름."""
    lines = [f"무선 인터페이스 '{name}' 를 찾지 못했어요."]
    if others:
        lines.append("  지금 보이는 무선 어댑터: " + ", ".join(f"'{n}' ({d or '설명 없음'})" for n, d in others))
        lines.append("  외장 어댑터는 다른 USB 포트에 꽂으면 이름이 바뀔 수 있어요. 위 이름으로 다시 실행해 주세요.")
    if problems:
        lines.append("  꽂혀 있지만 드라이버가 없거나 문제가 있는 장치: " + ", ".join(problems))
        lines.append("  → 어댑터 드라이버를 설치하거나, 뽑았다가 다시 꽂아 주세요.")
    elif not others:
        lines.append("  무선 어댑터가 하나도 안 보여요. 외장 어댑터가 꽂혀 있는지 확인해 주세요.")
    return "\n".join(lines)


def measure_problem(w, ssid):
    """측정이 끝난 뒤 어댑터 상태로 그 측정을 믿을 수 있는지 (순수 함수). 문제면 이유, 괜찮으면 None.
    w: 측정 직후 wifi_state (빈 dict = 어댑터가 사라짐)."""
    if not w:
        return "측정 어댑터가 사라짐 (빠졌거나 꺼짐)"
    if not w.get("connected") or w.get("ssid") != ssid:
        return "측정 중 연결이 끊기거나 바뀜"
    return None


def _require_adapter(name, exclude=None):
    """시작할 때 어댑터 확인: 없으면 이유를 알려 주고 끝, 무선이 꺼져 있으면 끝. 반환: wifi_state."""
    from netdiag.experimental import probe_live as pl
    st = pl.wifi_state(name)
    if not st:
        others = [(i["interface"], i.get("description")) for i in pl.wifi_interfaces()
                  if i.get("interface") not in (name, exclude)]
        sys.exit(missing_adapter_message(name, others, pl.problem_net_devices()))
    radio = pl.radio_state(st.get("description"))
    if radio in pl.RADIO_OFF_KO:
        sys.exit(f"'{name}' ({st.get('description')}): {pl.RADIO_OFF_KO[radio]}. 켜고 다시 실행해 주세요.")
    return st


def _trace_text(trace):
    """연결 기록 [(초, SSID, 사건)] → '0.0 요청 · 1.5 - · 4.6 home · 5.1 요청 …' (같은 상태가 이어지면 처음만)."""
    out, last = [], object()
    for t, ssid, ev in trace or []:
        if ev:
            out.append(f"{t} {ev}")
            last = object()
        elif ssid != last:
            out.append(f"{t} {ssid or '-'}")
            last = ssid
    return " · ".join(out)


def _track(created, iface, prof):
    """임시 프로필을 만들었다고 적는다 (이번 실행 목록 + 못 지우면 다음 실행이 지우도록 pending 기록)."""
    from netdiag.experimental import pending, probe_live as pl
    created.append((iface, prof))
    pending.add_profile(pl.wifi_state(iface).get("guid"), iface, prof)


def cleanup_leftovers(path=None):
    """지난 실행에서 외장이 빠져 못 되돌린 우선순위·못 지운 임시 프로필을 정리한다.
    어댑터가 아직 없으면 기록은 남겨 두고 알려만 준다."""
    from netdiag.experimental import elevate, pending, probe_live as pl
    data = pending.load(path)
    for m in data["metrics"]:
        name = pl.alias_of_guid(m["guid"])
        label = m.get("description") or m.get("alias")
        if not name:
            print(f"※ 지난번에 '{label}' 우선순위를 원래대로 못 돌렸어요. 그 어댑터를 꽂고 다시 실행하면 돌려요.")
            continue
        if pending.metrics_match(elevate.current_metrics(name), m["original"]):
            pending.drop_metric(m["guid"], path)
            continue
        print(f"※ 지난번에 못 되돌린 '{name}' 우선순위를 원래대로 돌려요 (관리자 권한 요청)…", end="", flush=True)
        ok, note = elevate.restore_metrics(name, m["guid"], m["original"])
        print(f" {note}")
        if ok:
            pending.drop_metric(m["guid"], path)
    left = 0
    for p in data["profiles"]:
        name = pl.alias_of_guid(p["guid"])
        if not name:
            left += 1
            continue
        if p["name"] in pl.profile_names(name):
            pl.delete_profile(name, p["name"])
        if p["name"] not in pl.profile_names(name):
            pending.drop_profile(p["guid"], p["name"], path)
        else:
            left += 1
    if left:
        print(f"※ 지난번에 못 지운 임시 프로필 {left}개가 있어요 (그 어댑터를 꽂고 다시 실행하면 지워요).")


def main_conflict(args, cfg, act=None):
    """메인 기능(진단·기준점 측정)과 겹치는지 보고 맞춘다. 반환: 지금 하면 안 되는 이유 또는 None.
    진단 중 외장 측정이면 외부 ping 대상을 진단과 다르게 바꾼다 (cfg['probe']['ext_host'], 바꾸면 한 줄 출력)."""
    from netdiag.experimental import cause
    if act is None:
        act = getattr(args, "main_act", None)    # 화면(Engine)에서 부르면 Engine 이 지금 상태를 넘김 (DB 를 안 읽음)
    if act is None:
        act = cause.main_activity(cause.main_db_path(getattr(args, "db", None)))
    if cause.live_experiment(cause.main_db_path(getattr(args, "db", None))):   # 다른 창의 실험도 (화면 Engine 은 모름)
        return cause.EXPERIMENT_BUSY
    why = cause.busy_reason(act, uses_internal=not getattr(args, "probe_iface", None))
    if why or not (act and act.get("live")):
        return why
    want = cfg["probe"]["ext_host"]
    alt = cause.avoid_target(want, act.get("ext_target"))
    if alt != want:
        cfg["probe"]["ext_host"] = alt
        print(f"※ 메인 진단이 외부 ping 을 {want} 로 하고 있어서 실험 측정은 {alt} 로 재요 (같은 대상을 동시에 치면 서로 손실)")
    return None


def _targets(args, cfg, alias, st0):
    """스캔해서 잴 후보를 고른다 (부작용: 스캔 기억). 반환: (targets, skipped, rows).
    _prepare 와 wifi-dual(문제 때만 방식)의 도중 찾기가 같이 쓴다 (도중에는 _prepare 를 부르면 안 됨:
    cleanup_leftovers 가 지금 쓰고 있는 우선순위 기록·임시 프로필을 '지난번 것'으로 보고 정리해 버림)."""
    from netdiag.experimental.wlanapi import WlanError
    pc = cfg["probe"]
    try:
        _, rows = _scan_rows(st0.get("description"), cfg, not args.no_scan)
    except WlanError as e:
        raise RuntimeError(f"Wi-Fi 정보를 읽지 못했어요: {e}")
    remember_scan(args, rows)
    by_profile = {r["profile"]: r for r in rows if r["profile"]}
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
                targets, (st0.get("band") or "").replace("GHz", "").strip() if st0.get("connected") else None)
        targets = targets[:args.max or pc["max_networks"]]
    return targets, skipped, rows


def _prepare(args, cfg, announce=True):
    """인터페이스·후보 목록. (alias, orig_ssid, orig_profile, targets, route)
    announce=False: 지금 잴 게 아니라 후보를 미리 볼 뿐 (wifi-dual 문제 때만 방식) → 후보가 없어도 끝내지 않음."""
    from netdiag.experimental import probe_live as pl
    from netdiag.experimental.wlanapi import WlanError
    pc = cfg["probe"]
    alias = args.iface
    busy = main_conflict(args, cfg)
    if busy:
        sys.exit(busy)
    cleanup_leftovers()
    st0 = _require_adapter(alias, exclude=args.probe_iface)
    orig_ssid = st0.get("ssid") if st0.get("connected") else None
    try:
        targets, skipped, rows = _targets(args, cfg, alias, st0)
    except RuntimeError as e:
        sys.exit(str(e))
    orig_profile = next((r["profile"] for r in rows if r["connected"]), None)
    if not targets and announce:
        sys.exit("잴 네트워크가 없어요. (wifi-scan 으로 후보를 확인해 주세요)")
    route = pl.default_route()
    print(f"인터페이스: {alias} ({st0.get('description')}) · 지금 {orig_ssid or '연결 안 됨'}")
    if args.probe_iface:
        if args.probe_iface == alias:
            sys.exit("--probe-iface 는 --iface 와 다른 어댑터여야 해요.")
        ps = _require_adapter(args.probe_iface, exclude=alias)
        print(f"측정 어댑터: {args.probe_iface} ({ps.get('description')}) · 지금 "
              f"{ps.get('ssid') if ps.get('connected') else '연결 안 됨'} → {alias} 연결은 끊지 않고 재요")
    elif route == alias:
        print("※ 이 인터페이스가 기본 인터넷 경로예요. 재는 동안 인터넷이 잠깐씩 끊겨요.")
    for r, reps in skipped:
        print(f"  (건너뜀) {r['ssid']}: 같은 공유기·대역이라 {', '.join(reps)} 결과로 대신해요")
    if announce:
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


def _line_of(src_ip, ref_ip, isp_cache, salt=None):
    """후보 연결(출발 주소 src_ip)의 회선: {isp, same_as_current, line_id}. 공인 IP 는 저장하지 않는다 (개인정보, 메모리에서
    비교만). same_as_current: 공인 IP 가 지금 네트워크와 같으면 True(같은 회선), 다르면 False, 모르면 None.
    line_id: 네트워크 기억용 솔트 해시 (salt 가 있을 때만, IP 로 되돌릴 수 없음)."""
    from netdiag import lineinfo
    from netdiag.experimental.netmemo import line_id
    ip = lineinfo.public_ip(src_ip).get("ip") if src_ip else None
    if not ip:
        return {"isp": None, "same_as_current": None, "line_id": None}
    if ip not in isp_cache:
        isp_cache[ip] = lineinfo.isp_of(ip)[0]
    return {"isp": isp_cache[ip], "same_as_current": lineinfo.same_line({"public_ip": ip}, {"public_ip": ref_ip}),
            "line_id": line_id(salt, ip) if salt else None}


def remember_scan(args, rows):
    """스캔 결과를 연결 없이 바로 네트워크 기억에 (--no-memo 면 안 함). 오래 안 본 네트워크는 정리."""
    memo = _memo(args)
    if memo is None:
        return
    from netdiag.experimental import netmemo
    netmemo.remember_scan_rows(memo, rows)
    netmemo.prune(memo)
    netmemo.save(memo)


def _row_router(r):
    return router_key((r.get("best") or {}).get("bssid"))


def _memo(args):
    """네트워크 기억 (netmemo). --no-memo 면 None (안 읽고 안 남김)."""
    if getattr(args, "no_memo", False):
        return None
    from netdiag.experimental import netmemo
    return netmemo.load()


def _run_probes(alias, targets, cfg, args, t_start, created):
    """후보마다 연결 → 측정. 원래 네트워크로 돌아가는 건 부르는 쪽에서.
    열린 Wi-Fi 는 임시 프로필을 만들고 created 에 넣는다 (부르는 쪽에서 지움)."""
    from netdiag.experimental import probe_live as pl
    from netdiag.experimental.probe import align_download, extend_allowed, extend_cfg, summarize, postscore
    pc = cfg["probe"]
    meas = args.probe_iface or alias
    have = set(pl.profile_names(meas)) if meas != alias else None
    results = []
    # 같은 회선 가리기: 지금 네트워크(내장)의 공인 IP 를 먼저 알아 두고 후보마다 비교 (lineinfo, 요청 1번씩)
    from netdiag import lineinfo
    from netdiag.experimental import netmemo
    src0 = pl.ip_config(alias)[0]
    ref_ip = lineinfo.public_ip(src0).get("ip") if src0 else None
    isp_cache = {}
    memo = _memo(args)
    salt = memo["salt"] if memo else None
    adapter = pl.wifi_state(meas).get("description")
    step = getattr(args, "on_step", None) or (lambda _d: None)   # 화면용 진행 (2026-11-25): 잴 목록 → 지금 재는 Wi-Fi
    step({"phase": "plan", "ssids": [r["ssid"] for r in targets]})
    for i_r, r in enumerate(targets):
        if time.perf_counter() - t_start > pc["budget_sec"]:
            print(f"  {r['ssid']}: 시간 제한({pc['budget_sec']}초)으로 건너뜀")
            continue
        busy = main_conflict(args, cfg)                  # 재는 도중에 메인 기능이 시작했을 수 있음
        if busy:
            print(f"  {busy} → 남은 후보는 건너뛰어요.")
            break
        if not pl.wifi_state(meas):
            why = "측정 어댑터가 사라짐 (빠졌거나 꺼짐)"
            print(f"  측정 어댑터({meas})가 사라졌어요. 남은 후보는 건너뛰어요.")
            results.append({"ssid": r["ssid"], "profile": r["profile"], "open": r["open"], "prescore": r["prescore"],
                            "measured_on": meas, "was_connected": r["connected"], "connect_ok": False,
                            "connect_sec": 0.0, "note": why, "invalid": why})
            break
        known_bad = memo and meas != alias and netmemo.known_unconnectable(memo, r["ssid"], _row_router(r), adapter)
        if known_bad:
            print(f"  {r['ssid']}: 건너뜀 (지난번에 이 측정 어댑터로 못 붙음: {known_bad}, 저장된 정보. 다시 시도하려면 --no-memo)")
            results.append({"ssid": r["ssid"], "profile": r["profile"], "open": r["open"], "prescore": r["prescore"],
                            "measured_on": meas, "was_connected": r["connected"], "connect_ok": False,
                            "connect_sec": 0.0, "note": f"저장된 정보: {known_bad}", "from_memo": True})
            continue
        step({"phase": "start", "i": i_r + 1, "n": len(targets), "ssid": r["ssid"]})
        print(f"  {r['ssid']}{' (열린 Wi-Fi)' if r['open'] else ''} 연결 중…", end="", flush=True)
        prof, note = r["profile"], ""
        if r["open"] and not prof:
            prof = pl.add_open_profile(meas, r["ssid"])
            if prof:
                _track(created, meas, prof)
            else:
                note = "임시 프로필을 못 만듦"
        elif have is not None and prof not in have:
            copied, why = pl.copy_profile(alias, meas, prof)
            if copied:
                _track(created, meas, prof)
                have.add(prof)
            else:
                prof, note = None, why or "측정 어댑터로 프로필을 복사하지 못함"
                if memo is not None and why:       # 보안 방식·Enterprise 처럼 다시 해도 같은 이유만 기억
                    netmemo.remember_unconnectable(memo, r["ssid"], _row_router(r), adapter, why)
        already = pl.wifi_state(meas).get("ssid") == r["ssid"]
        trace = []
        if not prof:
            ok, csec, (ip, gw, dns) = False, 0.0, (None, None, None)
        else:
            ok, csec, (ip, gw, dns), note = pl.connect(meas, prof, r["ssid"], pc["connect_timeout_sec"], trace=trace)
        rec = {"ssid": r["ssid"], "profile": prof if meas == alias else r["profile"], "open": r["open"],
               "prescore": r["prescore"],
               "pre_best": {k: v for k, v in (r["best"] or {}).items() if k != "ies"}, "measured_on": meas,
               "was_connected": r["connected"], "connect_ok": ok, "connect_sec": round(csec, 2), "note": note,
               "connect_trace": trace}
        results.append(rec)
        if not ok:
            print(f" 건너뜀 ({note})" if not prof else f" 실패 ({note}, {csec:.1f}초)")
            if prof and args.verbose:
                print(f"    연결 기록: {_trace_text(trace)}")
            continue
        metered = pl.is_metered(prof)
        t_m = time.perf_counter()
        portal = _try_portal(ip, cfg, args)
        can_extend = extend_allowed(time.perf_counter() - t_start, len(targets) - i_r - 1, pc)
        raw = pl.measure(ip, gw, dns, cfg, download=not args.no_download and not metered, fresh=not already,
                         can_extend=can_extend)
        raw["wifi"] = pl.wifi_state(meas)
        raw["connect_sec"] = None if already else round(csec, 2)
        m = summarize(raw)
        score, parts = postscore(m, cfg)
        w = raw["wifi"] or {}
        radio = (router_key(w.get("bssid")), (w.get("band") or "").replace("GHz", "").strip())
        same = next((x["ssid"] for x in results if x.get("radio") == radio), None) if radio[0] else None
        rec.update(ip=ip, gateway=gw, dns=dns, metered=metered, measure_sec=round(time.perf_counter() - t_m, 2),
                   metrics=m, postscore=score, parts=parts, raw=raw, radio=radio, same_radio_as=same, portal=portal)
        bad = measure_problem(w, r["ssid"])
        if bad:
            rec.update(invalid=bad, postscore=None)
            print(f" {bad} → 이 결과는 비교에서 빼요")
            if not w:
                print(f"  측정 어댑터({meas})가 사라졌어요. 남은 후보는 건너뛰어요.")
                break
            continue
        if not m["internet"]:
            print(" 로그인 필요 (자동 동의 못 함, 공유기 구간만 참고)" if portal
                  else " 인터넷 안 됨")
        else:
            print(f" {'이미 연결' if already else f'{csec:.1f}초'} · 점수 {score} · "
                  f"다운 {_fmt(m['dl_mbps'], 'Mbps')} · 외부 {_fmt(m['ext_p50'], 'ms')} · "
                  f"공유기 p90 {_fmt(m['gw_p90'], 'ms', 1)} · 사용 중 {_fmt(m.get('ext_load_p50'), 'ms')}")
        if raw.get("extended"):
            print(f"    ※ 평소 구간이 튀어서({raw['extended']}) {extend_cfg(pc)['sec']}초 더 측정했습니다 (점수는 합친 구간 기준)")
        if m["internet"]:
            rec["line"] = _line_of(ip, ref_ip, isp_cache, salt)
            ln = rec["line"]
            if memo is not None:
                netmemo.remember_line(memo, r["ssid"], radio[0], ln["line_id"], ln["isp"])
                netmemo.remember_score(memo, r["ssid"], radio[0], score)
            if ln["isp"] or ln["same_as_current"] is not None:
                line_txt = {True: "지금과 같은 회선", False: "다른 회선", None: "같은 회선인지 모름"}[ln["same_as_current"]]
                print(f"    회선: {ln['isp'] or '통신사 모름'} · {line_txt}")
        if m["internet"] and m.get("dl_mbps") is None and m.get("dl_error") and not args.no_download:
            print(f"    ※ {m['dl_error']}")
        if same:
            print(f"    ※ {same} 와 같은 공유기·대역이었어요")
    note = align_download(results, cfg)
    if note:
        print(f"  ※ {note}")
    if memo is not None:
        netmemo.save(memo)
    return results


def _restore(alias, orig_profile, orig_ssid, cfg):
    """alias 를 원래 네트워크로. 원래 연결이 없었으면(측정 어댑터) 연결을 끊는다."""
    from netdiag.experimental import probe_live as pl
    cur = pl.wifi_state(alias)
    if not cur:
        print(f"{alias}: 어댑터가 없어서(빠졌거나 꺼짐) 원래 네트워크로 되돌리지 못했어요")
        return False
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
    from netdiag.experimental import pending, probe_live as pl
    if keep in created:  # 갈아탄 네트워크의 프로필은 일부러 남긴다
        pending.drop_profile(pl.wifi_state(keep[0]).get("guid"), keep[1])
    gone = [c for c in created if c != keep]
    done, left = 0, 0
    for iface, p in gone:
        st = pl.wifi_state(iface)
        if not st:
            left += 1  # 어댑터가 빠짐: pending 기록이 남아 다음 실행 때 지운다
            continue
        pl.delete_profile(iface, p)
        if p in pl.profile_names(iface):
            left += 1
        else:
            done += 1
            pending.drop_profile(st.get("guid"), p)
    if done:
        print(f"임시 프로필 {done}개를 지웠어요.")
    if left:
        print(f"임시 프로필 {left}개는 못 지웠어요 (어댑터가 빠졌거나 지우기 실패). 다음에 실행할 때 지워요.")


def _print_results(results, total, verbose):
    print(f"\n결과 (총 {total:.0f}초)")
    cols = [("SSID", 24, "l"), ("사전점수", 9, "r"), ("측정점수", 9, "r"), ("대역", 5, "r"), ("링크", 7, "r"),
            ("다운", 8, "r"), ("외부", 7, "r"), ("공유기90", 9, "r"), ("손실", 6, "r"), ("사용중", 7, "r"),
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
            _fmt(loss, "%"), _fmt(m.get("ext_load_p50"), "ms"), _fmt(m.get("dns_ms"))]))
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


def _measure_phase(alias, targets, cfg, args, t_start, created, then=None, probe_first=True):
    """측정 단계. --probe-iface 면 그 어댑터로 재고(메트릭 보호 → 끝나면 그 어댑터만 원래대로),
    아니면 alias 로 잰다 (alias 복구는 부르는 쪽).
    then(results, ctx): 측정 직후, 측정 어댑터를 정리하기 전에 부른다 (갈아타기).
    ctx = {"meas", "guard", "p_prof", "p_ssid"} (--probe-iface 일 때, p_*: 측정 어댑터의 원래 연결) 또는 None.
    probe_first=False: 먼저 재지 않고 바로 then([], ctx) (wifi-dual 문제 때만 방식: 메트릭 보호만 켜 둠)."""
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
    guard = (MetricGuard(meas, getattr(args, "guard_metric", None) or cfg.get("probe_iface_metric", 500),
                         guid=ps.get("guid"), description=ps.get("description"),
                         force=getattr(args, "guard_force", False)) if not args.no_metric_guard else None)
    if guard:
        print("측정 어댑터 우선순위를 낮추려고 관리자 도우미를 띄워요 (작업 도우미가 없으면 UAC)…", flush=True)
        guard.__enter__()
        print(f"  {guard.note}")
        if not guard.active and "이미" not in guard.note:
            print("  ※ 재는 동안 인터넷 트래픽 일부가 측정 어댑터로 갈 수 있어요")
    try:
        # 시간 제한은 UAC 를 기다린 뒤부터 (UAC 창을 늦게 누르면 후보를 다 건너뛰던 문제, 2026-11-19 집)
        results = (_run_probes(alias, targets, cfg, args, time.perf_counter(), created) if probe_first else [])
        if then:
            then(results, {"meas": meas, "guard": guard, "p_prof": p_prof, "p_ssid": p_ssid})
    finally:
        print()
        _restore(meas, p_prof, p_ssid, cfg)
        if guard:
            guard.__exit__(None, None, None)
            if guard.active:
                print(f"{meas}: 우선순위를 원래대로 돌렸어요" if guard.restored else f"※ {guard.note}")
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


def _band(v):
    return (v or "").replace("GHz", "").replace(" ", "").strip() or None


def cause_targets(targets, mode, cur_router, cur_band):
    """진단 판정 방식(mode)으로 후보를 거른다. 지금 연결된 네트워크는 항상 남긴다 (비교 기준).
    반환: (남길 후보, [(후보, 뺀 이유)])"""
    from netdiag.experimental.cause import exclusion
    from netdiag.experimental.scan import _row_router_bands
    keep, out = [], []
    for r in targets:
        if not r.get("connected"):
            rk, bands = _row_router_bands(r)
            why = exclusion(mode, rk, {_band(b) for b in bands}, cur_router, cur_band)
            if why:
                out.append((r, why))
                continue
        keep.append(r)
    return keep, out


def mark_cause_exclusions(results, mode, cur_router, cur_band):
    """측정 뒤 한 번 더 확인: 실제로 붙은 공유기·대역(rec['radio'])과 회선 문제면 공인 IP(rec['line']).
    (스캔의 BSSID 추정이 틀렸거나, 듀얼 SSID 가 지금과 같은 대역에 붙었거나, 공유기는 달라도 같은 회선인 경우)
    반환: [(SSID, 뺀 이유)]"""
    from netdiag.experimental.cause import exclusion, line_exclusion
    out = []
    for r in results:
        if r.get("was_connected") or r.get("excluded"):
            continue
        why = None
        if r.get("radio"):
            rk, band = r["radio"]
            why = exclusion(mode, rk, {_band(band)}, cur_router, cur_band)
        why = why or line_exclusion(mode, (r.get("line") or {}).get("same_as_current"))
        if why:
            r["excluded"] = why
            out.append((r["ssid"], why))
    return out


def current_line_id(memo, alias):
    """지금 alias(내장)의 회선 해시 (공인 IP 를 물어 솔트 해시). 모르면 None. 네트워크 요청 1번."""
    from netdiag import lineinfo
    from netdiag.experimental import netmemo
    from netdiag.experimental import probe_live as pl
    if not memo:
        return None
    src = pl.ip_config(alias)[0]
    return netmemo.line_id(memo["salt"], lineinfo.public_ip(src).get("ip") if src else None)


def line_memo_split(targets, memo, cur_lid, now=None):
    """후보(지금 연결 빼고)를 네트워크 기억으로 나눈다 (순수 함수): (같은 회선, 다른 회선, 모름) SSID 목록."""
    from netdiag.experimental import netmemo
    same, other, unknown = [], [], []
    for r in targets:
        if r.get("connected"):
            continue
        k = netmemo.known_line(memo, r["ssid"], _row_router(r), now) if memo and cur_lid else None
        (unknown if not k else same if k[0] == cur_lid else other).append(r["ssid"])
    return same, other, unknown


def only_same_line(targets, memo, cur_lid, now=None):
    """기억상 후보가 모두 지금과 같은 회선인지 (순수 함수). 그러면 SSID 목록, 아니면(다른 회선·모르는 후보가 있거나 후보 없음) None.
    회선 문제 + 내장만일 때 '갈 곳이 없을 가능성이 높아요. 그래도 잴까요?' 를 묻는 데 쓴다 (12-02 사용자 결정).
    **후보를 빼지는 않는다** (11-21 결정: 회선은 바뀔 수 있음, 아래 memo_line_order). 외장이면 재는 비용이 없어서 안 묻는다."""
    same, other, unknown = line_memo_split(targets, memo, cur_lid, now)
    return same if same and not other and not unknown else None


SAME_LINE_ASK = ("주변 Wi-Fi 가 모두 지난번에 지금과 같은 회선이었습니다 ({ssids}). 회선 문제라 갈아탈 곳이 없을 가능성이 높고, "
                 "내장 어댑터로 재면 후보마다 인터넷이 잠깐씩 끊깁니다.")


def memo_line_order(targets, memo, alias, cur_lid=None, now=None):
    """회선 문제일 때 재는 순서만 정한다 (**빼지 않음**, 2026-11-21 사용자 결정): 지난번에 지금과 다른 회선이었던 후보 →
    모르는 후보 → 지난번에 같은 회선이었던 후보. 같은 무리 안에서는 원래 순서(사전 점수). 지금 연결은 맨 앞 그대로.
    빼지 않는 이유: 회선은 바뀔 수 있다 (핫스팟 Wi-Fi 공유를 껐다 켬, 예비 회선으로 넘어간 공유기). 기억만 보고 빼면 막상
    필요할 때 유일한 탈출구를 재지도 않고, 재지 않으니 기억도 안 고쳐진다. 같은 회선 판단은 늘 실제 측정으로 한다.
    cur_lid 를 안 주면 지금 내장의 공인 IP 를 물어 해시한다. 반환: (순서 바꾼 후보, {SSID: 참고 문구})"""
    from netdiag.experimental import netmemo
    if not memo:
        return targets, {}
    if cur_lid is None:
        cur_lid = current_line_id(memo, alias)
    if not cur_lid:
        return targets, {}
    hints, rank = {}, {}
    for i, r in enumerate(targets):
        k = None if r.get("connected") else netmemo.known_line(memo, r["ssid"], _row_router(r), now)
        if k:
            same = k[0] == cur_lid
            hints[r["ssid"]] = (f"지난번엔 지금과 {'같은' if same else '다른'} 회선이었어요 "
                                f"({k[1] or '통신사 모름'}, {netmemo.age_text(k[2])})" + (" → 뒤에 재요" if same else ""))
        rank[id(r)] = (0 if r.get("connected") else (3 if k and k[0] == cur_lid else 1 if k else 2), i)
    return sorted(targets, key=lambda r: rank[id(r)]), hints


def _cause_setup(args, alias):
    """--cause / 최근 진단 → {verdict, mode, reason, source}. 모르는 값이면 끝."""
    from netdiag.experimental import cause, probe_live as pl
    if args.cause == "none":
        mode, reason = cause.DEFAULT
        return {"verdict": None, "mode": mode, "reason": reason, "source": "--cause none"}
    if args.cause == "auto":
        db = cause.main_db_path(getattr(args, "db", None))
        if not os.path.exists(db):
            verdict, source = None, f"진단 DB 가 없어요 ({db}). 진단을 다른 폴더에서 켰다면 --db 로 그 DB 를 알려 주세요"
        else:
            cur = pl.wifi_state(alias)
            verdict, src = cause.usable_diagnosis(cause.latest_diagnosis(db), cur.get("ssid"), cause.now())
            source = f"최근 진단 ({src})" if verdict else src
    else:
        verdict = cause.resolve_cause(args.cause)
        if not verdict:
            sys.exit(f"--cause '{args.cause}' 를 모르겠어요. 쓸 수 있는 값: auto, none, "
                     + ", ".join(cause.ALIASES) + " 또는 판정 이름")
        source = "--cause"
    mode, reason = cause.policy_for(verdict)
    return {"verdict": verdict, "mode": mode, "reason": reason, "source": source}


def cmd_wifi_switch(args):
    """③ 후보를 재고, 지금 네트워크보다 확실히 좋으면 갈아탄다. 아니면 원래대로."""
    if sys.platform != "win32":
        sys.exit("wifi-switch 는 Windows 에서만 돼요.")
    from netdiag.experimental import probe_live as pl
    from netdiag.experimental.probe import choose_switch
    cfg = load_switch_config(args.switch_config)
    if args.min_gain is not None:
        cfg["switch"]["min_gain_pct"] = args.min_gain
    if args.min_gain_abs is not None:
        cfg["switch"]["min_gain_abs"] = args.min_gain_abs
    from netdiag.experimental import cause
    from netdiag.experimental.scan import router_key
    alias, orig_ssid, orig_profile, targets, route = _prepare(args, cfg)
    cz = _cause_setup(args, alias)
    print(f"진단 판정: {cz['verdict'] or '없음'} · {cz['source']}\n  → {cz['reason']}")
    if cz["mode"] == cause.STAY:
        print("갈아타지 않고 끝내요. (판정과 상관없이 재 보려면 --cause none)")
        return
    w0 = pl.wifi_state(alias)
    cur_router, cur_band = router_key(w0.get("bssid")), _band(w0.get("band"))
    targets, dropped = cause_targets(targets, cz["mode"], cur_router, cur_band)
    for r, why in dropped:
        print(f"  (빼요) {r['ssid']}: {why}")
    if cz["mode"] == cause.OTHER_LINE:
        memo = _memo(args)
        cur_lid = current_line_id(memo, alias)
        targets, hints = memo_line_order(targets, memo, alias, cur_lid=cur_lid)
        for ssid, h in hints.items():
            print(f"  (참고) {ssid}: {h}")
        same = None if args.probe_iface else only_same_line(targets, memo, cur_lid)
        if same and not args.force:
            print(SAME_LINE_ASK.format(ssids=", ".join(same)))
            ans = ""
            if sys.stdin and sys.stdin.isatty():
                try:
                    ans = input("그래도 재시겠습니까? [y/N] ").strip().lower()
                except EOFError:
                    ans = ""
            else:
                print("(확인할 수 없는 실행이라 재지 않습니다. 그래도 재려면 --force)")
            if ans not in ("y", "yes", "예", "ㅇ"):
                print("재지 않고 그대로 둡니다.")
                return
    if not any(not r.get("connected") for r in targets):
        print("판정에 맞는 다른 후보가 없어서 그대로 둬요.")
        return
    print()
    t_start = time.perf_counter()
    st = {"results": [], "decision": None, "switched": False, "seamless": None}
    final, created = {}, []

    def then(results, ctx):
        st["results"] = results
        for ssid, why in mark_cause_exclusions(results, cz["mode"], cur_router, cur_band):
            print(f"  ※ 재 보니 {ssid} 는 {why}라 비교에서 빼요")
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
                           "cause": dict(cz, dropped=[(r["ssid"], why) for r, why in dropped]),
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
            _track(created, alias, best["profile"])
    if not best["profile"]:
        print(" 실패: 프로필이 없어요")
        return False
    trace = []
    ok, csec, (ip, _, _), note = pl.connect(alias, best["profile"], best["ssid"],
                                            cfg["probe"]["connect_timeout_sec"], trace=trace)
    net = ok and pl.internet_ok(ip)
    if ok and not net and (best.get("portal") or {}).get("login"):
        _try_portal(ip, cfg, args)
        net = pl.internet_ok(ip)
    print(f" {'완료' if net else '실패: ' + (note or '인터넷 확인 실패')} ({csec:.1f}초)"
          + (f" · {note}" if net and note else ""))
    if (not ok or note) and args.verbose:
        print(f"    연결 기록: {_trace_text(trace)}")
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
    trace = []
    ok, csec, (ip, _, _), note = pl.connect(meas, ext_prof, best["ssid"], cfg["probe"]["connect_timeout_sec"],
                                            trace=trace)
    if not ok or not pl.internet_ok(ip):
        print(" 실패")
        if args.verbose:
            print(f"    연결 기록: {_trace_text(trace)}")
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
                busy = main_conflict(args, cfg)
                if busy:
                    raise MainBusy(busy)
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
                bad = measure_problem(raw["wifi"], r["ssid"])
                if bad:  # 손실투성이 측정이 짧은/긴 비교를 흐리지 않게 뺀다
                    rec.update(raw={"internet": False}, invalid=bad)
                    print(f" {bad} → 이 결과는 빼요")
                    if not raw["wifi"]:
                        raise AdapterGone(alias)
                    continue
                rec["raw"] = raw
                ls, lm = bench.score_cut(raw, cfg)
                ss, _ = bench.score_cut(raw, cfg, *cuts[0])
                print(f" 긴 {_fmt(ls, nd=1)} · 짧은({cuts[0][0]}+{cuts[0][1]}초) {_fmt(ss, nd=1)} · "
                      f"다운 {_fmt(lm['dl_mbps'], 'Mbps')} · 외부 {_fmt(lm['ext_p50'], 'ms')}"
                      + (f" · ※ {raw['dl_error']}" if lm["dl_mbps"] is None and raw.get("dl_error") else ""))
            if rnd < rounds and args.gap:
                # 쉬는 동안만 원래 네트워크로. gap 이 없으면 바로 다음 라운드라 돌아갈 필요가 없다
                # (점수에 연결 시간은 안 들어가서, 다음 라운드 첫 네트워크가 '이미 연결'이어도 결과는 같다)
                _restore(alias, orig_profile, orig_ssid, cfg)
                print(f"  {args.gap}초 쉬어요…")
                time.sleep(args.gap)
    except KeyboardInterrupt:
        print("\n중단했어요. 지금까지 잰 것만 정리해요.")
    except AdapterGone as e:
        print(f"  어댑터({e})가 사라졌어요. 지금까지 잰 것만 정리해요.")
    except MainBusy as e:
        print(f"  {e} → 멈추고 지금까지 잰 것만 정리해요.")
    finally:
        print()
        _restore(alias, orig_profile, orig_ssid, cfg)
    res = bench.analyze(records, cfg, cuts)
    text = bench.format_report(res, cuts, bc["idle_sec"], bc["dl_sec"])
    print(f"\n결과 (총 {(time.perf_counter() - t_start) / 60:.1f}분)\n" + text)
    _save(args, "bench", {"time": time.time(), "interface": alias, "default_route": route, "config": cfg,
                          "bench": bc, "orig_ssid": orig_ssid, "records": records, "analysis": res})


class AdapterGone(Exception):
    """재는 어댑터가 사라짐 (빠졌거나 꺼짐)."""


class MainBusy(Exception):
    """재는 도중에 메인 기능이 겹치는 측정(진단·기준점)을 시작함."""


def setup_status_text(st, names):
    """설치 상태 → 안내 줄들 (순수 함수). st: taskhelper.status(), names: {guid: 지금 이름 또는 None}."""
    if not st["registered"] and not st["files"]:
        return ["관리자 작업이 설치되어 있지 않아요. 외장으로 잴 때마다 UAC 창이 떠요.",
                "설치: python -m netdiag wifi-setup --probe-iface \"Wi-Fi 2\" (UAC 1번)"]
    lines = [f"관리자 작업: {'등록됨' if st['registered'] else '없음'} · 도우미 파일: {'있음' if st['files'] else '없음'}"]
    for g in st["guids"]:
        lines.append(f"  허용 어댑터: {names.get(g) or '지금 안 꽂힘'} ({g[:8]}…)")
    if st["registered"] and st["files"] and not st["script_current"]:
        lines.append("※ 설치된 도우미가 예전 버전이에요 (앱을 고친 뒤). 다시 설치할 때까지는 UAC 로 띄워요: wifi-setup 다시 실행")
    elif st["registered"] and st["files"]:
        lines.append("외장으로 잴 때 UAC 없이 우선순위를 바꿔요.")
    else:
        lines.append("※ 설치가 반쯤만 돼 있어요. wifi-setup 을 다시 실행하거나 --remove 로 지워 주세요")
    return lines


def cmd_wifi_setup(args):
    """관리자 작업(작업 스케줄러 도우미) 설치·제거·상태. 설치·제거는 UAC 한 번."""
    if sys.platform != "win32":
        sys.exit("wifi-setup 은 Windows 에서만 돼요.")
    from netdiag.experimental import probe_live as pl
    from netdiag.experimental import taskhelper
    st = taskhelper.status()
    if args.remove:
        if not st["registered"] and not st["files"]:
            print("설치된 관리자 작업이 없어요.")
            return
        print("관리자 작업과 도우미 파일을 지워요 (UAC 창이 떠요)…", flush=True)
        ok, why = taskhelper.remove()
        print("지웠어요. 이제 외장으로 잴 때 다시 UAC 창이 떠요." if ok else f"지우지 못했어요: {why}")
        return
    if args.status or not args.probe_iface:
        names = {g: pl.alias_of_guid(g) for g in st["guids"]}
        print("\n".join(setup_status_text(st, names)))
        if not args.status and not args.probe_iface:
            print("\n설치하려면 측정용 외장 어댑터를 알려 주세요: --probe-iface \"Wi-Fi 2\"")
        return
    w = _require_adapter(args.probe_iface)
    route = pl.default_route()
    if route == args.probe_iface:
        sys.exit(f"'{args.probe_iface}' 는 지금 인터넷이 나가는 어댑터예요. 측정용 외장 어댑터를 알려 주세요.")
    guids = sorted(set(st["guids"]) | {w.get("guid")})
    print("관리자 작업을 설치해요 (UAC 창이 한 번 떠요). 설치하면:")
    print(f"  - {taskhelper.install_dir()} 에 도우미(관리자만 고칠 수 있게)와 허용 어댑터 목록")
    print(f"  - 작업 스케줄러에 '{taskhelper.TASK_NAME}' (지금 사용자, 가장 높은 권한)")
    print(f"  - 허용 어댑터: {args.probe_iface} ({w.get('description')}){' 외 ' + str(len(guids) - 1) + '개' if len(guids) > 1 else ''}")
    print("  - 도우미가 하는 일은 허용 어댑터의 우선순위(메트릭) 바꾸기·되돌리기와, VPN 감시 중 Tailscale UDP(41641)")
    print("    수신 차단 규칙 'netdiag-ts-block' 넣고 지우기(끝나면 늘 지움)뿐입니다. 지우기: wifi-setup --remove")
    ok, why = taskhelper.install(guids)
    if not ok:
        sys.exit(f"설치하지 못했어요: {why}")
    st = taskhelper.status()
    print("설치했어요. 이제 외장으로 잴 때 UAC 창이 뜨지 않아요." if taskhelper.ready(w.get("guid"))
          else "설치는 끝났는데 확인이 안 돼요: " + " / ".join(setup_status_text(st, {})))


def _fmt_light(s):
    if not s or not s.get("n"):
        return "측정 중"
    p90 = "-" if s.get("p90") is None else f"{s['p90']:.0f}ms"
    return f"외부 p90 {p90} · 손실 {s['loss_pct']:.0f}%"


def cmd_wifi_dual(args):
    """이중 연결 (dual.py). 메인 진단이 문제를 확정하면 외장 어댑터 쪽으로 우선순위를 바꿔 새 연결을 예비로 보내고, 원래
    네트워크가 회복되면 되돌린다. --dry-run 이면 판단만 하고 우선순위는 안 바꿈.
    - 기본 = 문제 때만 (2026-11-22 사용자 결정, 처음 구상): 평소엔 내장(원래 네트워크)만 가볍게 지켜보고 외장은 쉰다. 문제가
      확정되면 그때 외장으로 원인에 맞는 후보를 재서 예비를 고르고, 붙여서 잠깐 잰 뒤 확실히 나으면 전환 (dual.OnDemand).
      전환한 뒤에만 예비를 계속 재고, 되돌리면 외장을 원래 상태로.
    - --standby = 예전 방식: 시작할 때 예비를 골라 붙여 두고 늘 잼 → 문제가 확정되면 약 10초 만에 전환 (dual.Controller)."""
    if sys.platform != "win32":
        sys.exit("wifi-dual 은 Windows 에서만 돼요.")
    if not args.probe_iface:
        sys.exit("예비용 외장 어댑터를 알려 주세요: --probe-iface \"Wi-Fi 2\"")
    from netdiag.config import load_config
    from netdiag.experimental import cause, dual, probe_live as pl
    from netdiag.experimental.elevate import bridge_metric, current_metrics
    cfg = load_switch_config(args.switch_config)
    main_cfg = load_config()
    dcfg = dict(dual.DEFAULT, **cfg.get("dual", {}))
    ready = bool(getattr(args, "ready", False))     # 미리 붙여 두기 + 보완 (화면의 '예비 연결', dual.Ready)
    standby = args.standby or ready
    if args.backup:
        args.profile = [args.backup]
    # 외장 평소 우선순위는 내장보다 확실히 낮게 (같은 값이면 어느 쪽으로 갈지 애매). 이중 연결은 도중에 우선순위를 바꿔야 해서
    # 이미 낮아도 도우미를 띄운다
    inner = [c["metric"] for c in current_metrics(args.iface)]
    args.guard_metric = max(cfg.get("probe_iface_metric", 500), (max(inner) + 10) if inner else 0)
    args.guard_force = True
    alias, orig_ssid, orig_profile, targets, route = _prepare(args, cfg, announce=standby)
    w0 = pl.wifi_state(alias)
    primary_radio = (router_key(w0.get("bssid")), _band(w0.get("band")))
    db = cause.main_db_path(args.db)
    if os.path.exists(db):
        print(f"진단 판정: {db} (진단이 꺼져 있거나 오래되면 직접 재서 일반 기준값으로 판정)")
    else:
        print("진단 DB 를 못 찾았어요 → 원래 네트워크를 직접 재서 일반 기준값(thresholds.json default_baseline)으로 판정해요"
              " (진단 화면 DB 가 다른 곳이면 --db)")
    print("방식: " + ("예비를 미리 붙여 두고, 문제인데 예비로 안 되거나 예비가 나빠지면 다시 찾아요 (--ready)" if ready
                     else "예비를 미리 붙여 두고 늘 재요 (--standby, 전환이 빠름)" if standby
                     else "평소엔 외장을 쉬게 두고, 문제가 확정되면 그때 외장으로 나은 곳을 찾아요"))
    log = {"time": time.time(), "interface": alias, "probe_interface": args.probe_iface, "dry_run": args.dry_run,
           "mode": "ready" if ready else "standby" if standby else "on_demand", "config": dcfg, "primary": orig_ssid, "backup": None,
           "events": [], "searches": []}
    created, st = [], {"results": []}
    t_start = time.perf_counter()

    def ev(kind, **kw):
        log["events"].append(dict(kind=kind, t=time.time(), **kw))
        hook = getattr(args, "on_event", None)        # 화면에서 돌릴 때 (service.run_dual): 전환·복귀 등을 바로 알림
        if hook:
            try:
                hook(kind, dict(kw))
            except Exception:
                pass

    def then(results, ctx):
        st["results"] = results
        meas, guard = ctx["meas"], ctx["guard"]
        pip, pgw, _ = pl.ip_config(alias)
        # 메인 진단(8.8.8.8)과 다른 대상 + 엇갈려서: 8.8.8.8 은 같은 공인 IP 에서 10ms 안에 겹쳐 온 ping 을 버린다
        # (2026-11-22 실측: 동시 20개 중 8~14개 손실, 0.05초 이상 떨어지면 0, 대상이 다르면 0). 같은 대상이면 메인 진단 손실도 올림
        act0 = cause.main_activity(db)
        ext = cause.avoid_target(dcfg.get("ext_host") or cfg["probe"]["ext_host"], (act0 or {}).get("ext_target"))
        pingers = {"p_ext": pl.Pinger(pip, ext, 1.0)}
        if pgw:                                                   # 진단 판정이 없을 때 직접 판정용 (공유기 구간)
            pingers["p_gw"] = pl.Pinger(pip, pgw, 1.0)
        for i, p in enumerate(pingers.values()):
            if i:
                time.sleep(dcfg.get("stagger_sec", 0.5))
            p.start()
        bk = {"rec": None, "info": None}                          # 지금 붙어 있는 예비

        def drop_backup_ping():
            """예비 ping 만 멈춤 (외장 연결은 그대로: 다음 측정이 어차피 다시 붙임)."""
            p = pingers.pop("b_ext", None)
            if p:
                p.stop()
            bk.update(rec=None, info=None)

        def attach(best):
            """외장을 예비에 붙이고 예비 ping 시작. 붙으면 True."""
            drop_backup_ping()
            ok, csec, (bip, _, _), note = pl.connect(meas, best["profile"], best["ssid"], cfg["probe"]["connect_timeout_sec"])
            if not ok or not bip:
                print(f"  예비({best['ssid']})에 붙지 못했어요: {note}")
                return False
            time.sleep(dcfg.get("stagger_sec", 0.5))
            pingers["b_ext"] = pl.Pinger(bip, ext, 1.0)
            pingers["b_ext"].start()
            info = dual.backup_info(best, primary_radio)
            bk.update(rec=best, info=info)
            log["backup"] = {"ssid": best["ssid"], **info}
            ev("backup", ssid=best["ssid"], same_line=info["same_line"], same_router=info["same_router"])
            return True

        def quiet(on):
            """찾는 동안(스캔 + 후보 측정) 원래 네트워크의 가벼운 측정은 따로 담았다가 버림 (판정에 안 씀).
            - 후보 측정이 같은 1.1.1.1 을 쳐서 겹침: 11/22 실기에서 찾은 뒤 원래 쪽 손실 5~6%
            - 스캔하는 4초 동안 무선이 바빠 공유기 응답이 튐: 11/23 학교 실측 중앙값 3 -> 8~23ms, 최대 67~94ms (외장으로 스캔해도
              16~29ms 로 비슷해서 외장 스캔은 안 함) -> 예비 다시 고르기 직후 직접 판정이 외부 정상인데 '혼잡'으로 오판했음"""
            for k in ("p_ext", "p_gw"):
                if k in pingers:
                    pingers[k].tag = "search" if on else "idle"
                    if not on:
                        pingers[k].samples.pop("search", None)

        def probe_quietly(cands):
            quiet(True)
            try:
                return _run_probes(alias, cands, cfg, args, time.perf_counter(), created)
            finally:
                quiet(False)

        def refresh():
            """미리 붙여 두기: 예비를 다시 고름 (원인과 상관없이 같은 공유기의 다른 대역 우선, choose_backup standby). 못 고르면 예전 예비로."""
            prev = bk["rec"]
            drop_backup_ping()
            print(f"\n[{time.strftime('%H:%M:%S')}] 예비를 다시 골라요…")
            if main_conflict(args, cfg):
                return prev is not None and attach(prev)
            quiet(True)                                   # 스캔부터 (스캔 중 공유기 응답이 튐)
            try:
                cands, _skipped, _rows = _targets(args, cfg, alias, w0)
            except Exception:
                quiet(False)
                return prev is not None and attach(prev)
            res = probe_quietly(cands)
            log["searches"].append({"t": time.time(), "verdict": None, "refresh": True, "results": res})
            best = dual.choose_backup(res, primary_radio, standby=True)
            if best is not None:
                describe(best, dual.backup_info(best, primary_radio))
                if attach(best):
                    return True
            if prev is not None:
                print("  새 예비를 못 찾아서 예전 예비에 다시 붙어요")
                return attach(prev)
            print("  예비로 쓸 곳이 없어요")
            return False

        def detach():
            """예비 ping 을 멈추고 외장을 원래 상태로 (문제 때만 방식: 평소엔 외장을 쉬게)."""
            p = pingers.pop("b_ext", None)
            if p:
                p.stop()
            bk.update(rec=None, info=None)
            _restore(meas, ctx.get("p_prof"), ctx.get("p_ssid"), cfg)

        def describe(best, info):
            line_txt = {False: "다른 회선", True: "같은 회선", None: "회선 모름"}[info["same_line"]]
            print(f"  예비: {best['ssid']} (점수 {best['postscore']}, {line_txt}"
                  f"{', 같은 공유기 다른 대역' if info['same_router'] else ''})")
            if primary_radio[1] == "2.4" and _band((best.get("raw") or {}).get("wifi", {}).get("band")) == "2.4":
                print("  ※ 둘 다 2.4GHz 라 같은 채널이면 서로 방해할 수 있어요 (11/19 집: 공유기 응답 2~7 → 93ms)")

        def search(verdict, mode):
            """문제 때만 방식: 외장으로 원인에 맞는 후보를 재서 예비를 고르고 붙여서 잠깐 잰다. 반환: (예비 측정값 또는 None, 이유)."""
            print(f"\n[{time.strftime('%H:%M:%S')}] {verdict} 확정 → 외장({meas})으로 나은 곳을 찾아요 "
                  f"({cause.policy_for(verdict)[1]})")
            prev = bk["rec"]

            def keep_prev():                              # 미리 붙여 두기: 못 찾으면 예전 예비에 다시 붙여 둠
                if ready and prev is not None:
                    attach(prev)
                else:
                    _restore(meas, ctx.get("p_prof"), ctx.get("p_ssid"), cfg)
            busy = main_conflict(args, cfg)
            if busy:
                return None, busy
            drop_backup_ping()
            quiet(True)                                   # 스캔부터 (스캔 중 공유기 응답이 튐)
            try:
                cands, _skipped, _rows = _targets(args, cfg, alias, w0)
            except Exception as e:                                # 스캔 실패 등: 이번엔 못 찾음
                quiet(False)
                keep_prev()
                return None, f"후보를 못 읽었어요 ({type(e).__name__})"
            cands, dropped = cause_targets(cands, mode, *primary_radio)
            for r, why in dropped:
                print(f"  (뺌) {r['ssid']}: {why}")
            res = probe_quietly(cands)
            mark_cause_exclusions(res, mode, *primary_radio)
            log["searches"].append({"t": time.time(), "verdict": verdict, "results": res})
            fit = [r for r in res if not r.get("excluded")
                   and dual.backup_fits(mode, dual.backup_info(r, primary_radio))]
            best = dual.choose_backup(fit, primary_radio, verdict)
            if best is None:
                keep_prev()
                return None, "이 원인에 효과 있는 후보가 없어요"
            describe(best, dual.backup_info(best, primary_radio))
            if not attach(best):
                keep_prev()
                return None, "예비에 붙지 못했어요"
            print(f"  예비를 {dcfg['confirm_sec']}초 재서 지금보다 확실히 나은지 봐요…", flush=True)
            time.sleep(dcfg["confirm_sec"])
            now = time.time()
            return dual.light_stats(pingers["b_ext"].samples.get("idle"), now, dcfg["window_sec"]), ""

        try:
            import psutil
        except ImportError:
            psutil = None

        def nic_bytes():                                          # 내장(원래 네트워크) 트래픽 (내 트래픽 포화 판정용)
            c = psutil.net_io_counters(pernic=True).get(alias) if psutil else None
            return (c.bytes_recv + c.bytes_sent) if c else None

        can_switch = bool(guard and guard.active) and not args.dry_run
        normal = guard.metric if guard else None
        state = {"switched": False}

        def do_switch(verdict, src, vwhy, reason, ps, bs):
            ev("switch", verdict=verdict, source=src, verdict_why=vwhy, reason=reason, primary=ps, backup=bs,
               backup_ssid=bk["rec"]["ssid"] if bk["rec"] else None)
            if not can_switch:
                print("  → (시험 모드) 여기서 예비로 바꿨을 거예요")
                return
            m = bridge_metric([c["metric"] for c in current_metrics(alias)])
            done = m is not None and guard.set_metric(m)
            state["switched"] = state["switched"] or done
            routed, t0 = False, time.time()
            while done and time.time() - t0 < 5:                  # 실제로 기본 경로가 외장으로 넘어갔는지
                routed = pl.default_route() == meas
                if routed:
                    break
                time.sleep(0.5)
            log["events"][-1]["routed"] = routed
            print(f"  → 새 연결을 예비({bk['rec']['ssid']})로 보내요" if routed
                  else "  → 우선순위는 바꿨는데 기본 경로가 안 넘어갔어요" if done else "  → 우선순위를 바꾸지 못했어요")
            print("    (이미 열린 연결은 원래 쪽에 남아요. 진단 화면 숫자는 지금부터 섞여요: Wi-Fi·공유기는 내장, "
                  "인터넷 쪽은 예비)")

        def do_return(reason, ps, bs):
            ev("return", reason=reason, primary=ps, backup=bs)
            if can_switch:
                done = guard.set_metric(normal)
                state["switched"] = state["switched"] and not done
                print("  → 원래 네트워크로 되돌렸어요" if done else "  → 되돌리지 못했어요 (끝날 때 원래대로 돌려요)")
            else:
                print("  → (시험 모드) 여기서 원래 네트워크로 되돌렸을 거예요")
            if not standby:
                detach()

        if standby:
            best = dual.choose_backup(results, primary_radio, standby=True)
            if best is None and not ready:
                print("\n예비로 쓸 후보가 없어요 (지금과 다른 공유기·대역에서 인터넷 되는 곳이 없음).")
                for p in pingers.values():
                    p.stop()
                return
            if best is None:                              # 미리 붙여 두기: 예비 없이 시작, 문제가 생기거나 10분 뒤 다시 찾음
                print("\n지금은 예비로 쓸 곳이 없어요. 문제가 생기면 다시 찾아요.")
            else:
                print()
                describe(best, dual.backup_info(best, primary_radio))
                if dual.backup_info(best, primary_radio)["same_line"] is True:
                    print("  ※ 예비가 지금과 같은 회선이라 회선 문제일 때는 바꾸지 않아요 (혼잡·신호 문제에만)")
                if not attach(best) and not ready:
                    for p in pingers.values():
                        p.stop()
                    return
        ctl = dual.Ready(dcfg) if ready else dual.Controller(dcfg) if standby else dual.OnDemand(dcfg)
        traffic, last_b, last_t, last_src = [], nic_bytes(), time.time(), None
        last_print, held = 0.0, False
        end = time.time() + args.minutes * 60 if args.minutes else None
        print(f"\n지켜보는 중 (5초마다{', 끝내려면 Ctrl+C' if not end else f', {args.minutes:g}분 뒤 끝남'})"
              f"{' — 시험 모드: 판단만 하고 우선순위는 안 바꿔요' if not can_switch else ''}")
        try:
            stop = getattr(args, "stop_event", None)         # 화면에서 끌 때 (설정 스위치·프로그램 종료)
            ev("watching", backup=bk["rec"]["ssid"] if bk["rec"] else None)
            from netdiag.experimental import heartbeat
            while (end is None or time.time() < end) and not (stop and stop.is_set()):
                for _ in range(5):                                # 1초마다 트래픽, 5초마다 판단
                    if stop and stop.is_set():
                        break
                    time.sleep(1)
                    b, t = nic_bytes(), time.time()
                    if b is not None and last_b is not None and t > last_t:
                        traffic.append((t, (b - last_b) * 8 / 1e6 / (t - last_t)))
                    last_b, last_t = b, t
                if stop and stop.is_set():                        # 끄는 중엔 판단하지 않음 (끄는 순간 전환하지 않게)
                    break
                now = time.time()
                traffic = [x for x in traffic if now - x[0] <= dcfg["window_sec"]]
                for p in pingers.values():                        # 오래된 측정은 버림 (계속 돌아서)
                    p.samples["idle"] = [x for x in p.samples.get("idle", []) if now - x[0] <= dcfg["window_sec"]]
                ps = dual.light_stats(pingers["p_ext"].samples.get("idle"), now, dcfg["window_sec"])
                bs = (dual.light_stats(pingers["b_ext"].samples.get("idle"), now, dcfg["window_sec"])
                      if "b_ext" in pingers else {})
                heartbeat.beat(held=bool(held))
                act = cause.main_activity(db, now)
                exp = cause.live_experiment(db, now)              # 실험 중 (11-23): 실험 세션 도중 Wi-Fi 를 바꾸지 않게
                if exp or (act and act["live"] and act["kind"] == "baseline"):   # 기준점 측정과 겹치면 안 됨: 원래대로 두고 기다림
                    what = "실험" if exp else "기준점 측정"
                    if held != what:
                        held = what
                        ev("hold", reason=f"{what} 중")
                        print(f"[{time.strftime('%H:%M:%S')}] 메인 기능이 {what}을 하는 중이라 전환을 멈춰요"
                              + (" (원래 네트워크로 되돌림)" if ctl.state == dual.BACKUP else ""))
                    if ctl.state == dual.BACKUP:
                        if can_switch and guard.set_metric(normal):
                            state["switched"] = False
                        ctl.force_primary(now)
                        if not standby:
                            detach()
                    elif exp and not standby and bk["rec"]:       # 미리 붙여 둔 예비도 떼어 외장을 쉬게 (실험 중 다른 무선
                        print("  실험 중이라 미리 붙여 둔 예비도 뗐어요 (끝나면 다시 찾음)")   # 트래픽·ping 이 섞이지 않게)
                        detach()
                    continue
                if held:
                    print(f"[{time.strftime('%H:%M:%S')}] {held}이 끝나서 다시 지켜봐요")
                    held = False
                verdict, vwhy = None, "진단 DB 없음"
                if os.path.exists(db):
                    verdict, vwhy = cause.usable_diagnosis(cause.latest_diagnosis(db), orig_ssid, now,
                                                           dcfg["verdict_max_age_sec"])
                src = "진단"
                if not verdict:                                   # 진단 판정을 못 쓰면 직접 잰 값 + 일반 기준값
                    gs = dual.light_stats((pingers.get("p_gw") and pingers["p_gw"].samples.get("idle")) or [],
                                          now, dcfg["window_sec"])
                    verdict, fwhy = dual.fallback_verdict(gs, ps, dual.p90_recent(traffic, now, dcfg["window_sec"]),
                                                          main_cfg, dcfg["min_samples"])
                    src, vwhy = "직접", f"{vwhy} → 일반 기준값: {fwhy}"
                if src != last_src and ctl.state == dual.PRIMARY:
                    print(f"  판정 근거: {'메인 진단' if src == '진단' else '직접 측정 + 일반 기준값'} ({vwhy})")
                last_src = src
                mode = cause.policy_for(verdict)[0]
                fits = dual.backup_fits(mode, bk["info"]) if bk["info"] else True
                action, reason = ctl.step(now, verdict, mode, fits, ps, bs)
                if action or now - last_print >= 30:
                    last_print = now
                    print(f"[{time.strftime('%H:%M:%S')}] {'예비 사용 중' if ctl.state == dual.BACKUP else '원래 네트워크'}"
                          f" · {'진단' if src == '진단' else '직접'} {verdict or '-'} · 원래 {_fmt_light(ps)}"
                          + (f" · 예비 {_fmt_light(bs)}" if bk["rec"] else "") + f" · {reason}")
                if action == dual.SEARCH:
                    ev("search", verdict=verdict, source=src, verdict_why=vwhy)
                    bs, why = search(verdict, mode)
                    ok = False
                    if bs is not None:
                        ps = dual.light_stats(pingers["p_ext"].samples.get("idle"), time.time(), dcfg["window_sec"])
                        ok, why = dual.backup_better(ps, bs, dcfg)
                    log["events"][-1].update(found=ok, why=why, backup=bs, primary=ps)
                    if ok:
                        print(f"  예비가 확실히 나아요: {why}")
                        do_switch(verdict, src, vwhy, why, ps, bs)
                    else:
                        print(f"  바꾸지 않아요: {why} ({dcfg['search_cooldown_sec'] // 60}분 동안 다시 안 찾음)")
                        if bk["rec"] and not standby:
                            detach()
                    ctl.found(time.time(), ok)
                elif action == dual.REFRESH:
                    ev("refresh", reason=reason)
                    refresh()
                elif action == "switch":
                    do_switch(verdict, src, vwhy, reason, ps, bs)
                elif action == "return":
                    do_return(reason, ps, bs)
        except KeyboardInterrupt:
            print("\n그만 지켜봐요.")
        finally:
            for p in pingers.values():
                p.stop()
            if state["switched"] and guard:
                guard.set_metric(normal)
                print("원래 네트워크로 되돌렸어요.")

    try:
        _measure_phase(alias, targets, cfg, args, t_start, created, then=then, probe_first=standby)
    except KeyboardInterrupt:
        print("\n중단했어요.")
    finally:
        _restore(alias, orig_profile, orig_ssid, cfg)
        _cleanup(created)
    _save(args, "dual", dict(log, results=st["results"]))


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
    s.add_argument("--no-memo", action="store_true",
                   help="네트워크 기억(같은 회선 묶음·연결 안 되는 네트워크)을 쓰지도 남기지도 않음")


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
                   help="(실험) 지금보다 이 %% 이상 높을 때만 갈아타기 (기본 0)")
    s.add_argument("--min-gain-abs", type=float, default=None,
                   help="지금보다 이 점수 이상 높을 때만 갈아타기 (기본 설정 파일 10점, 0 이면 점수 최고로)")
    s.add_argument("--cause", default="auto",
                   help="느린 원인(진단 판정)에 따라 후보 고르기: auto(기본, 최근 5분 같은 Wi-Fi 진단), none(판정 안 씀), "
                        "회선·dns·끊김(다른 공유기만), 혼잡·신호(같은 대역만 뺌), 내트래픽·정상(갈아타지 않음)")
    s.add_argument("--db", default=None, help="진단 판정을 읽을 메인 기능 DB (기본: 이 폴더 data/netdiag.db, 없으면 git 메인 체크아웃의 것)")
    s.add_argument("--force", action="store_true",
                   help="회선 문제 + 내장만인데 기억상 후보가 모두 같은 회선이어도 묻지 않고 잼")
    s.set_defaults(func=cmd_wifi_switch)

    s = sub.add_parser("wifi-dual", help="(실험) 이중 연결: 외장을 예비 Wi-Fi 에 붙여 두고 진단이 문제를 확정하면 우선순위 전환")
    _common_args(s)
    s.add_argument("--backup", default=None, help="예비로 쓸 프로필 (없으면 재서 다른 회선 우선으로 고름)")
    s.add_argument("--minutes", type=float, default=None, help="이 시간(분)만 지켜보고 끝냄 (없으면 Ctrl+C 까지)")
    s.add_argument("--dry-run", action="store_true", help="판단만 하고 우선순위는 안 바꿈")
    s.add_argument("--standby", action="store_true",
                   help="예비를 미리 붙여 두고 늘 잼 (전환이 빠름). 기본은 문제가 확정될 때만 외장으로 찾음")
    s.add_argument("--ready", action="store_true",
                   help="미리 붙여 두기 + 보완 (화면의 '예비 연결'): 문제인데 예비로 안 되거나 예비가 나빠지면 다시 찾음")
    s.add_argument("--db", default=None, help="진단 판정을 읽을 메인 기능 DB (기본: 이 폴더 data/netdiag.db, 없으면 git 메인 체크아웃의 것)")
    s.set_defaults(func=cmd_wifi_dual)

    s = sub.add_parser("wifi-setup", help="(실험) 관리자 작업 설치: 외장으로 잴 때 UAC 창 없이 (설치·제거 때 UAC 1번)")
    s.add_argument("--probe-iface", default=None, help="허용할 측정용 외장 어댑터 (예: 'Wi-Fi 2')")
    s.add_argument("--status", action="store_true", help="설치 상태만 보기")
    s.add_argument("--remove", action="store_true", help="관리자 작업과 도우미 파일 지우기")
    s.set_defaults(func=cmd_wifi_setup)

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
    s.add_argument("--no-memo", action="store_true", help="본 네트워크를 네트워크 기억에 남기지 않음")
    s.set_defaults(func=cmd_wifi_scan)

    from netdiag.experimental import vpn_cli, vpn_exp, vpn_exp_report, vpn_report
    vpn_cli.add_parsers(sub)
    vpn_report.add_parsers(sub)
    vpn_exp.add_parsers(sub)
    # 보고서는 판(판정 기준 태그)마다 따로 세는 vpn_exp_report 로 (vpn_exp.py 는 태그 비교 대상이라 안 고침, 12-03)
    sub.choices["wifi-vpn-exp-report"].set_defaults(func=vpn_exp_report.cmd_report)
