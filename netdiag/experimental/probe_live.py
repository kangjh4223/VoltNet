"""② 연결 후 짧은 측정 (Windows 전용, 실험).

지정한 무선 인터페이스(기본 내장 'Wi-Fi')를 후보 프로필로 연결하고, 모든 측정 트래픽을 그 인터페이스의
IPv4 주소에 묶어서(source bind) 보낸다. Windows 는 strong host 모델(WeakHostSend 꺼짐)이라 출발 주소를
묶으면 그 인터페이스로 나간다 → 외장 어댑터가 기본 경로여도 내장 어댑터를 잴 수 있다.
같은 이유로 실제 사용(내장 하나뿐)에서도 그대로 동작한다.

  - ping: ICMP API(IcmpSendEcho2Ex)로 출발 주소 지정, 공유기 50ms·외부 250ms 간격 (ping.exe 는 1초 간격이라 짧은 측정엔 부족)
  - DNS: 그 인터페이스의 DNS 서버로 UDP 질의 직접 (캐시 우회, 출발 주소 묶음)
  - TCP: google.com:443 연결 시간 (이름 조회는 시스템 기본 경로)
  - 인터넷 확인: msftconnecttest.com (connectivity: ok / portal / none). 포털이면 portal_login 이
    동의 버튼만 있는 HTML form 을 자동 제출 (portal.py 가 허락한 것만, 쿠키 유지, 리다이렉트 따라감)
  - 다운로드: dl_sec 동안만 받고 끊음. 그 동안의 ping 으로 '사용 중 지연'(bloat)
측정 중 화면/진단 Engine 과 함께 돌리지 않는다 (같은 인터페이스를 끊었다 붙임).
"""
import ctypes
import http.client
import os
import random
import socket
import struct
import threading
import time
from ctypes import wintypes

import subprocess

import codecs
import locale

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _oem_encoding():
    """UTF-8 이 아닐 때 쓰는 OEM 코드페이지 (config-v3 전 live.ENC 와 같음. 본 측정은 이제 Windows API 라 실험 코드에만 둔다)."""
    try:
        codecs.lookup("oem")
        return "oem"
    except LookupError:
        return locale.getpreferredencoding(False) or "utf-8"


ENC = _oem_encoding()
from netdiag.experimental.probe import split_netsh_interfaces, profile_is_metered


def run(cmd, timeout=15):
    """예전 live.run 과 같지만 UTF-8 을 먼저 시도한다.
    시스템 로캘이 한국어(949)인 PC 에서 창 없이 실행하면 netsh 는 UTF-8 로, ping 은 cp949 로 내보낸다."""
    try:
        b = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=NO_WINDOW).stdout
    except Exception:
        return ""
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        return b.decode(ENC, errors="replace")


# ---------- ICMP ----------
class _IP_OPTION_INFORMATION(ctypes.Structure):
    _fields_ = [("Ttl", ctypes.c_ubyte), ("Tos", ctypes.c_ubyte), ("Flags", ctypes.c_ubyte),
                ("OptionsSize", ctypes.c_ubyte), ("OptionsData", ctypes.c_void_p)]


class _ICMP_ECHO_REPLY(ctypes.Structure):
    _fields_ = [("Address", wintypes.ULONG), ("Status", wintypes.ULONG), ("RoundTripTime", wintypes.ULONG),
                ("DataSize", wintypes.USHORT), ("Reserved", wintypes.USHORT), ("Data", ctypes.c_void_p),
                ("Options", _IP_OPTION_INFORMATION)]


def _ipaddr(ip):
    return struct.unpack("<I", socket.inet_aton(ip))[0]


class Icmp:
    def __init__(self):
        self.dll = ctypes.WinDLL("iphlpapi.dll")
        self.dll.IcmpCreateFile.restype = wintypes.HANDLE
        self.dll.IcmpSendEcho2Ex.argtypes = [wintypes.HANDLE, wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                             wintypes.ULONG, wintypes.ULONG, ctypes.c_void_p, wintypes.WORD,
                                             ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD]
        self.dll.IcmpSendEcho2Ex.restype = wintypes.DWORD
        self.dll.IcmpCloseHandle.argtypes = [wintypes.HANDLE]
        self.h = self.dll.IcmpCreateFile()
        self.payload = ctypes.create_string_buffer(b"netdiag-probe" + b"\0" * 19, 32)
        self.buf = ctypes.create_string_buffer(ctypes.sizeof(_ICMP_ECHO_REPLY) + 32 + 64)

    def ping(self, src, dst, timeout_ms=1000):
        """RTT(ms, float) 또는 None(손실)."""
        t0 = time.perf_counter()
        n = self.dll.IcmpSendEcho2Ex(self.h, None, None, None, _ipaddr(src), _ipaddr(dst), self.payload, 32,
                                     None, self.buf, len(self.buf), timeout_ms)
        dt = (time.perf_counter() - t0) * 1000
        if not n:
            return None
        rep = _ICMP_ECHO_REPLY.from_buffer(self.buf)
        return dt if rep.Status == 0 else None

    def close(self):
        if self.h:
            self.dll.IcmpCloseHandle(self.h)
            self.h = None


