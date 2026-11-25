"""통신사 구간 측정 대상 고르기 (config-v5, 2026-11-26. 순수 함수, 네트워크 접근 없음).

8.8.8.8(외부)까지의 RTT 대부분은 통신사가 아니라 '통신사 → 구글' 연결 구간에서 생긴다 (11-26 실측, SK브로드밴드:
통신사 입구 3ms·통신사 DNS 5ms, 구글과 만나는 지점부터 33ms). 그래서 통신사 망 안쪽에 있는 대상을 하나 더 재서
'회선(통신사) 문제'가 집 회선·통신사 망 쪽인지, 통신사 바깥 쪽인지 가른다.

대상을 고르는 순서 (choose_isp_target):
  1. 어댑터가 받은 DNS 서버 중 공인 주소이고 공용 DNS(구글·클라우드플레어 등)가 아닌 것 → 통신사 DNS ('dns')
     (공유기가 DNS 를 대신 주는 집은 여기서 192.168.x 만 보여서 못 고름)
  2. 통신사 이름(lineinfo)을 알면 그 통신사의 알려진 DNS ('known_dns')
  3. 경로 찾기(TTL)에서 공유기 다음 첫 공인 주소 = 통신사 입구 ('hop'). DNS 질의는 안 함 (DNS 서버가 아님)
'dns'·'known_dns' 대상에는 ping 과 DNS 질의를 둘 다, 'hop' 대상에는 ping 만 보낸다.
"""
import ipaddress

# 통신사 DNS (공식 안내 주소). lineinfo.ISP_NAMES 의 이름과 같게
ISP_DNS = {
    "KT": ("168.126.63.1", "168.126.63.2"),
    "SK브로드밴드": ("219.250.36.130", "210.220.163.82"),
    "LG유플러스": ("164.124.101.2", "203.248.252.2"),
}

# 통신사 DNS 가 아닌 공용 DNS (사용자가 직접 넣은 것. 통신사 망 안쪽이 아님)
PUBLIC_RESOLVERS = {
    "8.8.8.8", "8.8.4.4",                    # Google
    "1.1.1.1", "1.0.0.1",                    # Cloudflare
    "9.9.9.9", "149.112.112.112",            # Quad9
    "208.67.222.222", "208.67.220.220",      # OpenDNS
    "94.140.14.14", "94.140.15.15",          # AdGuard
}

# 통신사 내부에서도 쓰는 공인이 아닌 대역 (CGNAT 100.64/10 은 ipaddress 가 private 로 보지 않아 따로)
_CGNAT = ipaddress.ip_network("100.64.0.0/10")


def is_public_ipv4(ip):
    """인터넷에서 쓰는 공인 IPv4 인지 (사설·CGNAT·루프백·링크로컬·멀티캐스트가 아님)."""
    try:
        a = ipaddress.IPv4Address(str(ip).strip())
    except (ipaddress.AddressValueError, ValueError):
        return False
    return not (a.is_private or a.is_loopback or a.is_link_local or a.is_multicast or a.is_reserved
                or a.is_unspecified or a in _CGNAT)


def first_public_hop(hops):
    """경로 찾기 결과 [(ttl, 주소 또는 None, rtt)] 에서 공유기 다음 첫 공인 주소 (= 통신사 입구). 없으면 None."""
    for _ttl, addr, _rtt in hops or []:
        if addr and is_public_ipv4(addr):
            return addr
    return None


def choose_isp_target(dns_servers=(), isp_name=None, hops=None):
    """통신사 구간 측정 대상 (주소, 종류) 또는 (None, None). 종류: 'dns' | 'known_dns' | 'hop'."""
    for d in dns_servers or ():
        if is_public_ipv4(d) and d not in PUBLIC_RESOLVERS:
            return d, "dns"
    known = ISP_DNS.get(isp_name or "")
    if known:
        return known[0], "known_dns"
    hop = first_public_hop(hops)
    if hop:
        return hop, "hop"
    return None, None


def sends_dns(kind):
    """이 종류의 대상에 DNS 질의도 보내는지 (DNS 서버일 때만)."""
    return kind in ("dns", "known_dns")


# ---------------------------------------------------------------- 다른 통신사 DNS (2026-11-26, 측정·저장만)
# 내 통신사 망 바깥이지만 국내인 기준점. 11-26 실측(SK 회선): SK DNS 5ms, KT DNS 6ms, LG유플러스 DNS 7ms, 구글 8.8.8.8 33ms
# → 국내 다른 통신사까지는 가깝고 구글만 멀리 돈다. '통신사 바깥' 문제가 국내 연결 전체인지 해외(구글) 쪽만인지,
# 그리고 8.8.8.8 하나만의 문제(ping 을 버림 등)인지 가르는 데 쓸 수 있다 (판정은 판정 담당이).
# 남의 서버라 ping 만, 5초에 한 번 (PEER_INTERVAL_SEC). DNS 질의는 안 보냄 (고객이 아니면 거절할 수 있고 정책상 맞지 않음)
PEER_INTERVAL_SEC = 5.0


def isp_of_dns(ip):
    """알려진 통신사 DNS 주소면 그 통신사 이름, 아니면 None."""
    return next((name for name, ips in ISP_DNS.items() if ip in ips), None)


def peer_targets(own_isp=None):
    """다른 통신사 DNS [(통신사 이름, 주소)]. 내 통신사를 모르면 세 곳 모두 (내 통신사가 섞여도 해는 없음)."""
    return [(name, ips[0]) for name, ips in ISP_DNS.items() if name != own_isp]
