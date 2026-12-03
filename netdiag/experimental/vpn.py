"""VPN 터널로 갈아타기 끊김 없애기 (실험, BYOS: 사용자 자신의 서버).

한계 (예비 연결·갈아타기): Wi-Fi 를 바꾸면 노트북 IP 가 바뀌어 이미 열린 연결(다운로드·통화·게임)이 끊긴다.
이중 연결로 우선순위를 넘겨도 열린 연결은 원래 어댑터에 남고 새 연결만 예비로 간다 (docs/experimental.md).

해결: 모든 트래픽을 VPN 터널(Tailscale = WireGuard) 안으로 보내고 사용자 서버(exit node)에서 인터넷으로 나가게 한다.
앱은 터널 안의 IP(바뀌지 않음)만 보므로, 바깥에서 터널을 실어 나르는 Wi-Fi 가 바뀌어도 연결이 그대로 이어진다
(WireGuard 는 보내는 쪽 주소가 바뀌어도 서버가 새 주소로 답함).

메인 진단과 겹침: exit node 를 켜면 기본 경로가 Tailscale 어댑터가 되어 메인 진단(동결 probes, 기본 경로 어댑터를 읽음)이
Wi-Fi·공유기를 못 찾는다. probes 는 고칠 수 없으므로 측정 대상(외부 ping·통신사·DNS)만 /32 경로로 원래 Wi-Fi 에 직접
붙인다 (`RouteGuard`, 관리자 도우미, ActiveStore 라 재부팅하면 사라짐, 이 프로그램이 끝나거나 죽으면 지움).
공유기 ping 은 `--exit-node-allow-lan-access` 로 터널 밖.

서버는 사용자 것 (BYOS): Tailscale 에서 exit node 로 켜 둔 아무 기기 (집 리눅스 서버, NAS, 클라우드). 서버 설정은 server/README.md.
"""
import ipaddress
import json
import os
import shutil
import subprocess
import tempfile
import time

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
TS_PATHS = (r"C:\Program Files\Tailscale\tailscale.exe", r"C:\Program Files (x86)\Tailscale\tailscale.exe")


# ---------------------------------------------------------------- 출구 서버까지 지연 검사 (12-02 사용자 결정, BYOS)

MAX_SERVER_RTT_MS = 30          # config/wifi_switch.json 'vpn.max_server_rtt_ms' 가 없을 때


def vpn_limits(switch_cfg=None):
    v = (switch_cfg or {}).get("vpn") or {}
    return {"max_ms": float(v.get("max_server_rtt_ms", MAX_SERVER_RTT_MS)), "pings": int(v.get("check_pings", 10))}


def server_rtt_verdict(rtts, max_ms=MAX_SERVER_RTT_MS):
    """출구 서버까지 ping 결과 [ms | None] → {ok, median, loss_pct, reason} (순수 함수).
    VPN 을 켜면 모든 통신이 서버를 거치므로 서버까지 지연이 모든 연결에 더해진다. 중앙값이 max_ms 를 넘으면 안 씀.
    절반 넘게 응답이 없어도 안 씀 (서버가 꺼졌거나 길이 나쁨)."""
    import statistics
    rtts = list(rtts or [])
    ok_r = [r for r in rtts if r is not None]
    loss = 100.0 * (len(rtts) - len(ok_r)) / len(rtts) if rtts else None
    if not ok_r:
        return {"ok": False, "median": None, "loss_pct": loss, "reason": "출구 서버가 응답하지 않습니다"}
    med = statistics.median(ok_r)
    if loss is not None and loss > 50:
        return {"ok": False, "median": med, "loss_pct": loss,
                "reason": f"출구 서버 응답이 {loss:.0f}% 손실됩니다"}
    if med > max_ms:
        return {"ok": False, "median": med, "loss_pct": loss,
                "reason": f"출구 서버까지 {med:.0f}ms 로 기준 {max_ms:.0f}ms 보다 멉니다. VPN 을 켜면 모든 연결이 이만큼 "
                          "느려지므로 쓸 수 없습니다. 집 서버나 국내 서버를 쓰세요"}
    return {"ok": True, "median": med, "loss_pct": loss, "reason": f"출구 서버까지 {med:.0f}ms (기준 {max_ms:.0f}ms 이하)"}