class Pinger(threading.Thread):
    """interval 마다 ping, 결과는 (t, rtt) 로 samples 에. 태그(idle/load)로 구간을 나눈다."""

    def __init__(self, src, dst, interval):
        super().__init__(daemon=True)
        self.src, self.dst, self.interval = src, dst, interval
        self.samples = {}
        self.tag = "idle"
        self._halt = threading.Event()

    def run(self):
        icmp = Icmp()
        try:
            nxt = time.perf_counter()
            while not self._halt.is_set():
                tag = self.tag
                r = icmp.ping(self.src, self.dst)
                self.samples.setdefault(tag, []).append((time.time(), r))
                nxt += self.interval
                d = nxt - time.perf_counter()
                if d > 0:
                    self._halt.wait(d)
                else:
                    nxt = time.perf_counter()
        finally:
            icmp.close()

    def stop(self):
        self._halt.set()
        self.join(2)


# ---------- 묶은(bound) 소켓 측정 ----------
def dns_query_ms(src, server, name, timeout=2.0):
    if not server:
        return None
    tid = random.randint(0, 0xFFFF)
    header = struct.pack(">HHHHHH", tid, 0x0100, 1, 0, 0, 0)
    qname = b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\x00"
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        s.bind((src, 0))
        t0 = time.perf_counter()
        s.sendto(header + qname + struct.pack(">HH", 1, 1), (server, 53))
        while True:
            data, _ = s.recvfrom(2048)
            if len(data) >= 2 and struct.unpack(">H", data[:2])[0] == tid:
                return (time.perf_counter() - t0) * 1000
    except Exception:
        return None
    finally:
        s.close()


def tcp_connect_ms(src, host, port=443, timeout=3.0):
    try:
        addr = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)[0][4]
    except Exception:
        return None
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.bind((src, 0))
        t0 = time.perf_counter()
        s.connect(addr)
        return (time.perf_counter() - t0) * 1000
    except Exception:
        return None
    finally:
        s.close()


CHECK_URL = "http://www.msftconnecttest.com/connecttest.txt"
CHECK_BODY = b"Microsoft Connect Test"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) netdiag-experimental"


def http_fetch(src, url, method="GET", body=None, cookies=None, timeout=5.0, limit=300_000):
    """출발 주소를 묶은 HTTP(S) 요청 하나 (리다이렉트 안 따라감). (status, location, body bytes, 메모).
    포털 페이지는 인증서가 이상한 경우가 많아서 HTTPS 검증 실패면 검증 없이 한 번 더 (동의 제출만 하므로)."""
    import ssl
    from urllib.parse import urlsplit
    u = urlsplit(url)
    host, port = u.hostname, u.port or (443 if u.scheme == "https" else 80)
    path = (u.path or "/") + (f"?{u.query}" if u.query else "")
    headers = {"User-Agent": UA, "Accept": "text/html,*/*"}
    if cookies:
        headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
    if body is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    note = ""
    for ctx in ([ssl.create_default_context(), ssl._create_unverified_context()] if u.scheme == "https" else [None]):
        try:
            if ctx is None:
                c = http.client.HTTPConnection(host, port, timeout=timeout, source_address=(src, 0))
            else:
                c = http.client.HTTPSConnection(host, port, timeout=timeout, source_address=(src, 0), context=ctx)
            c.request(method, path, body=body, headers=headers)
            r = c.getresponse()
            data = r.read(limit)
            if cookies is not None:
                for k, v in r.getheaders():
                    if k.lower() == "set-cookie":
                        name, _, val = v.split(";", 1)[0].partition("=")
                        cookies[name.strip()] = val.strip()
            loc = r.getheader("Location")
            c.close()
            return r.status, loc, data, note
        except ssl.SSLCertVerificationError:
            note = "인증서 확인 실패 → 확인 없이 접속"
        except Exception as e:
            return None, None, b"", f"{type(e).__name__}"
    return None, None, b"", note


