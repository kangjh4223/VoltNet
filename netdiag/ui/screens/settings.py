"""설정 화면 (왼쪽 아래 톱니바퀴, 2026-11-22 사용자 설계): 항목을 범주로 묶음.

화면(테마) / 실행(백그라운드) / 외장 어댑터(인식 상태, UAC 없이 사용) / Wi-Fi 갈아타기(측정 후 바로, 원클릭, 예비 자동 전환).
외장 어댑터·갈아타기 범주는 실험 기능 창구(Engine.wifi)가 있을 때만. 예비 자동 전환은 외장이 인식될 때만 켤 수 있음.
값 저장은 prefs.Prefs, 실제 동작은 메인 창이 읽음 (화면은 신호만 냄)."""
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QComboBox, QFrame, QHBoxLayout, QScrollArea, QToolButton, QVBoxLayout, QWidget

from netdiag.ui import theme
from netdiag.ui.widgets.common import ToggleSwitch, button, hline, label, line_icon

PAD = 28
THEME_ITEMS = (("light", "밝게"), ("dark", "어둡게"))
DUAL_DESC = "문제가 확인되면 외장 어댑터로 더 나은 Wi-Fi 를 찾아 연결을 넘기고, 원래 Wi-Fi 가 회복되면 되돌립니다."


def _row(title, desc, control):
    """설정 한 줄: 왼쪽 제목 + 설명(흐림), 오른쪽 조작."""
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 10, 0, 10)
    lay.setSpacing(16)
    left = QVBoxLayout()
    left.setSpacing(3)
    t = label(title)
    t.setStyleSheet("font-size: 14px; font-weight: 700;")
    left.addWidget(t)
    d = None
    if desc is not None:
        d = label(desc, "muted", wrap=True)
        left.addWidget(d)
    lay.addLayout(left, 1)
    lay.addWidget(control, 0, Qt.AlignVCenter)
    w.desc = d
    return w


