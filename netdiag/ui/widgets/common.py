"""공통 위젯: 카드, 상단 헤더, 배지, 버튼, 잠깐 뜨는 알림."""
from PySide6.QtCore import QPointF, QPropertyAnimation, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractButton, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QPushButton,
                               QToolTip,
                               QVBoxLayout, QWidget)

from netdiag.ui import theme


def label(text="", name=None, wrap=False, rich=False):
    lb = QLabel(text)
    if name:
        lb.setObjectName(name)
    lb.setWordWrap(wrap)
    lb.setTextFormat(Qt.RichText if rich else Qt.PlainText)
    return lb


def button(text, kind="primary"):
    b = QPushButton(text)
    b.setObjectName(kind)
    b.setCursor(Qt.PointingHandCursor)
    return b


REFRESH_CENTER = (0.5, 0.54)                     # ↻ 원의 중심 (아이콘 크기 비율). 도는 축도 여기


def _refresh_glyph(p, s, color, angle):
    """↻ 를 원 중심 기준 angle 도 돌려 그린다 (0 = 원래 모양). 그림 한가운데(0.5)가 아니라 원 중심(0.54)을 축으로 돌려야
    원이 제자리에서 돈다 (11-25: 한가운데를 축으로 돌렸더니 원이 흔들려 보였음)."""
    r = s * 0.30
    cx, cy = s * REFRESH_CENTER[0], s * REFRESH_CENTER[1]
    p.save()
    p.translate(cx, cy)
    p.rotate(angle)
    p.drawArc(QRectF(-r, -r, 2 * r, 2 * r), 30 * 16, -300 * 16)   # 1시 반 → 시계 방향 → 12시
    head = QPainterPath(QPointF(s * 0.17, -r))
    head.lineTo(QPointF(-s * 0.03, -r - s * 0.13))
    head.lineTo(QPointF(-s * 0.03, -r + s * 0.13))
    head.closeSubpath()
    p.setBrush(QColor(color))
    p.setPen(Qt.NoPen)
    p.drawPath(head)
    p.restore()


def spun_icon(kind, color, size, angle):
    """돌아가는 ↻ (새로고침 중, 2026-11-25). 비트맵을 돌리지 않고 선을 원 중심 기준으로 돌려 다시 그린다 (작은 크기에서 번짐·떨림 없음).
    버튼이 꺼져(setEnabled False) 있어도 흐려지지 않게 Disabled 모양도 같은 그림. kind 는 지금 'refresh' 만."""
    from PySide6.QtGui import QIcon, QPixmap
    icon = QIcon()
    for scale in (1, 2):
        s = size * scale
        pm = QPixmap(s, s)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(color), 1.6 * scale, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        _refresh_glyph(p, s, color, angle)
        p.end()
        pm.setDevicePixelRatio(scale)
        icon.addPixmap(pm, QIcon.Normal)
        icon.addPixmap(pm, QIcon.Disabled)
    return icon


