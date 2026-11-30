"""판정 배너: 판정 원(판정 중 / 정상 / 정상 + 신호 경고 / 문제) + 구간 4칸 카드.
11-27 (사용자 결정, 진단 화면 목업): 왼쪽 큰 판정 원 + 그 아래 안내 카드, 오른쪽 흰 카드에 구간 그림과 맨 아래 조작 줄.
예전의 '현재 판정' 글씨·흰 띠·판정 이름 아이콘은 없앰."""
from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QBoxLayout, QFrame, QHBoxLayout, QVBoxLayout, QWidget

from netdiag.ui import theme
from netdiag.ui.widgets.common import StatusIcon, hline, label, vline
from netdiag.ui.widgets.segment_chain import SegmentChain


# 판정 원 (11-27 사용자 결정, 진단 화면 목업): (테두리·글자 색, 바탕 위·아래 색). 판정 중 = 회색 원 + 도는 파란 원호,
# 정상 = 진한 초록, 문제 = 주황. 11-30: 판정 중 원 안은 흰색 (판정 섹션이 회색 바탕이라). 11-22 의 '아이콘 + 큰 글씨'(그 전엔 테두리 상자)를 대신함
CIRCLE = {"warmup": (theme.MUTED, theme.CARD, theme.CARD), "normal": (theme.GREEN_STRONG, theme.GREEN_SOFT, theme.GREEN_SOFT),
          "normal_warn": (theme.GREEN_STRONG, theme.GREEN_SOFT, theme.GREEN_SOFT),
          "busy": (theme.GREEN_STRONG, theme.GREEN_SOFT, theme.GREEN_SOFT),
          "problem": (theme.ORANGE, theme.ORANGE_SOFT, theme.ORANGE_SOFT),
          "uncertain": (theme.ORANGE, theme.ORANGE_SOFT, theme.ORANGE_SOFT)}
CIRCLE_D = (224, 180)     # 원 지름 (넓은 창, 좁은 창)
SECTION_PAD = ((32, 24, 32, 24), (16, 16, 16, 16))   # 위쪽 섹션 안쪽 여백 (넓은 창, 좁은 창)
SPLIT = (9, 11)           # 넓은 창 판정 : 구간 상태 너비 = 4.5 : 5.5 (11-30 사용자 결정, 예전 5:5)


