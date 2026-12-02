"""Windows Native Wifi API (wlanapi.dll) 를 ctypes 로 부른다. Windows 전용.

netsh 대신 쓰는 이유:
  - WlanScan 으로 새로 스캔시킬 수 있다 (netsh 는 Windows 가 갖고 있던 스캔 결과만 보여줌)
  - BSS 목록에 비콘 IE 원본이 들어 있어서 채널 사용률·기기 수·규격·채널 폭을 연결 없이 읽을 수 있다
  - 출력 언어(한/영)와 무관

Windows 11 24H2 부터는 스캔 결과를 읽으려면 위치 권한이 필요할 수 있다 (ERROR_ACCESS_DENIED = 5).
"""
import ctypes
import time
from ctypes import wintypes

ERROR_SUCCESS = 0
# 마지막 스캔이 끝나는 시각 (perf_counter). 스캔하는 동안·직후엔 같은 공간의 공유기 응답이 튀어서(11/23 실측: 중앙값 3 → 8~23ms,
# 최대 246ms) 짧은 측정이 이 뒤 잠깐 쉬고 시작한다 (probe_live.measure, probe.scan_settle_sec)
LAST_SCAN_AT = None
ERROR_ACCESS_DENIED = 5

WLAN_AVAILABLE_NETWORK_CONNECTED = 0x1
WLAN_AVAILABLE_NETWORK_HAS_PROFILE = 0x2

INTERFACE_STATES = {0: "not_ready", 1: "connected", 2: "ad_hoc_formed", 3: "disconnecting",
                    4: "disconnected", 5: "associating", 6: "discovering", 7: "authenticating"}
PHY_TYPES = {1: "fhss", 2: "dsss", 3: "irbaseband", 4: "a", 5: "b", 6: "g", 7: "n", 8: "ac",
             9: "ad", 10: "ax", 11: "be"}
AUTH_ALGOS = {1: "open", 2: "shared", 3: "wpa", 4: "wpa_psk", 5: "wpa_none", 6: "rsna", 7: "rsna_psk",
              8: "wpa3", 9: "wpa3_sae", 10: "owe", 11: "wpa3_ent"}


class WlanError(Exception):
    def __init__(self, func, code):
        super().__init__(f"{func} 실패 (코드 {code})")
        self.func, self.code = func, code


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


class WLAN_RATE_SET(ctypes.Structure):
    _fields_ = [("uRateSetLength", wintypes.ULONG), ("usRateSet", wintypes.USHORT * 126)]


class WLAN_BSS_ENTRY(ctypes.Structure):
    _fields_ = [("dot11Ssid", DOT11_SSID), ("uPhyId", wintypes.ULONG), ("dot11Bssid", ctypes.c_ubyte * 6),
                ("dot11BssType", ctypes.c_int), ("dot11BssPhyType", ctypes.c_int), ("lRssi", wintypes.LONG),
                ("uLinkQuality", wintypes.ULONG), ("bInRegDomain", ctypes.c_ubyte),
                ("usBeaconPeriod", wintypes.USHORT), ("ullTimestamp", ctypes.c_ulonglong),
                ("ullHostTimestamp", ctypes.c_ulonglong), ("usCapabilityInformation", wintypes.USHORT),
                ("ulChCenterFrequency", wintypes.ULONG), ("wlanRateSet", WLAN_RATE_SET),
                ("ulIeOffset", wintypes.ULONG), ("ulIeSize", wintypes.ULONG)]


class WLAN_BSS_LIST(ctypes.Structure):
    _fields_ = [("dwTotalSize", wintypes.DWORD), ("dwNumberOfItems", wintypes.DWORD),
                ("wlanBssEntries", WLAN_BSS_ENTRY * 1)]


class WLAN_AVAILABLE_NETWORK(ctypes.Structure):
    _fields_ = [("strProfileName", ctypes.c_wchar * 256), ("dot11Ssid", DOT11_SSID),
                ("dot11BssType", ctypes.c_int), ("uNumberOfBssids", wintypes.ULONG),
                ("bNetworkConnectable", wintypes.BOOL), ("wlanNotConnectableReason", wintypes.DWORD),
                ("uNumberOfPhyTypes", wintypes.ULONG), ("dot11PhyTypes", ctypes.c_int * 8),
                ("bMorePhyTypes", wintypes.BOOL), ("wlanSignalQuality", wintypes.ULONG),
                ("bSecurityEnabled", wintypes.BOOL), ("dot11DefaultAuthAlgorithm", ctypes.c_int),
                ("dot11DefaultCipherAlgorithm", ctypes.c_int), ("dwFlags", wintypes.DWORD),
                ("dwReserved", wintypes.DWORD)]


