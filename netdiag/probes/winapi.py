"""Windows API 로 직접 측정한다 (ctypes). 셸 명령(netsh·ping·PowerShell) 출력을 파싱하지 않는다.

config-v3 (2026-11-19) 에서 바꿈. 이유: 이 프로그램의 대상인 한국어 Windows 에서 netsh 출력 인코딩이 달라
신호 %·연결 상태·링크 속도를 못 읽었다 (명령 출력 언어·인코딩에 기대는 구조 자체의 약점).

  - Wi-Fi  : Native Wifi API (wlanapi.dll) WlanQueryInterface
             신호 % = wlanSignalQuality (netsh '신호' 와 같은 값), Rssi = wlan_intf_opcode_rssi (netsh 'Rssi' 와 같은 값)
  - ping   : ICMP API (iphlpapi.dll) IcmpSendEcho. ping.exe 가 내부에서 쓰는 것과 같은 API 라서
             RTT(밀리초 정수, 0 이면 ping.exe 처럼 '<1ms' → 0.5)·시간 초과(1000ms)·보내는 간격이 그대로다.
  - 기본 경로: IP Helper GetBestInterface + GetAdaptersAddresses (게이트웨이, DNS 서버, 인터페이스 이름, 어댑터 GUID)

모든 함수는 실패해도 예외를 내지 않고 None / {} 를 돌려준다 (프로브는 죽지 않는다).
Windows 가 아니면 ctypes.WinDLL 이 없어서 모두 None / {}.
"""
import ctypes
import socket
import struct
import threading
from ctypes import wintypes

ERROR_SUCCESS = 0
ERROR_BUFFER_OVERFLOW = 111

try:
    _iphlp = ctypes.WinDLL("iphlpapi.dll")
except (AttributeError, OSError):          # Windows 가 아님
    _iphlp = None
try:
    _wlan = ctypes.WinDLL("wlanapi.dll")
except (AttributeError, OSError):          # Windows 가 아니거나 WLAN 서비스 없음 (데스크톱 등)
    _wlan = None


def _ipv4_to_addr(ip):
    """'192.168.0.1' -> IPAddr (네트워크 바이트 순서 그대로 담은 ULONG)."""
    return struct.unpack("<I", socket.inet_aton(ip))[0]


# ---------------------------------------------------------------- 기본 경로 (IP Helper)

class SOCKADDR(ctypes.Structure):
    _fields_ = [("sa_family", ctypes.c_ushort), ("sa_data", ctypes.c_ubyte * 14)]


class SOCKET_ADDRESS(ctypes.Structure):
    _fields_ = [("lpSockaddr", ctypes.POINTER(SOCKADDR)), ("iSockaddrLength", ctypes.c_int)]


class _ADDR_ITEM(ctypes.Structure):
    """IP_ADAPTER_DNS_SERVER_ADDRESS / IP_ADAPTER_GATEWAY_ADDRESS 는 모양이 같다."""


_ADDR_ITEM._fields_ = [("Length", wintypes.ULONG), ("Reserved", wintypes.DWORD),
                       ("Next", ctypes.POINTER(_ADDR_ITEM)), ("Address", SOCKET_ADDRESS)]


class IP_ADAPTER_ADDRESSES(ctypes.Structure):
    """앞쪽(FirstGatewayAddress 까지)만 정의. 그 뒤 필드는 쓰지 않고, 목록은 Next 로 따라간다."""


