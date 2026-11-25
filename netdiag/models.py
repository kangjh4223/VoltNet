"""프로브가 만들어 내는 측정값과 분석 결과의 자료형.

시간(ts)은 모두 Unix epoch 초(float). DB에 저장할 때만 밀리초 정수로 바꾼다.
"""
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class PingResult:
    """ping 응답 하나. 1초 칸에 맞추지 않고 응답 하나하나를 그대로 기록한다."""
    target: str                 # 'gw' | 'ext' | 'isp' (config-v5: 통신사 구간) | 'peer:<통신사>' (다른 통신사 DNS)
    seq: int
    ts: float
    rtt_ms: Optional[float]     # None = 손실


@dataclass
class SlowSample:
    """5초마다 측정하는 항목 묶음."""
    ts: float
    connected: Optional[bool] = None
    ssid: Optional[str] = None
    bssid: Optional[str] = None
    channel: Optional[int] = None
    band: Optional[str] = None
    rssi_dbm: Optional[float] = None
    signal_pct: Optional[int] = None
    rssi_source: Optional[str] = None   # 'netsh_rssi' | 'signal_pct_estimate'
    rx_rate_mbps: Optional[float] = None
    tx_rate_mbps: Optional[float] = None
    dns_ms: Optional[float] = None      # 실패면 None
    dns_ok: Optional[bool] = None       # None = 측정 안 함
    tcp_ms: Optional[float] = None
    tcp_ok: Optional[bool] = None
    isp_dns_ms: Optional[float] = None  # config-v5: 통신사 DNS 에 직접 질의 (대상이 DNS 서버일 때만). 실패면 None
    isp_dns_ok: Optional[bool] = None   # None = 측정 안 함


@dataclass
class TrafficSample:
    """1초 동안 기본 인터페이스의 송수신량."""
    ts: float
    rx_kbps: Optional[float]
    tx_kbps: Optional[float]


@dataclass
class ProbeNote:
    """프로브가 측정 방식을 바꿨을 때 Engine 에 알리는 메모 (예: 외부 ping 대상 변경).
    측정값이 아니라서 윈도우에는 들어가지 않고, Engine 이 sessions.note 에 남긴다."""
    ts: float
    message: str
    ext_target: Optional[str] = None    # 외부 ping 대상을 바꿨으면 새 대상
    isp_target: Optional[str] = None    # config-v5: 통신사 구간 대상을 정했으면 그 주소
    isp_kind: Optional[str] = None      # 'dns' | 'known_dns' | 'hop' (probes/isp.py)
    peer_targets: Optional[str] = None  # 다른 통신사 DNS 'KT=168.126.63.1,LG유플러스=164.124.101.2' (정해지면)


@dataclass
class NetworkInfo:
    gateway: Optional[str] = None
    dns_server: Optional[str] = None
    interface: Optional[str] = None
    ssid: Optional[str] = None
    bssid: Optional[str] = None
    band: Optional[str] = None
    channel: Optional[int] = None


@dataclass
class WindowData:
    """최근 window_sec 초 안에 들어온 측정값."""
    start: float
    end: float
    gw: list = field(default_factory=list)
    ext: list = field(default_factory=list)
    slow: list = field(default_factory=list)
    traffic: list = field(default_factory=list)
    isp: list = field(default_factory=list)       # config-v5: 통신사 구간 ping
    peer: list = field(default_factory=list)      # 다른 통신사 DNS ping (5초 간격, 통신사 섞어서)