def check_server_rtt(ip, max_ms=MAX_SERVER_RTT_MS, pings=10):
    """출구 서버 터널 주소에 ping (exit node 를 켜지 않아도 터널로 감) → server_rtt_verdict."""
    from netdiag.experimental.probe_live import Icmp
    icmp, rtts = Icmp(), []
    try:
        for _ in range(pings):
            rtts.append(icmp.ping("0.0.0.0", ip))
            time.sleep(0.2)
    finally:
        icmp.close()
    return server_rtt_verdict(rtts, max_ms)


# ---------------------------------------------------------------- Tailscale 제어

def tailscale_exe():
    for p in TS_PATHS:
        if os.path.exists(p):
            return p
    return shutil.which("tailscale")


def _ts(args, timeout=15):
    exe = tailscale_exe()
    if not exe:
        return 127, "", "Tailscale 이 설치되어 있지 않습니다"
    try:
        r = subprocess.run([exe] + list(args), capture_output=True, text=True, encoding="utf-8",
                           errors="replace", creationflags=NO_WINDOW, timeout=timeout)
        return r.returncode, r.stdout, r.stderr
    except Exception as e:  # 프로브처럼 죽지 않는다
        return 1, "", str(e)


def _peer_name(p):
    """사람이 쓰는 기기 이름 (`tailscale set --exit-node=` 에도 이 이름)."""
    dns = (p.get("DNSName") or "").split(".")[0]
    return dns or p.get("HostName") or ""


def peer_path(p):
    """서버까지 터널이 어떻게 가는지 (순수 함수): 'lan'(같은 네트워크 직접) / 'direct'(인터넷 너머 직접, NAT 뚫음) /
    'relay:<지역>'(Tailscale 중계 서버 DERP, 직접이 안 될 때. 지연이 늘어남) / None(모름). 주소 자체는 남기지 않는다."""
    cur = (p or {}).get("CurAddr") or ""
    if cur:
        host = cur.rsplit(":", 1)[0].strip("[]")
        try:
            return "lan" if ipaddress.ip_address(host).is_private else "direct"
        except ValueError:
            return "direct"
    relay = (p or {}).get("Relay")
    return f"relay:{relay}" if relay else None


def parse_status(d):
    """`tailscale status --json` → 필요한 것만 (순수 함수).
    {running, state, self_ip, exit_node: {name, ip, online, os, path, rx, tx} | None, options: [{name, ip, online, os}]}"""
    d = d or {}
    peers = list((d.get("Peer") or {}).values())
    opts, cur = [], None
    for p in peers:
        ip = next(iter(p.get("TailscaleIPs") or []), None)
        item = {"name": _peer_name(p), "ip": ip, "online": bool(p.get("Online")), "os": p.get("OS") or ""}
        if p.get("ExitNodeOption"):
            opts.append(item)
        if p.get("ExitNode"):
            cur = dict(item, path=peer_path(p), rx=p.get("RxBytes"), tx=p.get("TxBytes"))
    ens = d.get("ExitNodeStatus")
    if ens and cur is None:          # 피어 목록에 없을 때 (드묾): 주소만이라도
        ip = next(iter(ens.get("TailscaleIPs") or []), "").split("/")[0] or None
        cur = {"name": ip or "?", "ip": ip, "online": bool(ens.get("Online")), "os": ""}
    state = d.get("BackendState") or "Unknown"
    self_ips = (d.get("Self") or {}).get("TailscaleIPs") or []
    return {"running": state == "Running", "state": state, "self_ip": next(iter(self_ips), None),
            "exit_node": cur, "options": sorted(opts, key=lambda o: (not o["online"], o["name"]))}


def status():
    rc, out, err = _ts(["status", "--json"])
    if rc == 127:
        return {"installed": False, "running": False, "state": "NotInstalled", "exit_node": None, "options": [],
                "error": err}
    try:
        st = parse_status(json.loads(out))
    except Exception:
        return {"installed": True, "running": False, "state": "Error", "exit_node": None, "options": [],
                "error": (err or out).strip()[:200]}
    st["installed"] = True
    return st


def use_exit_node(name, allow_lan=True):
    """exit node 켜기. 반환 (성공, 메시지). 공유기·같은 네트워크 기기(공유기 ping)는 터널 밖으로."""
    rc, out, err = _ts(["set", f"--exit-node={name}", f"--exit-node-allow-lan-access={'true' if allow_lan else 'false'}"])
    return rc == 0, (err or out).strip()


def clear_exit_node():
    rc, out, err = _ts(["set", "--exit-node="])
    return rc == 0, (err or out).strip()