class WLAN_AVAILABLE_NETWORK_LIST(ctypes.Structure):
    _fields_ = [("dwNumberOfItems", wintypes.DWORD), ("dwIndex", wintypes.DWORD),
                ("Network", WLAN_AVAILABLE_NETWORK * 1)]


def _array_at(head_struct, field, item_type, count):
    """가변 길이 배열(구조체 끝의 [1] 배열)을 count 개로 읽는다."""
    addr = ctypes.addressof(head_struct) + getattr(type(head_struct), field).offset
    return (item_type * count).from_address(addr)


def freq_to_band_channel(khz):
    mhz = khz / 1000
    if 2400 <= mhz < 2500:
        return "2.4", 14 if round(mhz) == 2484 else int(round((mhz - 2407) / 5))
    if 5150 <= mhz < 5925:
        return "5", int(round((mhz - 5000) / 5))
    if 5925 <= mhz <= 7125:
        return "6", int(round((mhz - 5950) / 5))
    return None, None


class Wlan:
    """wlanapi 핸들 하나. with 문으로 쓴다."""

    def __init__(self):
        self.dll = ctypes.WinDLL("wlanapi.dll")
        self.handle = wintypes.HANDLE()
        ver = wintypes.DWORD()
        rc = self.dll.WlanOpenHandle(2, None, ctypes.byref(ver), ctypes.byref(self.handle))
        if rc != ERROR_SUCCESS:
            raise WlanError("WlanOpenHandle", rc)

    def close(self):
        if self.handle:
            self.dll.WlanCloseHandle(self.handle, None)
            self.handle = wintypes.HANDLE()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _free(self, p):
        self.dll.WlanFreeMemory(p)

    def interfaces(self):
        """[{guid(GUID), guid_str, description, state}]"""
        p = ctypes.POINTER(WLAN_INTERFACE_INFO_LIST)()
        rc = self.dll.WlanEnumInterfaces(self.handle, None, ctypes.byref(p))
        if rc != ERROR_SUCCESS:
            raise WlanError("WlanEnumInterfaces", rc)
        try:
            head = p.contents
            out = []
            for it in _array_at(head, "InterfaceInfo", WLAN_INTERFACE_INFO, head.dwNumberOfItems):
                g = GUID.from_buffer_copy(it.InterfaceGuid)
                out.append({"guid": g, "guid_str": str(g), "description": it.strInterfaceDescription,
                            "state": INTERFACE_STATES.get(it.isState, str(it.isState))})
            return out
        finally:
            self._free(p)

    def radio_state(self, guid):
        """그 인터페이스의 무선 상태 (radio_summary). 못 읽으면 None."""
        size, data, vtype = wintypes.DWORD(), ctypes.c_void_p(), ctypes.c_int()
        rc = self.dll.WlanQueryInterface(self.handle, ctypes.byref(guid), WLAN_INTF_OPCODE_RADIO_STATE, None,
                                         ctypes.byref(size), ctypes.byref(data), ctypes.byref(vtype))
        if rc != ERROR_SUCCESS or not data.value:
            return None
        try:
            n = min(size.value, ctypes.sizeof(WLAN_RADIO_STATE))
            buf = (ctypes.c_char * ctypes.sizeof(WLAN_RADIO_STATE))()
            ctypes.memmove(buf, data.value, n)
            st = WLAN_RADIO_STATE.from_buffer_copy(buf)
            k = min(int(st.dwNumberOfPhys), 64)
            return radio_summary([(p.dot11SoftwareRadioState, p.dot11HardwareRadioState) for p in st.PhyRadioState[:k]])
        finally:
            self._free(data)

    def scan(self, guid, wait_sec=4.0):
        """새 스캔을 요청하고 wait_sec 기다린다. 요청이 거절돼도 (예: 이미 스캔 중) 예외 없이 False."""
        rc = self.dll.WlanScan(self.handle, ctypes.byref(guid), None, None, None)
        if rc == ERROR_SUCCESS:
            global LAST_SCAN_AT
            LAST_SCAN_AT = time.perf_counter() + (wait_sec or 0)   # 스캔이 끝나는 때 (측정은 이 뒤 잠깐 쉬고 시작)
        if rc == ERROR_SUCCESS and wait_sec:
            time.sleep(wait_sec)
        return rc == ERROR_SUCCESS

    def bss_list(self, guid):
        """[{ssid, bssid, rssi_dbm, link_quality, phy, freq_mhz, band, channel, ies(bytes)}]"""
        p = ctypes.POINTER(WLAN_BSS_LIST)()
        # dot11_BSS_type_any = 3, bSecurityEnabled 는 SSID 를 줄 때만 쓰임
        rc = self.dll.WlanGetNetworkBssList(self.handle, ctypes.byref(guid), None, 3, False, None,
                                            ctypes.byref(p))
        if rc != ERROR_SUCCESS:
            raise WlanError("WlanGetNetworkBssList", rc)
        try:
            head = p.contents
            out = []
            for e in _array_at(head, "wlanBssEntries", WLAN_BSS_ENTRY, head.dwNumberOfItems):
                ies = ctypes.string_at(ctypes.addressof(e) + e.ulIeOffset, e.ulIeSize) if e.ulIeSize else b""
                band, ch = freq_to_band_channel(e.ulChCenterFrequency)
                out.append({
                    "ssid": e.dot11Ssid.text(),
                    "bssid": ":".join(f"{b:02x}" for b in e.dot11Bssid),
                    "rssi_dbm": int(e.lRssi),
                    "link_quality": int(e.uLinkQuality),
                    "phy": PHY_TYPES.get(e.dot11BssPhyType, str(e.dot11BssPhyType)),
                    "freq_mhz": e.ulChCenterFrequency / 1000,
                    "band": band, "channel": ch, "ies": ies,
                })
            return out
        finally:
            self._free(p)

    def available_networks(self, guid):
        """[{ssid, profile, connectable, signal_pct, security, auth, connected, has_profile}]
        프로필이 있는 SSID 는 프로필마다 한 줄, 없는 SSID 는 profile 이 ''."""
        p = ctypes.POINTER(WLAN_AVAILABLE_NETWORK_LIST)()
        rc = self.dll.WlanGetAvailableNetworkList(self.handle, ctypes.byref(guid), 0, None, ctypes.byref(p))
        if rc != ERROR_SUCCESS:
            raise WlanError("WlanGetAvailableNetworkList", rc)
        try:
            head = p.contents
            out = []
            for n in _array_at(head, "Network", WLAN_AVAILABLE_NETWORK, head.dwNumberOfItems):
                out.append({
                    "ssid": n.dot11Ssid.text(),
                    "profile": n.strProfileName,
                    "connectable": bool(n.bNetworkConnectable),
                    "signal_pct": int(n.wlanSignalQuality),
                    "security": bool(n.bSecurityEnabled),
                    "auth": AUTH_ALGOS.get(n.dot11DefaultAuthAlgorithm, str(n.dot11DefaultAuthAlgorithm)),
                    "connected": bool(n.dwFlags & WLAN_AVAILABLE_NETWORK_CONNECTED),
                    "has_profile": bool(n.dwFlags & WLAN_AVAILABLE_NETWORK_HAS_PROFILE),
                })
            return out
        finally:
            self._free(p)


