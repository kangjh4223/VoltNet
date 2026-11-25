"""시뮬레이션 측정 (Windows 없이 개발·테스트·시연 연습용).

generate() 는 순수 생성기라서 테스트에서 '시간을 빨리 감아' 쓸 수 있고,
SimProbeSet 은 같은 생성기를 실제 시간(1초에 한 번)으로 흘려보낸다.
실행 중 set_scenario() 로 상황을 바꿀 수 있다.
"""
import random
import threading
import time

from netdiag.models import NetworkInfo, PingResult, SlowSample, TrafficSample

# 상황별 측정값 분포. 숫자는 대략적인 현실 값.
PROFILES = {
    #               gw_rtt(lo,hi) gw_loss ext_add(lo,hi) ext_loss rssi  dns(lo,hi) dns_fail bg_mbps(lo,hi) connected
    "normal":      dict(gw=(1.5, 5),  gl=0.0,  ex=(26, 42),   el=0.0,  rssi=-55, dns=(11, 19),  df=0.0, bg=(0.1, 0.8), conn=True),
    "weak_signal": dict(gw=(6, 45),   gl=0.05, ex=(26, 42),   el=0.0,  rssi=-73, dns=(12, 25),  df=0.0, bg=(0.1, 0.8), conn=True),
    "congestion":  dict(gw=(10, 70),  gl=0.07, ex=(26, 42),   el=0.0,  rssi=-56, dns=(12, 25),  df=0.0, bg=(0.1, 0.8), conn=True),
    "own_traffic": dict(gw=(15, 60),  gl=0.01, ex=(60, 150),  el=0.01, rssi=-55, dns=(15, 40),  df=0.0, bg=(12, 25),   conn=True),
    "isp":         dict(gw=(1.5, 5),  gl=0.0,  ex=(80, 220),  el=0.06, rssi=-55, dns=(15, 40),  df=0.0, bg=(0.1, 0.8), conn=True),
    "dns":         dict(gw=(1.5, 5),  gl=0.0,  ex=(26, 42),   el=0.0,  rssi=-55, dns=(180, 450), df=0.15, bg=(0.1, 0.8), conn=True),
    "disconnect":  dict(gw=(1.5, 5),  gl=1.0,  ex=(26, 42),   el=1.0,  rssi=-55, dns=(11, 19),  df=1.0, bg=(0.0, 0.1), conn=True),
    # 개인 기준 vs 고정 기준 비교용
    "home_normal":   dict(gw=(1, 3),  gl=0.0, ex=(7, 14),    el=0.0, rssi=-50, dns=(5, 10),   df=0.0, bg=(0.1, 0.8), conn=True),
    "home_isp_mild": dict(gw=(1, 3),  gl=0.0, ex=(40, 60),   el=0.0, rssi=-50, dns=(8, 14),   df=0.0, bg=(0.1, 0.8), conn=True),
    "cafe_normal":   dict(gw=(8, 20), gl=0.0, ex=(90, 130),  el=0.0, rssi=-66, dns=(30, 60),  df=0.0, bg=(0.1, 0.8), conn=True),
    # config-v5: 통신사 바깥 문제 (통신사 망 안은 멀쩡하고 8.8.8.8 쪽만 느림 → '회선 문제' + outside_isp)
    "outside":     dict(gw=(1.5, 5),  gl=0.0,  ex=(80, 220),  el=0.06, rssi=-55, dns=(11, 19),  df=0.0, bg=(0.1, 0.8), conn=True),
}

# config-v5: 통신사 구간 (통신사 DNS) 값. ix = 공유기 RTT 에 더하는 통신사 망 안쪽 시간, il = 손실, idns = 통신사 DNS 질의.
# 없는 상황은 ISP_DEFAULT (통신사 망 정상). 'isp' 는 통신사 망이 막힌 경우라 통신사 구간도 나쁨, 'dns' 는 지금 쓰는 DNS 만 느림
ISP_DEFAULT = dict(ix=(2, 6), il=0.0, idns=(8, 14), idf=0.0)
ISP_PROFILES = {
    "own_traffic":   dict(ix=(20, 70), il=0.01, idns=(12, 35), idf=0.0),
    "isp":           dict(ix=(60, 160), il=0.06, idns=(40, 120), idf=0.0),
    "disconnect":    dict(ix=(2, 6), il=1.0, idns=(8, 14), idf=1.0),
    "home_normal":   dict(ix=(1, 4), il=0.0, idns=(4, 8), idf=0.0),
    "home_isp_mild": dict(ix=(20, 40), il=0.0, idns=(10, 20), idf=0.0),
    "cafe_normal":   dict(ix=(5, 15), il=0.0, idns=(15, 30), idf=0.0),
}


SIM_PEERS = ("KT", "LG유플러스")      # (시뮬레이션) 내 통신사가 SK 라고 보고 다른 두 통신사


def isp_profile(scenario):
    return ISP_PROFILES.get(scenario, ISP_DEFAULT)

# 정답 라벨용: 시나리오 -> 기대 판정
EXPECTED = {
    "normal": "정상", "weak_signal": "신호 약함", "congestion": "Wi-Fi 혼잡·간섭",
    "own_traffic": "내 트래픽 포화", "isp": "회선(통신사) 문제", "dns": "DNS 문제",
    "disconnect": "공유기 연결 끊김",
    "home_normal": "정상", "home_isp_mild": "회선(통신사) 문제", "cafe_normal": "정상",
    "outside": "회선(통신사) 문제",
}


