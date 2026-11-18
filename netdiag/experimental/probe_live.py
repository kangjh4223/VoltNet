"""② 연결 후 짧은 측정 (Windows 전용, 실험).

지정한 무선 인터페이스(기본 내장 'Wi-Fi')를 후보 프로필로 연결하고, 모든 측정 트래픽을 그 인터페이스의
IPv4 주소에 묶어서(source bind) 보낸다. Windows 는 strong host 모델(WeakHostSend 꺼짐)이라 출발 주소를
묶으면 그 인터페이스로 나간다 → 외장 어댑터가 기본 경로여도 내장 어댑터를 잴 수 있다.
같은 이유로 실제 사용(내장 하나뿐)에서도 그대로 동작한다.

  - ping: ICMP API(IcmpSendEcho2Ex)로 출발 주소 지정, 공유기 50ms·외부 250ms 간격 (ping.exe 는 1초 간격이라 짧은 측정엔 부족)
  - DNS: 그 인터페이스의 DNS 서버로 UDP 질의 직접 (캐시 우회, 출발 주소 묶음)
  - TCP: google.com:443 연결 시간 (이름 조회는 시스템 기본 경로)
  - 인터넷 확인: msftconnecttest.com (캡티브 포털이면 다른 내용이 와서 False)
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

from netdiag.probes.live import ENC, NO_WINDOW
from netdiag.experimental.probe import split_netsh_interfaces, profile_is_metered


def run(cmd, timeout=15):
    """live.run 과 같지만 UTF-8 을 먼저 시도한다.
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


def internet_ok(src, timeout=4.0):
    """msftconnecttest 로 인터넷·캡티브 포털 확인."""
    try:
        c = http.client.HTTPConnection("www.msftconnecttest.com", 80, timeout=timeout, source_address=(src, 0))
        c.request("GET", "/connecttest.txt")
        r = c.getresponse()
        body = r.read(200)
        c.close()
        return r.status == 200 and body.startswith(b"Microsoft Connect Test")
    except Exception:
        return False


def download_mbps(src, url_host, url_path, sec, timeout=4.0):
    """sec 초 동안만 받는다. 첫 바이트 이후 받은 양 / 시간. 실패면 None."""
    try:
        c = http.client.HTTPSConnection(url_host, 443, timeout=timeout, source_address=(src, 0))
        c.request("GET", url_path, headers={"User-Agent": "netdiag-experimental"})
        r = c.getresponse()
        if r.status != 200:
            c.close()
            return None
        first = r.read(16384)
        if not first:
            c.close()
            return None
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
        return None


# ---------- 인터페이스 ----------
def wifi_interfaces():
    return split_netsh_interfaces(run(["netsh", "wlan", "show", "interfaces"]))


def wifi_state(alias):
    for it in wifi_interfaces():
        if it.get("interface") == alias:
            return it
    return {}


def ip_config(alias):
    """(ipv4, gateway, dns_server) — 그 인터페이스 것만 (기본 경로와 무관)."""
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


def connect(alias, profile, ssid, timeout=20.0):
    """프로필로 연결하고 IP·게이트웨이가 잡힐 때까지 기다림. (ok, 걸린 초, (ip, gw, dns), 메모)"""
    t0 = time.perf_counter()
    cur = wifi_state(alias)
    if not (cur.get("connected") and cur.get("ssid") == ssid):
        out = run(["netsh", "wlan", "connect", f"name={profile}", f"interface={alias}"])
        if "success" not in out.lower() and "완료" not in out:
            return False, time.perf_counter() - t0, (None, None, None), f"연결 요청 실패: {out.strip()[:80]}"
        time.sleep(1.0)  # 이전 연결이 끊기는 동안 예전 상태를 읽지 않게
    while time.perf_counter() - t0 < timeout:
        st = wifi_state(alias)
        if st.get("connected") and st.get("ssid") == ssid:
            cfg = ip_config(alias)
            if cfg[0] and cfg[1]:
                return True, time.perf_counter() - t0, cfg, ""
        elif st.get("connected") and st.get("ssid") and st.get("ssid") != ssid and time.perf_counter() - t0 > 8:
            return False, time.perf_counter() - t0, (None, None, None), f"다른 네트워크({st.get('ssid')})에 붙음"
        time.sleep(0.5)
    return False, time.perf_counter() - t0, (None, None, None), "시간 초과 (IP 를 못 받음)"


def measure(src, gw, dns_server, cfg, download=True):
    """지금 연결로 짧게 잰다. 원시 결과 dict (probe.summarize 로 요약)."""
    pc = cfg["probe"]
    raw = {"internet": internet_ok(src)}
    if not raw["internet"]:
        raw["internet_retry"] = True
        time.sleep(1.0)
        raw["internet"] = internet_ok(src)
    gwp = Pinger(src, gw, pc["gw_interval_sec"])
    exp = Pinger(src, pc["ext_host"], pc["ext_interval_sec"])
    gwp.start()
    exp.start()
    t_end = time.perf_counter() + pc["idle_sec"]
    dns, tcp = [], []
    while time.perf_counter() < t_end:
        dns.append(dns_query_ms(src, dns_server, pc["dns_name"]))
        if raw["internet"]:
            tcp.append(tcp_connect_ms(src, pc["tcp_host"]))
        rest = t_end - time.perf_counter()
        if rest > 0:
            time.sleep(min(pc["idle_sec"] / pc["dns_count"], rest))
    raw["dl_mbps"] = None
    if download and raw["internet"]:
        gwp.tag = exp.tag = "load"
        raw["dl_mbps"] = download_mbps(src, pc["dl_host"], pc["dl_path"], pc["dl_sec"])
    gwp.stop()
    exp.stop()
    raw.update(gw_idle=gwp.samples.get("idle", []), gw_load=gwp.samples.get("load", []),
               ext_idle=exp.samples.get("idle", []), ext_load=exp.samples.get("load", []),
               dns=dns, tcp=tcp)
    return raw