def connectivity(src, timeout=4.0, check_url=CHECK_URL):
    """('ok'|'portal'|'none', 포털 주소). 확인 주소가 다른 곳으로 넘어가거나 다른 내용이 오면 포털."""
    st, loc, data, _ = http_fetch(src, check_url, timeout=timeout, limit=4000)
    if st is None:
        return "none", None
    if st == 200 and data.startswith(CHECK_BODY):
        return "ok", None
    if st in (301, 302, 303, 307, 308) and loc:
        from urllib.parse import urljoin
        return "portal", urljoin(check_url, loc)
    if st == 200:  # 리다이렉트 대신 페이지를 바로 주는 포털
        return "portal", check_url
    return "none", None


def internet_ok(src, timeout=4.0):
    """msftconnecttest 로 인터넷·캡티브 포털 확인."""
    return connectivity(src, timeout)[0] == "ok"


def portal_login(src, start_url, pcfg, check=None):
    """포털의 동의 버튼을 자동으로 누른다 (portal.pick_action 이 허락한 form 만).
    (성공 여부, 단계 기록 목록). check() 가 True 를 돌려주면 성공 (기본: connectivity == 'ok')."""
    from urllib.parse import urlencode, urljoin
    from netdiag.experimental.portal import pick_action
    check = check or (lambda: connectivity(src)[0] == "ok")
    cookies, steps, url = {}, [], start_url
    method, body = "GET", None
    for _ in range(pcfg["max_steps"]):
        st, loc, data, note = http_fetch(src, url, method, body, cookies, pcfg["timeout_sec"])
        step = {"method": method, "url": url, "status": st}
        if note:
            step["note"] = note
        steps.append(step)
        method, body = "GET", None
        if st is None:
            step["result"] = "요청 실패"
            break
        if st in (301, 302, 303, 307, 308) and loc:
            url = urljoin(url, loc)
            continue
        if check():
            return True, steps
        kind, act = pick_action(data.decode("utf-8", errors="replace"), url)
        if kind == "follow":
            url = act
        elif kind == "submit":
            m, target, fields, label = act
            step["submit"] = {"url": target, "button": label, "fields": [k for k, _ in fields]}
            enc = urlencode(fields)
            if m == "post":
                method, url, body = "POST", target, enc.encode()
            else:
                url = target + (("&" if "?" in target else "?") + enc if enc else "")
        else:
            step["result"] = act
            return False, steps
    for _ in range(pcfg["recheck"]):
        if check():
            return True, steps
        time.sleep(1.0)
    return False, steps


def dl_fail_text(status=None, retry_after=None, exc=False):
    """다운로드 실패 이유 (순수 함수). 429 = 다운로드 서버가 이 IP 를 잠깐 막음 (11/21 집: 하루에 25~90MB 를 여러 번 받은 뒤
    'Retry-After: 3035', 핫스팟은 IP 가 달라서 받아짐)."""
    if exc:
        return "다운로드 실패 (연결 오류)"
    if status == 429:
        try:
            mins = max(1, round(int(retry_after) / 60))
            return f"다운로드 서버가 막음 (많이 받아서, 약 {mins}분 뒤 풀림)"
        except (TypeError, ValueError):
            return "다운로드 서버가 막음 (많이 받아서)"
    if status is not None and status != 200:
        return f"다운로드 서버 응답 {status}"
    return "다운로드 데이터 없음"


def _dl_open(src, url_host, url_path, timeout, err):
    """요청 → (연결, 응답, 첫 조각) 또는 실패면 None (이유는 err['why'])."""
    c = http.client.HTTPSConnection(url_host, 443, timeout=timeout, source_address=(src, 0))
    c.request("GET", url_path, headers={"User-Agent": "netdiag-experimental"})
    r = c.getresponse()
    first = r.read(16384) if r.status == 200 else b""
    if r.status != 200 or not first:
        if err is not None:
            err["why"] = dl_fail_text(r.status, r.getheader("Retry-After"))
        c.close()
        return None
    return c, r, first


