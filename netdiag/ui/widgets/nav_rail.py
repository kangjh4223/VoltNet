"""왼쪽 바 (11-22, 사용자 결정): 홈 / 진단 / 기준점 + 맨 아래 설정.
아이콘 아래에 글자 (일반 사용자 대상이라 아이콘만으로는 뜻이 안 보임). 고른 칸 = 옅은 남색 바탕 + 남색.
진행 중인 측정(진단·기준점 측정)이 있는 칸은 아이콘 오른쪽 위에 작은 점.
아이콘은 그림 파일 없이 직접 그림. 설정은 아직 아이콘만 (누르면 '준비 중' 알림, 메인 창)."""
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractButton, QButtonGroup, QFrame, QVBoxLayout, QWidget

from netdiag.ui import theme

RAIL_W = 76
ITEMS = (("home", "홈"), ("diag", "진단"), ("base", "기준점"))
SCAN_ITEM = ("scan", "탐색")   # 실험 기능 (Wi-Fi 탐색·측정·갈아타기), Engine 에 창구가 있을 때만 '진단' 다음에


def paint_glyph(p, kind, x, y, s, color, bg=None):
    """(x, y) 에서 한 변 s 인 칸에 선 아이콘. home(집) / diag(파형) / base(클립보드) / gear(톱니바퀴)."""
    p.save()
    p.translate(x, y)
    p.setPen(QPen(QColor(color), max(1.6, s * 0.085), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)

    def pt(a, b):
        return QPointF(s * a, s * b)

    if kind == "home":                           # 지붕 + 몸통 + 문
        roof = QPainterPath(pt(0.12, 0.50))
        roof.lineTo(pt(0.50, 0.16))
        roof.lineTo(pt(0.88, 0.50))
        p.drawPath(roof)
        body = QPainterPath(pt(0.24, 0.40))
        body.lineTo(pt(0.24, 0.86))
        body.lineTo(pt(0.76, 0.86))
        body.lineTo(pt(0.76, 0.40))
        p.drawPath(body)
        door = QPainterPath(pt(0.42, 0.86))
        door.lineTo(pt(0.42, 0.64))
        door.lineTo(pt(0.58, 0.64))
        door.lineTo(pt(0.58, 0.86))
        p.drawPath(door)
    elif kind == "diag":                         # 평소 선에서 튀었다 돌아오는 파형 (앱 아이콘과 같은 뜻)
        wave = QPainterPath(pt(0.08, 0.56))
        for a, b in ((0.30, 0.56), (0.40, 0.30), (0.54, 0.80), (0.64, 0.46), (0.72, 0.56), (0.92, 0.56)):
            wave.lineTo(pt(a, b))
        p.drawPath(wave)
    elif kind == "base":                         # 클립보드 + 목록 (기준점 측정 기록, 11-22 사용자 그림)
        p.drawRoundedRect(QRectF(s * 0.20, s * 0.16, s * 0.60, s * 0.74), s * 0.08, s * 0.08)
        p.setBrush(QColor(bg or theme.CARD))     # 집게: 판 위에 겹쳐 그림 (뒤 선을 가림, 바탕색으로 채움)
        p.drawRoundedRect(QRectF(s * 0.36, s * 0.08, s * 0.28, s * 0.16), s * 0.05, s * 0.05)
        p.setBrush(Qt.NoBrush)
        for yy in (0.43, 0.58, 0.73):
            p.drawPoint(pt(0.34, yy))
            p.drawLine(pt(0.45, yy), pt(0.67, yy))
    elif kind == "scan":                         # 돋보기 (11-22 사용자: 탐색 = 돋보기)
        p.drawEllipse(QRectF(s * 0.14, s * 0.14, s * 0.54, s * 0.54))
        p.drawLine(pt(0.61, 0.61), pt(0.88, 0.88))
    elif kind == "gear":                         # 톱니 8개 + 가운데 구멍
        import math
        c, r_out, r_in, n = s * 0.5, s * 0.42, s * 0.31, 8
        path = QPainterPath()
        for i in range(n * 4):
            ang = (i / (n * 4)) * 2 * math.pi - math.pi / 2
            r = r_out if i % 4 in (1, 2) else r_in
            q = QPointF(c + r * math.cos(ang), c + r * math.sin(ang))
            path.moveTo(q) if i == 0 else path.lineTo(q)
        path.closeSubpath()
        p.drawPath(path)
        p.drawEllipse(QPointF(c, c), s * 0.13, s * 0.13)
    p.restore()


class GlyphArt(QWidget):
    """빈 화면 가운데 그림: 옅은 회색 원 안에 바 아이콘 (진단 대기 = 파형, 새 기준점 측정 = 클립보드). 그림 파일 없이."""

    def __init__(self, kind="diag", size=150):
        super().__init__()
        self.kind = kind
        self.setFixedSize(size, size)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        s = self.width()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.GREY_SOFT))
        p.drawEllipse(QRectF(0, 0, s, s))
        p.setBrush(QColor(theme.SELECT_SOFT))
        p.drawEllipse(QPointF(s / 2, s / 2), s * 0.32, s * 0.32)
        g = s * 0.44
        paint_glyph(p, self.kind, (s - g) / 2, (s - g) / 2, g, theme.ACCENT, theme.SELECT_SOFT)
        p.end()


