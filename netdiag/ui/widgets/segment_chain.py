"""구간 그림: 실제 네트워크 구조대로 [노트북] ── Wi-Fi ── [공유기] ── 인터넷 회선 ── [인터넷], 인터넷 옆에 주소 찾기(DNS).

예전 4칸(Wi-Fi 신호 → 노트북↔공유기 → 공유기↔인터넷 → DNS)은 화살표 때문에 '신호를 지나 공유기에 닿고, 인터넷을 지나
DNS 에 닿는' 순서처럼 읽혔다. 실제로는 길이 2개(노트북↔공유기, 공유기↔인터넷)이고, 신호는 첫 길의 상태, DNS 는 그 길 위에서
쓰는 서비스다. 그래서 신호·응답을 첫 길 아래에 함께 두고, DNS 는 인터넷에 점선으로 매단 별도 칸으로 그린다.
상태 4개(wifi, gw, ext, dns)의 계산은 그대로 viewmodel.segments (화면 배치만 다름).

선 위 짧은 막대 = 실제 확인 신호(ping) 하나 (add_ping). 장식이 아니라 측정 결과에 묶여 있어서 끊기면 막대도 안 온다.
공유기 ping 은 노트북→공유기, 외부 ping 은 노트북→공유기→인터넷을 지나고, 답이 없던 ping 은 주황으로 가다가 흐려진다.
속도는 고정 (선 하나 1초, ping 간격과 같아 늘 하나쯤 흐름): 응답 시간(ms)대로 그리면 실제보다 수백 배 느린 그림이 되어 오해를 만든다.
움직임은 천천히 출발해 천천히 도착 (ease, 그릴 때만. 진행 계산은 일정 속도 그대로)."""
import math
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget

from netdiag.ui import theme
from netdiag.ui.widgets.common import draw_wifi, label

ICON = 34                 # 장소 아이콘 크기
LEG_SEC = 1.0             # ping 막대가 선 하나를 지나는 시간 (초). 0.5 는 휙 지나가 깜빡여 보여서 ping 간격(약 1초)에 맞춤
LOST_STOP = 0.55          # 답이 없던 ping 이 마지막 선의 어디까지 가는지 (그다음 흐려짐)
LOST_FADE = 0.3           # 흐려지는 데 걸리는 선 비율
PULSE_LEN = 16            # 막대 길이 (px)
FRAME_MS = 33             # 막대가 있을 때만 약 30fps 로 다시 그림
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


def pulse_states(pulses, link, now):
    """링크 위 막대들 -> [(진행 0..1, 답이 왔는지, 불투명도)] (순수 함수, 테스트).
    pulses: [(시작 시각, 'gw'|'ext', 답이 왔는지, 공유기까지 갔는지)]. link: 'wifi'(노트북↔공유기) | 'ext'(공유기↔인터넷).
    gw ping 은 wifi 선 하나, ext ping 은 wifi 선 → ext 선을 이어서 지난다. 답이 없던 ping 은 마지막 선의 LOST_STOP 에서 멈춰 흐려진다.
    답이 없던 ext ping 은 '공유기까지 갔는지'(직전 공유기 ping 이 성공했는지)가 아니면 wifi 선에서 멈춘다
    (공유기 연결이 끊겼는데 공유기까지 간 것처럼 그리지 않게)."""
    out = []
    for t0, target, ok, reached_gw in pulses:
        legs = ["wifi"] if target == "gw" or (not ok and not reached_gw) else ["wifi", "ext"]
        if link not in legs:
            continue
        e = (now - t0) / LEG_SEC - legs.index(link)          # 이 선에서의 진행 (선 하나 = 1)
        if e < 0:
            continue
        last = link == legs[-1]
        if ok or not last:
            if e <= 1:
                out.append((e, True if ok else not last, 1.0))
        else:                                                 # 답 없음: 마지막 선 중간에서 멈추고 흐려짐
            fade = (e - LOST_STOP) / LOST_FADE
            if fade < 1:
                out.append((min(e, LOST_STOP), False, 1.0 if fade <= 0 else 1.0 - fade))
    return out