class WLAN_PROFILE_INFO(ctypes.Structure):
    _fields_ = [("strProfileName", ctypes.c_wchar * 256), ("dwFlags", wintypes.DWORD)]


class WLAN_PROFILE_INFO_LIST(ctypes.Structure):
    _fields_ = [("dwNumberOfItems", wintypes.DWORD), ("dwIndex", wintypes.DWORD),
                ("ProfileInfo", WLAN_PROFILE_INFO * 1)]


def profile_list(wlan, guid):
    """인터페이스에 저장된 프로필 이름 (유니코드 그대로. netsh 는 로캘에 따라 한글이 깨짐)."""
    p = ctypes.POINTER(WLAN_PROFILE_INFO_LIST)()
    rc = wlan.dll.WlanGetProfileList(wlan.handle, ctypes.byref(guid), None, ctypes.byref(p))
    if rc != ERROR_SUCCESS:
        raise WlanError("WlanGetProfileList", rc)
    try:
        head = p.contents
        return [it.strProfileName for it in _array_at(head, "ProfileInfo", WLAN_PROFILE_INFO, head.dwNumberOfItems)]
    finally:
        wlan._free(p)


WLAN_PROFILE_USER = 0x2            # 이 사용자에게만 (netsh user=current 와 같음)


def reason_text(wlan, code):
    """WLAN 사유 코드를 Windows 가 주는 문장으로 (못 읽으면 코드 숫자)."""
    buf = ctypes.create_unicode_buffer(256)
    try:
        wlan.dll.WlanReasonCodeToString(wintypes.DWORD(code), 256, buf, None)
        return buf.value or str(code)
    except Exception:
        return str(code)


