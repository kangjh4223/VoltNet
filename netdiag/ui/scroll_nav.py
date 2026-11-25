"""오른쪽 화면을 끝까지 내린 뒤 휠을 더 굴리면 다음 칸으로 (2026-11-25 사용자).

왼쪽 바와 같은 순서(홈 → 진단 → 탐색 → 기준점), 위로 굴리면 이전 칸. 넘어가는 움직임은 왼쪽 바를 누를 때와 같다.
휙휙 넘어가지 않게 (사용자):
  - 끝에 닿은 뒤 굴린 것만 센다. 스크롤이 움직인 뒤 SETTLE 초 안의 휠은 무시 (끝에 닿는 순간의 관성으로 넘어가지 않게)
  - 끝에서 휠 NEED(세 칸) 만큼 더 굴려야 넘어감. 중간에 IDLE 초 멈추면 처음부터
  - 넘어간 뒤 COOLDOWN 초는 다시 안 넘어감 (연달아 두 칸 건너뛰지 않게)
  - 모으는 동안 화면 아래(위로면 위)에 '계속 내리면 진단' 안내와 차오르는 표시
OverscrollGate 는 Qt 없는 순수 로직 (시각을 받아서 계산, 테스트)."""
from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QWidget

from netdiag.ui import theme

NOTCH = 120                   # 휠 한 칸 (Qt angleDelta)


class OverscrollGate:
    NEED, IDLE, SETTLE, COOLDOWN = 3 * NOTCH, 0.45, 0.25, 0.8

    def __init__(self):
        self.acc, self.dir, self.last = 0, 0, -1e9
        self.last_moved, self.cool_until = -1e9, -1e9

    def moved(self, now):
        """화면이 실제로 스크롤됨 (끝이 아님): 모은 것은 버리고, 잠깐은 끝에서 굴려도 안 셈."""
        self.last_moved = now
        self.acc = 0

    def reset(self):
        self.acc = 0

    def push(self, direction, delta, now):
        """끝에서 굴림. direction 1 = 아래(다음 칸), -1 = 위(이전 칸), delta = 굴린 양(양수).
        반환 (진행 0~1, 넘어갈지). 무시하는 동안은 (0, False)."""
        if now < self.cool_until or now - self.last_moved < self.SETTLE:
            self.acc = 0
            return 0.0, False
        if direction != self.dir or now - self.last > self.IDLE:
            self.acc = 0
        self.acc += abs(delta)
        self.dir, self.last = direction, now
        if self.acc >= self.NEED:
            self.acc = 0
            self.cool_until = now + self.COOLDOWN
            return 1.0, True
        return self.acc / self.NEED, False


class NextHint(QWidget):
    """화면 아래(또는 위) 가운데의 작은 안내: '계속 내리면 진단' + 차오르는 바탕. 마우스는 통과."""

    W, H = 200, 34

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.text, self.progress, self.at_top = "", 0.0, False
        self.resize(self.W, self.H)
        self.hide()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def show_progress(self, text, progress, at_top):
        self.text, self.progress, self.at_top = text, progress, at_top
        p = self.parentWidget()
        self.move((p.width() - self.W) // 2, 14 if at_top else p.height() - self.H - 14)
        self.show()
        self.raise_()
        self.update()
        self._timer.start(int(OverscrollGate.IDLE * 1000) + 150)   # 멈추면 (처음부터 세니까) 안내도 사라짐

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QColor(theme.BORDER))
        p.setBrush(QColor(theme.CARD))
        p.drawRoundedRect(r, self.H / 2, self.H / 2)
        if self.progress > 0:                    # 왼쪽부터 차오름
            p.setClipRect(QRectF(r.x(), r.y(), r.width() * self.progress, r.height()))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.SELECT_SOFT))
            p.drawRoundedRect(r, self.H / 2, self.H / 2)
            p.setClipping(False)
        f = QFont(self.font())
        f.setPixelSize(13)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(theme.ACCENT))
        p.drawText(r, Qt.AlignCenter, ("↑ " if self.at_top else "↓ ") + self.text)
        p.end()