def ease(p):
    """천천히 출발해 천천히 도착 (사인 곡선). 0 -> 0, 0.5 -> 0.5, 1 -> 1."""
    return 0.5 - 0.5 * math.cos(math.pi * max(0.0, min(1.0, p)))


def pulse_color(ok, line_color):
    """막대 색: 답이 옴 = 하늘색, 답 없음 = 주황. 선이 같은 하늘색('내 사용량 많음' 선)이면 묻히지 않게 밝은 글자색으로."""
    if not ok:
        return theme.ORANGE
    return theme.TEXT if line_color == theme.BLUE else theme.BLUE


def pulse_done(t0, target, ok, reached_gw, now):
    legs = 1 if target == "gw" or (not ok and not reached_gw) else 2
    end = (legs - 1 + (1 if ok else LOST_STOP + LOST_FADE)) * LEG_SEC
    return now - t0 > end


class Link(QWidget):
    """두 장소 사이 선 + 선 위 이름 (Wi-Fi / 인터넷 회선). 색은 구간 상태. 위로 ping 막대가 지나감."""

    def __init__(self, caption, key=None, chain=None):
        super().__init__()
        self.caption, self.key, self.chain = caption, key, chain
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
        if self.chain is None:
            return
        span = self.width() - 6 - PULSE_LEN
        for prog, ok, alpha in pulse_states(self.chain.pulses, self.key, time.monotonic()):
            a = max(0.0, min(1.0, alpha))
            c = QColor(pulse_color(ok, color))
            c.setAlphaF(a)
            ring = QColor(theme.BG)                 # 어두운 테두리: 선이 어떤 색이어도 막대가 떨어져 보이게
            ring.setAlphaF(0.85 * a)
            p.setPen(QPen(ring, 2))
            p.setBrush(c)
            p.drawRoundedRect(QRectF(3 + span * ease(prog), y - 3, PULSE_LEN, 6), 3, 3)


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
        self.pulses = []                         # [(시작 시각, 'gw'|'ext', 답이 왔는지, 공유기까지 갔는지)] ping 막대
        self.gw_ok = True                        # 직전 공유기 ping 결과 (답 없는 외부 ping 을 어디서 멈출지)
        self.timer = QTimer(self)
        self.timer.setInterval(FRAME_MS)
        self.timer.timeout.connect(self._frame)
        self.links = {"wifi": Link("Wi-Fi", "wifi", self), "ext": Link("인터넷 회선", "ext", self)}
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

    def add_ping(self, target, ok):
        """확인 신호 하나가 끝났을 때 (target: 'gw' | 'ext', ok: 답이 왔는지) 막대 하나를 보냄."""
        if target not in ("gw", "ext"):
            return
        if target == "gw":
            self.gw_ok = bool(ok)
        self.pulses.append((time.monotonic(), target, bool(ok), bool(ok) if target == "gw" else self.gw_ok))
        del self.pulses[:-12]                    # 화면이 오래 멈췄다 와도 막대가 쌓이지 않게
        if not self.timer.isActive():
            self.timer.start()

    def stop_pulses(self):
        """진단이 끝나면 막대를 지우고 다시 그리기 타이머도 끔."""
        self.pulses = []
        self.gw_ok = True
        self.timer.stop()
        for ln in self.links.values():
            ln.update()

    def _frame(self):
        now = time.monotonic()
        self.pulses = [x for x in self.pulses if not pulse_done(*x, now)]
        for ln in self.links.values():
            ln.update()
        if not self.pulses:
            self.timer.stop()                    # 막대가 없으면 다시 그리지 않음

    def set_segments(self, segments):
        segs = {s.key: s for s in segments or []}
        for k, b in self.boxes.items():
            s = segs.get(k)
            b.set(s.label if s else "확인 중", s.tone if s else "pending")
        self.links["wifi"].set_tone(worst(self.boxes["wifi"].tone, self.boxes["gw"].tone))
        self.links["ext"].set_tone(self.boxes["ext"].tone)
        self.drop.set_tone(self.boxes["dns"].tone)