class VerdictCircle(QWidget):
    """판정 이름을 담은 큰 원 (직접 그림). 글자가 길면 두 줄로 나누고 크기를 줄임. text() 로 판정 이름."""

    def __init__(self):
        super().__init__()
        self.kind, self._text, self.angle = "warmup", "판정 중", 0
        self.timer = QTimer(self)                # 판정 중일 때만 테두리 위 파란 원호가 돎
        self.timer.timeout.connect(self._step)
        self.set_diameter(CIRCLE_D[0])

    def set_diameter(self, d):
        self.d = d
        self.setFixedSize(d + 4, d + 4)
        self.update()

    def text(self):
        return self._text

    def set_state(self, kind, text):
        self.kind, self._text = kind, text
        if kind == "warmup":
            if not self.timer.isActive() and self.isVisible():
                self.timer.start(40)
        else:
            self.timer.stop()
        self.update()

    def _step(self):
        self.angle = (self.angle + 9) % 360
        self.update()

    def hideEvent(self, e):                      # 화면에 안 보이면 돌리기 쉼
        self.timer.stop()
        super().hideEvent(e)

    def showEvent(self, e):
        if self.kind == "warmup":
            self.timer.start(40)
        super().showEvent(e)

    def _lines(self, font_px, inner):
        """글자를 원 안에 넣을 줄들. 한 줄이 넘치면 가운데에 가까운 띄어쓰기에서 두 줄로."""
        from PySide6.QtGui import QFont, QFontMetrics
        f = QFont(self.font())
        f.setPixelSize(font_px)
        f.setBold(True)
        fm = QFontMetrics(f)
        if fm.horizontalAdvance(self._text) <= inner:
            return f, [self._text]
        words = self._text.split(" ")
        if len(words) > 1:
            cuts = [(abs(len(" ".join(words[:i])) - len(" ".join(words[i:]))), i) for i in range(1, len(words))]
            i = min(cuts)[1]
            two = [" ".join(words[:i]), " ".join(words[i:])]
            if max(fm.horizontalAdvance(t) for t in two) <= inner:
                return f, two
        return None, None

    def paintEvent(self, e):
        from PySide6.QtGui import QFont, QLinearGradient
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        ring, top, bottom = CIRCLE.get(self.kind, CIRCLE["warmup"])
        w = max(5.0, self.d * 0.032)             # 테두리 두께 (목업 8px / 232px)
        r = QRectF(2 + w / 2, 2 + w / 2, self.d - w, self.d - w)
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, QColor(top).lighter(103))
        g.setColorAt(1, QColor(bottom))
        p.setPen(QPen(QColor(theme.LINE if self.kind == "warmup" else ring), w))
        p.setBrush(g)
        p.drawEllipse(r)
        if self.kind == "warmup":                # 회색 테두리 위를 도는 파란 원호
            p.setPen(QPen(QColor(theme.BLUE), w, Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            p.drawArc(r, int(-self.angle * 16), int(70 * 16))
        inner = self.d * 0.74
        for px in (round(self.d * 0.21), round(self.d * 0.15), round(self.d * 0.12), round(self.d * 0.1)):
            f, lines = self._lines(px, inner)
            if f is not None:
                break
        else:
            f, lines = QFont(self.font()), [self._text]
            f.setPixelSize(round(self.d * 0.1))
            f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(ring))
        from PySide6.QtGui import QFontMetrics
        fm = QFontMetrics(f)
        lh = fm.height() * 1.05
        y0 = 2 + self.d / 2 - lh * len(lines) / 2
        for i, t in enumerate(lines):
            p.drawText(QRectF(2, y0 + i * lh, self.d, lh), Qt.AlignCenter, t)
        p.end()


class VerdictBanner(QWidget):
    """진단 화면 위쪽: 왼쪽 섹션 = 판정 원 (+ 진단 화면이 넣는 안내), 세로 구분선, 오른쪽 섹션 = '구간 상태' 구간 그림·이름표 4개,
    맨 아래 가로선 + 조작 줄(비교 기준·진단 시간·진단 중지, 시뮬레이션 상황).
    11-27 저녁 (사용자 결정): 카드 대신 섹션 — 흰 바탕에 테두리 없이 구분선으로만 나눔. 좁은 창은 위아래 + 가로 구분선.
    11-30 (사용자 결정): 판정 섹션(판정 원 + 안내)만 회색 바탕 (BG). 그래서 여백은 줄 대신 섹션마다 안쪽에 둠."""

    def __init__(self):
        super().__init__()
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(0, 0, 0, 0)  # 11-30: 판정 섹션 회색이 가장자리까지 닿게 여백은 섹션 안쪽에
        self.row.setSpacing(0)
        left = self.left_box = QWidget()
        left.setObjectName("verdictsec")         # 11-30 (사용자): 판정 섹션만 회색 바탕
        left.setAttribute(Qt.WA_StyledBackground, True)
        left.setStyleSheet(f"#verdictsec {{ background: {theme.BG}; }}")
        self.left = QVBoxLayout(left)
        self.left.setContentsMargins(*SECTION_PAD[0])
        self.left.setSpacing(12)
        self.title = VerdictCircle()
        self.left.addWidget(self.title, 0, Qt.AlignHCenter)
        self.warn = label("", wrap=True)
        self.warn_row = QWidget()
        wr = QHBoxLayout(self.warn_row)
        wr.setContentsMargins(0, 0, 0, 0)
        wr.setSpacing(8)
        wr.addStretch(1)
        wr.addWidget(StatusIcon("warn", 18), 0, Qt.AlignTop)
        wr.addWidget(self.warn)
        wr.addStretch(1)
        self.left.addWidget(self.warn_row)
        self.row.addWidget(left, SPLIT[0])
        self.vsep = vline()                      # 왼쪽·오른쪽 섹션 구분선 (좁은 창은 가로선)
        self.hsep = hline()
        self.hsep.hide()
        self.row.addWidget(self.vsep)
        self.row.addWidget(self.hsep)

        self.card = QFrame()                     # 구간 상태 섹션 (테두리 없음)
        self.card.setObjectName("section")
        cl = self.card_lay = QVBoxLayout(self.card)
        cl.setContentsMargins(*SECTION_PAD[0])
        cl.setSpacing(10)
        cl.addWidget(label("구간 상태", "h2"))    # 11-27: 섹션 제목 (안내·측정 지표와 같은 형식). 요약 한 줄은 AI 같아서 뺌 (사용자)
        cl.addStretch(1)
        self.chain = SegmentChain()
        cl.addWidget(self.chain)
        cl.addStretch(1)
        cl.addWidget(hline())
        self.sim_controls = QHBoxLayout()
        self.sim_controls.setSpacing(12)
        cl.addLayout(self.sim_controls)
        self.controls = QHBoxLayout()
        self.controls.setSpacing(12)
        cl.addLayout(self.controls)
        self.row.addWidget(self.card, SPLIT[1])
        self.set_banner(None, [])

    def add_left(self, w):
        """판정 원 아래에 붙임 (진단 화면의 안내 카드)."""
        self.left.addWidget(w)
        return w

    def set_compact(self, compact):
        """좁은 창: 왼쪽(판정·안내)과 오른쪽(구간·조작) 섹션을 위아래로 (세로선 대신 가로선), 원은 조금 작게."""
        self.row.setDirection(QBoxLayout.TopToBottom if compact else QBoxLayout.LeftToRight)
        pad = SECTION_PAD[1 if compact else 0]
        self.left.setContentsMargins(*pad)
        self.card_lay.setContentsMargins(*pad)
        self.vsep.setVisible(not compact)
        self.hsep.setVisible(compact)
        self.title.set_diameter(CIRCLE_D[1] if compact else CIRCLE_D[0])

    def add_control(self, w, stretch=0, sim=False):
        """카드 맨 아래 조작 줄에 붙임. stretch=1 이면 남는 너비를 차지 (비교 기준 드롭다운). sim=True 면 그 위 시뮬레이션 줄."""
        (self.sim_controls if sim else self.controls).addWidget(w, stretch, Qt.AlignVCenter)
        return w

    def set_banner(self, banner, segments):
        kind = banner.kind if banner else "warmup"
        self.title.set_state(kind, banner.title if banner else "판정 중")
        self.warn.setStyleSheet(f"color: {theme.ORANGE}; font-size: 14px; font-weight: 700; background: transparent;")
        self.warn.setText(banner.warn if banner and banner.warn else "")
        self.warn_row.setVisible(bool(banner and banner.warn))
        self.chain.set_segments(segments)
