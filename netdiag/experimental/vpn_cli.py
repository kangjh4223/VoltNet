"""VPN(Tailscale exit node) 실험 명령: wifi-vpn (상태·켜기·끄기), wifi-vpn-roam (갈아탈 때 열린 연결이 살아남는지).

wifi-vpn-roam 은 같은 순서를 VPN 을 켜고 한 번, 끄고 한 번 돌려 비교하는 용도:
  다운로드 하나(TCP 연결 하나를 계속 읽음) + ping(0.2초) 을 돌리는 중에 내장 Wi-Fi 를 다른 네트워크로 갈아타고,
  그 연결이 끊겼는지·데이터가 몇 초 멈췄는지 기록한다 → reports/experimental/vpn-roam-*.json
"""
import http.client
import json
import os
import ssl
import threading
import time

from netdiag.experimental import vpn

DL_HOST = "speed.cloudflare.com"
DL_PATH = "/__down?bytes=2000000000"      # 끝나지 않을 만큼 크게 (읽는 속도를 제한하므로 실제로는 조금만 받음)
PING_HOST = "9.9.9.9"                    # 메인 진단 대상(8.8.8.8·1.1.1.1)이 아니어야 터널로 감 (우회 경로에 없음)


def _print_status(st):
    if not st.get("installed"):
        print("Tailscale 이 설치되어 있지 않습니다 (https://tailscale.com/download).")
        return
    print(f"Tailscale: {st['state']}" + (f" · 이 기기 {st.get('self_ip')}" if st.get("self_ip") else ""))
    en = st.get("exit_node")
    print("exit node: " + (f"{en['name']} ({en['ip']}, {'연결됨' if en['online'] else '연결 안 됨'})" if en else "사용 안 함"))
    if st.get("options"):
        print("쓸 수 있는 exit node:")
        for o in st["options"]:
            print(f"  - {o['name']:<20} {o['ip'] or '':<16} {o['os']:<8} {'온라인' if o['online'] else '오프라인'}")
    else:
        print("쓸 수 있는 exit node 없음 → 서버에서 exit node 를 켜고 관리 페이지에서 승인하세요 (server/README.md)")


def _route_now():
    from netdiag.probes import winapi
    return winapi.default_route()


def _public_ip():
    try:
        from netdiag.lineinfo import public_ip
        return public_ip(timeout=4.0)
    except Exception:
        return None


def cmd_wifi_vpn(args):
    st = vpn.status()
    if not (args.on or args.off):
        _print_status(st)
        r = _route_now()
        print(f"메인 진단이 읽을 어댑터(8.8.8.8 경로): {r.get('interface') or '없음'}")
        return 0
    if not st.get("installed"):
        _print_status(st)
        return 1
    if args.off:
        ok, msg = vpn.clear_exit_node()
        print("exit node 끔" if ok else f"끄지 못했습니다: {msg}")
        return 0 if ok else 1

    name = args.on if args.on is not True else next((o["name"] for o in st["options"] if o["online"]), None)
    if not name:
        _print_status(st)
        return 1
    wifi = _route_now()                       # 켜기 전 = 원래 Wi-Fi (우회 경로를 붙일 곳)
    ip0 = _public_ip()
    ok, msg = vpn.use_exit_node(name)
    if not ok:
        print(f"exit node 를 켜지 못했습니다: {msg}")
        return 1
    st = vpn.wait_exit_node(True)
    en = st.get("exit_node")
    print(f"exit node {name} 켬" + ("" if en and en.get("online") else " (서버 연결 확인 안 됨)"))
    ip1 = _public_ip()
    print(f"공인 IP: {ip0 or '?'} → {ip1 or '?'}" + ("  (서버 쪽으로 나감)" if ip0 and ip1 and ip0 != ip1 else ""))
    if not args.hold:
        r = _route_now()
        print(f"메인 진단이 읽을 어댑터: {r.get('interface') or '없음'}"
              + ("  ← Wi-Fi 가 아니라서 진단이 Wi-Fi 를 못 읽습니다. --hold 로 측정 대상 우회를 켜세요"
                 if r.get("interface") != wifi.get("interface") else ""))
        return 0

    # --hold: 측정 대상만 원래 Wi-Fi 로 직접 보내고 Ctrl+C 까지 유지 → 끝나면 경로 지우고 exit node 끔
    idx = _if_index(wifi.get("interface"))
    hosts = vpn.measurement_targets(wifi.get("dns_servers") or [])
    with vpn.RouteGuard(hosts, idx, wifi.get("gateway")) as g:
        print(g.note)
        r = _route_now()
        print(f"메인 진단이 읽을 어댑터: {r.get('interface') or '없음'}"
              + (" (원래 Wi-Fi, 진단 가능)" if r.get("interface") == wifi.get("interface") else " ← 우회가 안 됨"))
        print("유지 중… Ctrl+C 로 끝내면 우회 경로를 지우고 exit node 를 끕니다")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
    ok, _ = vpn.clear_exit_node()
    print("우회 경로 지움 · exit node " + ("끔" if ok else "끄지 못함 (tailscale set --exit-node= )"))
    return 0