def download_series(src, url_host, url_path, sec, timeout=4.0, err=None):
    """sec 초 동안 받으며 [(첫 바이트 후 경과초, 누적 바이트)] 와 첫 바이트 시각(time.time()).
    실패면 ([], None) 이고 err(dict)를 주면 err['why'] 에 이유. wifi-bench 가 앞부분만 잘라 짧은 측정을 흉내 낼 때 씀."""
    try:
        opened = _dl_open(src, url_host, url_path, timeout, err)
        if not opened:
            return [], None
        c, r, _ = opened
        t_first, t0 = time.time(), time.perf_counter()
        got, series, last = 0, [], 0.0
        while True:
            el = time.perf_counter() - t0
            if el >= sec:
                break
            b = r.read(65536)
            if not b:  # 파일 끝(서버 한도 100MB 미만) → 같은 연결로 다시 요청해서 이어 받음
                c.request("GET", url_path, headers={"User-Agent": "netdiag-experimental"})
                r = c.getresponse()
                if r.status != 200:
                    break
                continue
            got += len(b)
            el = time.perf_counter() - t0
            if el - last >= 0.1:
                series.append((round(el, 3), got))
                last = el
        series.append((round(time.perf_counter() - t0, 3), got))
        c.close()
        return series, t_first
    except Exception:
        if err is not None:
            err["why"] = dl_fail_text(exc=True)
        return [], None


def download_mbps(src, url_host, url_path, sec, timeout=4.0, err=None):
    """sec 초 동안만 받는다. 첫 바이트 이후 받은 양 / 시간. 실패면 None (err 를 주면 err['why'] 에 이유)."""
    try:
        opened = _dl_open(src, url_host, url_path, timeout, err)
        if not opened:
            return None
        c, r, _ = opened
        t0 = time.perf_counter()
        got = 0
        while time.perf_counter() - t0 < sec:
            b = r.read(65536)
            if not b:
                break
            got += len(b)
        el = time.perf_counter() - t0
        c.close()
        return got * 8 / el / 1e6 if el > 0 else None
    except Exception:
        if err is not None:
            err["why"] = dl_fail_text(exc=True)
        return None


# ---------- 인터페이스 ----------
def wifi_interfaces():
    return split_netsh_interfaces(run(["netsh", "wlan", "show", "interfaces"]))


def wifi_state(alias):
    """그 이름의 무선 인터페이스 정보. 없으면(빠졌거나 드라이버 없음) {}."""
    for it in wifi_interfaces():
        if it.get("interface") == alias:
            return it
    return {}


def alias_of_guid(guid):
    """GUID 로 지금 무선 인터페이스 이름 (다시 꽂아 이름이 바뀌어도 찾게). 없으면 None (빠짐)."""
    from netdiag.experimental.pending import norm_guid
    g = norm_guid(guid)
    return next((it["interface"] for it in wifi_interfaces() if g and it.get("guid") == g), None)


def radio_state(description):
    """그 어댑터의 무선 상태: 'on' / 'software_off'(비행기 모드·설정에서 끔) / 'hardware_off'(스위치·키) / None."""
    if not description:
        return None
    try:
        from netdiag.experimental import wlanapi
        with wlanapi.Wlan() as w:
            for it in w.interfaces():
                if it["description"] == description:
                    return w.radio_state(it["guid"])
    except Exception:
        return None
    return None


RADIO_OFF_KO = {"software_off": "무선이 꺼져 있어요 (비행기 모드이거나 Wi-Fi 를 끔)",
                "hardware_off": "무선이 꺼져 있어요 (노트북 무선 스위치나 비행기 모드 키)"}


def problem_net_devices():
    """꽂혀 있지만 드라이버가 없거나 문제가 있는 장치 이름 (네트워크 장치 또는 종류를 모르는 장치).
    드라이버가 없으면 Wi-Fi 목록에는 아예 안 뜨고 장치 관리자에만 '알 수 없는 장치'로 보인다. 못 읽으면 []."""
    script = ("Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue | Where-Object { $_.Status -ne 'OK' -and "
              "(-not $_.Class -or $_.Class -eq 'Net') } | ForEach-Object { $_.FriendlyName }")
    out = run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], timeout=20)
    return [x.strip() for x in out.splitlines() if x.strip()]


def driverless_usb():
    """드라이버가 없는 USB 장치 [{name, vendor, vid_pid}] (devices.parse_devices). 못 읽으면 []."""
    from netdiag.experimental.devices import parse_devices
    script = ("Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue | Where-Object { $_.InstanceId -like 'USB\\VID*' "
              "-and $_.Status -ne 'OK' } | ForEach-Object { \"$($_.Status)|$($_.Class)|$($_.FriendlyName)|$($_.InstanceId)\" }")
    return parse_devices(run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], timeout=20).splitlines())