class NavButton(QAbstractButton):
    """왼쪽 바 한 칸: 아이콘 + 아래 글자 (글자 없으면 아이콘만, 설정 칸)."""

    def __init__(self, kind, text="", checkable=True):
        super().__init__()
        self.kind, self.caption = kind, text
        self.running = False
        self.setCheckable(checkable)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(60, 58 if text else 46)
        self.setToolTip(text or "")
        self._hover = False

    def sizeHint(self):
        return QSize(self.width(), self.height())

    def set_running(self, on):
        if self.running != on:
            self.running = on
            self.update()

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        on = self.isChecked()
        rail = self.parent() if isinstance(self.parent(), NavRail) else None
        if rail is not None:
            # 고른 칸 표시(바탕·남색 아이콘·글자)는 바가 정한 칸 기준. 버튼의 '고름' 상태로 정하지 않음: 마우스로 누르면
            # Qt 가 클릭 신호 전에 버튼을 바로 다시 그려서, 그 기준이면 새 칸이 먼저 칠해지고 출발 칸을 잃었음 (11-25)
            # 바탕이 이 칸에 걸친 만큼 아이콘·글자도 회색 → 남색 (전환 중에는 서서히)
            k = rail.presence(self)
            bg = _mix(theme.CARD, theme.SELECT_SOFT, k)            # 아이콘 안 칠함은 지금 그 자리 바탕색으로
            if k == 0 and self._hover and not rail.sliding():
                bg = theme.GREY_SOFT
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(bg))
                p.drawRoundedRect(QRectF(self.rect()), 8, 8)
        else:
            k = 1.0 if on else 0.0
            bg = theme.SELECT_SOFT if on else theme.GREY_SOFT if self._hover else None
            if bg:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(bg))
                p.drawRoundedRect(QRectF(self.rect()), 8, 8)
        fg = _mix(theme.MUTED, theme.ACCENT, k)
        on = k >= 0.5                            # 굵은 글씨도 바탕이 반 넘게 걸쳤을 때
        s = 22
        x = (self.width() - s) / 2
        y = 8 if self.caption else (self.height() - s) / 2
        paint_glyph(p, self.kind, x, y, s, fg, bg)
        if self.running:                         # 진행 중인 측정 표시 (파란 점)
            p.setPen(QPen(QColor(bg or theme.CARD), 2))
            p.setBrush(QColor(theme.BLUE))
            p.drawEllipse(QPointF(x + s + 1, y + 2), 4.5, 4.5)
        if self.caption:
            f = QFont(self.font())
            f.setPixelSize(12)
            f.setBold(on)
            p.setFont(f)
            p.setPen(QColor(fg))
            p.drawText(QRectF(0, y + s + 4, self.width(), 18), Qt.AlignHCenter | Qt.AlignTop, self.caption)
        p.end()


def _mix(a, b, k):
    """색 a → b 를 k(0~1) 만큼 섞은 색 이름."""
    ca, cb = QColor(a), QColor(b)
    k = max(0.0, min(1.0, k))
    return QColor(round(ca.red() + (cb.red() - ca.red()) * k), round(ca.green() + (cb.green() - ca.green()) * k),
                  round(ca.blue() + (cb.blue() - ca.blue()) * k)).name()


