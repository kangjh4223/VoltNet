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
  [x] 외부 ping(8.8.8.8)이 막힌 네트워크면 1.1.1.1 로 바꿔 보기
      → 처음 15개가 연속 실패하고 TCP 연결은 되면 1.1.1.1 로 한 번 바꾼다 (LiveProbeSet._on_ext_initial_fail)

외부 ping 대체 규칙
  - 외부 ping 스트림은 첫 응답이 올 때까지 결과를 잠시 붙잡아 둔다 (hold_until_reply).
  - 첫 응답이 오면 붙잡아 둔 결과를 그대로 내보낸다 (진짜 손실이므로).
  - 15개 연속 실패 + TCP 연결 성공 = '8.8.8.8 ping 만 막힘' → 붙잡아 둔 손실은 버리고 1.1.1.1 로 바꾼다.
    (막힌 대상의 손실이 외부 손실률·기준을 오염시키지 않게. 바꾼 사실은 ProbeNote → sessions.note)
  - TCP 도 실패하면(진짜 인터넷 단절) 바꾸지 않고 손실을 그대로 내보낸다.
  - 바꾸는 건 세션당 한 번. 1.1.1.1 도 막혀 있으면 손실 그대로 → Analyzer 의 ping 차단 처리(TCP 대신 판정).
  - 진단은 기준의 ext_target 으로 시작한다 (set_ext_target). 기준이 1.1.1.1 이면 대체 대상은 8.8.8.8.
    진단 중에 바뀌어 기준과 달라지면 Engine 이 외부 ping 지표를 '모름'으로 돌린다.
