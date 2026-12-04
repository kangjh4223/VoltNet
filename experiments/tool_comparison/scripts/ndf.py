"""Windows Network Diagnostics Framework (문제 해결사 진단 엔진) 를 직접 호출."""
import ctypes, time, json, sys
from ctypes import wintypes as W

class GUID(ctypes.Structure):
    _fields_ = [("a", ctypes.c_ulong), ("b", ctypes.c_ushort), ("c", ctypes.c_ushort), ("d", ctypes.c_ubyte * 8)]

class RootCauseInfo(ctypes.Structure):
    _fields_ = [("desc", W.LPWSTR), ("id", GUID), ("flags", W.DWORD), ("iface", GUID),
                ("repairs", ctypes.c_void_p), ("nrep", ctypes.c_ushort)]

ndf = ctypes.WinDLL("ndfapi.dll")

def diagnose(url="http://www.msftconnecttest.com/", wait_ms=60000):
    h = ctypes.c_void_p()
    hr = ndf.NdfCreateWebIncident(ctypes.c_wchar_p(url), ctypes.byref(h))
    if hr:
        return {"error": f"create hr=0x{hr & 0xffffffff:08x}"}
    n = ctypes.c_ulong(); rc = ctypes.POINTER(RootCauseInfo)()
    t0 = time.time()
    hr = ndf.NdfDiagnoseIncident(h, ctypes.byref(n), ctypes.byref(rc), W.DWORD(wait_ms), W.DWORD(0))
    out = {"sec": round(time.time() - t0, 1), "hr": f"0x{hr & 0xffffffff:08x}",
           "causes": [rc[i].desc for i in range(n.value)] if hr == 0 else []}
    ndf.NdfCloseIncident(h)
    return out

if __name__ == "__main__":
    print(json.dumps(diagnose(), ensure_ascii=False))