def line_icon(kind, color, size=16):
    """버튼·입력칸 안의 작은 아이콘 (글꼴 기호 대신 직접 그림): play(채운 ▶) / plus(+) / search(돋보기) /
    down·up(꺾쇠 ˅ ˄, 접기·펼치기)."""
    from PySide6.QtGui import QIcon, QPixmap
    icon = QIcon()
    for scale in (1, 2):                         # 고해상도 화면용 2배
        s = size * scale
        pm = QPixmap(s, s)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(color), 1.6 * scale, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        if kind == "play":                       # 채운 세모 ▶ (11-22)
            path = QPainterPath(QPointF(s * 0.26, s * 0.16))
            path.lineTo(QPointF(s * 0.84, s * 0.50))
            path.lineTo(QPointF(s * 0.26, s * 0.84))
            path.closeSubpath()
            p.setBrush(QColor(color))
            p.drawPath(path)
        elif kind == "plus":
            p.drawLine(QPointF(s * 0.5, s * 0.18), QPointF(s * 0.5, s * 0.82))
            p.drawLine(QPointF(s * 0.18, s * 0.5), QPointF(s * 0.82, s * 0.5))
        elif kind == "refresh":                  # 새로고침 ↻ (11-22 탐색 화면): 오른쪽 위가 트인 원호 + 12시 끝에서 오른쪽(시계 방향) 화살촉
            _refresh_glyph(p, s, color, 0)
        elif kind in ("down", "up"):             # 꺾쇠 (11-22: 측정 지표 펼치기/접기)
            y0, y1 = (0.36, 0.64) if kind == "down" else (0.64, 0.36)
            path = QPainterPath(QPointF(s * 0.22, s * y0))
            path.lineTo(QPointF(s * 0.5, s * y1))
            path.lineTo(QPointF(s * 0.78, s * y0))
            p.drawPath(path)
        elif kind == "search":
            p.drawEllipse(QRectF(s * 0.14, s * 0.14, s * 0.52, s * 0.52))
            p.drawLine(QPointF(s * 0.58, s * 0.58), QPointF(s * 0.86, s * 0.86))
        p.end()
        pm.setDevicePixelRatio(scale)
        icon.addPixmap(pm)
    return icon


def hline():
    """패널 사이 얇은 가로 구분선."""
    f = QFrame()
    f.setFixedHeight(1)
    f.setStyleSheet(f"background: {theme.BORDER}; border: none;")
    return f


def vline():
    """패널 사이 얇은 세로 구분선."""
    f = QFrame()
    f.setFixedWidth(1)
    f.setStyleSheet(f"background: {theme.BORDER}; border: none;")
    return f


def scroll_page(max_width=None):
    """배경색 페이지 + 세로 스크롤. -> (스크롤 영역, 내용 레이아웃)"""
    from PySide6.QtWidgets import QScrollArea
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.NoFrame)
    inner = QWidget()
    inner.setObjectName("page")
    outer = QHBoxLayout(inner)
    outer.setContentsMargins(22, 18, 22, 22)
    col_w = QWidget()
    col_w.setObjectName("page")
    if max_width:
        col_w.setMaximumWidth(max_width)
    col = QVBoxLayout(col_w)
    col.setContentsMargins(0, 0, 0, 0)
    col.setSpacing(14)
    outer.addStretch(0 if not max_width else 1)
    outer.addWidget(col_w, 1)
    outer.addStretch(0 if not max_width else 1)
    area.setWidget(inner)
    return area, col


class Card(QFrame):
    def __init__(self, strong=False, margins=(22, 18, 22, 18), spacing=10):
        super().__init__()
        self.setObjectName("cardStrong" if strong else "card")
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(*margins)
        self.lay.setSpacing(spacing)


def draw_wifi(p, cx, cy, width, color, pen_w):
    """Wi-Fi 부채꼴: 호 3개(90도) + 점. (cx, cy) = 가운데, width = 가장 큰 호의 가로 폭.
    그림 전체(큰 호 위 끝 ~ 점 아래 끝)가 (cx, cy) 에 위아래로도 가운데가 되게 놓는다."""
    r1 = width / 2 / 0.7071                  # 45~135도 호의 가로 폭이 width 가 되는 반지름
    dot_r = pen_w * 0.85
    # 점↔작은 호의 빈틈을 호↔호의 빈틈과 같게: r3 - 선폭/2 - 점 반지름 = (r1 - r3)/2 - 선폭
    r3 = (r1 + 0.7 * pen_w) / 3
    r2 = (r1 + r3) / 2
    top, bottom = r1 + pen_w / 2, dot_r        # 점 중심에서 위로 / 아래로
    oy = cy + (top - bottom) / 2               # 점 중심 위치
    p.save()
    p.setPen(QPen(color, pen_w, Qt.SolidLine, Qt.RoundCap))
    p.setBrush(Qt.NoBrush)
    for r in (r1, r2, r3):
        p.drawArc(QRectF(cx - r, oy - r, 2 * r, 2 * r), 45 * 16, 90 * 16)
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    p.drawEllipse(QPointF(cx, oy), dot_r, dot_r)
    p.restore()