IP_ADAPTER_ADDRESSES._fields_ = [
    ("Length", wintypes.ULONG), ("IfIndex", wintypes.DWORD),
    ("Next", ctypes.POINTER(IP_ADAPTER_ADDRESSES)),
    ("AdapterName", ctypes.c_char_p),
    ("FirstUnicastAddress", ctypes.c_void_p), ("FirstAnycastAddress", ctypes.c_void_p),
    ("FirstMulticastAddress", ctypes.c_void_p),
    ("FirstDnsServerAddress", ctypes.POINTER(_ADDR_ITEM)),
    ("DnsSuffix", ctypes.c_wchar_p), ("Description", ctypes.c_wchar_p), ("FriendlyName", ctypes.c_wchar_p),
    ("PhysicalAddress", ctypes.c_ubyte * 8), ("PhysicalAddressLength", wintypes.ULONG),
    ("Flags", wintypes.ULONG), ("Mtu", wintypes.ULONG), ("IfType", wintypes.DWORD),
    ("OperStatus", ctypes.c_int), ("Ipv6IfIndex", wintypes.DWORD), ("ZoneIndices", wintypes.ULONG * 16),
    ("FirstPrefix", ctypes.c_void_p), ("TransmitLinkSpeed", ctypes.c_ulonglong),
    ("ReceiveLinkSpeed", ctypes.c_ulonglong), ("FirstWinsServerAddress", ctypes.c_void_p),
    ("FirstGatewayAddress", ctypes.POINTER(_ADDR_ITEM)),
]

AF_INET = 2
IF_TYPE_IEEE80211 = 71
GAA_FLAG_SKIP_ANYCAST, GAA_FLAG_SKIP_MULTICAST, GAA_FLAG_INCLUDE_GATEWAYS = 0x2, 0x4, 0x80


def _ipv4_list(item):
    out = []
    while item:
        sa = item.contents.Address.lpSockaddr
        if sa and sa.contents.sa_family == AF_INET:
            out.append(socket.inet_ntoa(bytes(sa.contents.sa_data[2:6])))
        item = item.contents.Next
    return out


def adapters():
    """IPv4 어댑터 목록 [{index, name(=InterfaceAlias), guid, description, wireless, gateways, dns}]."""
    if _iphlp is None:
        return []
    size = wintypes.ULONG(16 * 1024)
    flags = GAA_FLAG_SKIP_ANYCAST | GAA_FLAG_SKIP_MULTICAST | GAA_FLAG_INCLUDE_GATEWAYS
    for _ in range(3):
        buf = ctypes.create_string_buffer(size.value)
        rc = _iphlp.GetAdaptersAddresses(AF_INET, flags, None, buf, ctypes.byref(size))
        if rc == ERROR_SUCCESS:
            break
        if rc != ERROR_BUFFER_OVERFLOW:
            return []
    else:
        return []
    out = []
    p = ctypes.cast(buf, ctypes.POINTER(IP_ADAPTER_ADDRESSES))
    while p:
        a = p.contents
        out.append({
            "index": a.IfIndex,
            "name": a.FriendlyName,
            "guid": (a.AdapterName or b"").decode("ascii", "replace").strip("{}").lower(),
            "description": a.Description,
            "wireless": a.IfType == IF_TYPE_IEEE80211,
            "gateways": _ipv4_list(a.FirstGatewayAddress),
            "dns": _ipv4_list(a.FirstDnsServerAddress),
        })
        p = a.Next
    return out


def best_interface_index(dest="8.8.8.8"):
    """dest 로 나가는 인터페이스 번호 (라우팅 표 + 인터페이스 메트릭으로 Windows 가 고른 것). 실패면 None."""
    if _iphlp is None:
        return None
    idx = wintypes.DWORD()
    try:
        rc = _iphlp.GetBestInterface(wintypes.DWORD(_ipv4_to_addr(dest)), ctypes.byref(idx))
    except OSError:
        return None
    return idx.value if rc == ERROR_SUCCESS else None


def default_route():
    """기본 경로 어댑터 {gateway, dns_server, interface, guid, wireless}. 못 찾으면 {}."""
    idx = best_interface_index()
    if idx is None:
        return {}
    for a in adapters():
        if a["index"] == idx:
            return {"gateway": a["gateways"][0] if a["gateways"] else None,
                    "dns_server": a["dns"][0] if a["dns"] else None,
                    "dns_servers": list(a["dns"]),      # config-v5: 통신사 DNS 고르기 (probes/isp.py)
                    "interface": a["name"], "guid": a["guid"], "wireless": a["wireless"]}
    return {}


# ---------------------------------------------------------------- ping (ICMP API)

