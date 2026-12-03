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
from netdiag.experimental import vpnwatch as vw

# 다운로드 서버: 기록 시간 동안 끝나지 않을 만큼 큰 파일 (읽는 속도를 묶어서 실제로는 조금만 받음).
# 12-02 첫 10회(VPN 끔·Tailscale)는 Cloudflare `speed.cloudflare.com/__down?bytes=50000000` (약 75MB 넘으면 403).
# 그런데 WARP 로는 Cloudflare 가 이 요청을 거부함(403·연결 끊음) → 국내 Kakao 미러의 Ubuntu 이미지(약 3GB)로 바꿈
CLOUDFLARE_URL = "https://speed.cloudflare.com/__down?bytes=50000000"
DL_URL = "https://mirror.kakao.com/ubuntu-releases/24.04/ubuntu-24.04.5-live-server-amd64.iso"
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
        return (public_ip(timeout=4.0) or {}).get("ip")   # 비교에만 쓰고 출력·저장하지 않음
    except Exception:
        return None


def _server_close_enough(st, name, args):
    """출구 서버까지 지연 검사 (12-02 사용자 결정, BYOS: 기준 넘으면 못 씀). 반환 통과 여부."""
    from netdiag.experimental.scan import load_switch_config
    ip = next((o["ip"] for o in st.get("options") or [] if o["name"] == name), None)
    if ip is None and (st.get("exit_node") or {}).get("name") == name:
        ip = st["exit_node"].get("ip")
    if not ip:
        print(f"출구 서버 {name} 의 주소를 모릅니다")
        return False
    lim = vpn.vpn_limits(load_switch_config(getattr(args, "switch_config", None)))
    v = vpn.check_server_rtt(ip, lim["max_ms"], lim["pings"])
    print(("출구 서버 확인: " if v["ok"] else "쓸 수 없는 출구 서버: ") + v["reason"])
    return v["ok"]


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

    if args.on is not True:
        name = args.on
        if not _server_close_enough(st, name, args):
            return 1
    else:                                     # 이름이 없으면 기준을 넘지 않는 첫 번째 출구 서버
        name = next((o["name"] for o in st["options"] if o["online"] and _server_close_enough(st, o["name"], args)),
                    None)
        if not name:
            print("쓸 수 있는 출구 서버가 없습니다")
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
    print("공인 IP: " + ("확인 못 함" if not (ip0 and ip1) else "바뀜 (서버 쪽 회선으로 나감)" if ip0 != ip1
                         else "같음 (서버와 같은 회선에 있으면 정상)"))
    if not args.hold:
        r = _route_now()
        print(f"메인 진단이 읽을 어댑터: {r.get('interface') or '없음'}"
              + ("  ← Wi-Fi 가 아니라서 진단이 Wi-Fi 를 못 읽습니다. --hold 로 측정 대상 우회를 켜세요"
                 if r.get("interface") != wifi.get("interface") else ""))
        return 0

    # --hold: 측정 대상만 원래 Wi-Fi 로 직접 보내고 Ctrl+C 까지 유지 → 끝나면 경로 지우고 exit node 끔
    print("※ 12-02 실측: exit node 를 켜면 Tailscale 이 터널 밖 인터넷 통신을 막아, 우회 경로를 붙여도 외부·통신사 ping 이 "
          "100% 손실됩니다 (공유기·DNS·Wi-Fi 정보는 됨). 이 상태로 메인 진단을 켜면 '회선 문제'로 잘못 판정할 수 있습니다.")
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


RCVBUF = 32 * 1024   # 수신 버퍼를 작게: 천천히 읽으면 Windows 가 미리 받아 둔 데이터(자동 조정, 수 MB)로 네트워크 멈춤이
                     # 가려진다 (12-02 첫 실행 2번: 갈아타는 동안에도 계속 읽혀 '멈춤 0.1초'). 2000kbps 면 약 0.13초 분량


class _SmallBufHTTPS(http.client.HTTPSConnection):
    def connect(self):
        import socket
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, RCVBUF)   # 연결 전에 (창 크기 협상 전)
        s.settimeout(self.timeout)
        s.connect((self.host, self.port))
        self.sock = self._context.wrap_socket(s, server_hostname=self.host)


class _Stream(threading.Thread):
    """TCP 연결 하나로 큰 파일을 rate_kbps 로 천천히 읽는다. 끊기면 그 시각·이유를 남기고 다시 열지 않는다."""

    def __init__(self, rate_kbps, url=DL_URL, timeout=20.0):
        from urllib.parse import urlsplit
        u = urlsplit(url)
        self.host, self.port = u.hostname, u.port or 443
        self.path = (u.path or "/") + (f"?{u.query}" if u.query else "")
        super().__init__(daemon=True, name="vpn-roam-stream")
        self.rate = max(64, rate_kbps) * 1000 / 8
        self.timeout = timeout
        self.reads, self.error, self.eof, self.opened = [], None, None, None
        self._halt = threading.Event()

    def run(self):
        try:
            c = _SmallBufHTTPS(self.host, self.port, timeout=self.timeout, context=ssl.create_default_context())
            c.request("GET", self.path, headers={"User-Agent": "netdiag-vpn-roam"})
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


class _Route(threading.Thread):
    """기본 경로(8.8.8.8 로 나가는 어댑터)가 바뀔 때마다 (t, 어댑터 이름) 기록. 0.5초마다 (IP Helper, 약 5ms)."""

    def __init__(self, every=0.5):
        super().__init__(daemon=True, name="vpn-roam-route")
        self.every, self.out = every, []
        self._halt = threading.Event()

    def run(self):
        while not self._halt.is_set():
            name = (_route_now().get("interface") or "")
            if not self.out or self.out[-1][1] != name:
                self.out.append((time.time(), name))
            self._halt.wait(self.every)

    def stop(self):
        self._halt.set()


def _git_rev():
    import subprocess
    try:
        rev = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=5,
                             creationflags=vpn.NO_WINDOW).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], capture_output=True,
                               text=True, timeout=5, creationflags=vpn.NO_WINDOW).stdout.strip()
        return rev + ("+수정중" if dirty else "") if rev else None
    except Exception:
        return None


