"""실제 측정 (Windows 전용).

스레드 구성
  - 공유기 ping 리더, 외부 ping 리더: `ping -t` 를 한 번 실행해 두고 출력을 한 줄씩 읽는다.
    (1초마다 ping.exe 를 새로 띄우지 않는다)
  - 느린 프로브: 5초마다 netsh(Wi-Fi), DNS 질의, TCP 연결
  - 트래픽: 1초마다 기본 인터페이스의 송수신 바이트 차이

1일차 검증 (2026-11-13, Win11 영어 로캘 노트북. 자세한 내용은 CLAUDE.md 진행 상황)
  [x] `ping -t` 를 파이프로 읽을 때 한 줄씩 바로 나오는가 → 예 (평균 1.01초, 손실이면 2초 간격)
  [x] netsh 출력에 'Rssi' 줄이 있는가 → 예 (없는 PC 면 신호 % 환산 사용)
  [x] Wi-Fi 정보가 비어 있으면: 설정 > 개인 정보 및 보안 > 위치 권한 → 이 PC 는 권한 없이 나옴
  [x] psutil.net_io_counters(pernic=True) 의 키가 PowerShell InterfaceAlias 와 같은가 → 예 ('Wi-Fi')
  [ ] 한국어 로캘 Windows 에서 ping/netsh 출력 실기 확인
TODO(이후)
  [ ] 외부 ping(8.8.8.8)이 막힌 네트워크면 1.1.1.1 로 바꿔 보기
"""
import codecs
import locale
import random
import socket
import struct
import subprocess
import threading
import time

from netdiag.models import NetworkInfo, PingResult, SlowSample, TrafficSample
from netdiag.probes.parsers import classify_ping_line, parse_netsh_wlan

try:
    import psutil
except ImportError:          # 없으면 배경 트래픽은 None
    psutil = None

def _console_encoding():
    """ping/netsh/powershell 이 파이프로 내보내는 인코딩 = OEM 코드페이지.

    한국어 Windows 는 ANSI·OEM 둘 다 949 라 같지만, 시스템 로캘이 영어인 PC 는
    ANSI 1252 / OEM 437 로 서로 다르다. 'oem' 코덱은 Windows 에만 있다.
    (chcp 65001 로 UTF-8 출력을 시도해 봤지만 출력이 달라지지 않아 쓰지 않음)
    """
    try:
        codecs.lookup("oem")
        return "oem"
    except LookupError:
        return locale.getpreferredencoding(False) or "utf-8"


ENC = _console_encoding()
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def run(cmd, timeout=15):
    try:
        out = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=NO_WINDOW)
        return out.stdout.decode(ENC, errors="replace")
    except Exception:
        return ""


def get_route_info():
    """기본 경로의 게이트웨이, DNS 서버, 인터페이스 이름 (PowerShell, 언어 설정과 무관)."""
    script = (
        "$r = Get-NetRoute -DestinationPrefix 0.0.0.0/0 -ErrorAction SilentlyContinue | "
        "Sort-Object RouteMetric | Select-Object -First 1; "
        "if ($r) { $d = (Get-DnsClientServerAddress -InterfaceIndex $r.ifIndex "
        "-AddressFamily IPv4 -ErrorAction SilentlyContinue).ServerAddresses; "
        "\"$($r.NextHop)|$($d -join ',')|$($r.InterfaceAlias)\" }"
    )
    out = run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script]).strip()
    parts = out.split("|") if out else []
    return NetworkInfo(
        gateway=parts[0].strip() if len(parts) > 0 and parts[0].strip() else None,
        dns_server=parts[1].split(",")[0].strip() if len(parts) > 1 and parts[1].strip() else None,
        interface=parts[2].strip() if len(parts) > 2 and parts[2].strip() else None,
    )


def get_wifi():
    return parse_netsh_wlan(run(["netsh", "wlan", "show", "interfaces"]))


def dns_query_ms(server, name, timeout=2.0):
    """DNS 서버에 A 레코드 질의를 직접 보낸다 (Windows DNS 캐시 우회). 실패면 None."""
    if not server:
        return None
    tid = random.randint(0, 0xFFFF)
    header = struct.pack(">HHHHHH", tid, 0x0100, 1, 0, 0, 0)
    qname = b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\x00"
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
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


def tcp_connect_ms(host, port, timeout=3.0):
    """TCP 3-way handshake 시간 (DNS 조회 시간 제외). 실패면 None."""
    try:
        addr = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)[0][4]
    except Exception:
        return None
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        t0 = time.perf_counter()
        s.connect(addr)
        return (time.perf_counter() - t0) * 1000
    except Exception:
        return None
    finally:
        s.close()


