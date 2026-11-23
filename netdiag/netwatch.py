"""Wi-Fi 변경 알림 (화면 표시용, 측정·판정에는 안 씀). 11-22.

Windows WLAN API 의 WlanRegisterNotification 으로 연결 완료·끊김·다른 공유기로 이동 알림을 받으면 on_change() 를 부른다.
알림은 WLAN 서비스 스레드에서 오므로 on_change 는 가볍게(깃발만 세우기) 해야 한다. 화면은 0.2초 펌프에서 깃발을 보고
Engine.request_network_info() 를 부른다 (스레드 규칙: 화면 스레드만 Qt 를 만짐).
측정(probes/)은 동결 대상이라 여기 따로 둔다. Windows 가 아니거나 WLAN 서비스가 없으면 start() 가 False → 화면이 짧은 주기 확인으로.
"""
import sys

# WLAN_NOTIFICATION_SOURCE_*
SOURCE_ACM, SOURCE_MSM = 0x08, 0x10
# ACM: connection_complete=10, disconnected=21 / MSM: connected=4, roaming_end=6, disconnected=10
TRIGGERS = {SOURCE_ACM: {10, 21}, SOURCE_MSM: {4, 6, 10}}
# ACM: interface_arrival=13, interface_removal=14 (무선 어댑터를 꽂거나 뽑음, 11-23 설정 화면 외장 어댑터 자동 인식)
ADAPTER_CODES = {SOURCE_ACM: {13, 14}}


def is_trigger(source, code):
    """이 알림이 'Wi-Fi 가 바뀌었을 수 있음'인지 (신호 세기 변화 같은 잦은 알림은 무시)."""
    return code in TRIGGERS.get(source, ())


def is_adapter_change(source, code):
    """무선 어댑터를 꽂거나 뽑았는지."""
    return code in ADAPTER_CODES.get(source, ())


class WlanWatcher:
    def __init__(self, on_change, on_adapter=None):
        """on_adapter: 어댑터를 꽂거나 뽑았을 때, 또는 어느 어댑터든 연결이 바뀌었을 때 (외장 상태 다시 읽기, 가볍게)."""
        self.on_change, self.on_adapter = on_change, on_adapter
        self._handle = None
        self._cb = None                          # ctypes 콜백 참조를 붙잡아 둠 (풀리면 Windows 가 죽은 주소를 부름)

    def start(self):
        """-> 등록 성공 여부."""
        if sys.platform != "win32":
            return False
        try:
            import ctypes
            from ctypes import wintypes

            class GUID(ctypes.Structure):
                _fields_ = [("d1", wintypes.DWORD), ("d2", wintypes.WORD), ("d3", wintypes.WORD), ("d4", ctypes.c_ubyte * 8)]

            class NOTIFICATION(ctypes.Structure):
                _fields_ = [("source", wintypes.DWORD), ("code", wintypes.DWORD), ("guid", GUID),
                            ("size", wintypes.DWORD), ("data", ctypes.c_void_p)]

            CALLBACK = ctypes.WINFUNCTYPE(None, ctypes.POINTER(NOTIFICATION), ctypes.c_void_p)

            def cb(p, _ctx):
                try:
                    n = p.contents
                    adapter = is_adapter_change(n.source, n.code)
                    if is_trigger(n.source, n.code) or adapter:
                        self.on_change()
                        if self.on_adapter:
                            self.on_adapter()
                except Exception:                # 서비스 스레드에서 예외가 나면 안 됨
                    pass

            wlan = ctypes.windll.wlanapi
            handle, ver = wintypes.HANDLE(), wintypes.DWORD()
            if wlan.WlanOpenHandle(2, None, ctypes.byref(ver), ctypes.byref(handle)) != 0:
                return False
            self._cb = CALLBACK(cb)
            prev = wintypes.DWORD()
            wlan.WlanRegisterNotification.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, CALLBACK,
                                                      ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD))
            if wlan.WlanRegisterNotification(handle, SOURCE_ACM | SOURCE_MSM, True, self._cb, None, None,
                                             ctypes.byref(prev)) != 0:
                wlan.WlanCloseHandle(handle, None)
                self._cb = None
                return False
            self._handle = handle
            return True
        except (OSError, AttributeError):
            return False

    def stop(self):
        if self._handle is None:
            return
        try:
            import ctypes
            ctypes.windll.wlanapi.WlanCloseHandle(self._handle, None)   # 닫으면 알림 등록도 풀림
        except (OSError, AttributeError):
            pass
        self._handle = None