def ip_config(alias):
    """(ipv4, gateway, dns_server) — 그 인터페이스 것만 (기본 경로와 무관). IP 를 아직 못 받았으면(또는 169.254) ip=None,
    게이트웨이가 없으면 gw=None (connect 는 둘 다 잡힐 때까지 기다림).
    IP Helper API(게이트웨이·DNS) + psutil(IPv4)로 읽는다 (12-02: PowerShell `Get-NetIPConfiguration` 은 한 번에 약 4.5초라
    연결 한 번(집 중앙값 6.3초)의 대부분이었음 → 수 ms). 못 쓰면(psutil 없음 등) 예전처럼 PowerShell."""
    fast = _fast_ip_config(alias)
    return fast if fast is not None else _ps_ip_config(alias)


def _fast_ip_config(alias):
    """ip_config 의 빠른 길. 읽을 수 없으면 None (어댑터 목록을 못 읽음·psutil 없음·그 이름 어댑터 없음)."""
    try:
        import socket
        import psutil
        from netdiag.probes import winapi
        a = next((x for x in winapi.adapters() if x.get("name") == alias), None)
        if a is None:
            return None
        ips = [x.address for x in psutil.net_if_addrs().get(alias, []) if x.family == socket.AF_INET]
    except Exception:
        return None
    ip = next((i for i in ips if i and not i.startswith("169.254.")), None)
    gw = a["gateways"][0] if a.get("gateways") else None
    dns = a["dns"][0] if a.get("dns") else None
    return ip, gw, dns


def _ps_ip_config(alias):
    """ip_config 의 예전 길 (PowerShell, 약 4.5초)."""
    script = (f"$c = Get-NetIPConfiguration -InterfaceAlias '{alias}' -ErrorAction SilentlyContinue; "
              "if ($c) { $d = ($c.DNSServer | Where-Object AddressFamily -eq 2).ServerAddresses; "
              "\"$($c.IPv4Address.IPAddress)|$($c.IPv4DefaultGateway.NextHop)|$($d -join ',')\" }")
    out = run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script]).strip()
    p = (out.splitlines()[-1] if out else "").split("|")
    ip = p[0].split()[0] if p and p[0].strip() else None
    gw = p[1].split()[0] if len(p) > 1 and p[1].strip() else None
    dns = p[2].split(",")[0].strip() if len(p) > 2 and p[2].strip() else None
    if ip and ip.startswith("169.254."):
        ip = None
    return ip, gw, dns


def is_metered(profile):
    return profile_is_metered(run(["netsh", "wlan", "show", "profile", f"name={profile}"]))


def add_open_profile(alias, ssid):
    """열린 Wi-Fi 임시 프로필을 이 사용자·이 인터페이스에만 추가. 성공하면 프로필 이름, 아니면 None."""
    import tempfile
    from netdiag.experimental.probe import open_profile_xml
    fd, path = tempfile.mkstemp(suffix=".xml")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(open_profile_xml(ssid))
        out = run(["netsh", "wlan", "add", "profile", f"filename={path}", f"interface={alias}", "user=current"])
    finally:
        os.remove(path)
    return ssid if ("added" in out.lower() or "추가" in out) else None


def delete_profile(alias, name):
    run(["netsh", "wlan", "delete", "profile", f"name={name}", f"interface={alias}"])


def profile_names(alias):
    """alias 인터페이스의 저장된 프로필. WLAN API 로 읽고(한글 이름 안 깨짐), 안 되면 netsh."""
    from netdiag.experimental.probe import parse_profile_names
    desc = wifi_state(alias).get("description")
    if desc:
        try:
            from netdiag.experimental import wlanapi
            with wlanapi.Wlan() as w:
                for it in w.interfaces():
                    if it["description"] == desc:
                        return wlanapi.profile_list(w, it["guid"])
        except Exception:
            pass
    return parse_profile_names(run(["netsh", "wlan", "show", "profiles", f"interface={alias}"]))


def _on_iface(alias, fn):
    """alias 인터페이스의 GUID 로 fn(wlan, guid) (WLAN API). 어댑터가 없으면 RuntimeError."""
    from netdiag.experimental import wlanapi
    desc = wifi_state(alias).get("description")
    with wlanapi.Wlan() as w:
        for it in w.interfaces():
            if desc and it["description"] == desc:
                return fn(w, it["guid"])
    raise RuntimeError("Wi-Fi 어댑터를 찾지 못했습니다")


