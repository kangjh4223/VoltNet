"""설정에서 테마(밝게/어둡게)를 바꾸면 다시 시작하지 않고 바로 적용 (2026-11-25).

화면을 새로 만들지 않고 (진단·기준점 측정 중이어도 그래프·판정 기록이 그대로) 색만 바꾼다.
1. theme.apply_mode: 색 상수를 새 테마 값으로 (theme.X 를 그릴 때 읽는 곳은 이것만으로 바뀜)
2. 앱 스타일시트를 새로 만들고, 위젯마다 박혀 있는 스타일시트·서식 글·풍선 도움말 속 색 값을
   '예전 값 -> 같은 이름의 새 값' 으로 바꿔 씀 (theme.recolor)
3. 그림으로 만든 아이콘·pyqtgraph 처럼 스타일시트를 안 따르는 것은 위젯의 retheme(old, new) 이 맡음
4. 앱 아이콘(창·작업 표시줄·알림 영역)은 테마별 그림으로 바꿔 끼움
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel

from netdiag.ui import theme


def color_scheme(app):
    """Windows 제목 표시줄·기본 대화상자 색 (Qt 6.8+, 없으면 그냥 넘어감)."""
    try:
        app.styleHints().setColorScheme(Qt.ColorScheme.Dark if theme.MODE == "dark" else Qt.ColorScheme.Light)
    except AttributeError:
        pass


def apply(mode, app=None):
    """mode 로 바꾸고 열린 화면 전체에 적용. 바뀌었으면 True."""
    app = app or QApplication.instance()
    changed = theme.apply_mode(mode)
    if not changed or app is None:
        return bool(changed)
    old, new = changed
    color_scheme(app)
    font, mono = getattr(app, "_netdiag_fonts", (None, None))
    app.setStyleSheet(theme.stylesheet(font, mono))
    try:
        import pyqtgraph as pg
        pg.setConfigOptions(background=theme.CARD, foreground=theme.MUTED)   # 앞으로 만들 그래프
    except ImportError:
        pass
    for w in app.allWidgets():
        ss = w.styleSheet()
        if ss:
            n = theme.recolor(ss, old, new)
            if n != ss:
                w.setStyleSheet(n)
        if isinstance(w, QLabel):
            t = w.text()
            if "#" in t and "<" in t:            # 서식 글 (<span style='color:#...'>)
                n = theme.recolor(t, old, new)
                if n != t:
                    w.setText(n)
        tip = w.toolTip()
        if "#" in tip:
            n = theme.recolor(tip, old, new)
            if n != tip:
                w.setToolTip(n)
        hook = getattr(w, "retheme", None)
        if callable(hook):
            hook(old, new)
        w.update()
    # 앱 아이콘도 테마마다 다른 그림 (12-01): 창·작업 표시줄 + 알림 영역
    from netdiag.ui.widgets.common import app_icon
    icon = app_icon()
    app.setWindowIcon(icon)
    for w in app.topLevelWidgets():
        tray = getattr(w, "tray", None)
        if tray is not None and hasattr(tray, "icon"):
            tray.icon.setIcon(icon)
    return True