def _other_adapters(alias, from_ssid):
    """측정하지 않는 다른 무선 어댑터 (예: 외장). 이름 대신 원래 네트워크와 같은 곳에 붙었는지만 남김 + 우선순위."""
    from netdiag.experimental import probe_live as pl
    from netdiag.experimental.elevate import current_metrics
    out = []
    for it in pl.wifi_interfaces():
        name = it.get("interface")
        if not name or name == alias:
            continue
        m = [c["metric"] for c in current_metrics(name) if c.get("af") == 2]
        out.append({"name": name, "connected": bool(it.get("connected")),
                    "same_network_as_from": bool(it.get("connected")) and it.get("ssid") == from_ssid,
                    "metric_v4": m[0] if m else None})
    return out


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
    from netdiag.probes import winapi
    vs = vpn.status()
    en = vs.get("exit_node") if vs.get("exit_node") and vs["exit_node"].get("online") else None
    tun0 = vpn.active_tunnel(winapi.default_route(), winapi.adapters())   # Tailscale 이 아닌 VPN 도 (WireGuard·WARP 등)
    vpn_on = bool(en or tun0)
    provider = args.vpn_label or (tun0 or {}).get("kind") or ("tailscale" if en else None)
    print("VPN: " + (f"켜짐 · {provider}" + (f" · exit node {en['name']}" if en else "") if vpn_on else "꺼짐 (비교용)"))
    print(f"원래 {st0.get('ssid')} → {to_ssid} 로 갈아탑니다. 다운로드 1개 + ping {args.ping_host} 0.2초")
    ip0 = _public_ip()
    lip0 = pl.ip_config(alias)[0]          # 노트북 쪽 주소 (같은지만 남김: 같은 공유기면 같아도 연결이 끊기는지 보려고)
    others = _other_adapters(alias, st0.get("ssid"))
    for o in others:
        if o["connected"]:
            print(f"※ {o['name']} 도 연결되어 있음 (우선순위 {o['metric_v4']}): 내장이 끊긴 동안 새 연결은 그쪽으로 갈 수 있음")

    stream, ping, route = _Stream(args.rate_kbps, args.dl_url), _Ping(args.ping_host), _Route()
    t_start = time.time()
    for th in (stream, ping, route):
        th.start()
    time.sleep(args.before)
    if not stream.opened or stream.error:
        for th in (stream, ping, route):
            th.stop()
        print("다운로드가 시작되지 않아서 갈아타지 않고 끝냅니다" + (f": {stream.error[1]}" if stream.error else ""))
        return 1
    t_switch = time.time()
    print(f"{alias}: {to_ssid} 로 갈아타는 중…", end="", flush=True)
    trace = []
    ok, csec, (ip, _, _), note = pl.connect(alias, args.to, to_ssid, cfg["probe"]["connect_timeout_sec"], trace=trace)
    t_conn = time.time()
    same_local = (ip == lip0) if ip and lip0 else None
    print(f" {'완료' if ok else '실패: ' + note} ({csec:.1f}초)")
    time.sleep(args.after)
    t_end = time.time()
    for th in (stream, ping, route):
        th.stop()
    ip1 = _public_ip()
    en1 = vpn.status().get("exit_node") if vpn_on else None

    sm = vpn.summarize_roam({"reads": stream.reads, "error": stream.error, "eof": stream.eof},
                            ping.out, t_switch, t_end)
    print()
    print(f"다운로드 연결: {'살아남음' if sm['survived'] else '끊김'}"
          + (f" (갈아탄 뒤 {sm['error_after_sec']}초: {sm['error']})" if sm["error"] else "")
          + f" · 데이터 멈춤 최대 {sm['stream_gap_sec']}초 · 갈아탄 뒤 받은 양 {sm['bytes_after'] / 1e6:.1f}MB")
    print(f"ping: 끊김 최대 {sm['ping_gap_sec']}초 · 손실 {sm['ping_lost_after']}개")
    print(f"공인 IP: {'같음' if ip0 and ip0 == ip1 else '바뀜' if ip0 and ip1 else '확인 못 함'}")

    def rel(t):
        return round(t - t_start, 2)

    def tun(e):
        return {"path": e.get("path"), "rx": e.get("rx"), "tx": e.get("tx")} if e else None

    # 원본 기록 (reports/experimental 은 깃에 안 올림: Wi-Fi 이름이 있음). 보고서용 표는 wifi-vpn-report 가 이름표로 바꿔 만듦
    rec = {"kind": "vpn-roam", "version": 2,
           "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t_start)),
           "code": _git_rev(), "labels": {"from": args.from_label, "to": args.to_label}, "note": args.note,
           "vpn_on": vpn_on, "vpn_provider": provider, "vpn_adapter": (tun0 or {}).get("adapter"),
           "exit_node": en["name"] if en else None,
           "tunnel": {"before": tun(en), "after": tun(en1)} if vpn_on else None,
           "iface": alias, "from_ssid": st0.get("ssid"), "to_ssid": to_ssid,
           "other_adapters": others,
           "connect_ok": ok, "connect_sec": round(csec, 1), "connect_note": note,
           "connect_trace": trace,                     # (요청 뒤 초, 보인 SSID, 일)
           "same_public_ip": (ip0 == ip1) if ip0 and ip1 else None,   # IP 자체는 저장 안 함
           "same_local_ip": same_local,                                # 노트북 쪽 주소가 같은지 (12-02 B 실험 뒤 추가)
           "download": {"host": stream.host, "path": stream.path, "rate_kbps": args.rate_kbps, "rcvbuf": RCVBUF,
                        "opened": rel(stream.opened) if stream.opened else None,
                        "bytes_total": sum(n for _, n in stream.reads),
                        "error": [rel(stream.error[0]), stream.error[1]] if stream.error else None,
                        "eof": rel(stream.eof) if stream.eof else None},
           "rate_kbps": args.rate_kbps, "ping_host": args.ping_host, "ping_every_sec": ping.every,
           "t": {"switch": rel(t_switch), "connected": rel(t_conn), "end": rel(t_end)},
           "summary": sm,
           "routes": [(rel(t), n) for t, n in route.out],    # 기본 경로 어댑터가 바뀐 시각
           "reads": [(rel(t), n) for t, n in stream.reads],  # (초, 받은 바이트)
           "pings": [(rel(t), r) for t, r in ping.out]}      # (초, RTT ms | None=손실)
    if args.save:
        os.makedirs(args.save, exist_ok=True)
        path = os.path.join(args.save, time.strftime("vpn-roam-%Y%m%d-%H%M%S.json", time.localtime(t_start)))
        with open(path, "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False, indent=1)
        print(f"기록: {path}")
    if args.back:
        _restore(alias, st0.get("profile"), st0.get("ssid"), cfg)
    return 0


# ---------------------------------------------------------------- VPN 을 켠 동안의 감시 + 예비 전환 (vpnwatch.py)

def _nic_bytes(names):
    try:
        import psutil
        c = psutil.net_io_counters(pernic=True)
        return {n: (c[n].bytes_recv + c[n].bytes_sent) for n in names if n in c}
    except Exception:
        return {}


def _nic_sent(names):
    """어댑터별 누적 '보낸' 바이트. 넘김 확인용 (받는 방향은 출구 서버가 고르므로 노트북이 옮긴 것은 보내는 쪽으로 본다, 12-03)."""
    try:
        import psutil
        c = psutil.net_io_counters(pernic=True)
        return {n: c[n].bytes_sent for n in names if n in c}
    except Exception:
        return {}


def _nic_names():
    try:
        import psutil
        return list(psutil.net_io_counters(pernic=True))
    except Exception:
        return []


class _Traffic(threading.Thread):
    """노트북 트래픽 누적 바이트(수신+송신)를 1초마다 기록 (VPN 감시 2판: 1초 값의 p90).
    out      : **터널(Tailscale 가상 어댑터)** = 노트북이 인터넷 회선으로 주고받는 양 (출구 서버를 켜면 인터넷 통신이 모두 여기로).
               판정에 씀. 집 안 기기끼리의 통신처럼 회선을 안 쓰는 트래픽은 안 잡힘. 갈아타도 가상 어댑터는 하나라 그대로.
    out_phys : 실제 어댑터들(phys_names)의 합. 기록용 (터널 밖 트래픽이 얼마였나 나중에 보려고, 1판은 이것만 있었음).
    source   : 'tunnel' | 'physical' (가상 어댑터를 못 찾으면 실제 어댑터로 판정, 기록에 남김). psutil 이 없으면 기록 없음."""

    def __init__(self, phys_names, every=1.0):
        super().__init__(daemon=True, name="vpn-watch-traffic")
        self.phys = [n for n in phys_names if n]
        self.tunnel = vw.tunnel_nic(_nic_names())
        self.source = "tunnel" if self.tunnel else "physical"
        self.every, self.out, self.out_phys = every, [], []
        self._halt = threading.Event()

    def sample(self):
        b = _nic_bytes(self.phys + ([self.tunnel] if self.tunnel else []))
        now = time.time()
        phys = sum(v for k, v in b.items() if k in self.phys)
        if any(k in b for k in self.phys):
            self.out_phys.append((now, phys))
        if self.tunnel and self.tunnel in b:
            self.out.append((now, b[self.tunnel]))
        elif not self.tunnel and any(k in b for k in self.phys):
            self.out.append((now, phys))

    def run(self):
        while not self._halt.is_set():
            self.sample()
            self._halt.wait(self.every)

    def stop(self):
        self._halt.set()

    def record(self, rel):
        return {"source": self.source, "tunnel_nic": self.tunnel,
                "judge": [(rel(t), b) for t, b in self.out], "physical": [(rel(t), b) for t, b in self.out_phys]}


MOVE_CHECK_SEC, MOVE_SHARE, MOVE_MIN_SENT = 4.0, 0.6, 500


def tunnel_moved(before, after, to, frm, share=MOVE_SHARE, min_bytes=2000):
    """두 시점의 어댑터 누적 바이트 → 그 사이 트래픽이 주로 to 쪽으로 흘렀는지 (순수 함수). 반환 (bool | None, 근거).
    VPN 을 켜면 서버까지·인터넷 ping(1초마다)과 모든 통신이 터널(바깥 UDP)로 가서, 옮겨 갔으면 to 쪽 몫이 커진다.
    흐른 양이 너무 적으면(min_bytes 미만) None (판단 못 함)."""
    d_to = max(0, (after.get(to) or 0) - (before.get(to) or 0))
    d_fr = max(0, (after.get(frm) or 0) - (before.get(frm) or 0))
    if d_to + d_fr < min_bytes:
        return None, f"흐른 양이 적어 모름 ({(d_to + d_fr) / 1e3:.1f}KB)"
    r = d_to / (d_to + d_fr)
    return r >= share, f"{to} 몫 {100 * r:.0f}%"


def _confirm_move(to, frm, check_sec=MOVE_CHECK_SEC):
    """넘기거나 되돌린 뒤 터널이 정말 to 어댑터로 옮겨 갔는지 **보내는 바이트로** 확인, 안 됐으면 rebind 한 번 더.
    반환 (옮겨 감 bool, 메모). 흐른 양이 적어 모르면 옮겨 간 것으로 본다 (넘기는 동작을 막지 않음).

    보내는 쪽만 보는 이유 (12-03 시험, `reports/vpn-watch-live/*-summary.md`): 노트북의 우선순위 + rebind 는 보내는 길만 옮긴다
    (65번 중 63번). 받는 길은 출구 서버의 Tailscale 이 고르고, 집 경로가 살아 있으면 집에 남는다 (진짜 집 회선 문제면 1~27초 뒤 따라옴).
    예전처럼 보내기+받기 합계로 보면 다운로드가 대부분이라 '안 옮겨 감'이 되어, 잘 넘어가는 중에도 '넘기지 못함'으로 되돌릴 수 있었다.
    처음 이 확인을 넣은 계기(12-03 이른 실측 3번 '명령은 성공했는데 내장에 남음')도 합계로 본 것이라 같은 현상이었을 것으로 본다."""
    for attempt in (1, 2):
        b0 = _nic_sent([to, frm])
        time.sleep(check_sec)
        ok, note = tunnel_moved(b0, _nic_sent([to, frm]), to, frm, min_bytes=MOVE_MIN_SENT)
        note = "보내기 " + note
        if ok is not False:
            return True, ("옮겨 감 확인: " if ok else "") + note + (" (rebind 다시 해서)" if attempt == 2 else "")
        if attempt == 1:
            vpn.rebind()
    return False, note


RETURN_CUT_MIN, RETURN_CUT_MAX, RETURN_CUT_SETTLE = 2.0, 10.0, 0.5


def replies_after(samples, t):
    """(시각, rtt|None) 목록에서 t 뒤에 온 응답이 있는지 (순수 함수)."""
    return any(ts > t and r is not None for ts, r in samples or [])


def _cut_reconnect(iface, profile, ssid, srv_samples, reconnect_timeout=30.0):
    """떠나는 쪽 어댑터(iface)의 Wi-Fi 연결을 잠깐 끊었다가 다시 붙인다. 넘길 때는 내장, 되돌릴 때는 예비. 반환 dict (기록용).

    12-03 실측 (reports/vpn-watch-live/server-view·path-break·back-cut·watch-e2e-summary.md): 받는 방향은 노트북이 아니라
    출구 서버의 Tailscale 이 고르고, 두 경로가 다 살아 있으면 지금 경로를 유지한다.
    - 되돌리기: 우선순위·rebind 만으로는 서버가 핫스팟에 남는 일이 잦았다 (1/4). 예비를 끊으면 4/4 집으로 (대부분 1초)
    - 넘기기: 실제 집 경로 손실(30%)에서 우선순위·rebind 로 9번 연속 보내는 쪽조차 안 옮겨 감 (약 4분), 옮겨 간 뒤에도 서버가
      집으로 보내 '낫지 않음'으로 잘못 되돌림. 내장을 끊으면 두 방향 모두 핫스팟으로 갈 수밖에 없다
    다시 붙여도 서버는 지금(남은) 경로에 머문다. 서버가 남은 쪽으로 보내는지는 터널 너머 서버 ping 응답으로 본다:
    끊은 뒤 응답이 오면 그쪽으로 보내고 있는 것."""
    from netdiag.experimental import probe_live as pl
    t_cut = time.time()
    pl.disconnect(iface)
    back = False
    while time.time() - t_cut < RETURN_CUT_MAX:
        time.sleep(0.5)
        if time.time() - t_cut >= RETURN_CUT_MIN and replies_after(srv_samples(), t_cut + RETURN_CUT_SETTLE):
            back = True
            break
    off = time.time() - t_cut
    ok, took, _, note = pl.connect(iface, profile, ssid, timeout=reconnect_timeout)
    return {"iface": iface, "server_back": back, "off_sec": round(off, 1), "reconnect_ok": ok,
            "reconnect_sec": round(took, 1), "reconnect_note": note}


_return_cut = _cut_reconnect        # 예전 이름 (되돌릴 때만 쓰던 때)


def _block_wait(guard, target, srv_samples):
    """떠나는 쪽 어댑터로 들어오는 Tailscale UDP 를 막고(도우미 set_block), 터널 너머 서버 응답이 다시 올 때까지 기다린다
    (최소 RETURN_CUT_MIN, 최대 RETURN_CUT_MAX). Wi-Fi 는 끊지 않는다. 반환 dict (기록용).
    12-03 확인 (reports/vpn-watch-live/nudge-fw-summary.md): 예비에 있는 동안 내장 수신을 막자 서버가 약 2초 안에 핫스팟으로
    옮기고 막는 동안 머묾. 서버의 Tailscale 은 지연만으로 고르고 두 경로가 살아 있으면 지금 경로를 유지하므로, 떠나는 쪽이
    답하지 못하게 하는 것이 서버를 옮기는 방법 (Wi-Fi 끊기와 같은 효과, 끊김·다른 Wi-Fi 자동 연결 없음, 그 어댑터 측정은 계속)."""
    t0 = time.time()
    ok = guard.set_block(target)
    back = False
    while ok and time.time() - t0 < RETURN_CUT_MAX:
        time.sleep(0.5)
        if time.time() - t0 >= RETURN_CUT_MIN and replies_after(srv_samples(), t0 + RETURN_CUT_SETTLE):
            back = True
            break
    return {"block": target, "ok": ok, "server_back": back, "wait_sec": round(time.time() - t0, 1)}


def _block_note(r, blocked_name, to_name):
    if not r["ok"]:
        return f"{blocked_name} 수신 차단 실패"
    return (f"{blocked_name} 수신 차단 → " + (f"서버가 {_ro(to_name)} 보냄 ({r['wait_sec']}초)" if r["server_back"]
                                             else f"{r['wait_sec']}초 안에 서버 응답 없음"))


def _ro(word):
    """'집으로' / '예비로' (받침이 없거나 ㄹ 받침이면 '로')."""
    c = ord(word[-1]) - 0xAC00 if word else -1
    return word + ("으로" if 0 <= c < 11172 and c % 28 not in (0, 8) else "로")


def _cut_note(r, cut_name="예비", to_name="집"):
    return ((f"서버가 {_ro(to_name)} 보냄" if r["server_back"] else f"{RETURN_CUT_MAX:.0f}초 안에 서버 응답 없음")
            + f", {cut_name} {r['off_sec']}초 끊음 → 다시 연결 " + ("됨" if r["reconnect_ok"] else f"실패 ({r['reconnect_note']})"))


# ---- 도는 중에 무언가 죽었을 때 (12-03 최종 점검, 사용자 결정 '이상하면 멈추고 알린다').
# 판단 규칙(vpnwatch.py)은 그대로 두고 감시 반복문에서만 처리한다 (판단 정확도 실험과 무관).
BACKUP_DEAD_SEC, BACKUP_DEAD_MIN = 15.0, 8   # 예비에 있는 동안 최근 이만큼(이 개수 이상) 서버 응답이 하나도 없으면 예비가 죽은 것
BACKUP_BAD_HOLD_SEC = 600.0                  # 예비가 응답하지 않았으면 이만큼은 다시 넘기지 않음
NO_SWITCH_ALERT_SEC = 300.0                  # 넘길 수 없을 때 같은 알림을 다시 내기까지
SERVER_DEAD_MIN = 45                         # 넘길 곳이 없을 때: 최근 1분에 이만큼 보냈는데 응답이 하나도 없으면 멈춤
BOTH_CHECK_MIN = 10                          # 예비에서 응답이 없어 돌아온 뒤 원래에서도 이만큼 응답이 없으면 서버가 죽은 것
GW_GONE_SEC, GW_GONE_MIN = 10.0, 5           # 원래 공유기 응답이 최근 이만큼 하나도 없으면 원래 Wi-Fi 가 바뀌었는지 확인
# 출구 서버가 꺼짐 (12-03 실패 상황 c): 서버까지 응답이 최근 이만큼 하나도 없을 때만 Tailscale 이 보는 서버 상태를 읽음.
# 서버를 멈춘 실험에서 Tailscale 은 22초 만에 '연결 안 됨'으로 알았는데, 감시는 '회선 문제'로 예비로 넘겨 보고
# 돌아와 보고서야 멈춰서 인터넷이 약 75초 끊겼음 (바깥 확인 1.1.1.1 도 출구 서버를 거쳐 같이 끊겨 서버 탓인지 못 가림)
SERVER_GONE_SEC, SERVER_GONE_MIN = 10.0, 5


def no_reply(st, min_n):
    """구간 통계(vpnwatch.stats)에서 응답이 하나도 없는지 (순수 함수): min_n 개 이상 보냈고 모두 손실."""
    return (st.get("n") or 0) >= min_n and st.get("loss_pct") is not None and st["loss_pct"] >= 100.0


def server_offline(st):
    """`vpn.status()` 결과에서 지금 쓰는 출구 서버를 Tailscale 이 '연결 안 됨'으로 보는지 (순수 함수).
    상태를 못 읽었거나 출구 서버가 목록에 없으면 False (모르면 멈추지 않음)."""
    en = (st or {}).get("exit_node")
    return bool(st and st.get("running") and en and en.get("online") is False)


def _restore_dead_helper(guard, alias):
    """도우미가 죽어(작업 스케줄러 2시간 제한 등) 우선순위·수신 차단 규칙을 못 되돌렸을 때 복구 전용 도우미를 새로 띄운다.
    등록된 작업 도우미가 있을 때만 (UAC 창을 갑자기 띄우지 않음. 없으면 다음 실행의 정리에 맡김). 반환 (됐는지, 설명)."""
    from netdiag.experimental import elevate, pending, taskhelper
    orig = guard.original() or (pending.get_metric(guard.guid, guard.pending_path) or {}).get("original")
    if not (guard.guid and orig and taskhelper.ready(guard.guid)):
        return False, "프로그램을 다시 켜면 되돌립니다"
    ok, note = elevate.restore_metrics(alias, guard.guid, orig)
    if ok:
        pending.drop_metric(guard.guid, guard.pending_path)
    return ok, "되돌렸습니다" if ok else "프로그램을 다시 켜면 되돌립니다"


def cmd_wifi_vpn_watch(args):
    from netdiag.config import load_config
    from netdiag.experimental import probe_live as pl
    from netdiag.experimental import vpnwatch as vw
    from netdiag.experimental.elevate import MetricGuard, bridge_metric, current_metrics
    st = vpn.status()
    en = st.get("exit_node")
    if not (en and en.get("online") and en.get("ip")):
        print("VPN(exit node)이 켜져 있지 않습니다. 먼저 켜세요: python -m netdiag wifi-vpn --on <서버>")
        return 1
    if not _server_close_enough(st, en["name"], args):
        print("VPN 감시를 시작하지 않습니다. 출구 서버를 끄려면: python -m netdiag wifi-vpn --off")
        return 1
    main_cfg = load_config(None)
    metrics = main_cfg["metrics"]
    cut = (main_cfg.get("rules") or {}).get("disconnect_loss_pct", 80)
    cfg = dict(vw.DEFAULT)
    if args.fast:                                   # 확인용: 평소 20초, 넘긴 뒤 확인 12초, 예비 머묾 40초
        cfg.update(base_sec=20, verify_sec=12, verify_min_samples=8, min_samples=8, min_backup_sec=40,
                   retry_return_sec=40, cooldown_sec=30)
    alias, bk = args.iface, args.probe_iface
    pip, pgw, _ = pl.ip_config(alias)
    if not pip:
        print(f"{alias} 에 주소가 없습니다")
        return 1
    bst = pl.wifi_state(bk) if bk else {}
    bip, bgw = (pl.ip_config(bk)[:2] if bk and bst.get("connected") else (None, None))
    can_switch = bool(bip) and not args.dry_run
    bk_ssid = bst.get("ssid")
    bk_profile = bst.get("profile") or bk_ssid
    return_cut = can_switch and bool(bk_ssid) and not args.keep_backup
    ist = pl.wifi_state(alias)
    in_ssid = ist.get("ssid")
    in_profile = ist.get("profile") or in_ssid
    switch_cut = can_switch and bool(in_ssid) and not args.keep_primary
    use_block = can_switch and not args.no_block      # 기본: 떠나는 쪽 수신 차단 (실패하면 위의 끊기로)
    print(f"VPN 감시: exit node {en['name']} · 서버까지 = 서버 터널 주소 ping · 인터넷 = {cfg['ext_host']} (터널로)")
    print("예비: " + (f"{bk} ({'연결됨' if bip else '연결 안 됨'})" if bk else "없음 (감시만)")
          + (" · 시험 모드(넘기지 않음)" if args.dry_run else "")
          + (" · 넘기고 되돌릴 때 떠나는 쪽 Tailscale 수신을 막음" if use_block else
             (" · 넘길 때 내장을 잠깐 끊음" if switch_cut else "") + (" · 되돌릴 때 예비를 잠깐 끊음" if return_cut else "")))
    if args.fake_kind:
        print(f"※ 확인용: {args.fake_after:.0f}초 뒤부터 판단을 '{vw.KIND_KO[args.fake_kind]}' 로 바꿔 넣습니다 (실제 측정은 그대로 기록)")

    p = {"gw": pl.Pinger(pip, pgw, cfg["ping_interval"]) if pgw else None,
         "bgw": pl.Pinger(bip, bgw, cfg["ping_interval"]) if bip and bgw else None,
         "srv": pl.Pinger("0.0.0.0", en["ip"], cfg["ping_interval"]),
         "ext": pl.Pinger("0.0.0.0", cfg["ext_host"], cfg["ping_interval"])}
    for x in p.values():
        if x:
            x.start()
            time.sleep(0.25)
    traffic = _Traffic([alias, bk])
    traffic.start()
    print("내 기기 트래픽: " + (f"터널({traffic.tunnel}) 기준" if traffic.tunnel else "터널 어댑터를 못 찾아 실제 어댑터 기준"))

    def samples(key):
        return (p[key].samples.get("idle") if p.get(key) else None) or []

    def cut_and_reconnect(which="backup"):
        """떠나는 쪽을 잠깐 끊었다 붙임 (되돌릴 때 예비, 넘길 때 내장). 다시 붙어 주소가 바뀌었으면 그쪽 공유기 ping 을 새 주소로."""
        iface, prof, ssid, key = ((bk, bk_profile, bk_ssid, "bgw") if which == "backup"
                                  else (alias, in_profile, in_ssid, "gw"))
        r = _cut_reconnect(iface, prof, ssid, lambda: samples("srv"))
        nip, ngw = pl.ip_config(iface)[:2] if r["reconnect_ok"] else (None, None)
        if p.get(key) and nip and ngw and (nip, ngw) != (p[key].src, p[key].dst):
            old = p[key]
            old.stop()
            p[key] = pl.Pinger(nip, ngw, cfg["ping_interval"])
            p[key].samples = old.samples        # 지난 기록은 이어서 (판단 창은 시각으로 자름)
            p[key].start()
            r["ip_changed"] = True
        return r

    def primary_now():
        """원래(내장) Wi-Fi 가 감시를 시작했을 때와 같은 네트워크인지 → ('same' | 'moved' | 'readdr' | 'down', 주소, 공유기).
        moved = 다른 Wi-Fi 이름이거나 공유기 주소가 다름, readdr = 같은 네트워크인데 노트북 주소만 바뀜, down = 주소·공유기 없음(끊김)."""
        nip, ngw = pl.ip_config(alias)[:2]
        if not nip or not ngw:
            return "down", None, None
        ssid = pl.wifi_state(alias).get("ssid")
        if (in_ssid and ssid and ssid != in_ssid) or ngw != p["gw"].dst:
            return "moved", nip, ngw
        return ("same" if nip == p["gw"].src else "readdr"), nip, ngw

    # 화면에서 돌릴 때 (service.run_vpn_watch, 12-03): stop_event 가 켜지면 멈추고, on_event(kind, data) 로 상태를 바로 알림.
    # kind: start / base / poll / switch / return / alert(문제인데 넘기지 않음). 콘솔에서는 둘 다 없음 (print 만)
    stop = getattr(args, "stop_event", None)
    hook = getattr(args, "on_event", None)

    def emit(event, **data):
        # 첫 인자 이름을 'kind' 로 하면 판단 알림의 data 'kind' 와 겹쳐 TypeError 로 감시가 멈춤 (12-03 실기에서 겪음)
        if hook:
            try:
                hook(event, data)
            except Exception:
                pass

    inner = [c["metric"] for c in current_metrics(alias)]
    normal = max(500, (max(inner) + 10) if inner else 0)
    t0 = time.time()
    ctl = vw.Controller(cfg, now=t0)
    base, log = None, []
    # 넘길 수 없는 이유 (그러면 지켜보기만 함). 시험 모드(--dry-run)는 일부러 안 넘기는 것이라 해당 없음
    no_backup = None
    if not args.dry_run:
        if not bk:
            no_backup = "예비로 쓸 외장 어댑터가 없습니다"
        elif not bip:
            no_backup = f"외장 어댑터({bk})가 Wi-Fi 에 연결되어 있지 않습니다"
        elif bridge_metric(inner) is None:        # 넘길 때마다 실패할 것이라 미리 (내장 메트릭이 이미 1 이거나 못 읽음)
            no_backup, can_switch = "원래 Wi-Fi 의 우선순위를 읽지 못했거나 이미 가장 높아 예비를 앞세울 수 없습니다", False
    halt = None                 # 감시를 멈추는 이유 (None 이 아니면 반복을 끝내고 호출한 쪽에 알림)
    helper_dead = False         # 관리자 도우미가 응답하지 않음 (끝낼 때 기다리지 않고 복구 전용 도우미로)
    phys_backup = False         # 터널이 실제로 예비에 있는지 (끝낼 때 되돌릴지. 판단 상태와 다를 수 있음: 되돌리기가 실패한 때)
    both_check = False          # 예비에서 서버 응답이 하나도 없어 돌아옴 → 원래에서도 없으면 서버가 죽은 것
    backup_bad_until = 0.0      # 예비가 응답하지 않았음 → 이때까지는 넘기지 않음
    restore_note = None
    server_dead = False         # 멈춘 이유가 '출구 서버가 응답 없음' (화면은 이때만 출구 서버를 끔. 그 밖의 멈춤은 VPN 을 켜 둠, 12-03)
    server_gone = False         # Tailscale 이 출구 서버를 '연결 안 됨'으로 봐서 멈춤 (끝낼 때 서버 응답을 기다리지 않음)
    # guid 를 넘겨야 등록된 작업 도우미(UAC 없음)를 쓴다. 없으면 매번 UAC 창 (12-03 발견: 감시가 늘 UAC 로 띄우고 있었음)
    guard = MetricGuard(bk, normal, force=True, guid=bst.get("guid"), description=bst.get("description"))         if can_switch else None
    try:
        if guard:
            guard.__enter__()
            print(f"예비 우선순위 도우미: {guard.note}")
            if not guard.active:
                can_switch = False
                no_backup = f"우선순위를 바꾸는 관리자 도우미를 시작하지 못했습니다 ({guard.note})"
        watch_only = not can_switch and not args.dry_run
        if watch_only:
            print(f"※ 예비로 넘길 수 없어 지켜보기만 합니다: {no_backup}")
        vpn.rebind()                              # 시작할 때 터널을 원래(내장) 어댑터로 (전에 외장으로 옮겨 간 채일 수 있음)
        # 시간은 도우미가 준비된 뒤부터 센다 (12-03: 도우미가 뜨는 데 1분 가까이 걸린 실행에서 --minutes 측정 시간과
        # --fake-after/--fake-until 구간이 그만큼 줄어 넘기기 전에 끝났음)
        t0 = time.time()
        ctl = vw.Controller(cfg, now=t0)
        end = t0 + args.minutes * 60 if args.minutes else None
        emit("start", server=en["name"], backup=bk if can_switch else None,
             backup_ssid=bk_ssid if can_switch else None, base_sec=cfg["base_sec"],
             method=("block" if use_block else "cut" if (switch_cut or return_cut) else None) if can_switch else None,
             no_backup=no_backup if watch_only else None)
        while end is None or time.time() < end:
            if stop is not None:
                if stop.wait(5):
                    break
            else:
                time.sleep(5)
            now = time.time()
            on_backup = ctl.state in (vw.BACKUP, vw.TRY_SWITCH)
            since = max(now - cfg["window_sec"], ctl.since)
            gw = vw.stats(samples("bgw" if on_backup else "gw"), since, now)
            srv, ext = vw.stats(samples("srv"), since, now), vw.stats(samples("ext"), since, now)
            if base is None:
                if now - t0 < cfg["base_sec"]:
                    print(f"[{time.strftime('%H:%M:%S')}] 평소 재는 중 ({now - t0:.0f}/{cfg['base_sec']}초) · "
                          f"공유기 {_fmt(gw['p90'])} · 서버까지 {_fmt(srv['p90'])} · 인터넷 {_fmt(ext['p90'])}ms")
                    emit("poll", state="base", elapsed=round(now - t0), base_sec=cfg["base_sec"],
                         gw=gw["p90"], srv=srv["p90"], ext=ext["p90"])
                    continue
                g0, s0, e0 = (vw.stats(samples(k), t0, now) for k in ("gw", "srv", "ext"))
                if s0.get("p90") is None:         # 평소를 재는 동안 서버 응답이 한 번도 없음: 비교할 기준이 없다
                    halt = "출구 서버가 응답하지 않아 평소 상태를 잴 수 없습니다."
                    server_dead = True
                    break
                base = vw.make_base(g0, s0, e0)
                print(f"평소: 공유기 p90 {_fmt(g0['p90'])} · 서버까지 p90 {_fmt(s0['p90'])} · 인터넷 p90 {_fmt(e0['p90'])}ms")
                emit("base", gw=g0["p90"], srv=s0["p90"], ext=e0["p90"])
                ctl.since = now
                continue
            own = vw.traffic_mbps(traffic.out, now - cfg["window_sec"], now)
            kind, why = vw.judge(gw, srv, ext, base, metrics, cut, cfg["min_samples"], own, cfg["own_traffic_level"])
            if args.fake_kind and now - t0 >= args.fake_after and ctl.state in (vw.PRIMARY, vw.TRY_RETURN) \
                    and not (args.fake_until and now - t0 >= args.fake_until):
                kind, why = args.fake_kind, f"(확인용으로 넣은 판단) 실제: {KIND(kind)} {why}"

            # ---- 도는 중에 무언가 죽었는지 (판단보다 먼저 본다)
            # 원래 Wi-Fi 가 다른 네트워크로 바뀜: 공유기 ping 이 옛 주소에 묶여 모두 실패 → 'Wi-Fi 문제'로 넘김·복귀를 되풀이하게 됨
            if not on_backup and p.get("gw") and no_reply(vw.stats(samples("gw"), now - GW_GONE_SEC, now), GW_GONE_MIN):
                what, nip, ngw = primary_now()
                if what == "moved":
                    halt = "원래 Wi-Fi 가 다른 네트워크로 바뀌어 평소 기준이 맞지 않습니다. 다시 켜면 새 네트워크의 평소 상태를 잽니다."
                    break
                if what == "readdr":              # 같은 네트워크, 노트북 주소만 바뀜: 공유기 ping 을 새 주소로 (옛 기록은 버림)
                    p["gw"].stop()
                    p["gw"] = pl.Pinger(nip, ngw, cfg["ping_interval"])
                    p["gw"].start()
                    ctl.streak = 0
                    print(f"[{time.strftime('%H:%M:%S')}] 원래 Wi-Fi 의 주소가 바뀌어 공유기 측정을 새 주소로 다시 시작합니다")
                    continue
            # 출구 서버 자체가 꺼짐: 최근 응답이 하나도 없고 Tailscale 도 서버를 '연결 안 됨'으로 봄 → 넘겨 볼 것 없이 멈춤
            # (상태 읽기는 응답이 없을 때만. 어느 상태에서든: 넘긴 직후 확인 중이어도 예비로 버틸 이유가 없음)
            if no_reply(vw.stats(samples("srv"), now - SERVER_GONE_SEC, now), SERVER_GONE_MIN) \
                    and server_offline(vpn.status()):
                halt = "출구 서버가 Tailscale 에서 연결 끊김으로 표시되고 응답하지 않습니다. 서버가 꺼졌거나 서버 쪽 인터넷이 끊겼을 수 있습니다."
                server_gone = server_dead = True
                break
            # 예비에서 서버 응답이 하나도 없어 돌아온 뒤: 원래에서도 없으면 서버가 죽은 것 (VPN 을 켜 두면 인터넷이 막힘)
            if both_check and not on_backup:
                chk = vw.stats(samples("srv"), ctl.since, now)
                if no_reply(chk, BOTH_CHECK_MIN):
                    halt = "출구 서버가 원래 Wi-Fi 와 예비 Wi-Fi 어느 쪽으로도 응답하지 않습니다."
                    server_dead = True
                    break
                if (chk.get("n") or 0) >= BOTH_CHECK_MIN:    # 원래에서는 응답이 옴 → 예비 쪽이 죽은 것: 한동안 넘기지 않음
                    both_check, backup_bad_until = False, now + BACKUP_BAD_HOLD_SEC
            no_switch_why = no_backup if watch_only else \
                "예비 Wi-Fi 가 조금 전 응답하지 않았습니다" if now < backup_bad_until else None
            # 넘길 곳이 없는데 서버 응답이 1분 가까이 하나도 없음: 서버가 죽었든 회선이 죽었든 VPN 을 켜 둘 이유가 없음
            if no_switch_why and not on_backup and no_reply(srv, SERVER_DEAD_MIN):
                halt = "출구 서버가 1분 가까이 응답하지 않고 넘길 예비도 없습니다."
                server_dead = True
                break

            forced = alert = False
            if can_switch and ctl.state == vw.BACKUP and no_reply(
                    vw.stats(samples("srv"), max(now - BACKUP_DEAD_SEC, ctl.since), now), BACKUP_DEAD_MIN):
                # 예비에 있는 동안 예비가 죽음 (핫스팟 꺼짐 등): 돌아가 볼 시각을 기다리지 않고 바로 원래로
                ctl._go(vw.TRY_RETURN, now)
                action, reason = "return", "예비 Wi-Fi 에서 출구 서버 응답이 없어 바로 원래로 돌아갑니다"
                forced = both_check = True
            else:
                prev_state = ctl.state
                action, reason = ctl.step(now, kind, why, srv)
                if can_switch and prev_state == vw.TRY_SWITCH and action == "return" \
                        and no_reply(srv, cfg["verify_min_samples"]):
                    both_check = True             # 넘긴 뒤 확인하는 동안 예비에서 응답이 하나도 없었음
            if action == "switch" and no_switch_why:
                # 넘길 곳이 없음: 판단 상태를 원래로 돌려놓고 알리기만 (같은 알림은 NO_SWITCH_ALERT_SEC 뒤에 다시)
                ctl._go(vw.PRIMARY, now)
                ctl.cooldown_until = now + NO_SWITCH_ALERT_SEC
                action, alert = None, True
                reason = f"{KIND(kind)} · {why} → 넘기지 않습니다: {no_switch_why}"
            elif no_switch_why and action is None and ctl.state == vw.PRIMARY and kind in (vw.WIFI, vw.LINE) \
                    and now < ctl.cooldown_until:
                reason = f"{KIND(kind)} · {why} (넘기지 않음: {no_switch_why})"

            done, cut_rec = None, None
            if action and can_switch:
                m = bridge_metric([c["metric"] for c in current_metrics(alias)]) if action == "switch" else normal
                if m is None:
                    halt = "원래 Wi-Fi 의 우선순위가 이미 가장 높아 예비로 넘길 수 없습니다."
                    done = False
                else:
                    done = guard.set_metric(m) or guard.set_metric(m)   # 한 번은 다시 (도우미가 잠깐 늦은 것일 수 있음)
                    if not done:
                        # 도우미가 죽음 (작업 스케줄러 2시간 제한 등): 넘기지도 되돌리지도 못하므로 멈춘다
                        helper_dead = True
                        halt = "우선순위를 바꾸는 관리자 도우미가 동작하지 않아 " + (
                            "예비로 넘기지 못했습니다." if action == "switch" else "예비에서 원래 Wi-Fi 로 되돌리지 못했습니다.")
                if done and action != "switch" and use_block:
                    vpn.rebind()                  # 보내는 쪽은 내장으로 (도우미가 경로 알림도 일으킴)
                    # 받는 쪽(서버가 고름)도 집으로: 예비 수신을 잠깐 막고, 서버가 집으로 보내면 풂
                    cut_rec = _block_wait(guard, "self", lambda: samples("srv"))
                    unblocked = guard.set_block("none")
                    reason += f" ({_block_note(cut_rec, '예비', '집')}{'' if unblocked else ', 차단 풀기 실패'})"
                    if not cut_rec["ok"] and return_cut:
                        cut_rec = cut_and_reconnect("backup")
                        reason += f" → 대신 ({_cut_note(cut_rec)})"
                    ctl.since = time.time()       # 확인 구간은 옮겨 간 뒤부터
                elif done and action != "switch" and return_cut:
                    vpn.rebind()                  # 보내는 쪽은 내장으로
                    cut_rec = cut_and_reconnect("backup")  # 받는 쪽(서버가 고름)도 집으로: 예비를 잠깐 끊음
                    reason += f" ({_cut_note(cut_rec)})"
                    ctl.since = time.time()       # 확인 구간은 옮겨 간 뒤부터 (끊는 동안의 손실이 섞이지 않게)
                elif done:
                    vpn.rebind()                  # 터널이 새 기본 경로를 따라가게 (안 하면 메트릭을 되돌려도 외장에 남음)
                    if action == "switch" and use_block:
                        # 나빠진 내장으로 들어오는 수신을 막아 서버가 예비로 보내게. 예비에 있는 동안 계속 막아 둔다
                        # (12-03: 내장이 살아 있으면 서버는 손실 중이어도 지연이 짧은 집 경로로 돌아감)
                        cut_rec = _block_wait(guard, "other", lambda: samples("srv"))
                        reason += f" ({_block_note(cut_rec, '내장', '예비')})"
                        if not cut_rec["ok"] and switch_cut:
                            cut_rec = cut_and_reconnect("primary")
                            reason += f" → 대신 ({_cut_note(cut_rec, '내장', '예비')})"
                    elif action == "switch" and switch_cut:
                        # 나빠진 내장을 잠깐 끊어 보내기·받기 모두 예비로 (12-03 실제 손실 시험: 안 끊으면 9번 연속 못 넘김)
                        cut_rec = cut_and_reconnect("primary")
                        reason += f" ({_cut_note(cut_rec, '내장', '예비')})"
                    to, frm = (bk, alias) if action == "switch" else (alias, bk)
                    moved, move_note = _confirm_move(to, frm)
                    if cut_rec:
                        ctl.since = time.time()
                    if not moved and action == "switch":
                        # 실제로 안 옮겨 갔으면 '넘겨 봤는데 안 나음'으로 잘못 판단하지 않게 원래대로 (되돌린 효과 없음 대기도 안 함)
                        guard.set_metric(normal)
                        if guard.block:
                            guard.set_block("none")
                        vpn.rebind()
                        ctl._go(vw.PRIMARY, now)
                        reason += f" → 터널이 예비로 안 옮겨 가서 넘기지 못함 ({move_note})"
                        done = False
                    else:
                        reason += f" ({move_note})"
                if action == "switch":
                    phys_backup = bool(done)      # 안 옮겨 갔으면 위에서 원래대로 돌려놓았음
                elif done:
                    phys_backup = False
            print(f"[{time.strftime('%H:%M:%S')}] {ctl.state:<10} 공유기 {_fmt(gw['p90'])}·서버까지 {_fmt(srv['p90'])}·"
                  f"인터넷 {_fmt(ext['p90'])}ms (손실 {_fmt(srv['loss_pct'])}/{_fmt(ext['loss_pct'])}%) → {reason}"
                  + (f"  [{'넘김' if action == 'switch' else '되돌림'}{'' if done else ' (시험·못 함)'}]" if action else ""))
            emit("poll", state=ctl.state, kind=kind, kind_ko=KIND(kind) if kind else None, reason=reason,
                 gw=gw["p90"], srv=srv["p90"], ext=ext["p90"], srv_loss=srv["loss_pct"], ext_loss=ext["loss_pct"])
            if action and not halt:               # 멈추는 중이면 '잠시 뒤 다시 시도' 알림 대신 멈춘 이유가 나감
                emit("switch" if action == "switch" else "return", done=bool(done), can_switch=can_switch,
                     state=ctl.state, reason=reason, forced=forced)
            if alert:
                emit("alert", kind=kind, kind_ko=KIND(kind), why=no_switch_why, reason=reason)
            log.append({"t": round(now - t0, 1), "state": ctl.state, "kind": kind, "why": why, "action": action,
                        "done": done, "reason": reason, "cut": cut_rec, "gw": gw, "srv": srv, "ext": ext, "own_mbps": own,
                        "phys_mbps": vw.traffic_mbps(traffic.out_phys, now - cfg["window_sec"], now),
                        "nic_bytes": _nic_bytes([alias, bk] if bk else [alias])})
            if halt:
                break
    except KeyboardInterrupt:
        print("\n끝냅니다")
    finally:
        end_cut = None
        if guard:
            was_backup = phys_backup               # 판단 상태가 아니라 터널이 실제로 있는 곳 (되돌리기가 실패했을 수 있음)
            if was_backup and not helper_dead:
                guard.set_metric(normal)
            # 서버가 꺼졌으면 집으로 돌려놓을 상대가 없어 기다려도 소용없음 (12-03 c 재시험: 끝낼 때 10초를 그냥 기다림)
            if was_backup and use_block and guard.active and not helper_dead and not server_gone:
                # 예비에 있는 채로 끝나면 서버가 핫스팟으로 계속 보낼 수 있음 → 예비 수신을 잠깐 막아 집으로 돌려놓고 풂
                vpn.rebind()
                end_cut = _block_wait(guard, "self", lambda: samples("srv"))
                guard.set_block("none")
                print("끝낼 때 예비 정리: " + _block_note(end_cut, "예비", "집"))
            guard.__exit__(None, None, None)       # 도우미가 끝나며 수신 차단 규칙도 지움
            restored = True
            if helper_dead and guard.restored is not True:
                # 죽은 도우미는 우선순위·수신 차단 규칙을 못 되돌린다 → 복구 전용 도우미를 새로 (UAC 없이 될 때만)
                restored, restore_note = _restore_dead_helper(guard, bk)
                print(f"우선순위·수신 차단 규칙: {restore_note}")
            vpn.rebind()
            if was_backup and restored and return_cut and not server_gone and not (end_cut and end_cut.get("ok")):
                # 예비에 있는 채로 끝나면 서버가 핫스팟으로 계속 보낼 수 있음 (감시가 끝난 뒤에도 휴대폰 데이터)
                end_cut = cut_and_reconnect("backup")
                print("끝낼 때 예비 정리: " + _cut_note(end_cut))
        for x in p.values():
            if x:
                x.stop()
        traffic.stop()
    rec = {"kind": "vpn-watch", "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t0)), "code": _git_rev(),
           "rule_version": vw.RULE_VERSION,
           "exit_node": en["name"], "backup_adapter": bk, "can_switch": can_switch, "dry_run": args.dry_run,
           "use_block": use_block, "return_cut": return_cut, "switch_cut": switch_cut, "end_cut": end_cut,
           "halt": halt, "no_backup": no_backup, "helper_dead": helper_dead,
           "fake": {"kind": args.fake_kind, "after": args.fake_after, "until": args.fake_until} if args.fake_kind else None,
           "config": cfg, "base": base, "polls": log,
           "samples": {k: [(round(t - t0, 2), r) for t, r in samples(k)] for k in p if p[k]},
           "traffic": traffic.record(lambda t: round(t - t0, 2))}
    _save_rec(args.save, "vpn-watch", rec)
    if halt:
        # 스스로 멈춤: 이유를 호출한 쪽에 (화면은 service.run_vpn_watch 가 출구 서버를 끄고 알림으로)
        if helper_dead:
            halt += f" 우선순위와 수신 차단 규칙은 {restore_note or '프로그램을 다시 켜면 되돌립니다'}."
        args.stop_reason = halt
        args.stop_server_dead = server_dead
        print(f"VPN 감시를 멈췄습니다: {halt}")
        if hook is None:
            print("출구 서버는 켜져 있습니다. 끄려면: python -m netdiag wifi-vpn --off")
        return 2
    return 0


def KIND(k):
    from netdiag.experimental.vpnwatch import KIND_KO
    return KIND_KO.get(k, "판단 전") if k else "판단 전"


# ---------------------------------------------------------------- A: VPN 을 켜도 메인 진단 측정이 그대로인가

def _run_probes(sec):
    """메인 진단과 같은 측정(LiveProbeSet, 동결 probes)을 sec 초 돌려 측정값 목록 + 시작 때 네트워크 정보. DB 는 안 씀."""
    import queue
    from netdiag.probes.live import LiveProbeSet
    ps = LiveProbeSet()
    info = ps.network_info()
    q = queue.Queue()
    ps.start(q)
    time.sleep(sec)
    ps.stop()
    time.sleep(1.2)
    items = []
    while not q.empty():
        items.append(q.get_nowait())
    return info, items, ps


def _phase_stats(items, info, ps, cfg):
    from netdiag.analysis.stats import stats_options, window_stats
    from netdiag.models import ProbeNote, PingResult, SlowSample
    from netdiag.pipeline.window import WindowBuilder
    b = WindowBuilder(cfg["window_sec"])
    data = [x for x in items if not isinstance(x, ProbeNote)]
    for x in data:
        b.add(x)
    end = max((x.ts for x in data), default=time.time())
    st = window_stats(b.snapshot(end), **stats_options(cfg))
    slows = [x for x in data if isinstance(x, SlowSample)]
    pings = [x for x in data if isinstance(x, PingResult)]
    by = {}
    for p in pings:
        k = p.target.split(":")[0]
        by.setdefault(k, [0, 0])
        by[k][0] += 1
        by[k][1] += p.rtt_ms is None
    return {"stats": {k: (round(v, 2) if isinstance(v, float) else v) for k, v in st.items()},
            "interface": info.interface, "gateway_found": bool(info.gateway), "dns_server_public": bool(
                vpn.bypass_hosts([info.dns_server])) if info.dns_server else None,
            "wifi_read": sum(1 for s in slows if s.ssid) , "slow_samples": len(slows),
            "pings": {k: {"sent": n, "lost": lost} for k, (n, lost) in by.items()},
            "isp_kind": ps.isp_kind, "ext_target": ps.ext_target,
            "notes": [x.message for x in items if isinstance(x, ProbeNote)]}


COMPARE_METRICS = ["gw_rtt_p90", "gw_loss_pct", "gw_jitter", "ext_rtt_p90", "ext_loss_pct", "dns_med", "dns_fail_pct",
                   "tcp_med", "rssi_med", "bg_mbps", "isp_rtt_p90", "isp_loss_pct", "peer_rtt_p90"]


def cmd_wifi_vpn_diagcheck(args):
    from netdiag.config import load_config
    from netdiag.probes import winapi
    cfg = load_config(None)
    phases = [p.strip() for p in args.phases.split(",") if p.strip()]
    st = vpn.status()
    if "on" in phases and not any(o["name"] == args.exit_node and o["online"] for o in st.get("options") or []):
        print(f"exit node {args.exit_node} 를 쓸 수 없습니다")
        _print_status(st)
        return 1
    vpn.clear_exit_node()
    wifi = winapi.default_route()                    # VPN 끈 상태의 원래 Wi-Fi (우회 경로를 붙일 곳)
    out = []
    for i, ph in enumerate(phases, 1):
        print(f"===== {i}/{len(phases)} VPN {'켬 (+ 측정 대상 우회)' if ph == 'on' else '끔'} · {args.sec}초 =====")
        guard = None
        try:
            if ph == "on":
                ok, msg = vpn.use_exit_node(args.exit_node)
                vpn.wait_exit_node(True)
                if not args.no_bypass:
                    guard = vpn.RouteGuard(vpn.measurement_targets(wifi.get("dns_servers") or []),
                                           _if_index(wifi.get("interface")), wifi.get("gateway"))
                    guard.__enter__()
                    print(guard.note)
            info, items, ps = _run_probes(args.sec)
            r = _phase_stats(items, info, ps, cfg)
        finally:
            if guard:
                guard.__exit__(None, None, None)
            if ph == "on":
                vpn.clear_exit_node()
                time.sleep(2)
        r.update(phase=ph, bypass=bool(guard and guard.active), bypass_count=guard.count if guard else 0)
        print(f"  읽은 어댑터 {r['interface']} · 공유기 {'찾음' if r['gateway_found'] else '못 찾음'} · "
              f"Wi-Fi 정보 {r['wifi_read']}/{r['slow_samples']} · 외부 대상 {r['ext_target']} · 통신사 대상 {r['isp_kind']}")
        out.append(r)
    print()
    print(f"{'지표 (최근 1분)':<16}" + "".join(f"{'VPN ' + r['phase']:>12}" for r in out))
    for m in COMPARE_METRICS:
        print(f"{m:<16}" + "".join(f"{_fmt(r['stats'].get(m)):>12}" for r in out))
    rec = {"kind": "vpn-diagcheck", "time": time.strftime("%Y-%m-%d %H:%M:%S"), "code": _git_rev(),
           "exit_node": args.exit_node, "sec": args.sec, "phases": out}
    _save_rec(args.save, "vpn-diag", rec)
    return 0


def _fmt(v):
    return "-" if v is None else f"{v:.1f}" if isinstance(v, float) else str(v)


def _save_rec(folder, prefix, rec):
    if not folder:
        return
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, time.strftime(f"{prefix}-%Y%m%d-%H%M%S.json"))
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False, indent=1)
    print(f"기록: {path}")