class SettingsScreen(QWidget):
    prefChanged = Signal(str, object)
    adapterRefresh = Signal()
    helperAction = Signal(str)               # 'install' / 'remove'

    def __init__(self, prefs, wifi=False):
        super().__init__()
        self.prefs, self.wifi = prefs, wifi
        self.adapter, self.helper = None, None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.area = area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        page = QWidget()
        page.setObjectName("setpage")
        page.setStyleSheet(f"#setpage {{ background: {theme.CARD}; }}")
        area.setWidget(page)
        lay.addWidget(area)
        col = self.col = QVBoxLayout(page)
        col.setContentsMargins(PAD, 22, PAD, 22)
        col.setSpacing(0)
        col.addWidget(label("설정", "h2"))
        col.addSpacing(8)

        # ---------------- 화면
        self._section("화면")
        self.theme_combo = QComboBox()
        for key, text in THEME_ITEMS:
            self.theme_combo.addItem(text, key)
        self.theme_combo.setCurrentIndex(next(i for i, (k, _) in enumerate(THEME_ITEMS) if k == prefs.get("ui/theme")))
        self.theme_combo.activated.connect(lambda i: self._set("ui/theme", self.theme_combo.itemData(i)))
        self.theme_row = _row("테마", "다시 시작하면 적용됩니다.", self.theme_combo)
        col.addWidget(self.theme_row)

        # ---------------- 실행
        self._section("실행")
        self.bg = ToggleSwitch(prefs.get("run/background"))
        self.bg.toggled.connect(lambda on: self._set("run/background", on))
        col.addWidget(_row("백그라운드 실행", "창을 닫아도 알림 영역에서 측정을 계속합니다.", self.bg))

        if wifi:
            # ---------------- 외장 어댑터
            self._section("외장 어댑터")
            self.refresh = QToolButton()
            self.refresh.setIcon(line_icon("refresh", theme.MUTED, 18))
            self.refresh.setIconSize(QSize(18, 18))
            self.refresh.setAutoRaise(True)
            self.refresh.setCursor(Qt.PointingHandCursor)
            self.refresh.setToolTip("다시 확인")
            self.refresh.setStyleSheet("QToolButton { border: none; background: transparent; padding: 4px; }"
                                       f"QToolButton:hover {{ background: {theme.GREY_SOFT}; border-radius: 6px; }}")
            self.refresh.clicked.connect(self.adapterRefresh)
            self.adapter_row = _row("인식 상태", "확인하는 중…", self.refresh)
            col.addWidget(self.adapter_row)
            self.helper_btn = button("설정", "secondary")
            self.helper_btn.clicked.connect(self._helper_clicked)
            self.helper_row = _row("UAC 없이 사용", "", self.helper_btn)
            col.addWidget(self.helper_row)

            # ---------------- Wi-Fi 갈아타기
            self._section("Wi-Fi 갈아타기")
            self.auto = ToggleSwitch(prefs.get("switch/auto_after_measure"))
            self.auto.toggled.connect(lambda on: self._set("switch/auto_after_measure", on))
            col.addWidget(_row("측정 후 바로 갈아타기", "빠른 측정 뒤 더 나은 Wi-Fi 가 있으면 확인 없이 갈아탑니다.", self.auto))
            self.one = ToggleSwitch(prefs.get("switch/one_click"))
            self.one.toggled.connect(lambda on: self._set("switch/one_click", on))
            col.addWidget(_row("원클릭 갈아타기", "진단에서 문제가 확인되면 버튼 한 번으로 측정부터 갈아타기까지 진행합니다.", self.one))
            self.dual = ToggleSwitch(prefs.get("switch/dual"))
            self.dual.toggled.connect(lambda on: self._set("switch/dual", on))
            self.dual_row = _row("예비 자동 전환", DUAL_DESC, self.dual)
            col.addWidget(self.dual_row)
        col.addStretch(1)
        self.set_adapter(None, None, checking=True)

    def _section(self, title):
        self.col.addSpacing(14)
        h = label(title)
        h.setStyleSheet(f"color: {theme.MUTED}; font-size: 13px; font-weight: 700;")
        self.col.addWidget(h)
        self.col.addSpacing(4)
        self.col.addWidget(hline())

    def _set(self, key, value):
        self.prefs.set(key, value)
        self.prefChanged.emit(key, value)

    # ------------------------------------------------------------------ 외장 어댑터
    def set_adapter(self, adapter, helper, checking=False, error=None):
        if not self.wifi:
            return
        self.adapter, self.helper = adapter, helper
        d = self.adapter_row.desc
        if checking:
            d.setText("확인하는 중…")
        elif error:
            d.setText(f"확인하지 못했습니다: {error}")
        elif adapter:
            conn = f" · {adapter['ssid']} 연결됨" if adapter.get("ssid") else ""
            d.setText(f"인식됨 · {adapter['name']} ({adapter['description']}){conn}")
        else:
            d.setText("인식되지 않음 · 외장 Wi-Fi 어댑터를 꽂은 뒤 다시 확인하십시오.")
        d.setStyleSheet(f"color: {theme.BLUE if adapter and not checking else theme.MUTED};")
        h = helper or {}
        hd = self.helper_row.desc
        if checking or helper is None:
            hd.setText("")
            self.helper_btn.setEnabled(False)
        elif h.get("installed") and h.get("current") and h.get("allowed"):
            hd.setText("설정됨 · 외장 어댑터를 쓸 때 관리자 권한 창이 뜨지 않습니다.")
            self.helper_btn.setText("해제")
            self.helper_btn.setEnabled(True)
        elif h.get("installed"):
            hd.setText("다시 설정 필요 · " + ("프로그램이 업데이트되었습니다." if not h.get("current")
                                         else "이 어댑터가 등록되어 있지 않습니다."))
            self.helper_btn.setText("다시 설정")
            self.helper_btn.setEnabled(bool(adapter))
        else:
            hd.setText("설정 안 됨 · 외장 어댑터를 쓸 때마다 관리자 권한 창이 뜹니다. 설정할 때 한 번 뜹니다.")
            self.helper_btn.setText("설정")
            self.helper_btn.setEnabled(bool(adapter))
        # 예비 자동 전환은 외장이 인식될 때만 (11-22 사용자 결정)
        ok = bool(adapter) and not checking
        self.dual.setEnabled(ok)
        self.dual_row.setToolTip("" if ok else "외장 어댑터가 인식될 때만 켤 수 있습니다.")

    def set_dual_status(self, text, tone="muted"):
        """예비 자동 전환 줄 설명 자리에 지금 상태 (켜짐 · 지켜보는 중 / 예비 사용 중 · SSID / 오류). 빈 글이면 기본 설명."""
        if not self.wifi:
            return
        d = self.dual_row.desc
        d.setText(text or DUAL_DESC)
        d.setStyleSheet(f"color: {dict(ok=theme.BLUE, warn=theme.ORANGE).get(tone, theme.MUTED)};")

    def set_helper_busy(self, busy):
        if self.wifi:
            self.helper_btn.setEnabled(not busy)
            if busy:
                self.helper_btn.setText("진행 중…")

    def _helper_clicked(self):
        h = self.helper or {}
        self.helperAction.emit("remove" if h.get("installed") and h.get("current") and h.get("allowed") else "install")
