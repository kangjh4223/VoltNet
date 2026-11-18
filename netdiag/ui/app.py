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
    try:                                    # Windows 제목 표시줄·기본 대화상자도 어두운 색으로 (Qt 6.8+)
        app.styleHints().setColorScheme(Qt.ColorScheme.Dark)
    except AttributeError:
        pass
    font, mono = theme.pick_font(), theme.pick_font(theme.MONO_CANDIDATES)
    if font:
        app.setFont(QFont(font, 10))
    app.setStyleSheet(theme.stylesheet(font, mono))
    return app


def build(engine, cfg, sim=False, baseline_sec=None):
    ctl = AppController(engine, cfg, sim=sim, baseline_sec=baseline_sec)
    win = MainWindow(ctl, sim_scenarios=SIM_SCENARIOS if sim else None)
    return ctl, win


def run(engine, cfg, sim=False, baseline_sec=None, capture=None):
    app = make_app()
    ctl, win = build(engine, cfg, sim, baseline_sec)
    win.show()
    flow = None
    if capture:
        from netdiag.ui.capture import CaptureFlow
        flow = CaptureFlow(app, win, ctl, capture)
        flow.start()
    code = app.exec()
    return flow.result if flow else code