class PingStream(threading.Thread):
    """`ping -t host` 를 계속 돌리며 응답 하나마다 PingResult 를 낸다."""

    def __init__(self, target, host, out, seq_start=0):
        super().__init__(daemon=True, name=f"ping-{target}")
        self.target, self.host, self.out = target, host, out
        self.seq = seq_start
        self._stop_evt = threading.Event()
        self.proc = None

    def run(self):
        self.proc = subprocess.Popen(["ping", "-t", "-w", "1000", self.host],
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     creationflags=NO_WINDOW)
        header_skipped = False
        for raw in iter(self.proc.stdout.readline, b""):
            if self._stop_evt.is_set():
                break
            line = raw.decode(ENC, errors="replace")
            if not line.strip():
                continue
            if not header_skipped:        # 'Ping 8.8.8.8 32바이트 데이터 사용:'
                header_skipped = True
                continue
            kind, rtt = classify_ping_line(line)
            if kind == "ignore":
                continue
            self.seq += 1
            self.out.put(PingResult(self.target, self.seq, time.time(), rtt))
        self._kill()

    def stop(self):
        self._stop_evt.set()
        self._kill()

    def _kill(self):
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.terminate()
            except Exception:
                pass


class LiveProbeSet:
    def __init__(self, ext_host="8.8.8.8", dns_name="www.google.com",
                 tcp_host="www.google.com", tcp_port=443, slow_interval=5.0):
        self.ext_host, self.dns_name = ext_host, dns_name
        self.tcp_host, self.tcp_port = tcp_host, tcp_port
        self.slow_interval = slow_interval
        self._threads, self._streams = [], {}
        self._stop_evt = threading.Event()
        self.info = NetworkInfo()

    def network_info(self):
        route = get_route_info()
        wifi = get_wifi()
        self.info = NetworkInfo(gateway=route.gateway, dns_server=route.dns_server,
                                interface=route.interface, ssid=wifi.get("ssid"),
                                bssid=wifi.get("bssid"), band=wifi.get("band"),
                                channel=wifi.get("channel"))
        return self.info

    def start(self, out):
        self.out = out
        self._stop_evt.clear()
        if not self.info.gateway:
            self.network_info()
        self._start_stream("gw", self.info.gateway)
        self._start_stream("ext", self.ext_host)
        for fn in (self._slow_loop, self._traffic_loop):
            t = threading.Thread(target=fn, daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self):
        self._stop_evt.set()
        for s in self._streams.values():
            s.stop()

    def _start_stream(self, target, host):
        if not host:
            return
        old = self._streams.get(target)
        seq = old.seq if old else 0
        if old:
            old.stop()
        s = PingStream(target, host, self.out, seq_start=seq)
        s.start()
        self._streams[target] = s

    def _slow_loop(self):
        last_key = (self.info.ssid, self.info.bssid)
        while not self._stop_evt.is_set():
            t0 = time.time()
            wifi = get_wifi()
            key = (wifi.get("ssid"), wifi.get("bssid"))
            if key != last_key:
                # Wi-Fi 가 바뀌었을 때만 PowerShell 로 경로를 다시 확인 (느리니까)
                last_key = key
                old_gw = self.info.gateway
                self.network_info()
                if self.info.gateway and self.info.gateway != old_gw:
                    self._start_stream("gw", self.info.gateway)
            dns = dns_query_ms(self.info.dns_server, self.dns_name)
            tcp = tcp_connect_ms(self.tcp_host, self.tcp_port)
            self.out.put(SlowSample(
                ts=time.time(), connected=wifi.get("connected"), ssid=wifi.get("ssid"),
                bssid=wifi.get("bssid"), channel=wifi.get("channel"), band=wifi.get("band"),
                rssi_dbm=wifi.get("rssi_dbm"), signal_pct=wifi.get("signal_pct"),
                rssi_source=wifi.get("rssi_source"), rx_rate_mbps=wifi.get("rx_rate_mbps"),
                tx_rate_mbps=wifi.get("tx_rate_mbps"),
                dns_ms=dns, dns_ok=None if not self.info.dns_server else dns is not None,
                tcp_ms=tcp, tcp_ok=tcp is not None))
            self._stop_evt.wait(max(0.0, self.slow_interval - (time.time() - t0)))

    def _read_bytes(self):
        if psutil is None:
            return None
        counters = psutil.net_io_counters(pernic=True)
        c = counters.get(self.info.interface) if self.info.interface else None
        if c is None:
            return None              # TODO: 인터페이스 이름이 안 맞으면 매칭 규칙 보완
        return c.bytes_recv, c.bytes_sent

    def _traffic_loop(self):
        prev, prev_t = self._read_bytes(), time.time()
        while not self._stop_evt.wait(1.0):
            cur, now = self._read_bytes(), time.time()
            if prev and cur:
                dt = max(now - prev_t, 1e-3)
                self.out.put(TrafficSample(now, (cur[0] - prev[0]) * 8 / 1000 / dt,
                                           (cur[1] - prev[1]) * 8 / 1000 / dt))
            else:
                self.out.put(TrafficSample(now, None, None))
            prev, prev_t = cur, now
