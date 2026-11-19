"""공통 위젯: 카드, 상단 헤더, 배지, 버튼, 잠깐 뜨는 알림."""
from PySide6.QtCore import QPointF, QPropertyAnimation, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen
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


class FoldButton(QPushButton):
    """그래프 접기/펴기 (˄ / ˅ 그림). 글꼴에 없는 기호를 피하려고 그림 파일을 쓴다."""

    def __init__(self):
        super().__init__()
        self.setObjectName("fold")
        self.setCursor(Qt.PointingHandCursor)
        self.set_open(True)

    def set_open(self, is_open):
        self.setIcon(QIcon(theme.ARROW_UP if is_open else theme.ARROW_DOWN))
        self.setToolTip("그래프 접기" if is_open else "그래프 펴기")


def scroll_page(max_width=None):
    """배경색 페이지 + 세로 스크롤. -> (스크롤 영역, 내용 레이아웃)"""
    from PySide6.QtWidgets import QScrollArea
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.NoFrame)
    inner = QWidget()
    inner.setObjectName("page")
    outer = QHBoxLayout(inner)
    outer.setContentsMargins(28, 24, 28, 28)
    col_w = QWidget()
    col_w.setObjectName("page")
    if max_width:
        col_w.setMaximumWidth(max_width)
    col = QVBoxLayout(col_w)
    col.setContentsMargins(0, 0, 0, 0)
    col.setSpacing(18)
    outer.addStretch(0 if not max_width else 1)
    outer.addWidget(col_w, 1)
    outer.addStretch(0 if not max_width else 1)
    area.setWidget(inner)
    return area, col


class Card(QFrame):
    def __init__(self, strong=False, margins=(28, 24, 28, 24), spacing=12):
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


def paint_app_icon(p, s):
    """앱 아이콘: 강조 색 둥근 사각형 안에 흰 Wi-Fi 부채꼴. 화면 왼쪽 위와 창·작업 표시줄 아이콘이 같은 그림."""
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(theme.ACCENT))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(QRectF(0, 0, s, s), s * 0.22, s * 0.22)
    draw_wifi(p, s / 2, s / 2, s * 0.64, QColor(theme.ON_ACCENT), max(2.0, s / 12))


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
    """화면 왼쪽 위 앱 아이콘 (강조 색 둥근 사각형 + Wi-Fi)."""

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

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        s = self.width()
        draw_wifi(p, s / 2, s / 2, s * 0.92, self.color, max(2.0, s / 11))


class StatusIcon(QWidget):
    """동그라미 체크(ok) / 삼각형 느낌표(warn) / 동그라미 i(info)."""

    def __init__(self, kind="ok", size=22, color=None):
        super().__init__()
        self.setFixedSize(size, size)
        self.kind = kind
        self.color = QColor(color or (theme.ORANGE if kind == "warn" else theme.BLUE if kind == "ok" else theme.MUTED))

    def set_kind(self, kind, color=None):
        self.kind = kind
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
    """즐겨찾기 별 (직접 그림: ★ 글자는 글꼴에 따라 네모로 나옴). 켜짐 = 채운 하늘색, 꺼짐 = 흐린 테두리.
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
            p.setPen(QPen(QColor(theme.BLUE), 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(QColor(theme.BLUE))
        else:
            p.setPen(QPen(QColor(theme.MUTED if self._hover else theme.FAINT), 1.4, Qt.SolidLine, Qt.RoundCap,
                          Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
        p.drawPath(path)


class Header(Card):
    """상단: 앱 아이콘 + 제목 + 부제목, 오른쪽에 원하는 위젯."""

    def __init__(self, subtitle=""):
        super().__init__(margins=(24, 16, 24, 16))
        row = QHBoxLayout()
        row.setSpacing(14)
        row.addWidget(AppIcon(40))
        col = QVBoxLayout()
        col.setSpacing(2)
        t = label("기준 비교 네트워크 진단", "h3")
        t.setStyleSheet("font-size: 18px; font-weight: 800;")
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
        self.setStyleSheet(f"color: {fg}; background: {bg}; border-radius: 11px; padding: 3px 10px; "
                           f"font-size: 13px; font-weight: 700;")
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
