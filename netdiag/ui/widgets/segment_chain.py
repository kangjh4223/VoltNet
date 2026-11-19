"""구간 그림: 실제 네트워크 구조대로 [노트북] ── Wi-Fi ── [공유기] ── 인터넷 회선 ── [인터넷], 인터넷 옆에 주소 찾기(DNS).

예전 4칸(Wi-Fi 신호 → 노트북↔공유기 → 공유기↔인터넷 → DNS)은 화살표 때문에 '신호를 지나 공유기에 닿고, 인터넷을 지나
DNS 에 닿는' 순서처럼 읽혔다. 실제로는 길이 2개(노트북↔공유기, 공유기↔인터넷)이고, 신호는 첫 길의 상태, DNS 는 그 길 위에서
쓰는 서비스다. 그래서 신호·응답을 첫 길 아래에 함께 두고, DNS 는 인터넷에 점선으로 매단 별도 칸으로 그린다.
상태 4개(wifi, gw, ext, dns)의 계산은 그대로 viewmodel.segments (화면 배치만 다름)."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget

from netdiag.ui import theme
from netdiag.ui.widgets.common import draw_wifi, label

ICON = 34                 # 장소 아이콘 크기
ROW_Y = ICON / 2 + 2      # 선이 지나가는 높이 (아이콘 가운데)

# 칸 이름표: (앞 글자, 놓이는 곳)
PILL_PREFIX = {"wifi": "신호", "gw": "응답", "ext": "응답", "dns": "주소 찾기 (DNS)"}


def line_style(tone):
    """구간 선의 (색, 점선인지). 문제·확인 필요 = 주황, 신호 경고 = 옅은 주황, 내 사용량 많음 = 하늘색,
    정상 = 차분한 파랑, 모름·판정 중 = 흐린 점선."""
    return {
        "issue": (theme.ORANGE, False), "check": (theme.ORANGE, False), "warn": (theme.ORANGE_LINE, False),
        "busy": (theme.BLUE, False), "affected": (theme.MUTED, False), "ok": (theme.BLUE_LINE, False),
    }.get(tone, (theme.FAINT, True))


def worst(*tones):
    order = ["issue", "check", "busy", "warn", "affected", "ok", "unknown", "pending"]
    return min(tones, key=lambda t: order.index(t) if t in order else len(order))


class PlaceIcon(QWidget):
    """장소 아이콘 (직접 그림): laptop / router / internet."""

    def __init__(self, kind):
        super().__init__()
        self.kind = kind
        self.setFixedSize(ICON + 4, ICON + 4)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        s = ICON
        o = 2.0
        col = QColor(theme.TEXT)
        pen = QPen(col, 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        if self.kind == "laptop":
            p.drawRoundedRect(QRectF(o + s * 0.16, o + s * 0.18, s * 0.68, s * 0.46), 3, 3)        # 화면
            path = QPainterPath(QPointF(o + s * 0.06, o + s * 0.76))
            path.lineTo(o + s * 0.94, o + s * 0.76)
            path.lineTo(o + s * 0.86, o + s * 0.66)
            path.lineTo(o + s * 0.14, o + s * 0.66)
            path.closeSubpath()
            p.drawPath(path)                                                                       # 받침
        elif self.kind == "router":
            p.drawRoundedRect(QRectF(o + s * 0.1, o + s * 0.52, s * 0.8, s * 0.3), 4, 4)           # 몸통
            p.drawLine(QPointF(o + s * 0.28, o + s * 0.52), QPointF(o + s * 0.2, o + s * 0.24))      # 안테나
            p.drawLine(QPointF(o + s * 0.72, o + s * 0.52), QPointF(o + s * 0.8, o + s * 0.24))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.BLUE))
            for x in (0.3, 0.44):                                                                  # 불빛
                p.drawEllipse(QPointF(o + s * x, o + s * 0.67), 1.8, 1.8)
            draw_wifi(p, o + s * 0.5, o + s * 0.27, s * 0.34, QColor(theme.TEXT), 1.8)
        else:                                                                                      # 지구
            c = QPointF(o + s / 2, o + s / 2)
            r = s * 0.4
            p.drawEllipse(c, r, r)
            p.drawEllipse(c, r * 0.45, r)
            p.drawLine(QPointF(c.x() - r, c.y()), QPointF(c.x() + r, c.y()))
            for dy in (-0.5, 0.5):
                w = r * 0.87
                p.drawLine(QPointF(c.x() - w, c.y() + r * dy), QPointF(c.x() + w, c.y() + r * dy))


class Place(QWidget):
    """아이콘 + 이름 (노트북 / 공유기 / 인터넷)."""

    def __init__(self, kind, name):
        super().__init__()
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(4)
        col.addWidget(PlaceIcon(kind), 0, Qt.AlignHCenter)
        nm = label(name)
        nm.setStyleSheet(f"color: {theme.MUTED}; font-size: 12px; background: transparent;")
        nm.setAlignment(Qt.AlignHCenter)
        col.addWidget(nm)


class Link(QWidget):
    """두 장소 사이 선 + 선 위 이름 (Wi-Fi / 인터넷 회선). 색은 구간 상태."""

    def __init__(self, caption):
        super().__init__()
        self.caption = caption
        self.tone = "pending"
        self.setMinimumWidth(110)
        self.setFixedHeight(ICON + 4)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_tone(self, tone):
        self.tone = tone
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        color, dashed = line_style(self.tone)
        y = ROW_Y
        pen = QPen(QColor(color), 3 if self.tone in ("issue", "check", "busy") else 2,
                   Qt.DashLine if dashed else Qt.SolidLine, Qt.RoundCap)
        p.setPen(pen)
        p.drawLine(QPointF(3, y), QPointF(self.width() - 3, y))
        f = self.font()
        f.setPixelSize(12)
        p.setFont(f)
        p.setPen(QColor(theme.MUTED if self.tone not in ("issue", "check") else theme.ORANGE))
        p.drawText(QRectF(0, 0, self.width(), y - 4), Qt.AlignHCenter | Qt.AlignBottom, self.caption)


class Pill(QFrame):
    """상태 이름표: '신호  정상'. state 는 상태 글자 (테스트·코드가 boxes[key].state.text() 로 읽음)."""

    def __init__(self, prefix):
        super().__init__()
        self.setObjectName("pill")
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 5, 12, 5)
        row.setSpacing(8)
        self.title = label(prefix)
        self.state = label("확인 중")
        row.addWidget(self.title)
        row.addWidget(self.state)
        row.addStretch(1)
        self.tone = "pending"
        self.set("확인 중", "pending")

    def set(self, text, tone):
        self.tone = tone
        fg, bg, border = theme.TONES.get(tone, theme.TONES["pending"])
        width = 2 if tone in ("issue", "busy") else 1
        self.setStyleSheet(f"#pill {{ background: {bg}; border: {width}px solid {border}; border-radius: 9px; }}")
        self.title.setStyleSheet(f"color: {theme.MUTED}; font-size: 12px; background: transparent;")
        self.state.setStyleSheet(f"color: {fg}; font-size: 14px; font-weight: 800; background: transparent;")
        self.state.setText(text)


class DashedDrop(QWidget):
    """인터넷 아이콘에서 DNS 이름표로 내려오는 점선 (DNS 는 길 끝이 아니라 인터넷에서 쓰는 서비스)."""

    def __init__(self):
        super().__init__()
        self.tone = "pending"
        self.setFixedHeight(12)

    def set_tone(self, tone):
        self.tone = tone
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        color, _ = line_style(self.tone)
        p.setPen(QPen(QColor(color), 2, Qt.DotLine))
        x = (ICON + 4) / 2                       # 인터넷 아이콘 가운데 (아이콘은 칸 왼쪽에 붙음)
        p.drawLine(QPointF(x, 0), QPointF(x, self.height()))


class SegmentChain(QWidget):
    """[노트북] ─ Wi-Fi ─ [공유기] ─ 인터넷 회선 ─ [인터넷] + 아래에 상태 이름표 4개."""

    def __init__(self):
        super().__init__()
        g = QGridLayout(self)
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(4)
        g.setVerticalSpacing(8)
        self.links = {"wifi": Link("Wi-Fi"), "ext": Link("인터넷 회선")}
        g.addWidget(Place("laptop", "노트북"), 0, 0, Qt.AlignTop | Qt.AlignHCenter)
        g.addWidget(self.links["wifi"], 0, 1, Qt.AlignTop)
        g.addWidget(Place("router", "공유기"), 0, 2, Qt.AlignTop | Qt.AlignHCenter)
        g.addWidget(self.links["ext"], 0, 3, Qt.AlignTop)
        g.addWidget(Place("internet", "인터넷"), 0, 4, Qt.AlignTop | Qt.AlignLeft)   # DNS 이름표가 넓어도 선에 붙게
        self.boxes = {k: Pill(t) for k, t in PILL_PREFIX.items()}
        first = QVBoxLayout()                    # 첫 길(Wi-Fi) 아래: 신호 + 응답
        first.setSpacing(6)
        first.addWidget(self.boxes["wifi"])
        first.addWidget(self.boxes["gw"])
        first.addStretch(1)
        g.addLayout(first, 1, 1)
        second = QVBoxLayout()                   # 둘째 길(인터넷 회선) 아래: 응답
        second.addWidget(self.boxes["ext"])
        second.addStretch(1)
        g.addLayout(second, 1, 3)
        self.drop = DashedDrop()                 # 인터넷 → DNS 점선
        dns = QVBoxLayout()
        dns.setSpacing(0)
        dns.setContentsMargins(0, 0, 0, 0)
        dns.addWidget(self.drop)
        dns.addWidget(self.boxes["dns"], 0, Qt.AlignLeft)
        dns.addStretch(1)
        g.addLayout(dns, 1, 4)
        g.setRowMinimumHeight(1, 0)
        g.setColumnStretch(1, 1)
        g.setColumnStretch(3, 1)
        self.set_segments([])

    def set_segments(self, segments):
        segs = {s.key: s for s in segments or []}
        for k, b in self.boxes.items():
            s = segs.get(k)
            b.set(s.label if s else "확인 중", s.tone if s else "pending")
        self.links["wifi"].set_tone(worst(self.boxes["wifi"].tone, self.boxes["gw"].tone))
        self.links["ext"].set_tone(self.boxes["ext"].tone)
        self.drop.set_tone(self.boxes["dns"].tone)
