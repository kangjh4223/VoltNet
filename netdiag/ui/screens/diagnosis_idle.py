"""진단 탭의 대기 화면 (11-22, 왼쪽 바): 진단 중이 아닐 때 보이는 시작 화면.
그림 + 한 줄 설명 + 비교 기준 + [진단 시작]. 비교 기준 목록은 홈 화면 드롭다운과 같은 목록을 함께 씀
(어느 쪽에서 골라도 같은 기준점, 메인 창이 sync_from 으로 맞춤). 측정 중에는 시작 버튼을 막고 이유 한 줄."""
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QVBoxLayout, QWidget

from netdiag.ui import theme
from netdiag.ui import viewmodel as VM
from netdiag.ui.widgets.common import StatusIcon, button, label, line_icon
from netdiag.ui.widgets.nav_rail import paint_glyph

DIAG_TEXT = "  진단 시작"


class _Art(QWidget):
    """옅은 회색 원 안에 진단 파형 (그림 파일 없이)."""

    def __init__(self, size=150):
        super().__init__()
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
        paint_glyph(p, "diag", (s - g) / 2, (s - g) / 2, g, theme.ACCENT)
        p.end()


class DiagnosisIdleScreen(QWidget):
    startDiagnosis = Signal(object)      # 기준 이름 또는 None(일반 기준값)
    picked = Signal(int)                 # 드롭다운에서 고른 줄 (홈과 맞추기)

    def __init__(self):
        super().__init__()
        self.setObjectName("plainpanel")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.area = None                         # 캡처: 스크롤 영역 없음 (화면 그대로)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(32, 32, 32, 32)
        outer.addStretch(2)
        box = QWidget()
        box.setMaximumWidth(560)
        col = QVBoxLayout(box)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(12)
        col.addWidget(_Art(), 0, Qt.AlignHCenter)
        col.addSpacing(6)
        title = label("진단 대기", "h2")
        title.setAlignment(Qt.AlignHCenter)
        col.addWidget(title)
        desc = label("진단을 시작하면 최근 1분의 네트워크 상태를 기준점과 비교하여 문제 구간을 판정합니다.",
                     "muted", wrap=True)
        desc.setAlignment(Qt.AlignHCenter)
        col.addWidget(desc)
        col.addSpacing(8)
        crow = QHBoxLayout()
        crow.setSpacing(14)
        crow.addWidget(label("비교 기준", "muted"))
        self.combo = QComboBox()
        self.combo.setMinimumWidth(300)
        self.combo.activated.connect(self._activated)
        crow.addWidget(self.combo, 1)
        col.addLayout(crow)
        self.warn = QWidget()                    # 다른 Wi-Fi 에서 잰 기준점 (홈과 같은 주의 줄)
        wrow = QHBoxLayout(self.warn)
        wrow.setContentsMargins(0, 0, 0, 0)
        wrow.setSpacing(8)
        wrow.addWidget(StatusIcon("warn", 16), 0, Qt.AlignTop)
        wrow.addWidget(label(VM.OTHER_WIFI_WARN, "muted", wrap=True), 1)
        self.warn.hide()
        col.addWidget(self.warn)
        col.addSpacing(6)
        self.btn = button(DIAG_TEXT, "primary")
        self.btn.setIcon(line_icon("play", theme.ON_ACCENT))
        self.btn.setMinimumHeight(44)
        self.btn.setMinimumWidth(200)
        self.btn.clicked.connect(lambda: self.startDiagnosis.emit(self.combo.currentData()))
        col.addWidget(self.btn, 0, Qt.AlignHCenter)
        self.lock_lb = label("", "muted", wrap=True)
        self.lock_lb.setAlignment(Qt.AlignHCenter)
        self.lock_lb.hide()
        col.addWidget(self.lock_lb)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(box, 1)
        row.addStretch(1)
        outer.addLayout(row)
        outer.addStretch(3)
        self.busy, self.lock = False, None
        self._update_btn()

    def share_model(self, model):
        """홈 화면 비교 기준 드롭다운과 같은 목록."""
        self.combo.setModel(model)

    def sync_from(self, index, warn):
        """홈에서 고른 줄·주의 표시를 그대로."""
        self.combo.blockSignals(True)
        self.combo.setCurrentIndex(index)
        self.combo.blockSignals(False)
        self.warn.setVisible(bool(warn))

    def _activated(self, i):
        self.picked.emit(i)

    def set_busy(self, busy):
        self.busy = busy
        self._update_btn()

    def set_lock(self, text):
        """측정 중이면 시작 막음 + 이유 (None = 풂)."""
        self.lock = text
        self._update_btn()

    def _update_btn(self):
        self.btn.setEnabled(not self.busy and not self.lock)
        self.btn.setText("준비 중…" if self.busy else DIAG_TEXT)
        self.lock_lb.setText(self.lock or "")
        self.lock_lb.setVisible(bool(self.lock))