def set_profile_xml(alias, xml, all_users=False):
    """프로필 XML 을 alias 에 등록 (파일 없이, 기본은 이 사용자에게만). 반환 (성공, 실패 이유).
    all_users=True: 모든 사용자 프로필 (아이디·비밀번호 Wi-Fi, wlanapi.set_profile 참고)."""
    from netdiag.experimental import wlanapi
    return _on_iface(alias, lambda w, g: wlanapi.set_profile(w, g, xml, all_users=all_users))


def set_login(alias, name, user_xml):
    """Enterprise 프로필에 아이디·비밀번호 넣기 (WLAN API). 반환 (성공, 실패 이유)."""
    from netdiag.experimental import wlanapi
    return _on_iface(alias, lambda w, g: wlanapi.set_eap_user_data(w, g, name, user_xml))


def profile_xml(alias, name):
    """저장된 프로필 XML (비밀번호는 암호화된 채)."""
    from netdiag.experimental import wlanapi
    return _on_iface(alias, lambda w, g: wlanapi.get_profile(w, g, name))


def copy_profile(src_alias, dst_alias, name):
    """src 인터페이스의 저장된 프로필을 dst 에 임시로 복사 (비밀번호는 암호화된 채로, 수동 연결).
    반환: (프로필 이름 또는 None, 못 쓰는 이유 또는 "").
    Enterprise(로그인하는 Wi-Fi)면 **복사하기 전에** 그 이유를 돌려준다 (로그인 정보가 안 옮겨져서 연결해도 시간 초과만 난다).
    예전엔 먼저 복사해서, 외장이 WPA3-Enterprise 를 지원하지 않으면 '어댑터 미지원'으로 끝났다. 그런데 학교 AP 는 WPA2-Enterprise
    도 받아 주는 겸용이라 외장으로 한 번 직접 로그인하면 붙는다 (2026-12-02 학교 실기). 그 밖에는 어댑터가 보안 방식을
    지원하지 않으면 그 이유."""
    import glob
    import shutil
    import tempfile
    from netdiag.experimental.probe import manual_profile_xml, add_profile_problem, profile_copy_problem
    d = tempfile.mkdtemp(prefix="netdiag_prof_")
    try:
        run(["netsh", "wlan", "export", "profile", f"name={name}", f"interface={src_alias}", f"folder={d}"])
        files = glob.glob(os.path.join(d, "*.xml"))
        if not files:
            return None, "프로필을 내보내지 못함"
        with open(files[0], encoding="utf-8-sig") as f:
            xml = manual_profile_xml(f.read())
        why = profile_copy_problem(xml)
        if why:
            return None, why
        with open(files[0], "w", encoding="utf-8") as f:
            f.write(xml)
        out = run(["netsh", "wlan", "add", "profile", f"filename={files[0]}", f"interface={dst_alias}", "user=current"])
    finally:
        shutil.rmtree(d, ignore_errors=True)
    why = add_profile_problem(out, xml)
    if why:
        return None, why
    return name, ""


def default_route():
    """지금 기본 경로(0.0.0.0/0)의 인터페이스 이름. Windows 처럼 경로 메트릭 + 인터페이스 메트릭이 가장 작은 것.
    IP Helper API(`probes.winapi.default_route`, GetBestInterface: 라우트 + 인터페이스 메트릭)로 읽는다 (12-02: PowerShell
    `Get-NetRoute` 는 한 번에 약 1.2초라, 경로가 바뀌길 0.5초 간격으로 기다리는 곳에서 느렸음 → 약 5ms). 못 쓰면 PowerShell."""
    try:
        from netdiag.probes import winapi
        return winapi.default_route().get("interface") or ""
    except Exception:
        pass
    return run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                "(Get-NetRoute -DestinationPrefix 0.0.0.0/0 | Sort-Object { $_.RouteMetric + $_.InterfaceMetric } | "
                "Select-Object -First 1).InterfaceAlias"]).strip()


RESCAN_WAIT_SEC = 4.0   # 연결 요청이 거절됐을 때 다시 스캔하고 기다리는 시간


def rescan(alias, wait_sec=RESCAN_WAIT_SEC):
    """alias 어댑터로 주변 Wi-Fi 를 새로 스캔 (WlanScan). 스캔했으면 True, 어댑터·API 를 못 쓰면 False."""
    try:
        _on_iface(alias, lambda w, g: w.scan(g, wait_sec))
        return True
    except Exception:
        return False


def disconnect(alias):
    run(["netsh", "wlan", "disconnect", f"interface={alias}"])