def rebind():
    """터널 바깥 길(UDP)을 지금 기본 경로 어댑터로 다시 잡게 함 (`tailscale debug rebind`). 반환 성공 여부.
    12-02 실측: Tailscale 은 우선순위(메트릭)를 낮춰 되돌려도 터널을 원래 어댑터로 옮기지 않았다 (외장으로 한 번 옮긴 뒤 계속 외장,
    다운로드 3초에 내장 0MB / 외장 24MB). rebind 하자 바로 내장으로 (내장 10.7MB / 외장 0MB). 그래서 예비로 넘기거나 되돌릴 때마다 부른다.
    'debug' 명령이라 Tailscale 버전이 바뀌면 동작이 달라질 수 있다.
    12-03 (v1.104.7 소스를 읽은 답): `debug rebind` 는 소켓만 다시 열고 새 공인 주소를 다시 알리는 일(ReSTUN)은 안 한다.
    그러면 상대가 옛 주소가 든 목록을 계속 쓸 수 있어서 바로 뒤에 `debug restun` 을 붙인다. rebind 는 실패해도 0 을 돌려준다."""
    rc, _, _ = _ts(["debug", "rebind"])
    _ts(["debug", "restun"])
    return rc == 0


def wait_exit_node(want_on, timeout=15.0):
    """exit node 상태가 원하는 대로 될 때까지 (켜기는 서버와 연결까지 몇 초). 반환: 마지막 status."""
    t0, st = time.time(), status()
    while time.time() - t0 < timeout:
        on = bool(st.get("exit_node")) and st["exit_node"].get("online")
        if bool(on) == bool(want_on):
            break
        time.sleep(0.5)
        st = status()
    return st


# ---------------------------------------------------------------- 이 프로그램이 켠 출구 서버 표시 (12-03 최종 점검)
# 화면의 VPN 감시가 출구 서버를 켠 채 프로그램이 강제로 끝나면(작업 관리자·전원·오류) 출구 서버가 켜진 채 남는다.
# 그러면 프로그램이 꺼진 뒤에도 모든 인터넷이 서버를 거치고(서버가 꺼져 있으면 인터넷이 막힘), 그 상태로 진단을 켜면
# '회선 문제'로 오판한다. 켤 때 표시 파일을 남기고 끌 때 지워서, 다음 실행 때 표시가 남아 있으면 꺼 준다.
# 사용자가 직접 켠 출구 서버는 표시가 없어서 건드리지 않는다.

def exit_mark_path():
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return os.path.join(base, "netdiag", "vpn_exit_on.json")


def mark_exit_on(server):
    """출구 서버를 켜기 직전에 남기는 표시. 못 써도 감시는 막지 않는다."""
    path = exit_mark_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"server": server, "time": time.time()}, f, ensure_ascii=False)
        return True
    except OSError:
        return False


def exit_mark():
    """남아 있는 표시의 서버 이름 (없거나 못 읽으면 None)."""
    try:
        with open(exit_mark_path(), encoding="utf-8") as f:
            v = json.load(f)
        return str(v.get("server") or "") or None if isinstance(v, dict) else None
    except (OSError, ValueError):
        return None


def clear_exit_mark():
    try:
        os.remove(exit_mark_path())
    except OSError:
        pass


def clear_leftover_exit_node():
    """지난 실행이 켠 채 끝낸 출구 서버를 끈다. 반환 (끈 서버 이름 | None, 아직 남은 서버 이름 | None).
    표시가 없으면 아무것도 안 함 (tailscale 도 부르지 않음). 표시의 서버가 지금 켜져 있을 때만 끈다:
    꺼져 있거나 다른 서버로 바뀌어 있으면(사용자가 그 뒤에 직접 바꾼 것) 표시만 지운다."""
    server = exit_mark()
    if not server:
        return None, None
    st = status()
    if st.get("state") == "Error":               # Tailscale 상태를 못 읽음: 다음에 다시 봄
        return None, server
    cur = (st.get("exit_node") or {}).get("name")
    if cur != server:
        clear_exit_mark()
        return None, None
    ok, _ = clear_exit_node()
    if not ok:
        return None, server
    clear_exit_mark()
    return server, None


# ---------------------------------------------------------------- VPN 종류와 상관없이 알아보기

