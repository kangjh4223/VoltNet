"""프로그램이 어떻게 끝나든 자식 프로세스(ping -t)가 남지 않게 한다 (Windows Job Object).

`ping -t` 는 끝나지 않는 자식 프로세스라서, 파이썬이 정상 종료 경로(PingStream.stop)를 거치지 못하고
죽으면(작업 관리자 강제 종료, 창 강제 닫기, 예외로 인터프리터가 바로 끝남) 계속 떠 있게 된다.
(2026-11-15 확인: python 을 강제 종료하자 `ping -t -w 1000 8.8.8.8` 이 남아 있었음)

방법: 지금 파이썬 프로세스를 'KILL_ON_JOB_CLOSE' Job 에 넣는다. 이후 만드는 자식은 Job 을 그대로 물려받고,
파이썬이 끝나면 운영체제가 Job 핸들을 닫으면서 Job 안의 프로세스를 모두 끝낸다.
- 이 프로그램이 만든 자식만 대상이다. 이미 떠 있는 다른 ping.exe 를 이름으로 찾아 죽이지 않는다.
- 측정 방식(probes/)은 그대로다. 실제 측정 프로브를 쓰기 직전에 한 번 부른다.
- Windows 가 아니거나 실패하면(이미 다른 Job 에 묶여 중첩이 안 되는 경우 등) 아무것도 하지 않고 False.
"""
import sys

_job = None          # 핸들을 닫으면 Job 이 바로 닫히므로 프로세스가 끝날 때까지 들고 있는다


def kill_children_on_exit():
    """성공하면 True. 여러 번 불러도 한 번만 한다."""
    global _job
    if _job is not None:
        return True
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes
    except ImportError:
        return False

    class IO_COUNTERS(ctypes.Structure):
        _fields_ = [(n, ctypes.c_ulonglong) for n in
                    ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                     "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong),
                    ("PerJobUserTimeLimit", ctypes.c_longlong),
                    ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
                    ("IoInfo", IO_COUNTERS),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    JobObjectExtendedLimitInformation = 9
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000

    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
        k32.SetInformationJobObject.restype = wintypes.BOOL
        k32.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
        k32.AssignProcessToJobObject.restype = wintypes.BOOL
        k32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        k32.CloseHandle.argtypes = (wintypes.HANDLE,)

        job = k32.CreateJobObjectW(None, None)
        if not job:
            return False
        info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        ok = k32.SetInformationJobObject(job, JobObjectExtendedLimitInformation,
                                         ctypes.byref(info), ctypes.sizeof(info))
        if ok:
            ok = k32.AssignProcessToJobObject(job, k32.GetCurrentProcess())
        if not ok:
            k32.CloseHandle(job)
            return False
        _job = job
        return True
    except (OSError, AttributeError):
        return False