def _if_index(alias):
    from netdiag.probes import winapi
    return next((a["index"] for a in winapi.adapters() if a["name"] == alias), None)


class _Stream(threading.Thread):
    """TCP 연결 하나로 큰 파일을 rate_kbps 로 천천히 읽는다. 끊기면 그 시각·이유를 남기고 다시 열지 않는다."""

    def __init__(self, rate_kbps, timeout=20.0):
        super().__init__(daemon=True, name="vpn-roam-stream")
        self.rate = max(64, rate_kbps) * 1000 / 8
        self.timeout = timeout
        self.reads, self.error, self.eof, self.opened = [], None, None, None
        self._halt = threading.Event()

    def run(self):
        try:
            c = http.client.HTTPSConnection(DL_HOST, timeout=self.timeout, context=ssl.create_default_context())
            c.request("GET", DL_PATH, headers={"User-Agent": "netdiag-vpn-roam"})
            r = c.getresponse()
            if r.status != 200:
                self.error = (time.time(), f"HTTP {r.status}")
                return
            self.opened = time.time()
            chunk = 16 * 1024
            while not self._halt.is_set():
                t0 = time.time()
                b = r.read(chunk)
                if not b:
                    self.eof = time.time()
                    return
                self.reads.append((time.time(), len(b)))
                self._halt.wait(max(0.0, len(b) / self.rate - (time.time() - t0)))
        except Exception as e:
            self.error = (time.time(), f"{type(e).__name__}: {e}"[:160])

    def stop(self):
        self._halt.set()


class _Ping(threading.Thread):
    def __init__(self, host, every=0.2):
        super().__init__(daemon=True, name="vpn-roam-ping")
        self.host, self.every, self.out = host, every, []
        self._halt = threading.Event()

    def run(self):
        from netdiag.probes import winapi
        p = winapi.Pinger(self.host)
        if not p.ok:
            return
        try:
            while not self._halt.is_set():
                t0 = time.perf_counter()
                self.out.append((time.time(), p.echo(1000)))
                self._halt.wait(max(0.0, self.every - (time.perf_counter() - t0)))
        finally:
            p.close()

    def stop(self):
        self._halt.set()