# 어댑터 설명(Description)에 들어가는 말 → VPN 종류. 갈아타기 실험은 어떤 VPN 이든 기본 경로가 터널이면 'VPN 켬'으로 본다
TUNNEL_KINDS = (("tailscale", "tailscale"), ("wireguard", "wireguard"), ("cloudflare", "warp"), ("warp", "warp"),
                ("wan miniport", "windows-vpn"), ("tap-windows", "openvpn"), ("openvpn", "openvpn"),
                ("ovpn", "openvpn"), ("zerotier", "zerotier"), ("netbird", "netbird"), ("wintun", "wireguard"))


def tunnel_kind(description):
    d = (description or "").lower()
    return next((kind for key, kind in TUNNEL_KINDS if key in d), None)


def active_tunnel(route, adapters):
    """기본 경로 어댑터가 VPN 터널이면 {adapter, kind}, 아니면 None (순수 함수).
    route: winapi.default_route() 결과, adapters: winapi.adapters() 결과."""
    name = (route or {}).get("interface")
    a = next((x for x in adapters or [] if x.get("name") == name), None)
    if not a or a.get("wireless"):
        return None
    kind = tunnel_kind(a.get("description"))
    return {"adapter": name, "kind": kind} if kind else None


# ---------------------------------------------------------------- 측정 대상 우회 (메인 진단용)

def _public_v4(h):
    try:
        ip = ipaddress.IPv4Address(str(h).strip())
    except (ipaddress.AddressValueError, ValueError):
        return None
    if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified \
            or ip in ipaddress.IPv4Network("100.64.0.0/10"):      # CGNAT = Tailscale 주소대
        return None
    return str(ip)


def bypass_hosts(*groups):
    """터널 밖(원래 Wi-Fi)으로 직접 보낼 측정 대상 (순수 함수): 공인 IPv4 만, 순서 유지, 중복 없음.
    사설 주소(공유기·사설 DNS)는 allow-lan-access 로 이미 터널 밖이라 뺀다."""
    out = []
    for g in groups:
        for h in ([g] if isinstance(g, str) else (g or [])):
            ip = _public_v4(h)
            if ip and ip not in out:
                out.append(ip)
    return out


MAIN_EXT_TARGETS = ("8.8.8.8", "1.1.1.1")   # 메인 진단 외부 ping (막히면 서로 바뀜, 설계 결정 14)


def measurement_targets(dns_servers=(), extra=()):
    """메인 진단이 칠 수 있는 공인 대상 전부: 외부 ping 두 대상, 어댑터 DNS, 알려진 통신사 DNS 전부(config-v5 통신사 ping·
    다른 통신사 ping. 진단은 기준점의 대상을 쓰므로 어느 것이든 될 수 있음), extra(기준점의 통신사 입구 주소 등).
    probes 는 읽기만. 갈아타기 실험의 ping(9.9.9.9)은 터널로 가야 해서 넣지 않는다."""
    from netdiag.probes.isp import ISP_DNS
    known = [ip for ips in ISP_DNS.values() for ip in ips]
    return bypass_hosts(list(MAIN_EXT_TARGETS), list(dns_servers or []), known, list(extra or []))


def route_script(hosts, if_index, gateway, parent_pid, work_dir):
    """관리자 도우미 (순수 함수): hosts 를 /32 경로로 if_index·gateway 에 붙이고, 정지 파일 또는 부모가 사라지면 지운다.
    값은 여기서 검증해서 넣는다 (IP·정수만, 스크립트에 명령이 끼어들지 않게). 결과는 파일 이름으로 (ready / done)."""
    hs = bypass_hosts(hosts)
    gw = str(ipaddress.IPv4Address(gateway))
    arr = "@(" + ", ".join(f"'{h}'" for h in hs) + ")"
    d = "'" + str(work_dir).replace("'", "''") + "'"
    return f"""$ErrorActionPreference = 'SilentlyContinue'
$dir = {d}; $idx = {int(if_index)}; $gw = '{gw}'; $ppid = {int(parent_pid)}
$hosts = {arr}
$added = @()
foreach ($h in $hosts) {{
  $p = "$h/32"
  if (-not (Get-NetRoute -DestinationPrefix $p -InterfaceIndex $idx -PolicyStore ActiveStore)) {{
    New-NetRoute -DestinationPrefix $p -InterfaceIndex $idx -NextHop $gw -RouteMetric 0 -PolicyStore ActiveStore | Out-Null
    if ($?) {{ $added += $h }} }} }}
New-Item -ItemType File -Force (Join-Path $dir "ready_$($added.Count)") | Out-Null
while ((Get-Process -Id $ppid -ErrorAction SilentlyContinue) -and -not (Test-Path (Join-Path $dir 'stop'))) {{
  Start-Sleep -Milliseconds 300 }}
foreach ($h in $added) {{
  Remove-NetRoute -DestinationPrefix "$h/32" -InterfaceIndex $idx -NextHop $gw -PolicyStore ActiveStore -Confirm:$false }}
New-Item -ItemType File -Force (Join-Path $dir 'done') | Out-Null
"""