class ICMP_ECHO_REPLY(ctypes.Structure):
    _fields_ = [("Address", wintypes.ULONG), ("Status", wintypes.ULONG), ("RoundTripTime", wintypes.ULONG),
                ("DataSize", wintypes.USHORT), ("Reserved", wintypes.USHORT), ("Data", ctypes.c_void_p),
                ("Ttl", ctypes.c_ubyte), ("Tos", ctypes.c_ubyte), ("Flags", ctypes.c_ubyte),
                ("OptionsSize", ctypes.c_ubyte), ("OptionsData", ctypes.c_void_p)]


IP_SUCCESS = 0
PING_PAYLOAD = b"abcdefghijklmnopqrstuvwabcdefghi"   # ping.exe 기본과 같은 32바이트

if _iphlp is not None:
    _iphlp.IcmpCreateFile.restype = wintypes.HANDLE
    _iphlp.IcmpCloseHandle.argtypes = [wintypes.HANDLE]
    _iphlp.IcmpSendEcho.argtypes = [wintypes.HANDLE, wintypes.ULONG, ctypes.c_void_p, wintypes.WORD,
                                    ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD]
    _iphlp.IcmpSendEcho.restype = wintypes.DWORD


class Pinger:
    """ICMP 핸들 하나로 echo 를 보낸다. 스레드마다 하나씩 만든다.

    echo(timeout_ms) -> RTT(ms) | None(손실). ping.exe 와 같은 규칙:
      응답 상태가 성공(IP_SUCCESS)일 때만 응답. 'TTL 만료', '대상 호스트에 연결할 수 없음' 등은 손실.
      RTT 는 밀리초 정수, 0 이면 ping.exe 가 '<1ms' 로 쓰는 값이라 0.5 (예전 파서와 같은 값).
    """

    def __init__(self, host):
        self.host = host
        self.handle = None
        self._addr = None
        self._buf = ctypes.create_string_buffer(ctypes.sizeof(ICMP_ECHO_REPLY) + len(PING_PAYLOAD) + 8 + 64)
        self._payload = ctypes.create_string_buffer(PING_PAYLOAD, len(PING_PAYLOAD))
        if _iphlp is None:
            return
        h = _iphlp.IcmpCreateFile()
        if h and h != wintypes.HANDLE(-1).value:
            self.handle = h

    @property
    def ok(self):
        return self.handle is not None

    def _resolve(self):
        if self._addr is None:
            try:
                self._addr = _ipv4_to_addr(socket.gethostbyname(self.host))
            except OSError:
                return None
        return self._addr

    def echo(self, timeout_ms=1000):
        addr = self._resolve() if self.handle else None
        if addr is None:
            return None
        n = _iphlp.IcmpSendEcho(self.handle, addr, self._payload, len(PING_PAYLOAD), None,
                                self._buf, len(self._buf), timeout_ms)
        if n == 0:
            return None
        r = ICMP_ECHO_REPLY.from_buffer(self._buf)
        if r.Status != IP_SUCCESS:
            return None
        return 0.5 if r.RoundTripTime == 0 else float(r.RoundTripTime)

    def close(self):
        if self.handle is not None:
            _iphlp.IcmpCloseHandle(self.handle)
            self.handle = None

    def probe_ttl(self, ttl, timeout_ms=800):
        """TTL 을 ttl 로 제한한 echo 하나 (경로 찾기, config-v5). (상태, 응답한 주소, RTT) 또는 (None, None, None).
        중간 장비면 상태가 IP_TTL_EXPIRED_TRANSIT 이고 주소가 그 장비, 목적지면 IP_SUCCESS."""
        addr = self._resolve() if self.handle else None
        if addr is None:
            return None, None, None
        opt = IP_OPTION_INFORMATION(Ttl=ttl)
        n = _iphlp.IcmpSendEcho(self.handle, addr, self._payload, len(PING_PAYLOAD), ctypes.byref(opt),
                                self._buf, len(self._buf), timeout_ms)
        if n == 0:
            return None, None, None
        r = ICMP_ECHO_REPLY.from_buffer(self._buf)
        who = socket.inet_ntoa(struct.pack("<I", r.Address))
        return r.Status, who, (0.5 if r.RoundTripTime == 0 else float(r.RoundTripTime))