# ---------------------------------------------------------------- C: VPN 을 켜면 평소에 얼마나 느려지나

def _download_mbps(url, sec):
    from urllib.parse import urlsplit
    u = urlsplit(url)
    try:
        c = http.client.HTTPSConnection(u.hostname, u.port or 443, timeout=10, context=ssl.create_default_context())
        c.request("GET", u.path + (f"?{u.query}" if u.query else ""), headers={"User-Agent": "netdiag-vpn-cost"})
        r = c.getresponse()
        if r.status != 200:
            return None
        t0, n = time.perf_counter(), 0
        while time.perf_counter() - t0 < sec:
            b = r.read(256 * 1024)
            if not b:
                break
            n += len(b)
        dt = time.perf_counter() - t0
        c.close()
        return round(n * 8 / dt / 1e6, 1) if dt > 0 else None
    except Exception:
        return None


def _cost_round(args):
    import statistics
    from urllib.parse import urlsplit
    from netdiag.probes import winapi
    from netdiag.probes.live import tcp_connect_ms
    p = winapi.Pinger(args.ping_host)
    rtts = []
    for _ in range(args.pings):
        t0 = time.perf_counter()
        rtts.append(p.echo(1000))
        time.sleep(max(0.0, 0.2 - (time.perf_counter() - t0)))
    p.close()
    ok = sorted(r for r in rtts if r is not None)
    host = urlsplit(args.dl_url).hostname
    tcps = [t for t in (tcp_connect_ms(host, 443) for _ in range(5)) if t is not None]
    return {"ping_med": statistics.median(ok) if ok else None,
            "ping_p90": ok[min(len(ok) - 1, int(len(ok) * 0.9))] if ok else None,
            "ping_loss": sum(r is None for r in rtts), "tcp_med": round(statistics.median(tcps), 1) if tcps else None,
            "dl_mbps": _download_mbps(args.dl_url, args.dl_sec)}