class RouteGuard:
    """with RouteGuard(hosts, if_index, gateway) as g: ...   (g.active, g.count: 붙인 경로 수, g.note)
    측정 대상만 원래 Wi-Fi 로 직접. UAC 한 번 (관리자 작업 도우미는 메트릭 전용이라 안 씀)."""

    def __init__(self, hosts, if_index, gateway, ready_timeout=60.0):
        self.hosts, self.if_index, self.gateway = bypass_hosts(hosts), if_index, gateway
        self.ready_timeout = ready_timeout
        self.active, self.count, self.note, self.dir = False, 0, "", None

    def __enter__(self):
        if not self.hosts or not self.gateway or self.if_index is None:
            self.note = "붙일 대상이나 Wi-Fi 공유기 정보가 없음"
            return self
        from netdiag.experimental.elevate import _launch
        self.dir = tempfile.mkdtemp(prefix="netdiag_vpnroute_")
        ok, why = _launch(route_script(self.hosts, self.if_index, self.gateway, os.getpid(), self.dir), self.dir)
        if not ok:
            self.note = why
            return self
        t0 = time.time()
        while time.time() - t0 < self.ready_timeout:
            r = [n for n in os.listdir(self.dir) if n.startswith("ready_")]
            if r:
                self.active, self.count = True, int(r[0][6:])
                self.note = f"측정 대상 {self.count}개를 Wi-Fi 로 직접 보냄 (끝나면 지움)"
                return self
            time.sleep(0.3)
        self.note = "도우미가 시작되지 않았어요"
        open(os.path.join(self.dir, "stop"), "w").close()
        return self

    def __exit__(self, *exc):
        if not self.dir:
            return False
        open(os.path.join(self.dir, "stop"), "w").close()
        t0 = time.time()
        while self.active and time.time() - t0 < 10 and not os.path.exists(os.path.join(self.dir, "done")):
            time.sleep(0.2)
        if os.path.exists(os.path.join(self.dir, "done")):
            shutil.rmtree(self.dir, ignore_errors=True)
        return False


# ---------------------------------------------------------------- 갈아탈 때 열린 연결 확인 (요약은 순수 함수)

def max_gap(times, start, end):
    """start~end 사이 times(오름차순 초) 의 가장 긴 빈틈 (start·end 포함). times 가 없으면 end - start."""
    pts = [start] + [t for t in times if start <= t <= end] + [end]
    return max((b - a for a, b in zip(pts, pts[1:])), default=0.0)


def summarize_roam(stream, pings, t_switch, t_end):
    """갈아타기 실험 요약 (순수 함수).
    stream: {"reads": [(t, 바이트)], "error": (t, 메시지) | None, "eof": t | None}
    pings: [(t, rtt_ms | None)]. t_switch: 갈아타기 요청 시각, t_end: 기록 끝.
    반환: 연결 살아남음, 갈아탄 뒤 받은 바이트, 데이터 끊긴 최대 시간, ping 끊긴 최대 시간·손실 수."""
    reads = stream.get("reads") or []
    err = stream.get("error")
    end = err[0] if err else (stream.get("eof") or t_end)
    after = [(t, n) for t, n in reads if t >= t_switch]
    ok_t = [t for t, r in pings if r is not None]
    lost = sum(1 for t, r in pings if t >= t_switch and r is None)
    survived = err is None and any(n > 0 for _, n in after) and (stream.get("eof") or t_end) >= t_end - 1.0
    return {
        "survived": bool(survived),
        "error": err[1] if err else None,
        "error_after_sec": round(err[0] - t_switch, 1) if err else None,
        "bytes_after": sum(n for _, n in after),
        "stream_gap_sec": round(max_gap([t for t, _ in reads], t_switch, end), 1),
        "ping_gap_sec": round(max_gap(ok_t, t_switch, t_end), 1),
        "ping_lost_after": lost,
    }