class IP_OPTION_INFORMATION(ctypes.Structure):
    _fields_ = [("Ttl", ctypes.c_ubyte), ("Tos", ctypes.c_ubyte), ("Flags", ctypes.c_ubyte),
                ("OptionsSize", ctypes.c_ubyte), ("OptionsData", ctypes.c_void_p)]


IP_TTL_EXPIRED_TRANSIT = 11013


def trace_route(dest, max_hops=10, timeout_ms=800):
    """목적지까지 거치는 장비 [(ttl, 주소 또는 None, RTT 또는 None)] (tracert 와 같은 방식, 단계마다 한 번만).
    목적지에 닿거나 max_hops 까지. ICMP 를 못 쓰면 []. 응답 없는 단계는 (ttl, None, None)."""
    p = Pinger(dest)
    if not p.ok:
        return []
    out = []
    try:
        for ttl in range(1, max_hops + 1):
            status, who, rtt = p.probe_ttl(ttl, timeout_ms)
            if status in (IP_SUCCESS, IP_TTL_EXPIRED_TRANSIT):
                out.append((ttl, who, rtt))
                if status == IP_SUCCESS:
                    break
            else:
                out.append((ttl, None, None))
    finally:
        p.close()
    return out


# ---------------------------------------------------------------- Wi-Fi (Native Wifi API)

class GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8)]

    def __str__(self):
        d4 = bytes(self.Data4)
        return f"{self.Data1:08x}-{self.Data2:04x}-{self.Data3:04x}-{d4[:2].hex()}-{d4[2:].hex()}"


class WLAN_INTERFACE_INFO(ctypes.Structure):
    _fields_ = [("InterfaceGuid", GUID), ("strInterfaceDescription", ctypes.c_wchar * 256),
                ("isState", wintypes.DWORD)]


class WLAN_INTERFACE_INFO_LIST(ctypes.Structure):
    _fields_ = [("dwNumberOfItems", wintypes.DWORD), ("dwIndex", wintypes.DWORD),
                ("InterfaceInfo", WLAN_INTERFACE_INFO * 1)]


class DOT11_SSID(ctypes.Structure):
    _fields_ = [("uSSIDLength", wintypes.ULONG), ("ucSSID", ctypes.c_ubyte * 32)]

    def text(self):
        return bytes(self.ucSSID[:self.uSSIDLength]).decode("utf-8", errors="replace")


class WLAN_ASSOCIATION_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("dot11Ssid", DOT11_SSID), ("dot11BssType", ctypes.c_int), ("dot11Bssid", ctypes.c_ubyte * 6),
                ("dot11PhyType", ctypes.c_int), ("uDot11PhyIndex", wintypes.ULONG),
                ("wlanSignalQuality", wintypes.ULONG), ("ulRxRate", wintypes.ULONG), ("ulTxRate", wintypes.ULONG)]


class WLAN_SECURITY_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("bSecurityEnabled", wintypes.BOOL), ("bOneXEnabled", wintypes.BOOL),
                ("dot11AuthAlgorithm", ctypes.c_int), ("dot11CipherAlgorithm", ctypes.c_int)]


class WLAN_CONNECTION_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("isState", ctypes.c_int), ("wlanConnectionMode", ctypes.c_int),
                ("strProfileName", ctypes.c_wchar * 256),
                ("wlanAssociationAttributes", WLAN_ASSOCIATION_ATTRIBUTES),
                ("wlanSecurityAttributes", WLAN_SECURITY_ATTRIBUTES)]