class NavRail(QFrame):
    selected = Signal(str)          # 'home' / 'diag' / 'base' (사용자가 누를 때만)
    settingsClicked = Signal()

    def __init__(self, scan=False):
        super().__init__()
        self.setObjectName("navrail")
        self.setFixedWidth(RAIL_W)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 14, 8, 14)
        lay.setSpacing(6)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.btns = {}
        items = list(ITEMS)
        if scan:
            items.insert(2, SCAN_ITEM)
        for key, text in items:
            b = NavButton(key, text)
            b.clicked.connect(lambda _=False, k=key: self.selected.emit(k))
            self.group.addButton(b)
            self.btns[key] = b
            lay.addWidget(b, 0, Qt.AlignHCenter)
        lay.addStretch(1)
        sep = QFrame()
        sep.setFixedSize(44, 1)
        sep.setStyleSheet(f"background: {theme.BORDER}; border: none;")
        lay.addWidget(sep, 0, Qt.AlignHCenter)
        lay.addSpacing(6)
        self.settings = NavButton("gear")          # 11-22: 설정 화면이 생겨서 고른 칸 표시도 (예전엔 '준비 중' 알림만)
        self.settings.setToolTip("설정")
        self.settings.clicked.connect(self.settingsClicked)
        self.group.addButton(self.settings)
        lay.addWidget(self.settings, 0, Qt.AlignHCenter)
        self._key = None                         # 바가 표시하는 고른 칸 (버튼의 '고름' 상태와 따로, set_current 로만 바뀜)
        self._follow = None                      # 화면 전환을 따라 움직이는 중: (시작 자리, 끝 자리, 진행 0~1)

    def current(self):
        return next((k for k, b in self.btns.items() if b.isChecked()), None)

    def _checked_button(self):
        return next((b for b in (*self.btns.values(), self.settings) if b.isChecked()), None)

    def _button(self, key):
        return self.settings if key == "settings" else self.btns.get(key)

    def pill_rect(self):
        """지금 그리는 고른 칸 바탕 (화면 전환을 따라 움직이는 중이면 그 위치, 아니면 바가 표시하는 칸)."""
        if self._follow is not None:
            a, b, t = self._follow
            return QRectF(a.x() + (b.x() - a.x()) * t, a.y() + (b.y() - a.y()) * t,
                          a.width() + (b.width() - a.width()) * t, a.height() + (b.height() - a.height()) * t)
        b = self._button(self._key) if self._key else self._checked_button()
        return QRectF(b.geometry()) if b else None

    def sliding(self):
        return self._follow is not None

    def set_current(self, key, follow=False):
        """화면이 바뀔 때 고른 칸 표시만 (selected 신호는 안 냄).
        follow=True: 이전 칸에서 새 칸으로 가는 길을 잡아 두고, 위치는 화면 전환이 follow_to(t) 로 정한다
        (11-25 사용자: 하이라이트가 오른쪽 화면 움직임과 딱 같이. 따로 타이머를 돌리면 미세하게 어긋남). 길이 생기면 True."""
        old = self.pill_rect() if self._key or self._follow is not None else None   # 출발 = 바가 표시하던 자리
        self._follow = None
        if key in self.btns:
            self.btns[key].setChecked(True)
        elif key == "settings":
            self.settings.setChecked(True)
        if self._button(key) is not None:
            self._key = key
        new = self.pill_rect()
        if follow and old is not None and new is not None and old != new and self.isVisible():
            self._follow = (QRectF(old), QRectF(new), 0.0)
        self._repaint_buttons()
        self.update()
        return self._follow is not None

    def peek(self, key):
        """(휠로 끄는 중) 칸은 바꾸지 않고, 지금 칸에서 key 칸으로 가는 길만 잡아 둠 → follow_to(t) 로 따라감.
        놓아서 제자리로 돌아오면 end_follow() 로 원래 칸, 넘어가면 set_current(key)."""
        old, b = self.pill_rect(), self._button(key)
        if old is not None and b is not None:
            self._follow = (QRectF(old), QRectF(b.geometry()), 0.0)
            self._repaint_buttons()
            self.update()

    def follow_to(self, t):
        if self._follow is not None:
            a, b, _ = self._follow
            self._follow = (a, b, t)
            self.update()
            self._repaint_buttons()              # 칸마다 아이콘·글자색이 바탕 위치를 따라 바뀜

    def presence(self, btn):
        """고른 칸 바탕이 이 버튼에 걸친 정도 (0~1, 세로로 겹친 비율)."""
        r, g = self.pill_rect(), QRectF(btn.geometry())
        if r is None or g.height() <= 0:
            return 0.0
        return max(0.0, min(r.bottom(), g.bottom()) - max(r.top(), g.top())) / g.height()

    def end_follow(self):
        if self._follow is not None:
            self._follow = None
            self._repaint_buttons()
            self.update()

    def _repaint_buttons(self):
        for b in (*self.btns.values(), self.settings):
            b.update()

    def paintEvent(self, e):
        super().paintEvent(e)
        r = self.pill_rect()
        if r is not None:
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.SELECT_SOFT))
            p.drawRoundedRect(r, 8, 8)
            p.end()

    def set_running(self, key):
        """진행 중인 측정이 있는 칸에 점 (None = 없음)."""
        for k, b in self.btns.items():
            b.set_running(k == key)