def cmd_wifi_vpn_cost(args):
    import statistics
    st = vpn.status()
    if not any(o["name"] == args.exit_node and o["online"] for o in st.get("options") or []):
        print(f"exit node {args.exit_node} 를 쓸 수 없습니다")
        return 1
    rounds = []
    try:
        for i in range(1, args.rounds + 1):
            for ph in ("off", "on"):
                if ph == "on":
                    vpn.use_exit_node(args.exit_node)
                    vpn.wait_exit_node(True)
                    time.sleep(2)
                else:
                    vpn.clear_exit_node()
                    time.sleep(2)
                r = dict(_cost_round(args), round=i, phase=ph, time=time.strftime("%H:%M:%S"))
                print(f"{i}회 VPN {ph:>3}: ping {_fmt(r['ping_med'])}/{_fmt(r['ping_p90'])}ms (손실 {r['ping_loss']}) · "
                      f"TCP {_fmt(r['tcp_med'])}ms · 다운로드 {_fmt(r['dl_mbps'])}Mbps")
                rounds.append(r)
    finally:
        vpn.clear_exit_node()
    summ = {}
    for ph in ("off", "on"):
        rs = [r for r in rounds if r["phase"] == ph]
        summ[ph] = {k: (round(statistics.median([r[k] for r in rs if r[k] is not None]), 1)
                        if any(r[k] is not None for r in rs) else None)
                    for k in ("ping_med", "ping_p90", "tcp_med", "dl_mbps")}
    print(f"\n중앙값  끔: {summ['off']}\n        켬: {summ['on']}")
    rec = {"kind": "vpn-cost", "time": time.strftime("%Y-%m-%d %H:%M:%S"), "code": _git_rev(),
           "exit_node": args.exit_node, "ping_host": args.ping_host, "dl_host": vpn_host(args.dl_url),
           "dl_sec": args.dl_sec, "rounds": rounds, "summary": summ}
    _save_rec(args.save, "vpn-cost", rec)
    return 0