class WLAN_BSS_ENTRY(ctypes.Structure):
    _fields_ = [("dot11Ssid", DOT11_SSID), ("uPhyId", wintypes.ULONG), ("dot11Bssid", ctypes.c_ubyte * 6),
                ("dot11BssType", ctypes.c_int), ("dot11BssPhyType", ctypes.c_int), ("lRssi", wintypes.LONG),
                ("uLinkQuality", wintypes.ULONG), ("bInRegDomain", ctypes.c_ubyte),
                ("usBeaconPeriod", wintypes.USHORT), ("ullTimestamp", ctypes.c_ulonglong),
                ("ullHostTimestamp", ctypes.c_ulonglong), ("usCapabilityInformation", wintypes.USHORT),
                ("ulChCenterFrequency", wintypes.ULONG), ("wlanRateSet_len", wintypes.ULONG),
                ("wlanRateSet", wintypes.USHORT * 126), ("ulIeOffset", wintypes.ULONG), ("ulIeSize", wintypes.ULONG)]


class WLAN_BSS_LIST(ctypes.Structure):
    _fields_ = [("dwTotalSize", wintypes.DWORD), ("dwNumberOfItems", wintypes.DWORD),
                ("wlanBssEntries", WLAN_BSS_ENTRY * 1)]


WLAN_STATE_CONNECTED = 1
OPCODE_CURRENT_CONNECTION, OPCODE_CHANNEL_NUMBER = 7, 8
OPCODE_RSSI = 0x10000102           # wlan_intf_opcode_rssi (msm 영역)
DOT11_BSS_TYPE_ANY = 3


def _array_at(head, field, item_type, count):
    """구조체 끝의 [1] 가변 길이 배열을 count 개로 읽는다."""
    return (item_type * count).from_address(ctypes.addressof(head) + getattr(type(head), field).offset)


def band_of(freq_khz=None, channel=None):
    """'2.4 GHz' | '5 GHz' | '6 GHz' | None (netsh '대역' 줄과 같은 모양)."""
    if freq_khz:
        mhz = freq_khz / 1000
        if 2400 <= mhz < 2500:
            return "2.4 GHz"
        if 5150 <= mhz < 5925:
            return "5 GHz"
        if 5925 <= mhz <= 7125:
            return "6 GHz"
    if channel:                      # 주파수를 모를 때만. 6GHz 채널 번호는 5GHz 와 겹쳐서 구분 못 함
        return "2.4 GHz" if channel <= 14 else "5 GHz"
    return None


def _mac(b):
    return ":".join(f"{x:02x}" for x in b)


class _WlanSession:
    def __init__(self):
        self.handle = wintypes.HANDLE()
        ver = wintypes.DWORD()
        if _wlan.WlanOpenHandle(2, None, ctypes.byref(ver), ctypes.byref(self.handle)) != ERROR_SUCCESS:
            self.handle = None

    def close(self):
        if self.handle:
            _wlan.WlanCloseHandle(self.handle, None)
            self.handle = None

    def interfaces(self):
        p = ctypes.POINTER(WLAN_INTERFACE_INFO_LIST)()
        if _wlan.WlanEnumInterfaces(self.handle, None, ctypes.byref(p)) != ERROR_SUCCESS:
            return []
        try:
            head = p.contents
            return [{"guid": GUID.from_buffer_copy(it.InterfaceGuid), "guid_str": str(GUID.from_buffer_copy(it.InterfaceGuid)),
                     "description": it.strInterfaceDescription, "state": int(it.isState)}
                    for it in _array_at(head, "InterfaceInfo", WLAN_INTERFACE_INFO, head.dwNumberOfItems)]
        finally:
            _wlan.WlanFreeMemory(p)

    def query(self, guid, opcode, ctype):
        size, data, vtype = wintypes.DWORD(), ctypes.c_void_p(), ctypes.c_int()
        rc = _wlan.WlanQueryInterface(self.handle, ctypes.byref(guid), opcode, None,
                                      ctypes.byref(size), ctypes.byref(data), ctypes.byref(vtype))
        if rc != ERROR_SUCCESS or not data.value:
            return None
        try:
            return ctype.from_buffer_copy(ctypes.string_at(data.value, ctypes.sizeof(ctype)))
        finally:
            _wlan.WlanFreeMemory(data)

    def bss_freq_khz(self, guid, bssid):
        p = ctypes.c_void_p()
        rc = _wlan.WlanGetNetworkBssList(self.handle, ctypes.byref(guid), None, DOT11_BSS_TYPE_ANY,
                                         False, None, ctypes.byref(p))
        if rc != ERROR_SUCCESS or not p.value:
            return None
        try:
            head = WLAN_BSS_LIST.from_address(p.value)
            for e in _array_at(head, "wlanBssEntries", WLAN_BSS_ENTRY, head.dwNumberOfItems):
                if _mac(e.dot11Bssid) == bssid:
                    return int(e.ulChCenterFrequency)
            return None
        finally:
            _wlan.WlanFreeMemory(p)