OTHER_GRACE_SEC = 4.0   # 연결 요청 직후엔 이전 네트워크가 아직 보일 수 있어서 이만큼은 '다른 네트워크'로 안 봄


def connect(alias, profile, ssid, timeout=20.0, retries=2, trace=None):
    """프로필로 연결하고 IP·게이트웨이가 잡힐 때까지 기다림. (ok, 걸린 초, (ip, gw, dns), 메모)

    요청한 네트워크 대신 다른 네트워크에 붙으면 연결을 다시 요청한다 (retries 번까지).
    계기 (2026-11-19·21 집, 3번): 핫스팟(연결 10~13초)·2.4G 로 가려는데 그 사이 Windows 가 자동 연결 프로필
    (집 Wi-Fi·5G)에 먼저 붙어서 '다른 네트워크에 붙음'으로 실패. 예전엔 8초가 지나면 바로 실패였다.
    trace(list)를 주면 (요청 뒤 초, 보인 SSID 또는 None, '요청'/'') 를 쌓는다 (원인 분석용, 결과 JSON 에 저장)."""
    t0 = time.perf_counter()

    def log(ssid_seen, ev=""):
        if trace is not None:
            trace.append((round(time.perf_counter() - t0, 1), ssid_seen, ev))

    def request():
        out = run(["netsh", "wlan", "connect", f"name={profile}", f"interface={alias}"])
        log(None, "요청")
        return "success" in out.lower() or "완료" in out, out

    cur = wifi_state(alias)
    if not cur:
        return False, 0.0, (None, None, None), "어댑터가 사라짐 (빠졌거나 꺼짐)"
    tries, other, t_req = 0, None, t0
    if not (cur.get("connected") and cur.get("ssid") == ssid):
        ok, out = request()
        if not ok and rescan(alias):
            # 이 어댑터의 주변 목록에 그 네트워크가 아직 없으면 Windows 가 요청을 바로 거절함 ('프로필에 지정된 네트워크에
            # 연결할 수 없습니다'). 계기 (2026-11-29 집, bench 2번): 5G·무밴드 이름에 붙어 있던 내장이 2.4G 를 목록에 안 갖고
            # 있어서 원래 Wi-Fi 로 못 돌아오고 라운드가 빠짐. 직접 스캔하자 바로 붙음 → 스캔하고 한 번 더 요청
            log(None, "스캔")
            ok, out = request()
        if not ok:
            return False, time.perf_counter() - t0, (None, None, None), f"연결 요청 실패: {out.strip()[:80]}"
        t_req = time.perf_counter()
        time.sleep(1.0)  # 이전 연결이 끊기는 동안 예전 상태를 읽지 않게
    while time.perf_counter() - t0 < timeout:
        st = wifi_state(alias)
        seen = st.get("ssid") if st.get("connected") else None
        log(seen)
        if not st:
            return False, time.perf_counter() - t0, (None, None, None), "어댑터가 사라짐 (빠졌거나 꺼짐)"
        if seen == ssid:
            cfg = ip_config(alias)
            if cfg[0] and cfg[1]:
                return True, time.perf_counter() - t0, cfg, (f"다시 요청 {tries}번" if tries else "")
        elif seen and time.perf_counter() - t_req > OTHER_GRACE_SEC:
            other = seen
            if tries >= retries:
                break
            tries += 1
            ok, _ = request()
            t_req = time.perf_counter()
            time.sleep(1.0)
            continue
        time.sleep(0.5)
    took = time.perf_counter() - t0
    again = f", 다시 요청 {tries}번" if tries else ""
    if other and wifi_state(alias).get("ssid") != ssid:
        return False, took, (None, None, None), f"다른 네트워크({other})에 붙음{again}"
    return False, took, (None, None, None), f"시간 초과 (IP 를 못 받음{again})"


