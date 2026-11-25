"""실제 측정 (Windows 전용).

config-v3 (2026-11-19): 셸 명령(ping -t, netsh, PowerShell) 출력 파싱을 Windows API 직접 호출로 바꿨다
(`probes/winapi.py`). 한국어 Windows 에서 netsh 출력 인코딩 때문에 신호 %·연결 상태를 못 읽던 문제 해결.
ping 은 ping.exe 가 내부에서 쓰는 ICMP API(IcmpSendEcho) 를 같은 규칙(32바이트, 시간 초과 1초, 응답이면 1초 간격·
손실이면 2초 간격, RTT 0 → 0.5ms)으로 불러서 측정 특성을 그대로 유지한다.

스레드 구성
  - 공유기 ping, 외부 ping: 대상마다 스레드 하나가 ICMP echo 를 보내고 응답 하나마다 PingResult 를 낸다
  - 느린 프로브: 5초마다 Wi-Fi(WLAN API), DNS 질의, TCP 연결
  - 트래픽: 1초마다 기본 인터페이스의 송수신 바이트 차이

Wi-Fi 는 기본 경로 어댑터의 것을 읽는다 (외장 어댑터를 꽂아도 실제로 인터넷이 나가는 쪽).
예전 netsh 방식은 '첫 번째 무선 인터페이스' 를 읽어서 어댑터가 둘이면 다른 쪽을 읽을 수 있었다.

1일차 검증 (2026-11-13, Win11 영어 로캘 노트북. 자세한 내용은 CLAUDE.md 진행 상황)
  [x] ping 응답 간격 평균 1.01초, 손실이면 2초 간격 (ICMP API 로도 같은 규칙)
  [x] psutil.net_io_counters(pernic=True) 의 키가 인터페이스 별칭과 같은가 → 예 ('Wi-Fi')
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
import random
import socket
import struct
import threading
import time

from netdiag.models import NetworkInfo, PingResult, ProbeNote, SlowSample, TrafficSample
from netdiag.probes import isp as isp_pick
from netdiag.probes import winapi

try:
    import psutil
except ImportError:          # 없으면 배경 트래픽은 None
    psutil = None

PING_TIMEOUT_MS = 1000       # 예전 `ping -t -w 1000` 과 같음
PING_INTERVAL = 1.0          # 응답이면 보낸 시각부터 1초 간격, 손실이면 결과 뒤 1초 더 쉼 (ping.exe 와 같음:
                             # 2026-11-19 나란히 비교에서 ping.exe 응답 간격 1.006초, 손실이면 2초)


def get_route_info():
    """기본 경로의 게이트웨이, DNS 서버, 인터페이스 이름 (IP Helper API)."""
    r = winapi.default_route()
    return NetworkInfo(gateway=r.get("gateway"), dns_server=r.get("dns_server"), interface=r.get("interface"))


def get_wifi(guid=None):
    """Wi-Fi 상태 dict (WLAN API). guid 를 안 주면 기본 경로 어댑터의 것."""
    if guid is None:
        guid = winapi.default_route().get("guid")
    return winapi.wifi_status(guid)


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
    """ICMP echo 를 계속 보내며 응답 하나마다 PingResult 를 낸다 (예전 `ping -t host` 와 같은 간격).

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
        self._stop_evt = threading.Event()

    def run(self):
        pinger = winapi.Pinger(self.host)
        if not pinger.ok:                  # 프로브는 죽지 않는다 (ICMP 를 못 쓰면 결과 없음)
            return
        try:
            while not self._stop_evt.is_set():
                t0 = time.perf_counter()
                rtt = pinger.echo(PING_TIMEOUT_MS)
                if self._stop_evt.is_set():
                    break
                self.feed(rtt)
                wait = PING_INTERVAL if rtt is None else PING_INTERVAL - (time.perf_counter() - t0)
                self._stop_evt.wait(max(0.0, wait))
        finally:
            pinger.close()

    def feed(self, rtt, ts=None):
        """echo 결과 하나 처리 (rtt=None 이면 손실). 네트워크 없이 테스트할 수 있게 run 에서 분리."""
        if self._stop_evt.is_set():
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
        self._wifi_guid = None          # 기본 경로 어댑터 GUID (Wi-Fi 정보를 이 어댑터에서 읽음)
        # config-v5: 통신사 구간 대상 (통신사 DNS 또는 통신사 입구). 진단은 기준점의 대상으로 시작(set_isp_target),
        # 정해진 게 없으면 시작할 때 뒤에서 고른다(_pick_isp). isp_name: 통신사 이름을 알면 (Engine 이 회선 정보로 넣음)
        self.isp_host, self.isp_kind, self.isp_name = None, None, None
        self._dns_servers = []

    @property
    def ext_target(self):
        """지금 외부 ping 대상 (시작 전이면 시작할 대상)."""
        s = self._streams.get("ext")
        return s.host if s else self.ext_host

    def set_ext_target(self, host):
        """시작 전에 외부 ping 대상을 정한다 (진단은 기준과 같은 대상으로)."""
        if host:
            self.ext_host = host

    @property
    def isp_target(self):
        return self.isp_host

    def set_isp_target(self, host, kind=None):
        """시작 전에 통신사 구간 대상을 정한다 (진단은 기준점과 같은 대상으로, config-v5)."""
        if host:
            self.isp_host, self.isp_kind = host, kind

    def network_info(self):
        route = winapi.default_route()
        self._wifi_guid = route.get("guid")
        wifi = get_wifi(self._wifi_guid) if self._wifi_guid else {}
        self._dns_servers = list(route.get("dns_servers") or [])
        self.info = NetworkInfo(gateway=route.get("gateway"), dns_server=route.get("dns_server"),
                                interface=route.get("interface"), ssid=wifi.get("ssid"),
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
        if self.isp_host:
            self._start_stream("isp", self.isp_host)
            self._start_peers()
        else:                                   # 뒤에서 고름 (경로 찾기는 몇 초 걸릴 수 있어 시작을 기다리게 하지 않음)
            t = threading.Thread(target=self._pick_isp, daemon=True, name="isp-pick")
            t.start()
            self._threads.append(t)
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

    def _pick_isp(self):
        """통신사 구간 대상을 골라 ping 을 시작하고 ProbeNote 로 알린다 (Engine 이 세션에 기록). 못 고르면 측정 안 함."""
        hops = None
        host, kind = isp_pick.choose_isp_target(self._dns_servers, self.isp_name, None)
        if host is None and not self._stop_evt.is_set():
            hops = winapi.trace_route(self.ext_host, max_hops=10)     # 통신사 입구 찾기
            host, kind = isp_pick.choose_isp_target(self._dns_servers, self.isp_name, hops)
        if host is None or self._stop_evt.is_set():
            if not self._stop_evt.is_set():
                self.out.put(ProbeNote(time.time(), "통신사 구간 측정 대상을 찾지 못해 통신사 구간은 재지 않습니다."))
            return
        self.isp_host, self.isp_kind = host, kind
        self._start_stream("isp", host)
        what = {"dns": "통신사 DNS", "known_dns": "통신사 DNS(알려진 주소)", "hop": "통신사 입구(경로 찾기)"}[kind]
        self.out.put(ProbeNote(time.time(), f"통신사 구간 측정 대상: {what}", isp_target=host, isp_kind=kind))
        self._start_peers()

    def _start_peers(self):
        """다른 통신사 DNS 에 5초 간격 ping (국내 다른 통신사와의 연결 기준점, 측정·저장만). 내 통신사는 이름 또는
        고른 통신사 DNS 주소로 알아내고, 모르면 세 곳 모두."""
        own = self.isp_name or isp_pick.isp_of_dns(self.isp_host)
        peers = isp_pick.peer_targets(own)
        if not peers or self._stop_evt.is_set():
            return
        t = threading.Thread(target=self._peer_loop, args=(peers,), daemon=True, name="peer-ping")
        t.start()
        self._threads.append(t)
        self.out.put(ProbeNote(time.time(), "다른 통신사 DNS 측정: " + ", ".join(n for n, _ in peers),
                               peer_targets=",".join(f"{n}={ip}" for n, ip in peers)))

    def _peer_loop(self, peers):
        pingers = [(name, winapi.Pinger(ip)) for name, ip in peers]
        seq = {name: 0 for name, _ in peers}
        try:
            while not self._stop_evt.is_set():
                t0 = time.time()
                for name, p in pingers:
                    if self._stop_evt.is_set() or not p.ok:
                        continue
                    rtt = p.echo(PING_TIMEOUT_MS)
                    seq[name] += 1
                    self.out.put(PingResult("peer:" + name, seq[name], time.time(), rtt))
                self._stop_evt.wait(max(0.0, isp_pick.PEER_INTERVAL_SEC - (time.time() - t0)))
        finally:
            for _, p in pingers:
                p.close()

    def _slow_loop(self):
        last_key = (self.info.ssid, self.info.bssid)
        while not self._stop_evt.is_set():
            t0 = time.time()
            if not self._wifi_guid:          # 시작할 때 경로가 없었으면 (연결 안 됨) 다시 찾아본다
                self._wifi_guid = winapi.default_route().get("guid")
            wifi = get_wifi(self._wifi_guid) if self._wifi_guid else {}
            key = (wifi.get("ssid"), wifi.get("bssid"))
            if key != last_key:
                # Wi-Fi 가 바뀌었을 때만 경로를 다시 확인 (기본 경로 어댑터가 바뀌었을 수도 있음)
                last_key = key
                old_gw = self.info.gateway
                self.network_info()
                if self.info.gateway and self.info.gateway != old_gw:
                    self._start_stream("gw", self.info.gateway)
            dns = dns_query_ms(self.info.dns_server, self.dns_name)
            tcp = tcp_connect_ms(self.tcp_host, self.tcp_port)
            isp_dns_on = bool(self.isp_host) and isp_pick.sends_dns(self.isp_kind)
            isp_dns = dns_query_ms(self.isp_host, self.dns_name) if isp_dns_on else None
            self.out.put(SlowSample(
                ts=time.time(), connected=wifi.get("connected"), ssid=wifi.get("ssid"),
                bssid=wifi.get("bssid"), channel=wifi.get("channel"), band=wifi.get("band"),
                rssi_dbm=wifi.get("rssi_dbm"), signal_pct=wifi.get("signal_pct"),
                rssi_source=wifi.get("rssi_source"), rx_rate_mbps=wifi.get("rx_rate_mbps"),
                tx_rate_mbps=wifi.get("tx_rate_mbps"),
                dns_ms=dns, dns_ok=None if not self.info.dns_server else dns is not None,
                tcp_ms=tcp, tcp_ok=tcp is not None,
                isp_dns_ms=isp_dns, isp_dns_ok=(isp_dns is not None) if isp_dns_on else None))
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
