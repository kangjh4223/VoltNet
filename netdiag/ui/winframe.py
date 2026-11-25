"""Windows 11 창 테두리 다듬기: 제목 표시줄 색을 앱 머리글과 같게, 모서리는 각지게 (11-21, 사용자 결정 'A: 기본 창 다듬기').
제목 표시줄의 아이콘·글자도 숨김 (hide_caption, 머리글과 겹쳐서. 작업 표시줄 이름은 그대로).
기본 제목 표시줄은 그대로라 끌기·화면 가장자리 붙이기·배치 메뉴·크기 조절은 Windows 가 그대로 해 준다.
Windows 10 이나 다른 OS 에서는 아무것도 안 함 (실패해도 조용히 넘어감)."""
import sys

DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_BORDER_COLOR = 34
DWMWA_CAPTION_COLOR = 35
DWMWA_TEXT_COLOR = 36
DWMWCP_DONOTROUND = 1
WTA_NONCLIENT = 1
WTNCA_NODRAWCAPTION, WTNCA_NODRAWICON, WTNCA_NOSYSMENU = 1, 2, 4


def animations_enabled():
    """Windows 설정 '애니메이션 효과'(접근성 > 시각 효과)가 켜져 있는지 (SPI_GETCLIENTAREAANIMATION).
    끈 사용자에게는 화면 전환 애니메이션을 안 보임 (2026-11-25). 다른 OS·읽기 실패면 True."""
    if sys.platform != "win32":
        return True
    try:
        import ctypes
        on = ctypes.c_int(1)
        if ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0):
            return bool(on.value)
    except Exception:
        pass
    return True


def colorref(hex_color):
    """'#RRGGBB' -> COLORREF (0x00BBGGRR)."""
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return r | (g << 8) | (b << 16)


def style_window(hwnd, caption, text, border):
    """-> 적용한 속성 개수 (0 이면 이 Windows 에서는 안 됨)."""
    if sys.platform != "win32" or not hwnd:
        return 0
    try:
        import ctypes
        from ctypes import wintypes
        set_attr = ctypes.windll.dwmapi.DwmSetWindowAttribute
        set_attr.argtypes = (wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD)
        set_attr.restype = ctypes.c_long
    except (OSError, AttributeError):
        return 0
    ok = 0
    for attr, value in ((DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_DONOTROUND),
                        (DWMWA_CAPTION_COLOR, colorref(caption)),
                        (DWMWA_TEXT_COLOR, colorref(text)),
                        (DWMWA_BORDER_COLOR, colorref(border))):
        v = ctypes.c_uint(value)
        if set_attr(wintypes.HWND(hwnd), attr, ctypes.byref(v), ctypes.sizeof(v)) == 0:
            ok += 1
    return ok


def square_corners(hwnd):
    """모서리만 각지게 (11-22: 확인 대화상자·드롭다운 목록·툴팁 등 앱이 띄우는 모든 창). -> 적용했는지."""
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        import ctypes
        from ctypes import wintypes
        set_attr = ctypes.windll.dwmapi.DwmSetWindowAttribute
        set_attr.argtypes = (wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD)
        set_attr.restype = ctypes.c_long
        v = ctypes.c_uint(DWMWCP_DONOTROUND)
        return set_attr(wintypes.HWND(hwnd), DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(v), ctypes.sizeof(v)) == 0
    except (OSError, AttributeError):
        return False


class SquareWindows:
    """앱의 모든 창이 처음 보일 때 모서리를 각지게 하는 이벤트 필터 (QApplication.installEventFilter 용).
    Qt 를 여기서 바로 import 하지 않으려고 make() 로 만든다."""

    @staticmethod
    def make(parent):
        from PySide6.QtCore import QEvent, QObject, QTimer

        class _Filter(QObject):
            def eventFilter(self, obj, ev):
                # Show 이벤트 순간에는 창이 아직 화면에 안 올라와서 DWM 이 설정을 무시함 (실제 대화상자에서 확인:
                # 그 자리에서 부르면 둥근 모서리 그대로, 보인 뒤에 부르면 직각) -> 이벤트 처리가 끝난 직후에 적용.
                # 다시 보일 때마다 적용 (드롭다운 목록처럼 숨겼다 다시 쓰는 창도)
                if ev.type() == QEvent.Show and obj.isWidgetType() and obj.isWindow():
                    obj.setProperty("_square", True)
                    hwnd = int(obj.winId())
                    QTimer.singleShot(0, lambda h=hwnd: square_corners(h))
                return False

        return _Filter(parent)


def hide_caption(hwnd):
    """제목 표시줄의 아이콘·제목 글자를 그리지 않음 (11-21, 바로 아래 머리글과 겹쳐서). 창 제목 자체는 그대로라
    작업 표시줄·Alt+Tab 에는 이름·아이콘이 나온다. 아이콘을 숨기려면 창 메뉴(NOSYSMENU)도 같이 꺼야 함 (Win11 확인).
    -> 성공 여부."""
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        import ctypes
        from ctypes import wintypes

        class WTA_OPTIONS(ctypes.Structure):
            _fields_ = [("dwFlags", wintypes.DWORD), ("dwMask", wintypes.DWORD)]
        flags = WTNCA_NODRAWCAPTION | WTNCA_NODRAWICON | WTNCA_NOSYSMENU
        opt = WTA_OPTIONS(flags, flags)
        fn = ctypes.windll.uxtheme.SetWindowThemeAttribute
        fn.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
        fn.restype = ctypes.c_long
        return fn(wintypes.HWND(hwnd), WTA_NONCLIENT, ctypes.byref(opt), ctypes.sizeof(opt)) == 0
    except (OSError, AttributeError):
        return False