# 앱 아이콘 그림 (11-22, 사용자가 준 두 번째 그림을 직접 그림으로 옮김. 첫 그림(11-21)의 점선은 없앰). 좌표는 한 변 1 기준.
# 위: 평소 선에서 튀었다 돌아오는 파형 / 아래: 기준선 = '평소와 비교'
ICON_PULSE = ((0.094, 0.497), (0.500, 0.497), (0.545, 0.377), (0.588, 0.518), (0.646, 0.255),
              (0.697, 0.630), (0.750, 0.415), (0.797, 0.583), (0.837, 0.497), (0.906, 0.497))
ICON_BASE_Y = 0.736


def paint_app_icon(p, s):
    """앱 아이콘: 남색 둥근 사각형 안에 흰 파형 + 기준선. 화면 왼쪽 위와 창·작업 표시줄 아이콘이 같은 그림.
    작은 크기(24px 미만)는 선을 굵게 (16px 에서도 알아보게)."""
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(theme.ACCENT))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(QRectF(0, 0, s, s), s * 0.14, s * 0.14)
    white = QColor(theme.ON_ACCENT)
    w = max(1.6, s * (0.06 if s < 24 else 0.034))
    pen = QPen(white, w, Qt.SolidLine, Qt.FlatCap, Qt.MiterJoin)
    pen.setMiterLimit(8)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    path = QPainterPath(QPointF(ICON_PULSE[0][0] * s, ICON_PULSE[0][1] * s))
    for x, y in ICON_PULSE[1:]:
        path.lineTo(QPointF(x * s, y * s))
    p.drawPath(path)
    p.drawLine(QPointF(0.094 * s, ICON_BASE_Y * s), QPointF(0.906 * s, ICON_BASE_Y * s))


def app_icon(sizes=(16, 24, 32, 48, 64, 128, 256)):
    """창 제목 표시줄·작업 표시줄용 QIcon (크기별로 그려서 작은 크기도 선명하게)."""
    from PySide6.QtGui import QIcon, QPixmap
    icon = QIcon()
    for s in sizes:
        pm = QPixmap(s, s)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        paint_app_icon(p, s)
        p.end()
        icon.addPixmap(pm)
    return icon


class AppIcon(QWidget):
    """화면 왼쪽 위 앱 아이콘 (남색 둥근 사각형 + 파형·기준선)."""

    def __init__(self, size=40):
        super().__init__()
        self.setFixedSize(size, size)

    def paintEvent(self, _):
        p = QPainter(self)
        paint_app_icon(p, self.width())


class WifiIcon(QWidget):
    """파란 Wi-Fi 부채꼴 (이모지는 글꼴에 따라 안 나와서 직접 그림)."""

    def __init__(self, size=22, color=None):
        super().__init__()
        self.setFixedSize(size, size)
        self.color = QColor(color or theme.BLUE)

    def retheme(self, old, new):
        self.color = QColor(theme.recolor(self.color.name().upper(), old, new))
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        s = self.width()
        draw_wifi(p, s / 2, s / 2, s * 0.92, self.color, max(2.0, s / 11))


