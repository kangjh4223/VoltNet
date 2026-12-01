"""설정 화면 (왼쪽 아래 톱니바퀴, 2026-11-22 사용자 설계): 항목을 범주로 묶음.

화면(테마) / 실행(백그라운드) / 외장 어댑터(연결 상태, 권한 창 없이 사용, 예비 연결) / 갈아타기(문제 발견 시 자동 탐색, 측정 후 자동 전환).
외장 어댑터·갈아타기 범주는 실험 기능 창구(Engine.wifi)가 있을 때만. 예비 연결은 외장이 인식될 때만 켤 수 있음.
값 저장은 prefs.Prefs, 실제 동작은 메인 창이 읽음 (화면은 신호만 냄)."""
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QComboBox, QFrame, QHBoxLayout, QScrollArea, QToolButton, QVBoxLayout, QWidget

from netdiag.ui import theme
from netdiag.ui.widgets.common import ToggleSwitch, button, hline, label, line_icon

PAD = 28
THEME_ITEMS = (("light", "밝게"), ("dark", "어둡게"))
DUAL_DESC = "문제가 생기면 외장 어댑터로 더 나은 Wi-Fi 에 연결을 넘기고, 회복되면 되돌립니다."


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
        self.pending_left = 0                    # 외장이 없어서 못 되돌린 설정 개수 (지난번에 뽑혀서)
        self.problems = []                       # 드라이버가 없는 USB 장치 (꽂았는데 인식 안 될 때 안내, 11-23)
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
        self.theme_row = _row("테마", "바로 적용됩니다.", self.theme_combo)
        col.addWidget(self.theme_row)
        self.wheel = ToggleSwitch(prefs.get("ui/wheel_nav"))
        self.wheel.toggled.connect(lambda on: self._set("ui/wheel_nav", on))
        col.addWidget(_row("휠로 화면 넘기기", "화면 맨 아래에서 휠을 더 굴리면 다음 화면으로 넘어갑니다. 끄면 왼쪽 메뉴로만 이동합니다.", self.wheel))

        # ---------------- 실행
        self._section("실행")
        self.bg = ToggleSwitch(prefs.get("run/background"))
        self.bg.toggled.connect(lambda on: self._set("run/background", on))
        col.addWidget(_row("백그라운드 실행", "창을 닫아도 알림 영역에서 측정을 계속합니다.", self.bg))
        self.notify = ToggleSwitch(prefs.get("run/notify"))
        self.notify.toggled.connect(lambda on: self._set("run/notify", on))
        col.addWidget(_row("Windows 알림", "창을 보고 있지 않을 때 인터넷이 느려지거나 Wi-Fi 를 바꾸면 알립니다.", self.notify))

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
            self.adapter_row = _row("연결 상태", "확인하는 중…", self.refresh)
            col.addWidget(self.adapter_row)
            self.helper_btn = button("설정", "secondary")
            self.helper_btn.clicked.connect(self._helper_clicked)
            self.helper_row = _row("권한 창 없이 사용", "", self.helper_btn)     # 11-23: 'UAC' 는 개발 용어라
            col.addWidget(self.helper_row)
            # 예비 연결 (예전 '예비 자동 전환'): 켜 두면 뒤에서 계속 지켜보는 기능이고 외장이 있어야 해서 이 범주로 (11-23 사용자 결정)
            self.dual = ToggleSwitch(prefs.get("switch/dual"))
            self.dual.toggled.connect(lambda on: self._set("switch/dual", on))
            self.dual_row = _row("예비 연결", DUAL_DESC, self.dual)
            col.addWidget(self.dual_row)

            # ---------------- 갈아타기 (둘 다 켜면: 문제가 확정되는 즉시 측정하고, 더 나은 곳이 있으면 바로 전환)
            self._section("갈아타기")
            self.search = ToggleSwitch(prefs.get("switch/auto_search"))
            self.search.toggled.connect(lambda on: self._set("switch/auto_search", on))
            col.addWidget(_row("문제 발견 시 자동 탐색", "진단에서 문제가 확인되면 주변 Wi-Fi 를 바로 측정합니다.", self.search))
            self.auto = ToggleSwitch(prefs.get("switch/auto_after_measure"))
            self.auto.toggled.connect(lambda on: self._set("switch/auto_after_measure", on))
            col.addWidget(_row("측정 후 자동 전환", "측정 결과 더 나은 Wi-Fi 가 있으면 확인 없이 전환합니다.", self.auto))
            self.share = ToggleSwitch(prefs.get("switch/share_band_password"))
            self.share.toggled.connect(lambda on: self._set("switch/share_band_password", on))
            col.addWidget(_row("다른 대역에 같은 비밀번호 시도",
                               "이름이 대역 표시(_5G 등)만 다른 Wi-Fi 는 저장된 비밀번호로 연결해 봅니다. 연결되지 않으면 지웁니다.",
                               self.share))
        col.addStretch(1)
        self.set_adapter(None, None, checking=True)

    def retheme(self, old, new):
        """테마를 바꿨을 때 (retheme.py): 그림으로 만든 아이콘만 다시."""
        if getattr(self, "refresh", None) is not None:
            self.refresh.setIcon(line_icon("refresh", theme.MUTED, 18))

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
    def set_adapter(self, adapter, helper, checking=False, error=None, problems=None):
        if not self.wifi:
            return
        self.adapter, self.helper = adapter, helper
        if problems is not None:
            self.problems = list(problems)
        d = self.adapter_row.desc
        if checking:
            d.setText("확인하는 중…")
        elif error:
            d.setText(f"확인하지 못했습니다: {error}")
        elif adapter:
            conn = f" · {adapter['ssid']} 연결됨" if adapter.get("ssid") else ""
            d.setText(f"인식됨 · {adapter['name']} ({adapter['description']}){conn}")
        elif self.problems:
            from netdiag.experimental.devices import problem_text
            d.setText("인식되지 않음 · " + problem_text(self.problems))
        elif self.pending_left:
            d.setText("인식되지 않음 · 지난번에 외장 어댑터가 빠져 못 되돌린 설정이 있습니다. 다시 꽂으면 원래대로 돌립니다.")
        else:
            d.setText("인식되지 않음 · 외장 Wi-Fi 어댑터를 꽂으면 자동으로 인식합니다.")
        d.setStyleSheet(f"color: {theme.BLUE if adapter and not checking else theme.ORANGE if self.problems and not adapter and not checking else theme.MUTED};")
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
        # 예비 연결은 외장이 인식될 때만 (11-22 사용자 결정)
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

    def set_dual_lock(self, locked):
        """예비 연결이 도는 동안 갈아타기 두 항목을 끔 (11-23 사용자 결정): 회색 꺼짐 + 못 누름. 저장된 값(prefs)은 그대로라
        예비 연결이 멈추면(끄거나 외장을 뽑음) 원래 값으로 다시 보임. 실제 동작도 메인 창이 같은 조건으로 막음."""
        if not self.wifi:
            return
        tip = "예비 연결이 켜져 있는 동안은 쓰지 않습니다." if locked else ""
        for sw, key in ((self.search, "switch/auto_search"), (self.auto, "switch/auto_after_measure")):
            sw.blockSignals(True)
            sw.setChecked(False if locked else self.prefs.get(key))
            sw.blockSignals(False)
            sw.setEnabled(not locked)
            sw.setToolTip(tip)
            sw.update()

    def set_helper_busy(self, busy):
        if self.wifi:
            self.helper_btn.setEnabled(not busy)
            if busy:
                self.helper_btn.setText("진행 중…")

    def _helper_clicked(self):
        h = self.helper or {}
        self.helperAction.emit("remove" if h.get("installed") and h.get("current") and h.get("allowed") else "install")