# ---------------------------------------------------------------- 제목 표시줄을 앱이 그림 (11-21, 사용자 결정 'B: 직접 그리기')
# Qt 의 FramelessWindowHint 로 띄운 뒤 창 스타일에 캡션·두꺼운 테두리를 되살리고(그림자·최소화 애니메이션·화면 가장자리
# 붙이기·Win+방향키), WM_NCCALCSIZE 를 0 으로 답해 창 전체를 앱 화면으로 쓴다. 끌기·크기 조절은 WM_NCHITTEST 에서
# 머리글 = HTCAPTION, 가장자리 = HTLEFT 등으로 답해 Windows 가 그대로 처리. 최대화 버튼 위 Windows 11 배치 메뉴는 없음.
WM_NCCALCSIZE, WM_NCHITTEST, WM_NCACTIVATE = 0x0083, 0x0084, 0x0086
HTCLIENT, HTCAPTION = 1, 2
HTLEFT, HTRIGHT, HTTOP, HTTOPLEFT, HTTOPRIGHT, HTBOTTOM, HTBOTTOMLEFT, HTBOTTOMRIGHT = 10, 11, 12, 13, 14, 15, 16, 17
GWL_STYLE = -16
WS_POPUP, WS_CAPTION, WS_THICKFRAME, WS_SYSMENU = 0x80000000, 0x00C00000, 0x00040000, 0x00080000
WS_MINIMIZEBOX, WS_MAXIMIZEBOX = 0x00020000, 0x00010000
SWP_FLAGS = 0x0020 | 0x0002 | 0x0001 | 0x0004 | 0x0010      # FRAMECHANGED | NOMOVE | NOSIZE | NOZORDER | NOACTIVATE


def _user32():
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    getter = getattr(u, "GetWindowLongPtrW", u.GetWindowLongW)
    setter = getattr(u, "SetWindowLongPtrW", u.SetWindowLongW)
    getter.argtypes, getter.restype = (wintypes.HWND, ctypes.c_int), ctypes.c_ssize_t
    setter.argtypes, setter.restype = (wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t), ctypes.c_ssize_t
    u.DefWindowProcW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    u.DefWindowProcW.restype = ctypes.c_ssize_t
    return u, getter, setter


def enable_custom_frame(hwnd):
    """FramelessWindowHint 창에 Windows 창 기능을 되살림 (스타일·그림자). -> 성공 여부."""
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        import ctypes
        from ctypes import wintypes
        u, get_style, set_style = _user32()
        style = get_style(wintypes.HWND(hwnd), GWL_STYLE) & 0xFFFFFFFF
        style = (style & ~WS_POPUP) | WS_CAPTION | WS_THICKFRAME | WS_SYSMENU | WS_MINIMIZEBOX | WS_MAXIMIZEBOX
        set_style(wintypes.HWND(hwnd), GWL_STYLE, ctypes.c_ssize_t(ctypes.c_int32(style).value).value)

        class MARGINS(ctypes.Structure):
            _fields_ = [("l", ctypes.c_int), ("r", ctypes.c_int), ("t", ctypes.c_int), ("b", ctypes.c_int)]
        ctypes.windll.dwmapi.DwmExtendFrameIntoClientArea(wintypes.HWND(hwnd), ctypes.byref(MARGINS(0, 0, 0, 1)))  # 그림자
        u.SetWindowPos(wintypes.HWND(hwnd), None, 0, 0, 0, 0, SWP_FLAGS)
        return True
    except (OSError, AttributeError):
        return False


def frame_thickness(hwnd):
    """최대화하면 창이 화면 밖으로 나가는 테두리 두께 (물리 픽셀)."""
    try:
        import ctypes
        u = ctypes.windll.user32
        dpi = u.GetDpiForWindow(hwnd) or 96
        return u.GetSystemMetricsForDpi(32, dpi) + u.GetSystemMetricsForDpi(92, dpi)   # SM_CXSIZEFRAME + SM_CXPADDEDBORDER
    except (OSError, AttributeError):
        return 8


WM_DEVICECHANGE, DBT_DEVNODES_CHANGED = 0x0219, 0x0007


def is_device_change(msg_ptr):
    """장치가 꽂히거나 빠졌다는 Windows 메시지인지 (모든 최상위 창에 옴, 드라이버가 없는 장치도)."""
    try:
        from ctypes import wintypes
        m = wintypes.MSG.from_address(msg_ptr)
        return m.message == WM_DEVICECHANGE and m.wParam == DBT_DEVNODES_CHANGED
    except Exception:
        return False


def handle_message(addr, hit_test):
    """nativeEvent 의 메시지 주소 -> 답(정수) 또는 None(기본 처리). hit_test(): 지금 커서 위치의 HT* 값."""
    import ctypes
    from ctypes import wintypes
    msg = wintypes.MSG.from_address(addr)
    if msg.message == WM_NCCALCSIZE and msg.wParam:
        return 0                                  # 테두리·제목 표시줄 없이 창 전체를 앱 화면으로
    if msg.message == WM_NCHITTEST:
        return hit_test()
    if msg.message == WM_NCACTIVATE:              # 창 활성/비활성 때 Windows 가 옛 제목 표시줄을 잠깐 그리지 않게
        u, _, _ = _user32()
        return u.DefWindowProcW(msg.hWnd, msg.message, msg.wParam, -1)
    return None