class StatusIcon(QWidget):
    """동그라미 체크(ok) / 삼각형 느낌표(warn) / 동그라미 i(info)."""

    def __init__(self, kind="ok", size=22, color=None, filled=False):
        super().__init__()
        self.setFixedSize(size, size)
        self.kind = kind
        self.filled = filled                     # True: 채운 동그라미 + 흰 체크 (시작 화면 일치 안내)
        self.color = QColor(color or (theme.ORANGE if kind == "warn" else theme.BLUE if kind == "ok" else theme.MUTED))

    def retheme(self, old, new):
        """테마를 바꿨을 때 (retheme.py): 들고 있는 색을 같은 이름의 새 색으로."""
        self.color = QColor(theme.recolor(self.color.name().upper(), old, new))
        self.update()

    def set_kind(self, kind, color=None, filled=None):
        self.kind = kind
        if filled is not None:
            self.filled = filled
        self.color = QColor(color or (theme.ORANGE if kind == "warn" else theme.BLUE if kind == "ok" else theme.MUTED))
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        s = self.width()
        c = s / 2
        w = max(1.6, s / 12)
        p.setPen(QPen(self.color, w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        if self.kind == "warn":
            path = QPainterPath()
            path.moveTo(s * 0.5, s * 0.1)
            path.lineTo(s * 0.92, s * 0.88)
            path.lineTo(s * 0.08, s * 0.88)
            path.closeSubpath()
            p.drawPath(path)
            p.drawLine(QPointF(c, s * 0.38), QPointF(c, s * 0.62))
            self._dot(p, c, s * 0.76, w)
            return
        # 좌표는 실수로 (정수로 자르면 작은 크기에서 동그라미 중심과 안쪽 그림이 1px 어긋남)
        m = w / 2 + 0.5
        if self.filled and self.kind == "ok":
            p.setPen(Qt.NoPen)
            p.setBrush(self.color)
            p.drawEllipse(QRectF(0.5, 0.5, s - 1, s - 1))
            p.setPen(QPen(QColor("#FFFFFF"), max(2.0, s / 9), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
        else:
            p.drawEllipse(QRectF(m, m, s - 2 * m, s - 2 * m))
        if self.kind == "ok":
            path = QPainterPath()
            path.moveTo(s * 0.3, s * 0.52)
            path.lineTo(s * 0.45, s * 0.66)
            path.lineTo(s * 0.71, s * 0.38)
            p.drawPath(path)
        else:                                    # i: 점(위) + 세로선, 위아래로도 가운데
            p.drawLine(QPointF(c, s * 0.49), QPointF(c, s * 0.71))   # 점과 선 사이를 띄워 작은 크기에서도 i 로 보이게
            self._dot(p, c, s * 0.29, w)

    def _dot(self, p, x, y, w):
        p.save()
        p.setPen(Qt.NoPen)
        p.setBrush(self.color)
        r = w * 0.62
        p.drawEllipse(QPointF(x, y), r, r)
        p.restore()


class InfoIcon(StatusIcon):
    """제목 옆 ⓘ: 마우스를 올리면 설명 툴팁, 눌러도 같은 설명 (터치스크린은 '올리기'가 없어서)."""

    def __init__(self, text, size=16, how=None):
        super().__init__("info", size, theme.FAINT)
        self.text, self.how, self.detail = text, how, None
        self.setToolTip(self.tooltip_html())
        self.setCursor(Qt.PointingHandCursor)

    def set_detail(self, detail):
        """설명 아래 덧붙일 자세한 내용 (예: '지금: 최근 1분 동안 60개 중 0개 손실'). 바뀔 때만 다시 만듦."""
        if detail != self.detail:
            self.detail = detail
            self.setToolTip(self.tooltip_html())

    def set_how(self, how):
        """'재는 방법' 줄 바꾸기 (예: 외부 ping 대상이 1.1.1.1 로 바뀜)."""
        self.how = how
        self.setToolTip(self.tooltip_html())

    def tooltip_html(self):
        # 서식 있는 글(<p>)이어야 Qt 가 긴 설명을 줄바꿈해서 보여 준다
        html = f"<p style='margin: 2px; line-height: 140%'>{self.text}</p>"
        if self.detail:
            html += f"<p style='margin: 6px 2px 2px 2px; font-weight: 700'>{self.detail}</p>"
        if self.how:
            html += (f"<hr style='border: none; height: 1px; background: {theme.LINE}'/>"
                     f"<p style='margin: 2px; color: {theme.MUTED}; font-size: 12px'>재는 방법: {self.how}</p>")
        return html

    def enterEvent(self, e):
        self.set_kind("info", theme.MUTED)
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.set_kind("info", theme.FAINT)
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        QToolTip.showText(e.globalPosition().toPoint(), self.tooltip_html(), self)


class StarButton(QAbstractButton):
    """즐겨찾기 별 (직접 그림: ★ 글자는 글꼴에 따라 네모로 나옴). 켜짐 = 채운 남색(상징색, 11-21), 꺼짐 = 흐린 테두리.
    노랑 대신 파랑 계열: 이 화면에서 노랑·주황은 '문제'라서."""

    def __init__(self, size=22):
        super().__init__()
        self.setCheckable(True)
        self.setFixedSize(size + 8, size + 8)
        self.setCursor(Qt.PointingHandCursor)
        self.toggled.connect(self._tip)
        self._tip(False)
        self._hover = False

    def _tip(self, on):
        self.setToolTip("즐겨찾기 해제" if on else "즐겨찾기")

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, _):
        import math
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        cx, cy = w / 2, h / 2 + h * 0.03          # 별은 무게가 위에 있어서 살짝 아래로
        ro, ri = min(w, h) / 2 - 4, (min(w, h) / 2 - 4) * 0.45
        path = QPainterPath()
        for i in range(10):
            r = ro if i % 2 == 0 else ri
            a = -math.pi / 2 + i * math.pi / 5
            pt = QPointF(cx + r * math.cos(a), cy + r * math.sin(a))
            path.moveTo(pt) if i == 0 else path.lineTo(pt)
        path.closeSubpath()
        if self.isChecked():
            p.setPen(QPen(QColor(theme.ACCENT), 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(QColor(theme.ACCENT))
        else:
            p.setPen(QPen(QColor(theme.MUTED if self._hover else theme.FAINT), 1.4, Qt.SolidLine, Qt.RoundCap,
                          Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
        p.drawPath(path)


class CaptionButton(QAbstractButton):
    """머리글 오른쪽 위 창 버튼 (최소화·최대화/이전 크기·닫기). 직접 그림, Windows 기본 버튼 크기(46x32).
    닫기에 마우스를 올리면 Windows 와 같은 빨강 (판정 색이 아니라 운영체제 관례라 예외)."""

    W, H = 46, 32

    def __init__(self, kind):
        super().__init__()
        self.kind = kind
        self.setFixedSize(self.W, self.H)
        self.setToolTip({"min": "최소화", "max": "최대화", "close": "닫기"}[kind])
        self.setFocusPolicy(Qt.NoFocus)
        self._hover = False
        self.clicked.connect(self._act)

    def _act(self):
        w = self.window()
        if self.kind == "min":
            w.showMinimized()
        elif self.kind == "max":
            w.showNormal() if w.isMaximized() else w.showMaximized()
        else:
            w.close()

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        close_hot = self.kind == "close" and (self._hover or self.isDown())
        if self._hover or self.isDown():
            p.fillRect(self.rect(), QColor("#C42B1C" if self.kind == "close" else theme.GREY_SOFT))
        p.setRenderHint(QPainter.Antialiasing, self.kind == "close")
        p.setPen(QPen(QColor("#FFFFFF" if close_hot else theme.TEXT), 1.0))
        p.setBrush(Qt.NoBrush)
        cx, cy, r = self.W / 2, self.H / 2, 5.0
        if self.kind == "min":
            p.drawLine(QPointF(cx - r, cy + 0.5), QPointF(cx + r, cy + 0.5))
        elif self.kind == "max":
            if self.window().isMaximized():          # 이전 크기로: 겹친 네모 두 개
                p.drawRect(QRectF(cx - r + 0.5, cy - r + 2.5, 2 * r - 2, 2 * r - 2))
                p.drawLine(QPointF(cx - r + 2.5, cy - r + 0.5), QPointF(cx + r + 0.5, cy - r + 0.5))
                p.drawLine(QPointF(cx + r + 0.5, cy - r + 0.5), QPointF(cx + r + 0.5, cy + r - 2.5))
            else:
                p.drawRect(QRectF(cx - r + 0.5, cy - r + 0.5, 2 * r, 2 * r))
        else:
            p.drawLine(QPointF(cx - r, cy - r), QPointF(cx + r, cy + r))
            p.drawLine(QPointF(cx + r, cy - r), QPointF(cx - r, cy + r))


class Header(QFrame):
    """상단 띠: 앱 아이콘 + 제목 + 부제목, 오른쪽에 원하는 위젯.
    11-21: 둥근 카드 대신 창 가로 끝까지 붙은 흰 띠 + 아래쪽 남색 줄 (처음엔 위쪽이었음).
    Windows 에서는 제목 표시줄을 없애고 이 띠가 그 자리 (오른쪽 위 창 버튼, 끌어서 옮기기는 winframe·MainWindow).
    화면마다 스크롤 영역 위에 고정 (내려도 안 움직임)."""

    def __init__(self, subtitle=""):
        super().__init__()
        self.setObjectName("appbar")
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.lay = QVBoxLayout()
        self.lay.setContentsMargins(22, 20, 16, 10)     # 11-22: 위 여백 10 → 20 (창 버튼 줄과 붙어 보여서)
        outer.addLayout(self.lay, 1)
        self.caption = QWidget()                 # 창 버튼 (제목 표시줄을 앱이 그릴 때만 보임, MainWindow 가 켬)
        cap = QHBoxLayout(self.caption)
        cap.setContentsMargins(0, 0, 0, 0)
        cap.setSpacing(0)
        self.caption_btns = [CaptionButton(k) for k in ("min", "max", "close")]
        for b in self.caption_btns:
            cap.addWidget(b)
        self.caption.hide()
        outer.addWidget(self.caption, 0, Qt.AlignTop)
        row = QHBoxLayout()
        row.setSpacing(14)
        row.addWidget(AppIcon(40))
        col = QVBoxLayout()
        col.setSpacing(2)
        t = label("기준 비교 네트워크 진단", "h3")
        t.setStyleSheet("font-size: 16px; font-weight: 800;")
        col.addWidget(t)
        self.subtitle = label(subtitle, "muted")
        col.addWidget(self.subtitle)
        row.addLayout(col)
        row.addStretch(1)
        self.right = QHBoxLayout()
        self.right.setSpacing(12)
        row.addLayout(self.right)
        self.lay.addLayout(row)

    def add_right(self, w):
        self.right.addWidget(w)
        return w


class Badge(QLabel):
    def __init__(self, text="", level="unknown"):
        super().__init__(text)
        self.set(level, text)

    def set(self, level, text):
        fg, bg = theme.BADGE.get(level, theme.BADGE["unknown"])
        self.setText(text or "")
        if bg:                                   # 나쁨·많음: 작은 각진 색 배지
            self.setStyleSheet(f"color: {fg}; background: {bg}; border-radius: 4px; padding: 3px 8px; "
                               f"font-size: 13px; font-weight: 700;")
        else:                                    # 정상·모름: 바탕 없는 흐린 글씨 (11-21)
            self.setStyleSheet(f"color: {fg}; background: transparent; padding: 3px 0; font-size: 13px; font-weight: 600;")
        self.setVisible(bool(text))


class Toast(QLabel):
    """창 위쪽 가운데에 잠깐 뜨는 알림 (error / network_change / clock_jump, 버튼 확인)."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("toast")
        self.setAlignment(Qt.AlignCenter)
        self.setWordWrap(True)
        self.hide()
        self._eff = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._eff)
        self._anim = QPropertyAnimation(self._eff, b"opacity", self)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._fade)

    def show_text(self, text, kind="info", ms=3500):
        if not text:
            return
        self.setObjectName("toastWarn" if kind == "warn" else "toast")
        self.setStyle(self.style())
        self.setText(text)
        w = min(640, self.parent().width() - 40)
        self.setFixedWidth(w)
        self.adjustSize()
        self.move((self.parent().width() - w) // 2, 92)
        self._anim.stop()
        self._eff.setOpacity(1.0)
        self.show()
        self.raise_()
        self._timer.start(ms)

    def _fade(self):
        self._anim.setDuration(400)
        self._anim.setStartValue(1.0)
        self._anim.setEndValue(0.0)
        self._anim.finished.connect(self.hide)
        self._anim.start()


class ToggleSwitch(QAbstractButton):
    """켜기/끄기 스위치 (설정 화면, 11-22). 직접 그림: 켜짐 = 남색 바탕 + 오른쪽 동그라미, 꺼짐 = 회색 + 왼쪽."""

    def __init__(self, checked=False):
        super().__init__()
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(42, 24)

    def sizeHint(self):
        return QSize(42, 24)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        on, en = self.isChecked(), self.isEnabled()
        track = theme.ACCENT if on else theme.LINE
        if not en:
            track = theme.DISABLED
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(track))
        r = QRectF(0, 0, self.width(), self.height())
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        d = r.height() - 6
        x = r.width() - d - 3 if on else 3
        p.setBrush(QColor(theme.ON_ACCENT if en else theme.CARD))
        p.drawEllipse(QRectF(x, 3, d, d))
        p.end()


class ComboWheelPass:
    """드롭다운 위에서 굴린 휠로 선택이 바뀌지 않게 하고, 그 휠은 화면 스크롤로 넘김 (2026-11-25 사용자: 화면을 휠로 넘기는 기능과
    겹쳐서, 스크롤하다 커서가 드롭다운 위를 지나면 비교 기준 등이 바뀌었음). 펼친 목록 안의 휠은 그대로 목록 스크롤.
    가장 가까운 스크롤 영역이 받고, 그 영역이 끝이라 못 움직이면 창(메인 창 wheelEvent: 끝에서 다음 칸 끌기)으로."""

    def __init__(self):
        from PySide6.QtCore import QObject

        class _Filter(QObject):
            def eventFilter(self_, obj, ev):
                from PySide6.QtCore import QEvent
                if ev.type() != QEvent.Wheel:
                    return False
                try:
                    ComboWheelPass.forward(obj, ev)
                except Exception:
                    pass
                return True                      # 드롭다운 자신은 휠을 안 씀 (선택이 안 바뀜)

        self.filter = _Filter()

    def attach(self, root):
        """root 아래 모든 드롭다운에 건다 (이미 걸린 것은 Qt 가 한 번만 부름)."""
        from PySide6.QtWidgets import QComboBox
        for c in root.findChildren(QComboBox):
            c.installEventFilter(self.filter)

    @staticmethod
    def forward(combo, ev):
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QWheelEvent
        from PySide6.QtWidgets import QAbstractScrollArea, QApplication
        gpos = ev.globalPosition()

        def send(target):
            local = QPointF(target.mapFromGlobal(gpos.toPoint()))
            fwd = QWheelEvent(local, gpos, ev.pixelDelta(), ev.angleDelta(), ev.buttons(), ev.modifiers(),
                              ev.phase(), ev.inverted())
            fwd.setAccepted(False)
            QApplication.sendEvent(target, fwd)
            return fwd.isAccepted()

        w = combo.parentWidget()
        while w is not None and not isinstance(w, QAbstractScrollArea):
            w = w.parentWidget()
        if w is not None and send(w.viewport()):
            return
        send(combo.window())