def _second(t, p, seq, rng, slow_every=5, block_gw=False, ip=None):
    """시각 t 의 1초 분량 측정값 목록. ip: 통신사 구간 값 (isp_profile, 없으면 정상)."""
    ip = ip or ISP_DEFAULT
    items = []
    gw = None if rng.random() < p["gl"] else rng.uniform(*p["gw"])
    if block_gw:
        gw = None
    items.append(PingResult("gw", seq, t + 0.01, gw))
    ext_rtt = None
    if rng.random() >= p["el"]:
        ext_rtt = (gw if gw is not None else rng.uniform(*PROFILES["normal"]["gw"])) + rng.uniform(*p["ex"])
    items.append(PingResult("ext", seq, t + 0.03, ext_rtt))
    isp_rtt = None
    if rng.random() >= ip["il"]:
        isp_rtt = (gw if gw is not None else rng.uniform(*PROFILES["normal"]["gw"])) + rng.uniform(*ip["ix"])
    items.append(PingResult("isp", seq, t + 0.02, isp_rtt))
    bg = rng.uniform(*p["bg"])
    items.append(TrafficSample(t + 0.5, bg * 1000 * 0.9, bg * 1000 * 0.1))
    if seq % slow_every == 0:
        dns_ok = rng.random() >= p["df"]
        tcp_ok = p["el"] < 1.0
        items.append(SlowSample(
            ts=t + 0.6, connected=p["conn"], ssid="SIM_WiFi", bssid="00:11:22:33:44:55", channel=6,
            band="2.4GHz", rssi_dbm=p["rssi"] + rng.uniform(-2, 2), rssi_source="sim",
            rx_rate_mbps=144.0 if p["rssi"] > -65 else 39.0, tx_rate_mbps=144.0 if p["rssi"] > -65 else 39.0,
            dns_ms=rng.uniform(*p["dns"]) if dns_ok else None, dns_ok=dns_ok,
            tcp_ms=(ext_rtt or 40) * 1.1 if tcp_ok else None, tcp_ok=tcp_ok))
        slow = items[-1]
        isp_dns_ok = rng.random() >= ip["idf"]
        slow.isp_dns_ms = rng.uniform(*ip["idns"]) if isp_dns_ok else None
        slow.isp_dns_ok = isp_dns_ok
        for k, peer in enumerate(SIM_PEERS):            # 다른 통신사 DNS: 5초마다 (실제와 같은 간격)
            pr = None
            if rng.random() >= ip.get("pl", ip["il"]):
                pr = (gw if gw is not None else rng.uniform(*PROFILES["normal"]["gw"])) + rng.uniform(*ip["ix"]) \
                    + rng.uniform(*ip.get("px", (1, 4)))
            items.append(PingResult("peer:" + peer, seq // slow_every, t + 0.7 + 0.05 * k, pr))
    return items


def generate(plan, start_ts, seed=0, block_gw=False):
    """plan: [(시나리오, 초), ...] -> (측정값 목록, 정답 라벨 목록[(시작, 끝, 시나리오, 기대 판정)])."""
    rng = random.Random(seed)
    items, labels = [], []
    t, seq = start_ts, 0
    for scenario, seconds in plan:
        p = PROFILES[scenario]
        seg_start = t
        for _ in range(int(seconds)):
            seq += 1
            items.extend(_second(t, p, seq, rng, block_gw=block_gw, ip=isp_profile(scenario)))
            t += 1.0
        labels.append((seg_start, t, scenario, EXPECTED[scenario]))
    return items, labels


class SimProbeSet:
    """실시간(1초에 한 번)으로 시뮬레이션 측정값을 흘려보낸다."""

    def __init__(self, scenario="normal", seed=None, block_gw=False):
        self.scenario = scenario
        self.rng = random.Random(seed)
        self.block_gw = block_gw
        self.ext_target = "8.8.8.8"
        self.isp_target, self.isp_kind = "203.0.113.53", "dns"   # (시뮬레이션) 통신사 DNS 자리 (문서용 주소 대역)
        self._stop_evt = threading.Event()

    def set_isp_target(self, host, kind=None):
        """(시뮬레이션) 통신사 구간 대상. 값만 기록한다."""
        if host:
            self.isp_target, self.isp_kind = host, kind or self.isp_kind

    def set_ext_target(self, host):
        """(시뮬레이션) 외부 ping 대상. 값만 기록하고 생성하는 측정값은 같다."""
        if host:
            self.ext_target = host

    def set_scenario(self, name):
        if name not in PROFILES:
            raise ValueError(f"알 수 없는 시나리오: {name} (가능: {', '.join(PROFILES)})")
        self.scenario = name

    def network_info(self):
        return NetworkInfo(gateway="192.168.0.1", dns_server="192.168.0.1", interface="Wi-Fi",
                           ssid="SIM_WiFi", bssid="00:11:22:33:44:55", band="2.4GHz", channel=6)

    def start(self, out):
        self._stop_evt.clear()
        threading.Thread(target=self._loop, args=(out,), daemon=True).start()

    def stop(self):
        self._stop_evt.set()

    def _loop(self, out):
        seq = 0
        while not self._stop_evt.is_set():
            seq += 1
            for x in _second(time.time(), PROFILES[self.scenario], seq, self.rng, block_gw=self.block_gw,
                             ip=isp_profile(self.scenario)):
                out.put(x)
            self._stop_evt.wait(1.0)