"""
import codecs
import locale
import random
import socket
import struct
import subprocess
import threading
import time

from netdiag.models import NetworkInfo, PingResult, ProbeNote, SlowSample, TrafficSample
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
    """`ping -t host` 를 계속 돌리며 응답 하나마다 PingResult 를 낸다.

    hold_until_reply=N (>0) 이면 첫 응답이 올 때까지 결과를 붙잡아 둔다.
      - 응답이 오면 붙잡아 둔 결과를 원래 시각 그대로 내보내고, 이후로는 바로바로 낸다.
      - N 개 연속 실패하면 on_initial_fail(self) 를 부른다. 콜백이 대상을 바꿨으면(True)
        콜백 안에서 discard_held() 로 버리고, 아니면(False) 그대로 내보낸다.
      - 붙잡고 있는 중에 stop() 되면 그대로 내보낸다 (측정값을 잃지 않게).
    seq 는 실제로 내보낼 때 매기므로 버린 결과 때문에 번호가 비지 않는다.
    """

    def __init__(self, target, host, out, seq_start=0, hold_until_reply=0, on_initial_fail=None):
        super().__init__(daemon=True, name=f"ping-{target}")
        self.target, self.host, self.out = target, host, out
        self.seq = seq_start
        self.hold_until_reply = hold_until_reply
        self.on_initial_fail = on_initial_fail
        self._holding = hold_until_reply > 0
        self._held = []                    # [(ts, rtt)]
        self._lock = threading.Lock()
        self._header_skipped = False
        self._stop_evt = threading.Event()
        self.proc = None

    def run(self):
        try:
            self.proc = subprocess.Popen(["ping", "-t", "-w", "1000", self.host],
                                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                         creationflags=NO_WINDOW)
        except Exception:                  # 프로브는 죽지 않는다 (ping 이 없으면 결과 없음)
            return
        for raw in iter(self.proc.stdout.readline, b""):
            if self._stop_evt.is_set():
                break
            self.feed_line(raw.decode(ENC, errors="replace"))
        self._kill()

    def feed_line(self, line, ts=None):
        """ping 출력 한 줄 처리. (프로세스 없이 테스트할 수 있게 run 에서 분리)"""
        if self._stop_evt.is_set() or not line.strip():
            return
        if not self._header_skipped:       # 'Ping 8.8.8.8 32바이트 데이터 사용:'
            self._header_skipped = True
            return
        kind, rtt = classify_ping_line(line)
        if kind == "ignore":
            return
        ts = time.time() if ts is None else ts
        with self._lock:
            if not self._holding:
                self._emit(ts, rtt)
                return
            self._held.append((ts, rtt))
            if rtt is not None:
                self._release_locked()
                return
            if len(self._held) < self.hold_until_reply:
                return
        # N 개 연속 실패. 콜백은 TCP 확인으로 몇 초 걸릴 수 있으니 lock 밖에서 부른다.
        switched = bool(self.on_initial_fail and self.on_initial_fail(self))
        if not switched:
            with self._lock:
                self._release_locked()

    def discard_held(self):
        """대상을 바꿀 때: 붙잡아 둔 결과(막힌 대상의 손실)를 버린다."""
        with self._lock:
            self._held, self._holding = [], False

    def _release_locked(self):
        held, self._held, self._holding = self._held, [], False
        for ts, rtt in held:
            self._emit(ts, rtt)

    def _emit(self, ts, rtt):
        self.seq += 1
        self.out.put(PingResult(self.target, self.seq, ts, rtt))

    def stop(self):
        self._stop_evt.set()
        with self._lock:
            self._release_locked()
        self._kill()

    def _kill(self):
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.terminate()
            except Exception:
                pass


class LiveProbeSet:
    def __init__(self, ext_host="8.8.8.8", dns_name="www.google.com",
                 tcp_host="www.google.com", tcp_port=443, slow_interval=5.0,
                 ext_fallback_hosts=("1.1.1.1", "8.8.8.8"), ext_fallback_after=15):
        self.ext_host, self.dns_name = ext_host, dns_name
        self.tcp_host, self.tcp_port = tcp_host, tcp_port
        self.slow_interval = slow_interval
        self.ext_fallback_hosts = tuple(ext_fallback_hosts)   # 지금 대상과 다른 첫 번째로 바꾼다
        self.ext_fallback_after = ext_fallback_after     # 0 이면 대체하지 않음
        self.ext_switched = False
        self._threads, self._streams = [], {}
        self._streams_lock = threading.RLock()
        self._stop_evt = threading.Event()
        self.info = NetworkInfo()

    @property
    def ext_target(self):
        """지금 외부 ping 대상 (시작 전이면 시작할 대상)."""
        s = self._streams.get("ext")
        return s.host if s else self.ext_host

    def set_ext_target(self, host):
        """시작 전에 외부 ping 대상을 정한다 (진단은 기준과 같은 대상으로)."""
        if host:
            self.ext_host = host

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
        with self._streams_lock:
            for s in self._streams.values():
                s.stop()

    def _start_stream(self, target, host):
        if not host:
            return
        with self._streams_lock:
            if self._stop_evt.is_set():
                return
            old = self._streams.get(target)
            seq = old.seq if old else 0
            if old:
                old.stop()
            s = self._make_stream(target, host, seq)
            s.start()
            self._streams[target] = s

    def _make_stream(self, target, host, seq):
        if target == "ext" and self.ext_fallback_after:
            return PingStream(target, host, self.out, seq_start=seq,
                              hold_until_reply=self.ext_fallback_after,
                              on_initial_fail=self._on_ext_initial_fail)
        return PingStream(target, host, self.out, seq_start=seq)

    def _on_ext_initial_fail(self, stream):
        """외부 ping 이 처음 N 개 연속 실패했을 때 (ext 스트림 스레드에서 불림).

        TCP 연결이 되면 '이 대상의 ping 만 막힘'으로 보고 대체 대상으로 한 번 바꾼다. -> True
        TCP 도 안 되거나, 이미 바꿨거나, 측정이 끝났으면 바꾸지 않는다. -> False (손실 그대로 기록)
        """
        fallback = next((h for h in self.ext_fallback_hosts if h != stream.host), None)
        if self._stop_evt.is_set() or self.ext_switched or not fallback:
            return False
        if tcp_connect_ms(self.tcp_host, self.tcp_port) is None:
            return False
        with self._streams_lock:
            if self._stop_evt.is_set():
                return False
            self.ext_switched = True
            stream.discard_held()
            self._start_stream("ext", fallback)
        self.out.put(ProbeNote(time.time(), (
            f"외부 ping {stream.host} 이 처음 {self.ext_fallback_after}개 연속 실패했지만 "
            f"TCP 연결은 돼서 외부 ping 대상을 {fallback} 로 바꿨어요."), ext_target=fallback))
        return True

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