def set_profile(wlan, guid, xml, overwrite=True, all_users=False):
    """프로필 추가 (파일을 거치지 않아 비밀번호가 디스크에 안 남음). 반환 (성공, 실패 이유 문장).
    all_users: 모든 사용자 프로필로 (아이디·비밀번호 Wi-Fi 는 이래야 WlanSetProfileEapXmlUserData 로 넣은 계정을 Windows 가
    '저장된 자격 증명'으로 씀. 이 사용자 전용 프로필이면 넣어도 안 쓰고 사용자 입력을 기다림 → 뒤에서 연결하면 멈춤. 12-02 학교 실기)."""
    reason = wintypes.DWORD()
    rc = wlan.dll.WlanSetProfile(wlan.handle, ctypes.byref(guid), 0 if all_users else WLAN_PROFILE_USER,
                                 ctypes.c_wchar_p(xml), None,
                                 bool(overwrite), None, ctypes.byref(reason))
    if rc == ERROR_SUCCESS:
        return True, ""
    return False, reason_text(wlan, reason.value) if reason.value else f"코드 {rc}"


def set_eap_user_data(wlan, guid, name, xml):
    """Enterprise 프로필에 아이디·비밀번호 (이 사용자 것). 반환 (성공, 실패 이유)."""
    rc = wlan.dll.WlanSetProfileEapXmlUserData(wlan.handle, ctypes.byref(guid), ctypes.c_wchar_p(name), 0,
                                               ctypes.c_wchar_p(xml), None)
    if rc == ERROR_SUCCESS:
        return True, ""
    return False, f"코드 {rc}"


def get_profile(wlan, guid, name):
    """저장된 프로필 XML. 비밀번호는 암호화된 채(protected=true)로 온다 (평문 키 플래그를 안 줌)."""
    xml = ctypes.c_wchar_p()
    flags, access = wintypes.DWORD(0), wintypes.DWORD()
    rc = wlan.dll.WlanGetProfile(wlan.handle, ctypes.byref(guid), ctypes.c_wchar_p(name), None, ctypes.byref(xml),
                                 ctypes.byref(flags), ctypes.byref(access))
    if rc != ERROR_SUCCESS:
        raise WlanError("WlanGetProfile", rc)
    try:
        return xml.value
    finally:
        wlan._free(xml)


def delete_profile(wlan, guid, name):
    return wlan.dll.WlanDeleteProfile(wlan.handle, ctypes.byref(guid), ctypes.c_wchar_p(name), None) == ERROR_SUCCESS


WLAN_INTF_OPCODE_RADIO_STATE = 4
DOT11_RADIO_ON, DOT11_RADIO_OFF = 1, 2


class WLAN_PHY_RADIO_STATE(ctypes.Structure):
    _fields_ = [("dwPhyIndex", wintypes.DWORD), ("dot11SoftwareRadioState", ctypes.c_int),
                ("dot11HardwareRadioState", ctypes.c_int)]


class WLAN_RADIO_STATE(ctypes.Structure):
    _fields_ = [("dwNumberOfPhys", wintypes.DWORD), ("PhyRadioState", WLAN_PHY_RADIO_STATE * 64)]


def radio_summary(phys):
    """[(소프트웨어, 하드웨어)] 무선 상태 → 'on' / 'software_off' / 'hardware_off' / None (순수 함수).
    켜진 PHY 가 하나라도 있으면 on. 다 꺼졌으면 하드웨어(스위치·비행기 모드 키)가 먼저."""
    phys = [p for p in phys or [] if p]
    if not phys:
        return None
    if any(sw == DOT11_RADIO_ON and hw == DOT11_RADIO_ON for sw, hw in phys):
        return "on"
    if any(hw == DOT11_RADIO_OFF for _, hw in phys):
        return "hardware_off"
    if any(sw == DOT11_RADIO_OFF for sw, _ in phys):
        return "software_off"
    return None


def pick_interface(ifaces, want=None):
    """want(설명 일부나 GUID 일부)와 맞는 인터페이스. 없으면 연결된 것, 그것도 없으면 첫 번째.
    외장 어댑터를 붙이면 --interface 로 고른다."""
    if not ifaces:
        return None
    if want:
        w = want.lower()
        for it in ifaces:
            if w in it["description"].lower() or w in it["guid_str"]:
                return it
        return None
    for it in ifaces:
        if it["state"] == "connected":
            return it
    return ifaces[0]