_band_cache = {}                 # bssid -> band (BSS 목록 조회를 5초마다 하지 않게)
_band_lock = threading.Lock()


def pick_wlan_interface(ifaces, guid=None):
    """guid(기본 경로 어댑터)와 같은 무선 인터페이스. 없으면 연결된 첫 번째, 그것도 없으면 첫 번째."""
    if not ifaces:
        return None
    if guid:
        for it in ifaces:
            if it["guid_str"] == guid.lower().strip("{}"):
                return it
    for it in ifaces:
        if it["state"] == WLAN_STATE_CONNECTED:
            return it
    return ifaces[0]


def wifi_status(guid=None):
    """지금 Wi-Fi 연결 상태. 예전 parse_netsh_wlan 과 같은 키를 쓴다.

    {interface, interface_guid, connected, state, ssid, bssid, signal_pct, rssi_dbm, rssi_source,
     channel, band, rx_rate_mbps, tx_rate_mbps}
    rssi_dbm 은 드라이버가 주는 RSSI (netsh 'Rssi' 와 같은 값, 판정에는 신호 % 환산값을 씀 — 설계 결정 15).
    연결 안 됨이면 connected False 와 인터페이스 정보만. 무선 어댑터가 없거나 실패하면 {}.
    """
    if _wlan is None:
        return {}
    s = _WlanSession()
    if not s.handle:
        return {}
    try:
        it = pick_wlan_interface(s.interfaces(), guid)
        if it is None:
            return {}
        alias = next((a["name"] for a in adapters() if a["guid"] == it["guid_str"]), None)
        info = {"interface": alias or it["description"], "interface_guid": it["guid_str"],
                "connected": it["state"] == WLAN_STATE_CONNECTED,
                "state": "connected" if it["state"] == WLAN_STATE_CONNECTED else "disconnected"}
        if not info["connected"]:
            return info
        conn = s.query(it["guid"], OPCODE_CURRENT_CONNECTION, WLAN_CONNECTION_ATTRIBUTES)
        if conn is None:
            return info
        a = conn.wlanAssociationAttributes
        info.update(ssid=a.dot11Ssid.text(), bssid=_mac(a.dot11Bssid), signal_pct=int(a.wlanSignalQuality),
                    rx_rate_mbps=a.ulRxRate / 1000.0, tx_rate_mbps=a.ulTxRate / 1000.0)
        ch = s.query(it["guid"], OPCODE_CHANNEL_NUMBER, wintypes.ULONG)
        info["channel"] = int(ch.value) if ch is not None and ch.value else None
        rssi = s.query(it["guid"], OPCODE_RSSI, wintypes.LONG)
        if rssi is not None and rssi.value < 0:
            info["rssi_dbm"], info["rssi_source"] = float(rssi.value), "wlan_rssi"
        else:
            info["rssi_dbm"], info["rssi_source"] = info["signal_pct"] / 2.0 - 100, "signal_pct_estimate"
        with _band_lock:
            band = _band_cache.get(info["bssid"])
        if band is None:
            band = band_of(s.bss_freq_khz(it["guid"], info["bssid"]), info["channel"])
            if band:
                with _band_lock:
                    _band_cache[info["bssid"]] = band
        info["band"] = band
        return info
    except Exception:
        return {}
    finally:
        s.close()