def cmd_wifi_vpn_roam(args):
    from netdiag.experimental import probe_live as pl
    from netdiag.experimental.cli import _restore, main_conflict
    from netdiag.experimental.scan import load_switch_config

    cfg = load_switch_config(args.switch_config)
    why = main_conflict(args, cfg)
    if why:
        print(why)
        return 1
    alias = args.iface
    st0 = pl.wifi_state(alias)
    if not st0.get("connected"):
        print(f"{alias} 가 Wi-Fi 에 연결되어 있지 않습니다")
        return 1
    to_ssid = args.ssid or args.to
    if st0.get("ssid") == to_ssid:
        print(f"이미 {to_ssid} 에 연결되어 있습니다. 다른 네트워크를 --to 로 지정하세요")
        return 1
    vs = vpn.status()
    en = vs.get("exit_node")
    vpn_on = bool(en and en.get("online"))
    print(f"VPN: {'켜짐 · exit node ' + en['name'] if vpn_on else '꺼짐 (비교용)'}")
    print(f"원래 {st0.get('ssid')} → {to_ssid} 로 갈아탑니다. 다운로드 1개 + ping {args.ping_host} 0.2초")
    ip0 = _public_ip()

    stream, ping = _Stream(args.rate_kbps), _Ping(args.ping_host)
    stream.start()
    ping.start()
    t_start = time.time()
    time.sleep(args.before)
    if not stream.opened:
        print("다운로드가 시작되지 않았습니다" + (f": {stream.error[1]}" if stream.error else ""))
    t_switch = time.time()
    print(f"{alias}: {to_ssid} 로 갈아타는 중…", end="", flush=True)
    ok, csec, (ip, _, _), note = pl.connect(alias, args.to, to_ssid, cfg["probe"]["connect_timeout_sec"])
    t_conn = time.time()
    print(f" {'완료' if ok else '실패: ' + note} ({csec:.1f}초)")
    time.sleep(args.after)
    t_end = time.time()
    stream.stop()
    ping.stop()
    ip1 = _public_ip()

    sm = vpn.summarize_roam({"reads": stream.reads, "error": stream.error, "eof": stream.eof},
                            ping.out, t_switch, t_end)
    print()
    print(f"다운로드 연결: {'살아남음' if sm['survived'] else '끊김'}"
          + (f" (갈아탄 뒤 {sm['error_after_sec']}초: {sm['error']})" if sm["error"] else "")
          + f" · 데이터 멈춤 최대 {sm['stream_gap_sec']}초 · 갈아탄 뒤 받은 양 {sm['bytes_after'] / 1e6:.1f}MB")
    print(f"ping: 끊김 최대 {sm['ping_gap_sec']}초 · 손실 {sm['ping_lost_after']}개")
    print(f"공인 IP: {'같음' if ip0 and ip0 == ip1 else '바뀜' if ip0 and ip1 else '확인 못 함'}")

    rec = {"kind": "vpn-roam", "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t_start)),
           "vpn_on": vpn_on, "exit_node": en["name"] if en else None,
           "from_ssid": st0.get("ssid"), "to_ssid": to_ssid, "connect_ok": ok, "connect_sec": round(csec, 1),
           "connect_note": note, "same_public_ip": (ip0 == ip1) if ip0 and ip1 else None,   # IP 자체는 저장 안 함
           "rate_kbps": args.rate_kbps, "ping_host": args.ping_host,
           "t": {"switch": round(t_switch - t_start, 2), "connected": round(t_conn - t_start, 2),
                 "end": round(t_end - t_start, 2)},
           "summary": sm,
           "reads": [(round(t - t_start, 2), n) for t, n in stream.reads],
           "pings": [(round(t - t_start, 2), r) for t, r in ping.out]}
    if args.save:
        os.makedirs(args.save, exist_ok=True)
        path = os.path.join(args.save, time.strftime("vpn-roam-%Y%m%d-%H%M%S.json", time.localtime(t_start)))
        with open(path, "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False, indent=1)
        print(f"기록: {path}")
    if args.back:
        _restore(alias, st0.get("profile"), st0.get("ssid"), cfg)
    return 0


def add_parsers(sub):
    s = sub.add_parser("wifi-vpn", help="(실험) VPN(Tailscale exit node) 상태·켜기·끄기")
    s.add_argument("--on", nargs="?", const=True, default=None, help="exit node 켜기 (이름, 없으면 온라인인 첫 번째)")
    s.add_argument("--off", action="store_true", help="exit node 끄기")
    s.add_argument("--hold", action="store_true",
                   help="켠 뒤 메인 진단 측정 대상만 원래 Wi-Fi 로 직접 보내고(관리자 1번) Ctrl+C 까지 유지")
    s.set_defaults(func=cmd_wifi_vpn)

    s = sub.add_parser("wifi-vpn-roam", help="(실험) 다운로드·ping 중에 Wi-Fi 를 갈아타서 열린 연결이 살아남는지 (VPN 켜고/끄고 비교)")
    s.add_argument("--iface", default="Wi-Fi")
    s.add_argument("--to", required=True, help="갈아탈 Wi-Fi 프로필 (보통 SSID 와 같음)")
    s.add_argument("--ssid", default=None, help="프로필 이름과 SSID 가 다를 때")
    s.add_argument("--before", type=float, default=10.0, help="갈아타기 전 기록 초")
    s.add_argument("--after", type=float, default=30.0, help="갈아탄 뒤 기록 초")
    s.add_argument("--rate-kbps", type=int, default=2000, help="다운로드 읽는 속도 (회선을 채우지 않게)")
    s.add_argument("--ping-host", default=PING_HOST)
    s.add_argument("--no-back", dest="back", action="store_false", help="끝난 뒤 원래 Wi-Fi 로 돌아가지 않음")
    s.add_argument("--db", default=None)
    s.add_argument("--switch-config", default=None)
    s.add_argument("--save", nargs="?", const="reports/experimental", default="reports/experimental")
    s.set_defaults(func=cmd_wifi_vpn_roam)