def measure(src, gw, dns_server, cfg, download=True, fresh=False, can_extend=False):
    """지금 연결로 짧게 잰다. 원시 결과 dict (probe.summarize 로 요약).
    fresh: 방금 연결함 (연결 직후 connect_settle_sec 쉼). 스캔 직후면 scan_settle_sec 쉼 (probe.settle_wait).
    can_extend: 평소 구간이 의심스러우면(probe.idle_suspect) 평소 구간을 extend.sec 더 잰다 (한 번, 합친 구간으로 점수)."""
    from netdiag.experimental import wlanapi
    from netdiag.experimental.probe import extend_cfg, idle_suspect, settle_wait
    pc = cfg["probe"]
    raw = {"internet": internet_ok(src)}
    if not raw["internet"]:
        raw["internet_retry"] = True
        time.sleep(1.0)
        raw["internet"] = internet_ok(src)
    wait = settle_wait(time.perf_counter(), wlanapi.LAST_SCAN_AT, fresh, pc)
    if wait:
        raw["settle_sec"] = round(wait, 2)
        time.sleep(wait)
    gwp = Pinger(src, gw, pc["gw_interval_sec"])
    exp = Pinger(src, pc["ext_host"], pc["ext_interval_sec"])
    gwp.start()
    exp.start()
    dns, tcp = [], []

    def idle_for(sec):
        t_end = time.perf_counter() + sec
        while time.perf_counter() < t_end:
            dns.append(dns_query_ms(src, dns_server, pc["dns_name"]))
            if raw["internet"]:
                tcp.append(tcp_connect_ms(src, pc["tcp_host"]))
            rest = t_end - time.perf_counter()
            if rest > 0:
                time.sleep(min(pc["idle_sec"] / pc["dns_count"], rest))

    idle_for(pc["idle_sec"])
    if can_extend:
        why = idle_suspect({"gw_idle": list(gwp.samples.get("idle", [])),
                            "ext_idle": list(exp.samples.get("idle", [])), "dns": dns}, pc)
        if why:
            raw["extended"] = why
            idle_for(extend_cfg(pc)["sec"])
    raw["dl_mbps"], raw["dl_error"] = None, None
    if not download:
        raw["dl_error"] = "다운로드 안 함 (데이터 요금제 네트워크이거나 --no-download)"
    elif raw["internet"]:
        gwp.tag = exp.tag = "load"
        err = {}
        raw["dl_mbps"] = download_mbps(src, pc["dl_host"], pc["dl_path"], pc["dl_sec"], err=err)
        raw["dl_error"] = err.get("why")
    gwp.stop()
    exp.stop()
    raw.update(gw_idle=gwp.samples.get("idle", []), gw_load=gwp.samples.get("load", []),
               ext_idle=exp.samples.get("idle", []), ext_load=exp.samples.get("load", []),
               dns=dns, tcp=tcp)
    return raw


def measure_long(src, gw, dns_server, cfg, idle_sec, dl_sec, dl_path=None, download=True):
    """wifi-bench 용 긴 측정. measure() 와 같은 순서·간격(ping, DNS·TCP 는 probe.idle_sec/dns_count 마다)으로
    idle_sec 재고 dl_sec 다운로드. 시각을 모두 남겨서 bench.slice_raw 로 앞부분만 잘라 쓸 수 있다."""
    pc = cfg["probe"]
    raw = {"internet": internet_ok(src)}
    if not raw["internet"]:
        raw["internet_retry"] = True
        time.sleep(1.0)
        raw["internet"] = internet_ok(src)
    gwp = Pinger(src, gw, pc["gw_interval_sec"])
    exp = Pinger(src, pc["ext_host"], pc["ext_interval_sec"])
    iv = pc["idle_sec"] / pc["dns_count"]
    gwp.start()
    exp.start()
    raw["t0"] = time.time()
    t_end = time.perf_counter() + idle_sec
    dns, tcp = [], []
    while time.perf_counter() < t_end:
        t_next = time.perf_counter() + iv
        dns.append((time.time(), dns_query_ms(src, dns_server, pc["dns_name"])))
        if raw["internet"]:
            tcp.append((time.time(), tcp_connect_ms(src, pc["tcp_host"])))
        rest = min(t_next, t_end) - time.perf_counter()
        if rest > 0:
            time.sleep(rest)
    raw["t_load"], raw["t_first"], raw["dl_series"], raw["dl_error"] = None, None, [], None
    if not download:
        raw["dl_error"] = "다운로드 안 함 (데이터 요금제 네트워크)"
    elif raw["internet"]:
        gwp.tag = exp.tag = "load"
        raw["t_load"] = time.time()
        err = {}
        raw["dl_series"], raw["t_first"] = download_series(src, pc["dl_host"], dl_path or pc["dl_path"], dl_sec,
                                                           err=err)
        raw["dl_error"] = err.get("why")
    gwp.stop()
    exp.stop()
    raw.update(gw_idle=gwp.samples.get("idle", []), gw_load=gwp.samples.get("load", []),
               ext_idle=exp.samples.get("idle", []), ext_load=exp.samples.get("load", []),
               dns=dns, tcp=tcp)
    return raw