def vpn_host(url):
    from urllib.parse import urlsplit
    return urlsplit(url).hostname


def add_parsers(sub):
    s = sub.add_parser("wifi-vpn-watch",
                       help="(실험) VPN 을 켠 동안의 감시: 공유기·서버까지·인터넷 세 구간으로 판단, 지금 Wi-Fi 문제면 예비로 넘기고 확인")
    s.add_argument("--iface", default="Wi-Fi")
    s.add_argument("--probe-iface", default=None, help="예비 어댑터 (미리 예비 Wi-Fi 에 붙여 둠, 예: 'Wi-Fi 2'). 없으면 감시만")
    s.add_argument("--minutes", type=float, default=None, help="이만큼만 (없으면 Ctrl+C 까지)")
    s.add_argument("--dry-run", action="store_true", help="판단만, 우선순위는 안 바꿈")
    s.add_argument("--keep-backup", action="store_true",
                   help="되돌릴 때 예비 연결을 끊지 않음 (예전 방식. 서버가 예비로 계속 보낼 수 있음)")
    s.add_argument("--no-block", action="store_true",
                   help="떠나는 쪽 Tailscale 수신 차단(도우미의 방화벽 규칙)을 쓰지 않고 Wi-Fi 잠깐 끊기로 (예전 방식)")
    s.add_argument("--keep-primary", action="store_true",
                   help="넘길 때 내장 연결을 끊지 않음 (예전 방식. 실제 회선 문제에서 넘기지 못하는 일이 잦았음)")
    s.add_argument("--fast", action="store_true", help="확인용으로 시간 값을 짧게 (평소 20초, 확인 12초, 예비 머묾 40초)")
    s.add_argument("--fake-kind", choices=["wifi", "line", "server_line"], default=None,
                   help="확인용: --fake-after 초 뒤부터 판단을 이것으로 바꿔 넣음 (넘기기·확인·되돌리기 동작 시험)")
    s.add_argument("--fake-after", type=float, default=60.0)
    s.add_argument("--fake-until", type=float, default=None, help="이 초 뒤부터는 다시 실제 판단")
    s.add_argument("--save", nargs="?", const="reports/experimental", default="reports/experimental")
    s.add_argument("--switch-config", default=None, help="실험 설정 파일 (출구 서버 지연 기준 vpn.max_server_rtt_ms)")
    s.set_defaults(func=cmd_wifi_vpn_watch)

    s = sub.add_parser("wifi-vpn-diagcheck",
                       help="(실험) VPN 을 켜도 메인 진단 측정이 그대로인지: 끔 → 켬(+측정 대상 우회) → 끔 으로 같은 측정, 1분 지표 비교")
    s.add_argument("--exit-node", default="sonserver")
    s.add_argument("--sec", type=int, default=90, help="단계마다 측정 초 (마지막 60초로 지표 계산)")
    s.add_argument("--phases", default="off,on,off")
    s.add_argument("--no-bypass", action="store_true", help="측정 대상 우회 없이 켬 (진단이 망가지는지 보려고)")
    s.add_argument("--save", nargs="?", const="reports/experimental", default="reports/experimental")
    s.set_defaults(func=cmd_wifi_vpn_diagcheck)

    s = sub.add_parser("wifi-vpn-cost", help="(실험) VPN 비용: 끔/켬 번갈아 ping·TCP 연결·다운로드 속도")
    s.add_argument("--exit-node", default="sonserver")
    s.add_argument("--rounds", type=int, default=3)
    s.add_argument("--pings", type=int, default=30)
    s.add_argument("--ping-host", default=PING_HOST)
    s.add_argument("--dl-url", default=DL_URL)
    s.add_argument("--dl-sec", type=float, default=6.0)
    s.add_argument("--save", nargs="?", const="reports/experimental", default="reports/experimental")
    s.set_defaults(func=cmd_wifi_vpn_cost)

    s = sub.add_parser("wifi-vpn", help="(실험) VPN(Tailscale exit node) 상태·켜기·끄기")
    s.add_argument("--on", nargs="?", const=True, default=None, help="exit node 켜기 (이름, 없으면 온라인인 첫 번째)")
    s.add_argument("--off", action="store_true", help="exit node 끄기")
    s.add_argument("--hold", action="store_true",
                   help="켠 뒤 메인 진단 측정 대상만 원래 Wi-Fi 로 직접 보내고(관리자 1번) Ctrl+C 까지 유지")
    s.add_argument("--switch-config", default=None, help="실험 설정 파일 (출구 서버 지연 기준 vpn.max_server_rtt_ms)")
    s.set_defaults(func=cmd_wifi_vpn)

    s = sub.add_parser("wifi-vpn-roam", help="(실험) 다운로드·ping 중에 Wi-Fi 를 갈아타서 열린 연결이 살아남는지 (VPN 켜고/끄고 비교)")
    s.add_argument("--iface", default="Wi-Fi")
    s.add_argument("--to", required=True, help="갈아탈 Wi-Fi 프로필 (보통 SSID 와 같음)")
    s.add_argument("--ssid", default=None, help="프로필 이름과 SSID 가 다를 때")
    s.add_argument("--before", type=float, default=10.0, help="갈아타기 전 기록 초")
    s.add_argument("--after", type=float, default=30.0, help="갈아탄 뒤 기록 초")
    s.add_argument("--rate-kbps", type=int, default=2000, help="다운로드 읽는 속도 (회선을 채우지 않게)")
    s.add_argument("--ping-host", default=PING_HOST)
    s.add_argument("--dl-url", default=DL_URL,
                   help=f"다운로드 서버 (https, 큰 파일). 12-02 첫 10회는 {CLOUDFLARE_URL} (WARP 로는 막힘)")
    s.add_argument("--no-back", dest="back", action="store_false", help="끝난 뒤 원래 Wi-Fi 로 돌아가지 않음")
    s.add_argument("--from-label", default=None, help="보고서에 쓸 원래 네트워크 이름표 (예: '집 2.4G'). Wi-Fi 이름 대신")
    s.add_argument("--to-label", default=None, help="보고서에 쓸 갈아탈 네트워크 이름표 (예: '핫스팟')")
    s.add_argument("--note", default=None, help="이 실행 메모 (보고서 표에 그대로)")
    s.add_argument("--vpn-label", default=None,
                   help="VPN 종류 이름표 (예: wireguard, warp, ikev2). 없으면 기본 경로 어댑터 설명으로 알아봄")
    s.add_argument("--db", default=None)
    s.add_argument("--switch-config", default=None)
    s.add_argument("--save", nargs="?", const="reports/experimental", default="reports/experimental")
    s.set_defaults(func=cmd_wifi_vpn_roam)
