"""화면 실행 (python -m netdiag ui). QApplication + 글꼴·스타일 + 메인 창."""
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

from netdiag.ui import theme
from netdiag.ui.controller import AppController
from netdiag.ui.main_window import MainWindow

SIM_SCENARIOS = ("normal", "weak_signal", "congestion", "own_traffic", "isp", "dns", "disconnect")


def make_app():
    app = QApplication.instance() or QApplication(sys.argv[:1])
    if sys.platform == "win32":             # 작업 표시줄에서 파이썬이 아니라 이 프로그램 아이콘으로 묶이게
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("netdiag.ui")
        except (AttributeError, OSError):
            pass
    try:                                    # Windows 제목 표시줄·기본 대화상자도 어두운 색으로 (Qt 6.8+)
        app.styleHints().setColorScheme(Qt.ColorScheme.Dark if theme.MODE == "dark" else Qt.ColorScheme.Light)
    except AttributeError:
        pass
    font, mono = theme.pick_font(), theme.pick_font(theme.MONO_CANDIDATES)
    if font:
        app.setFont(QFont(font, 10))
    app.setStyleSheet(theme.stylesheet(font, mono))
    from netdiag.ui.widgets.common import app_icon
    app.setWindowIcon(app_icon())
    if sys.platform == "win32" and app.platformName() == "windows" and not getattr(app, "_square_filter", None):
        from netdiag.ui.winframe import SquareWindows   # 11-22: 확인 대화상자 등 모든 창 모서리를 각지게 (Windows 11)
        app._square_filter = SquareWindows.make(app)
        app.installEventFilter(app._square_filter)
    return app


def build(engine, cfg, sim=False, baseline_sec=None, settings=None):
    """settings: 화면 설정(그래프 접힘 등)을 기억할 QSettings. None 이면 기억 안 함 (테스트·캡처)."""
    ctl = AppController(engine, cfg, sim=sim, baseline_sec=baseline_sec)
    win = MainWindow(ctl, sim_scenarios=SIM_SCENARIOS if sim else None, settings=settings)
    return ctl, win


def run(engine, cfg, sim=False, baseline_sec=None, capture=None):
    app = make_app()
    settings = None
    if not capture:                          # 캡처는 늘 같은 화면(전부 펼침)이어야 해서 기억한 상태를 안 씀
        from PySide6.QtCore import QSettings
        settings = QSettings("netdiag", "netdiag-ui")
    ctl, win = build(engine, cfg, sim, baseline_sec, settings)
    if capture:                              # 캡처는 화면 크기와 상관없이 같은 크기 (노트북 1536x816 의 92% 와 같음)
        win.resize(1360, 750)
    else:                                    # Wi-Fi 를 바꾸면 화면 Wi-Fi 줄·일치 안내도 따라가게 (11-22)
        ctl.start_net_watch()
        app.aboutToQuit.connect(ctl.stop_net_watch)
    if not capture:                          # 알림 영역 아이콘: 측정 중에 창을 닫아도 숨겨 두고 계속 측정
        from netdiag.ui import tray
        if tray.available():
            win.attach_tray(tray.Tray(win, app.windowIcon()))
    win.show()
    flow = None
    if capture:
        from netdiag.ui.capture import CaptureFlow
        flow = CaptureFlow(app, win, ctl, capture)
        flow.start()
    code = app.exec()
    return flow.result if flow else code
