"""메인 창: 머리글 + 왼쪽 바(홈 / 진단 / 기준점 + 설정) + 화면, 확인 대화상자, 잠깐 뜨는 알림, 측정 중 닫기 처리.
11-22 왼쪽 바 (사용자 결정): 탭마다 화면 — 홈 = 시작 화면, 진단 = 진단 중이면 진단 화면 아니면 대기 화면,
기준점 = 이름 입력(①) / 측정 중·결과. 측정은 한 번에 하나라(Engine 하나) 진단 중에는 기준점 측정을, 기준점 측정 중에는
진단을 막고 이유를 보여 준다. 다른 탭을 봐도 측정값은 진행 중인 화면으로 계속 넘긴다 (돌아왔을 때 그래프가 비지 않게)."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QCursor, QGuiApplication, QPainter
from PySide6.QtWidgets import (QAbstractButton, QApplication, QComboBox, QHBoxLayout, QLineEdit, QMainWindow, QMessageBox,
                               QStackedWidget, QVBoxLayout, QWidget)

from netdiag.engine import BASELINE, DIAGNOSIS, IDLE
from netdiag.ui import text as T
from netdiag.ui import theme
from netdiag.ui.screens.baseline_run import BaselineRunScreen
from netdiag.ui.screens.diagnosis import DiagnosisScreen
from netdiag.ui.screens.diagnosis_idle import DiagnosisIdleScreen
from netdiag.ui.screens.first_run import FirstRunScreen
from netdiag.ui.screens.home import HomeScreen
from netdiag.ui.prefs import Prefs
from netdiag.ui.screens.scan import ScanScreen
from netdiag.ui.screens.settings import SettingsScreen
from netdiag.ui.widgets.common import Header, Toast
from netdiag.ui.widgets.nav_rail import NavRail

LOCK_BASELINE = "진단 중에는 기준점을 측정할 수 없습니다. 진단을 먼저 중지하세요."
LOCK_DIAGNOSIS = "기준점 측정 중에는 진단할 수 없습니다."
# VPN 감시와 메인 측정은 함께 못 씀 (12-03 사용자 결정): 출구 서버를 켜면 메인 측정의 외부·통신사 ping 이 막힘
LOCK_VPN_BASELINE = "VPN 감시 중에는 기준점을 측정할 수 없습니다. 설정에서 VPN 감시를 끈 뒤 측정하세요."
LOCK_VPN_DIAGNOSIS = "VPN 감시 중에는 진단할 수 없습니다. 설정에서 VPN 감시를 끈 뒤 진단하세요."
# 감시는 멈췄지만 출구 서버를 켜 둔 때 (12-03): 외부 ping 이 터널을 타서 같은 이유로 막음
LOCK_VPNON_BASELINE = "VPN 이 켜져 있어 기준점을 측정할 수 없습니다. 설정에서 VPN 을 끈 뒤 측정하세요."
LOCK_VPNON_DIAGNOSIS = "VPN 이 켜져 있어 진단할 수 없습니다. 설정에서 VPN 을 끈 뒤 진단하세요."


COMPACT_OPEN_W = 780     # 처음 열 때 가로 (좁은 배치)


TRANSITION_MS = 320          # 왼쪽 바 전환: 휴대폰처럼 페이지째 위아래로 밀려 넘어감 (2026-11-25 사용자, 처음 0.2초 겹치기를 대신함)
# 속도 곡선: 처음 천천히 → 가운데 빠르게 → 끝 살짝 천천히 (11-25 사용자: '스프링 느낌'. 처음 빠른 OutCubic 0.32초를 대신함)


GLIDE_MS = 120                          # 휠로 끌 때 칸 사이를 이어 주는 시간 (11-25: 칸마다 뚝뚝 끊겨 보였음)
BLUR_OLD_AT, BLUR_NEW_UNTIL = 0.5, 0.7   # 떠나는 화면은 반쯤 넘어가면 다 흐림, 들어오는 화면은 70% 지점에서 선명 (11-25 사용자)


def soft_blur(pm, factor=7):
    """스냅샷을 흐리게: 절반 크기로 줄여 그 안에서 작게 줄였다 부드럽게 키우기를 두 번 (11-25: 원래 크기로 하면 150% 배율
    1896x1028 한 장 15ms 라 전환 시작이 멈칫. 다른 스레드로 돌려도 파이썬 잠금 때문에 화면 타이머가 기다려서 소용없었음).
    결과는 절반 해상도 그림 (그릴 때 선명한 그림 크기로 늘려 그림, ScreenFade._draw). 흐린 그림이라 해상도 차이는 안 보임."""
    from PySide6.QtCore import QSize
    if pm.isNull():
        return pm
    dpr = pm.devicePixelRatio()
    half = QSize(max(1, pm.width() // 2), max(1, pm.height() // 2))
    out = pm.scaled(half, Qt.IgnoreAspectRatio, Qt.FastTransformation)
    for f in (factor, max(2, factor // 2)):
        small = out.scaled(QSize(max(1, half.width() // f), max(1, half.height() // f)),
                           Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        out = small.scaled(half, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    return out


class ScreenFade(QWidget):
    """화면 전환 동안 진짜 화면 위에 덮는 그림 (이전 화면·새 화면 스냅샷). 진단 화면의 실시간 그래프를 직접 움직이면 버벅이기
    쉬워서 그림 두 장만 움직인다. 그동안에도 측정값은 뒤에서 계속 쌓이고, 끝나면 진짜 화면이 보인다. 마우스는 통과.
    휴대폰 페이지처럼 두 화면이 붙은 채로 같이 밀림 (11-25 사용자). direction: 아래 칸으로 = 1 (이전 화면은 위로 나가고 새 화면이
    아래에서 올라옴), 위 칸 = -1, 0 = 같은 줄이 아님(겹쳐 바뀜).
    흐림 (11-25 사용자): 떠나는 화면은 넘어갈수록 흐려지고(반쯤에서 다 흐림), 들어오는 화면은 흐린 채 들어와 선명해짐.
    interactive=True: 스스로 움직이지 않고 set_t 로 위치를 받음 (휠로 끌기), 놓으면 settle 로 끝까지 또는 제자리로."""

    def __init__(self, parent, old_pm, new_pm, direction, ms, done, on_step=None, interactive=False):
        from PySide6.QtCore import QEasingCurve, QVariantAnimation
        super().__init__(parent)
        self.old_pm, self.new_pm, self.dir, self._done, self._on_step = old_pm, new_pm, direction, done, on_step
        self.old_blur, self.new_blur = soft_blur(old_pm), soft_blur(new_pm)
        self.t = 0.0
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        # 불투명: 장면마다 아래 진짜 화면까지 다시 그리지 않게 (안 그러면 진단 화면이 장면마다 30ms, 11-25 측정)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setGeometry(parent.rect())
        self.anim = QVariantAnimation(self)
        self.anim.valueChanged.connect(self._step)
        self._then = None                        # 움직임이 끝나면 부를 것 (자동 전환 = finish, 끌다 놓음 = settle 의 then)
        self.anim.finished.connect(lambda: self._then() if self._then else None)
        self.show()
        self.raise_()
        if not interactive:
            self.anim.setStartValue(0.0)
            self.anim.setEndValue(1.0)
            self.anim.setDuration(ms)
            self.anim.setEasingCurve(QEasingCurve.InOutCubic)
            self._then = self.finish
            # 시계는 첫 장면을 그린 뒤부터 (첫 장면은 창 전체를 처음 그려서 40~70ms. 그동안 시계가 돌면 움직임 앞부분이
            # 건너뛰어져 '툭' 끊겨 보였음, 11-25 측정). 첫 장면이 안 그려져도 0.1초 뒤엔 시작
            from PySide6.QtCore import QTimer
            self._pending = True
            QTimer.singleShot(100, self._start)

    def _start(self):
        if getattr(self, "_pending", False) and self._then is not None:
            self._pending = False
            self.anim.start()

    def _step(self, v):
        self.set_t(float(v))

    def set_t(self, t):
        self.t = max(0.0, min(1.0, t))
        if self._on_step:                        # 왼쪽 바 하이라이트도 같은 진행값으로 (따로 타이머를 안 씀)
            self._on_step(self.t)
        self.update()

    def _move(self, target, ms, curve, then):
        """지금 위치에서 target 으로 ms 동안. 목표를 바꾸는 동안은 값이 나가지 않게 막음
        (11-25: 끝난 애니메이션에 새 끝값을 넣는 순간 그 값을 한 번 내보내서, 한 장면 동안 목표 위치로 튀었다 돌아왔음)."""
        self.anim.blockSignals(True)
        self.anim.stop()
        self.anim.setStartValue(self.t)
        self.anim.setEndValue(float(target))
        self.anim.setDuration(max(1, ms))
        self.anim.setEasingCurve(curve)
        self.anim.blockSignals(False)
        self._then = then
        self.anim.start()

    def glide(self, target, ms):
        """(휠로 끄는 중) 휠 칸마다 뚝뚝 끊지 않고 지금 위치에서 target 으로 부드럽게 (새 칸이 오면 거기서 다시)."""
        from PySide6.QtCore import QEasingCurve
        self._move(target, ms, QEasingCurve.OutCubic, None)

    def settle(self, target, ms, then):
        """(휠로 끌다 놓음) 지금 위치에서 target(1 = 끝까지, 0 = 제자리)으로 간 뒤 then(). 천천히 출발해 빨라졌다 천천히 멈춤
        (11-25: 처음이 가장 빠른 곡선이었더니, 멈춰 있던 화면이 갑자기 튀어 나가 '멈췄다가 확 넘어감'으로 보였음)."""
        from PySide6.QtCore import QEasingCurve
        self._move(target, ms, QEasingCurve.InOutCubic, then)

    def _draw(self, p, sharp, blur, y, amount):
        p.setOpacity(1.0)
        p.drawPixmap(0, y, sharp)
        if amount > 0 and blur is not None:      # 흐린 그림은 절반 해상도: 선명한 그림과 같은 크기로 늘려 그림
            from PySide6.QtCore import QRectF
            ds = sharp.deviceIndependentSize()
            p.setOpacity(amount)
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawPixmap(QRectF(0, y, ds.width(), ds.height()), blur, QRectF(blur.rect()))
            p.setRenderHint(QPainter.SmoothPixmapTransform, False)

    def paintEvent(self, e):
        from PySide6.QtGui import QColor, QPainter
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(theme.BG))
        b_old = min(1.0, self.t / BLUR_OLD_AT)
        b_new = max(0.0, 1.0 - self.t / BLUR_NEW_UNTIL)
        if self.dir:
            h = self.height()
            y = round(self.dir * h * self.t)      # 둘이 붙어서 같이 밀림 (사이가 벌어지거나 겹치지 않게 같은 값에서)
            self._draw(p, self.old_pm, self.old_blur, -y, b_old)
            self._draw(p, self.new_pm, self.new_blur, self.dir * h - y, b_new)
        else:
            self._draw(p, self.old_pm, self.old_blur, 0, b_old)
            p.setOpacity(self.t)
            p.drawPixmap(0, 0, self.new_pm)
        p.end()
        if getattr(self, "_pending", False):
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, self._start)

    def finish(self):
        if self._done is None:
            return
        done, self._done = self._done, None
        self.anim.stop()
        if self._on_step:
            self._on_step(1.0)
        done(self)                               # 멈춰 둔 진짜 화면을 먼저 깨우고(_thaw)
        self.close_now()                         # 그다음 치움: 거꾸로면 한 장면 동안 빈 바탕이 번쩍였음 (11-25 '전환 직후 끊김')

    def close_now(self):
        self._then = None
        self.anim.stop()
        self.hide()
        self.deleteLater()


class MainWindow(QMainWindow):
    def __init__(self, controller, sim_scenarios=None, settings=None):
        super().__init__()
        self.ctl = controller
        self.engine = controller.engine
        self.setWindowTitle("VoltNet")
        # Windows: 제목 표시줄을 없애고 머리글이 그 자리 (창 버튼·끌기는 직접, 나머지 창 기능은 winframe 이 되살림)
        self.custom_frame = QGuiApplication.platformName() == "windows"
        if self.custom_frame:
            self.setWindowFlag(Qt.FramelessWindowHint, True)
        self.net_info, self.wifi, self.line = None, None, None
        self._closing = False
        self.tray = None                 # 알림 영역 아이콘 (attach_tray). 있으면 측정 중 X 는 창만 숨김
        self.quit_requested = False      # 아이콘 메뉴 '완전히 종료'
        self._baseline_done = False

        dur = controller.baseline_duration()
        self.first = FirstRunScreen(dur)
        self.home = HomeScreen(dur)
        T.configure(controller.cfg)
        self.base_run = BaselineRunScreen(controller.cfg)
        self.diag = DiagnosisScreen(controller.cfg, sim_scenarios, settings)
        self.idle = DiagnosisIdleScreen()
        self.idle.share_model(self.home.combo.model())      # 비교 기준 목록은 홈과 같은 것
        self.stack = QStackedWidget()
        # '탐색' (실험 기능: Wi-Fi 탐색·측정·갈아타기) 은 Engine 에 창구가 있을 때만 (11-22)
        self.scan = ScanScreen() if getattr(self.engine, "wifi", None) is not None else None
        self.prefs = Prefs(settings)                 # 설정 탭 값 (11-22). settings=None(테스트·캡처)이면 메모리에만
        self.settings_scr = SettingsScreen(self.prefs, wifi=self.scan is not None)
        self._auto_last = 0.0                        # 문제 발견 시 자동 탐색: 마지막으로 시작한 시각 (연달아 돌지 않게)
        self._auto_resume = False                    # 자동 탐색 때문에 멈춘 진단을 측정 뒤 다시 시작
        self._pending_switch = None
        self.screens = [w for w in (self.first, self.home, self.base_run, self.diag, self.idle, self.scan,
                                    self.settings_scr) if w]
        for w in self.screens:
            self.stack.addWidget(w)
        self.tab_of = {self.first: "base", self.base_run: "base", self.home: "home", self.diag: "diag", self.idle: "diag"}
        if self.scan:
            self.tab_of[self.scan] = "scan"
        self.tab_of[self.settings_scr] = "settings"
        self._rescan = False
        self.header = Header("Wi-Fi 확인 중…")   # 창 전체에 하나 (11-22: 화면마다 있던 것을 합침)
        self.rail = NavRail(scan=self.scan is not None)
        shell = QWidget()
        col = QVBoxLayout(shell)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        col.addWidget(self.header)
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(self.rail)
        body.addWidget(self.stack, 1)
        col.addLayout(body, 1)
        self.shell = shell
        self.setCentralWidget(shell)
        show_caption = self.custom_frame or QGuiApplication.platformName() == "offscreen"   # 캡처 화면에도 보이게
        self.header.caption.setVisible(show_caption)
        self.toast = Toast(self)
        self._base_result = False                # 기준점 탭: 측정 결과를 아직 보여 주는 중 (다른 탭으로 가면 풂)

        # 왼쪽 바
        self.rail.selected.connect(lambda tab: self._by_user(self.go, tab))
        self.rail.settingsClicked.connect(lambda: self._by_user(self._open_settings))
        # 왼쪽 바를 눌러 오갈 때 애니메이션 (2026-11-25): 실제 실행 + Windows '애니메이션 효과' 켜짐일 때만.
        # 테스트·캡처(settings=None)는 0 (바로 바뀜, 화면 확인이 흔들리지 않게)
        from netdiag.ui.winframe import animations_enabled
        self.anim_ms = TRANSITION_MS if settings is not None and animations_enabled() else 0
        self._user_nav = False
        self._fade = None
        # 끝까지 내린 뒤 휠을 더 굴리면 다음 칸으로 (11-25 사용자, scroll_nav). 앱 전체 휠을 가로채 보기만 함 (막지 않음)
        from PySide6.QtCore import QTimer
        from netdiag.ui.scroll_nav import OverscrollDrag
        self._drag = OverscrollDrag()
        self._peek = None                        # 휠로 끄는 중: {"tab", "fade"}
        self._release = QTimer(self)             # 휠이 멈추면 '놓은 것'
        self._release.setSingleShot(True)
        self._release.timeout.connect(self._drag_release)
        from netdiag.ui.widgets.common import ComboWheelPass
        self._combo_wheel = ComboWheelPass()      # 드롭다운 위 휠은 선택을 바꾸지 않고 화면 스크롤로 (11-25 사용자)
        self._combo_wheel.attach(self)
        # 휠은 스크롤이 끝에 닿아 못 움직이면 부모로 올라와 이 창의 wheelEvent 까지 온다 (아직 움직이면 안 옴) → 그것만 셈.
        # 스크롤이 실제로 움직인 때는 스크롤바 신호로만 앎 (앱 전체 이벤트를 가로채면 모든 그리기마다 파이썬이 불려 느려졌음:
        # 빠른 테스트 3분 → 17분)
        from PySide6.QtWidgets import QAbstractScrollArea
        for scr in self.screens:
            for sa in scr.findChildren(QAbstractScrollArea):
                sa.verticalScrollBar().valueChanged.connect(self._scrolled)
        self.settings_scr.prefChanged.connect(self._pref_changed)
        self.settings_scr.adapterRefresh.connect(self._check_adapter)
        self.settings_scr.helperAction.connect(self._helper_action)
        if hasattr(self.settings_scr, "vpnToggled"):
            self.settings_scr.vpnToggled.connect(self._vpn)
            self.settings_scr.vpnOff.connect(self._vpn_off)

        # 화면 -> 명령
        self.first.startBaseline.connect(lambda name: self.ctl.start_baseline(name))
        self.first.diagnoseWithoutBaseline.connect(lambda: self.ctl.start_diagnosis(None))
        self.home.startDiagnosis.connect(self._start_diagnosis)
        self.home.choiceChanged.connect(self._sync_idle)
        self.idle.startDiagnosis.connect(self._start_diagnosis)
        self.idle.picked.connect(self._idle_picked)
        self.home.hideBaseline.connect(self._hide_baseline)
        self.home.favoriteToggled.connect(self._toggle_favorite)
        self.base_run.stopRequested.connect(self._stop_baseline)
        self.base_run.goDiagnosis.connect(lambda: self._start_diagnosis(None))
        self.base_run.goHome.connect(self.show_start)
        self.base_run.retry.connect(self.show_new_baseline)
        self.diag.stopRequested.connect(self._stop_diagnosis)
        self.diag.recheckRequested.connect(self._recheck)
        self.diag.baselineChangeRequested.connect(self._change_baseline)
        self.diag.simScenario.connect(self.ctl.set_sim_scenario)
        self._adapter_seen = None                    # 마지막으로 본 외장 (다시 꽂힘 감지)
        if self.scan:                                # 지난번에 외장이 뽑혀 못 되돌린 설정 정리 (11-23, 앱을 켤 때)
            from PySide6.QtCore import QTimer
            QTimer.singleShot(1000, self.engine.request_wifi_cleanup)
            QTimer.singleShot(1500, self.engine.request_wifi_adapter)   # 외장 상태도 한 번 (뒤에 꽂히면 '다시 꽂힘'으로 알아보게)
        if self.scan and self.prefs.get("switch/dual"):     # 지난번에 켜 둔 예비 자동 전환
            from PySide6.QtCore import QTimer
            QTimer.singleShot(1500, lambda: self._dual(True))
        if self.scan:
            self.scan.refreshRequested.connect(self._wifi_scan)
            self.scan.measureRequested.connect(self._wifi_measure)
            self.scan.switchRequested.connect(self._wifi_switch)
            self.scan.passwordRequested.connect(self._wifi_password)
            self.scan.copyRequested.connect(self._wifi_copy_password)
            self.scan.loginRequested.connect(self._wifi_login)
            self.scan.set_share(self.prefs.get("switch/share_band_password"))

        # controller -> 화면
        self.ctl.event.connect(self.on_event)
        self.ctl.toast.connect(self.toast.show_text)
        self.ctl.busy.connect(self._busy)
        self.ctl.baselineStarted.connect(self._baseline_started)
        self.ctl.baselineNeedsConfirm.connect(self._confirm_replace)
        self.ctl.startFailed.connect(lambda msg: self.toast.show_text(msg, "warn"))

        self.show_start()
        self._sync_state()
        self._fit_min_width()
        # 처음 가로 = 좁은 배치로 보기 좋은 폭 (11-22 사용자: 최소 폭 589px 는 너무 좁고 길쭉해 보임 -> 780px, 넓은 배치보다는 좁게).
        # 높이는 화면의 92%. 최소 폭은 그대로라 더 줄일 수 있음
        self._fit_screen(max(self.min_width, min(COMPACT_OPEN_W, self.wide_width - 1)))
        self.ctl.request_network_info()

    COMPACT_SCREENS = ("diag", "home", "base_run")

    def _set_compact(self, compact):
        """좁은 창 / 넓은 창 배치 (11-22 사용자 결정: 가로를 줄이고 세로로, 측정 지표는 접어 두고 펴서 봄.
        넓히면 예전 배치). 화면마다 set_compact."""
        self.compact = bool(compact)
        for name in self.COMPACT_SCREENS:
            scr = getattr(self, name)
            scr.set_compact(self.compact)
            # 배치 방향만 바뀐 위젯은 레이아웃이 기억한 크기(최소 폭)를 그대로 써서 좁아지지 않았음 -> 크기를 다시 계산하게
            for w in scr.findChildren(QWidget):
                w.updateGeometry()

    def _fit_min_width(self):
        """넓은 배치가 잘리지 않는 폭(wide_width)과 좁은 배치의 최소 폭(min_width)을 잰다. 창 최소 가로 = 좁은 배치.
        창이 wide_width 이상이면 넓은 배치, 아니면 좁은 배치 (resizeEvent). 배치를 바꿔도 최소 폭이 그대로라 왔다 갔다 하지 않음."""
        self._set_compact(False)
        self.wide_width = self._need_width()
        self._set_compact(True)
        self.min_width = self._need_width()
        self.setMinimumWidth(self.min_width)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        want = self.width() < getattr(self, "wide_width", 0)
        if getattr(self, "compact", None) is not None and want != self.compact:
            self._set_compact(want)

    def _need_width(self):
        """화면마다 스크롤 내용의 최소 폭 중 가장 큰 것 + 왼쪽 바 + 세로 스크롤바 (11-22: 더 줄이면 오른쪽이 잘리고
        가로 스크롤이 생겼음)."""
        need = 0
        for scr in self.screens:
            area = getattr(scr, "area", None)
            if area is not None:
                need = max(need, area.widget().minimumSizeHint().width() + area.verticalScrollBar().sizeHint().width())
            else:
                need = max(need, scr.minimumSizeHint().width())
        return self.rail.width() + need + 2

    # ------------------------------------------------------------------ 화면 전환 (왼쪽 바)
    def _by_user(self, fn, *a):
        """왼쪽 바를 사용자가 눌렀을 때만 전환 애니메이션 (측정이 끝나 저절로 바뀌는 화면은 바로)."""
        self._user_nav = True
        try:
            fn(*a)
        finally:
            self._user_nav = False

    def _show(self, w):
        """화면을 바꾸고 왼쪽 바의 고른 칸도 맞춤. 기준점 탭을 떠나면 끝난 측정 결과는 접음 (다음엔 이름 입력부터)."""
        if self.tab_of.get(w) != "base" and self.engine.state != BASELINE:
            self._base_result = False
        old = self.stack.currentWidget()
        animate = bool(self._user_nav and self.anim_ms and old is not None and old is not w and self.isVisible())
        if self._peek is not None:               # 휠로 끄는 중에 다른 전환: 끌던 것은 바로 거둠
            self._drag_cancel_now()
        if self._fade is not None:               # 빠르게 연달아 누름: 하던 전환은 바로 끝냄
            self._fade.finish()
        old_pm = old.grab() if animate else None
        self.stack.setCurrentWidget(w)
        self.rail.set_current(self.tab_of.get(w), follow=animate)
        if animate:
            order = list(self.rail.btns) + ["settings"]
            a, b = self.tab_of.get(old), self.tab_of.get(w)
            d = (order.index(b) > order.index(a)) - (order.index(b) < order.index(a)) \
                if a in order and b in order else 0
            w.layout().activate() if w.layout() else None
            new_pm = w.grab()
            self._freeze(w)                      # 덮여 있는 동안 진짜 화면은 안 그림 (실시간 그래프가 전환을 끊었음, 11-25)
            self._fade = ScreenFade(self.stack, old_pm, new_pm, d, self.anim_ms, self._fade_done,
                                    on_step=self.rail.follow_to)

    def _freeze(self, w):
        self._frozen = w
        w.setUpdatesEnabled(False)

    def _thaw(self):
        w, self._frozen = getattr(self, "_frozen", None), None
        if w is not None:
            w.setUpdatesEnabled(True)            # 다시 켜면 한 번 새로 그림 (그동안 쌓인 측정값까지)

    def _fade_done(self, fade):
        self._thaw()
        self.rail.end_follow()
        if self._fade is fade:
            self._fade = None

    def go(self, tab):
        """왼쪽 바 칸을 누름."""
        if tab == "home":
            self._refresh_home()
            self._show(self.home)
        elif tab == "diag":
            if self.engine.state == DIAGNOSIS:
                self._show(self.diag)
            else:
                self._refresh_home()             # 비교 기준 목록 (홈과 같은 것)
                self._show(self.idle)
        elif tab == "scan" and self.scan:
            self._show(self.scan)
            if self.scan.scan is None and not self.engine.wifi_busy:
                self._wifi_scan()
        elif tab == "base":
            if self.engine.state == BASELINE or self._base_result:
                self._show(self.base_run)
            elif self.stack.currentWidget() is not self.first:
                self.show_new_baseline()

    def show_start(self):
        """처음 화면: 기준점이 있으면 홈, 없으면 기준점 탭의 첫 실행 화면."""
        ov = self.engine.baseline_overview()
        if ov:
            self._refresh_home(ov)
            self._show(self.home)
        else:
            self.first.set_mode(first=True, count=0)
            self._prepare_name()
            self._show(self.first)

    def show_new_baseline(self):
        """기준점 탭의 이름 입력 화면 (결과 화면의 [다시 측정]도)."""
        self._base_result = False
        n = len(self.engine.baseline_overview())
        self.first.set_mode(first=n == 0, count=n)
        self._prepare_name()
        self._show(self.first)

    def _start_diagnosis(self, name):
        """홈·대기 화면의 [진단 시작]. 이미 진단 중이면 진단 화면으로만 (홈 버튼이 '진단 화면 보기')."""
        if self.engine.state == DIAGNOSIS:
            self._by_user(self._show, self.diag)
            return
        self._diag_by_user = True                # 시작되면 진단 화면으로 넘어갈 때도 바 클릭과 같은 애니메이션 (11-25 사용자)
        self.ctl.start_diagnosis(name)

    def _sync_idle(self):
        self.idle.sync_from(self.home.combo.currentIndex(), self.home.other_wifi())

    def _idle_picked(self, i):
        """대기 화면 드롭다운에서 고름 -> 홈에서 고른 것과 같게 (표의 고른 줄·주의 줄도)."""
        self.home.combo.setCurrentIndex(i)
        self.home._picked(i)

    def _sync_state(self):
        """측정 상태 -> 왼쪽 바 점, 화면별 막기 (측정은 한 번에 하나). VPN 감시가 켜져 있으면 기준점 측정·진단 시작을 막음."""
        st = self.engine.state
        kept = getattr(self, "_vpn_kept", None) and not getattr(self, "_vpn_on", False)
        vpn = (getattr(self, "_vpn_on", False) or bool(kept)) and st not in (DIAGNOSIS, BASELINE)
        lock_b, lock_d = (LOCK_VPNON_BASELINE, LOCK_VPNON_DIAGNOSIS) if kept else (LOCK_VPN_BASELINE, LOCK_VPN_DIAGNOSIS)
        self.rail.set_running("diag" if st == DIAGNOSIS else "base" if st == BASELINE else None)
        self.first.set_lock(LOCK_BASELINE if st == DIAGNOSIS else lock_b if vpn else None)
        self.home.set_lock("diagnosis" if st == DIAGNOSIS else "baseline" if st == BASELINE else "vpn" if vpn else None,
                           lock_d if vpn else None)
        self.idle.set_lock(LOCK_DIAGNOSIS if st == BASELINE else lock_d if vpn else None)

    def _set_subtitle(self, text):
        self.header.subtitle.setText(text)

    def _prepare_name(self):
        """기준점 이름 입력칸 준비: 이미 있는 이름(같은 이름 안내용). 추천 이름은 미리 채우지 않음 (설계 결정 2, 11-20)."""
        self.first.set_known({b["name"]: bool(b.get("experiment_sessions")) for b in self.engine.baseline_overview()})

    def _refresh_home(self, ov=None):
        ov = ov if ov is not None else self.engine.baseline_overview()
        match = self.engine.match_baseline(self.net_info) if self.net_info else None
        self.home.refresh(ov, match, self.net_info, self.wifi, self.engine.recent_diagnosis(), line=self.line)

    def _busy(self, busy):
        self.first.set_busy(busy)
        self.home.set_busy(busy)
        self.idle.set_busy(busy)
        self.diag.set_busy(busy)

    # ------------------------------------------------------------------ 이벤트
    def on_event(self, ev):
        t, d = ev.type, ev.data
        if t == "network_info":
            info = d.get("info")
            if not d.get("from_session") and not (info and info.ssid) and self.ctl.net_settling:
                self._set_subtitle("Wi-Fi 확인 중…")              # Wi-Fi 전환 중: 잠깐 '없음'이 와도 안내는 바꾸지 않음
                self.first.set_network("Wi-Fi 확인 중…")
                self._net_key = None
                return
            if d.get("info") is not None and not d.get("from_session"):
                self.net_info, self.wifi, self.line = d["info"], d.get("wifi"), d.get("line")
            line = (T.network_line(d.get("info"), d.get("wifi"), d.get("line")) if d.get("info")
                    else "Wi-Fi 연결 확인 실패")
            key = (line, getattr(info, "bssid", None), getattr(info, "gateway", None))
            if key == getattr(self, "_net_key", None):      # 30초 확인 등으로 같은 내용이 다시 오면 안 그림 (보던 화면 유지)
                return
            self._net_key = key
            self.first.set_network(line)
            self._set_subtitle(f"Wi-Fi · {line}" if info and info.ssid else line)   # 'Wi-Fi · Wi-Fi 연결 없음' 겹침 방지
            if self.stack.currentWidget() in (self.home, self.idle):
                self._refresh_home()
        elif t == "baseline_progress":
            self.base_run.on_progress(d["elapsed"], d["duration"])
        elif t == "baseline_window" and self.engine.state == BASELINE:
            self.base_run.on_window(d)
        elif t == "tick":                        # 보고 있는 탭과 상관없이 진행 중인 화면으로 (돌아왔을 때 그래프가 비지 않게)
            if self.engine.state == BASELINE:
                self.base_run.on_tick(d.get("items", []))
            elif self.engine.state == DIAGNOSIS:
                self.diag.on_event(ev)
        elif t == "baseline_done":
            self._baseline_done = True
            self.base_run.on_done(d["ok"], d["message"])
            self._sync_state()
        elif t == "diagnosis_started":
            self.diag.begin(self.engine.session_info(), self.engine.baseline_overview(), self.ctl.restart_before)
            self.ctl.restart_before = None
            self._sync_state()
            if getattr(self, "_diag_by_user", False):
                self._diag_by_user = False
                self._by_user(self._show, self.diag)
            else:
                self._show(self.diag)
        elif t == "network_change" and self.engine.state == DIAGNOSIS and d.get("new"):
            self._set_subtitle(f"Wi-Fi · {d['new']}")       # 진단 중 Wi-Fi 가 바뀌면 머리글도 (판정은 다시 시작)
        elif t in ("window", "verdict_change", "explanation"):
            if t == "verdict_change":
                self._maybe_auto_search(d["result"])
            self.diag.on_event(ev)
        elif t.startswith("dual_") and self.scan:
            self._on_dual(t, d)
        elif t.startswith("vpn_") and self.scan:
            self._on_vpn(t, d)
        elif t.startswith("wifi_") and self.scan:
            self._on_wifi(t, d)
        elif t == "stopped":
            self.diag.on_event(ev)
            if d.get("kind") == "baseline" and not self._baseline_done:
                self.base_run.on_done(False, "기준점 측정이 중단되었습니다. 기존 기준점은 유지됩니다.")
            self._sync_state()

    # ------------------------------------------------------------------ 설정 (11-22)
    def _open_settings(self):
        self._show(self.settings_scr)
        self._check_adapter()

    def _check_adapter(self):
        if self.scan and self.engine.request_wifi_adapter():
            self.settings_scr.set_adapter(None, None, checking=True)
        if self.scan and not self.engine.vpn_running():
            self.engine.request_vpn_options()

    def _pref_changed(self, key, value):
        if key == "ui/theme":
            self._retheme(value)
        elif key == "switch/dual":
            self._dual(bool(value))
        elif key == "switch/share_band_password" and self.scan:
            self.scan.set_share(bool(value))

    def _retheme(self, mode):
        """테마 바로 적용 (11-25, 예전엔 다시 시작해야 했음). 화면은 그대로 두고 색만 바꿈 (retheme.py)."""
        from netdiag.ui import retheme
        if not retheme.apply(mode):
            return
        self._style_frame()
        self.update()

    def _style_frame(self):
        """Windows 11 제목 표시줄 자리·테두리 색을 지금 테마로 (winframe. 안 되는 Windows 면 그대로)."""
        if self.custom_frame and getattr(self, "_framed", False):
            from netdiag.ui import theme
            from netdiag.ui.winframe import style_window
            style_window(int(self.winId()), theme.CARD, theme.TEXT, theme.BORDER)   # 각진 모서리·테두리 색

    def _dual(self, on):
        """예비 자동 전환 켜기/끄기 (설정 스위치, 시작할 때 저장값)."""
        if not self.scan:
            return
        if on:
            if self.engine.wifi_external() is None:
                self.settings_scr.set_dual_status("외장 어댑터가 인식되지 않아 켜지 않았습니다.", "warn")
                return
            if self.engine.start_dual():
                self.settings_scr.set_dual_status("켜는 중…")
        else:
            self.engine.stop_dual()
            self.settings_scr.set_dual_status("끄는 중… (전환돼 있으면 원래 Wi-Fi 로 되돌립니다)")

    def _dual_follow_adapter(self, adapter, error=None):
        """외장 어댑터를 뽑으면 예비 자동 전환을 멈추고, 다시 꽂으면 (설정이 켜져 있으면) 다시 켬 (11-23 자동 인식).
        VPN 감시도 외장을 뽑으면 멈춤 (12-03 사용자: 외장으로 넘기는 기능이라). 다시 꽂아도 자동으로 켜지 않음 (켜기는 저장 안 함)."""
        if not error and adapter is None and self.engine.vpn_running():
            self._vpn_unplugged = True
            self.engine.stop_vpn(keep_exit=True)     # 서버는 살아 있으니 VPN 은 켜 둠 (12-03 사용자 결정)
            self.settings_scr.set_vpn_status("외장 어댑터가 빠져 자동 넘기기를 멈추는 중… (VPN 은 켜 둡니다)", "warn")
        if error or not self.prefs.get("switch/dual"):
            return
        if adapter is None and self.engine.dual_running():
            self._dual_unplugged = True
            self.engine.stop_dual()
            self.settings_scr.set_dual_status("외장 어댑터가 빠져 멈췄습니다. 다시 꽂으면 켜집니다.", "warn")
        elif adapter is not None and not self.engine.dual_running() and getattr(self, "_dual_unplugged", False):
            self._dual_unplugged = False
            self._dual(True)

    def _on_dual(self, t, d):
        s = self.settings_scr
        if t == "dual_state":
            running = bool(d.get("running"))      # 도는 동안 갈아타기 설정·탐색 측정은 끔, 멈추면 원래대로 (11-23)
            self.settings_scr.set_dual_lock(running)
            self.settings_scr.set_vpn_lock(running)        # 같은 외장을 쓰는 VPN 감시도 (12-03)
            self.scan.set_locked(running or self.engine.vpn_running())
            if d.get("running"):
                self._dual_backup = None
                s.set_dual_status("켜짐 · 예비를 찾는 중")
            elif getattr(self, "_dual_unplugged", False):
                s.set_dual_status("외장 어댑터가 빠져 멈췄습니다. 다시 꽂으면 켜집니다.", "warn")
            elif d.get("error"):
                s.set_dual_status(f"멈춤 · {d['error']}", "warn")
                self.toast.show_text(f"예비 연결을 멈췄습니다: {d['error']}", "warn")
            else:
                s.set_dual_status("")
            server = getattr(self, "_vpn_after_dual", None)
            if not running and server:               # VPN 감시를 켜려고 예비 연결을 끈 것: 다 꺼졌으니 이제 켬
                self._vpn_after_dual = None
                s.set_vpn_status("")
                self._vpn(True)
            return
        if t != "dual_event":
            return
        kind, data = d.get("kind"), d.get("data") or {}
        watching = lambda: s.set_dual_status(           # noqa: E731
            f"켜짐 · 예비: {self._dual_backup} · 지켜보는 중" if getattr(self, "_dual_backup", None)
            else "켜짐 · 예비로 쓸 곳 없음 · 지켜보는 중", "ok")
        if kind == "backup":
            line = {False: "다른 회선", True: "같은 회선"}.get(data.get("same_line"), "")
            self._dual_backup = data.get("ssid", "") + (f" ({line})" if line else "")
            watching()
        elif kind == "watching":
            watching()
        elif kind == "search":
            s.set_dual_status("문제 확인 · 더 나은 Wi-Fi 를 찾는 중", "ok")
        elif kind == "refresh":
            s.set_dual_status("예비를 다시 고르는 중", "ok")
        elif kind == "switch":
            ssid = data.get("backup_ssid") or "예비 Wi-Fi"
            s.set_dual_status(f"예비 사용 중 · {ssid}", "ok")
            self._dual_notice("예비 Wi-Fi 로 전환", f"{ssid} (으)로 새 연결을 보냅니다. 원래 Wi-Fi 가 회복되면 되돌립니다.")
        elif kind == "return":
            watching()
            self._dual_notice("원래 Wi-Fi 로 복귀", "원래 Wi-Fi 가 회복되어 되돌렸습니다.")
        elif kind == "hold":
            s.set_dual_status("기준점 측정 중이라 멈춤")

    # ------------------------------------------------------------------ VPN 감시 (설정 'VPN', 12-03)
    def _vpn(self, on):
        """VPN 감시 켜기/끄기 (설정 스위치. 저장 안 함: 다시 켤 때 자동으로 켜지 않음)."""
        s = self.settings_scr
        if not self.scan:
            return
        if on:
            server = s.selected_vpn_server()
            if self.engine.wifi_external() is None:     # 외장으로 넘기는 기능이라 내장만 있으면 켜지 않음 (12-03 사용자)
                s.set_vpn_running(False)
                s.set_vpn_status("외장 어댑터가 인식되지 않아 켜지 않았습니다.", "warn")
                return
            if not server:
                s.set_vpn_running(False)
                s.set_vpn_status("출구 서버를 먼저 고르세요.", "warn")
                return
            # 메인 측정과 함께 못 씀 (12-03 사용자 결정): 출구 서버를 켜면 메인 측정의 외부·통신사 ping 이 막혀
            # 틀린 기준점이 저장되고 진단이 오판함. 반대쪽(VPN 감시 중 측정 시작)은 _sync_state 가 막음
            st = self.engine.state
            if st != IDLE or self.ctl.starting:
                s.set_vpn_running(False)
                s.set_vpn_status("기준점 측정 중에는 VPN 감시를 켤 수 없습니다. 측정이 끝난 뒤 켜세요." if st == BASELINE
                                 else "진단 중에는 VPN 감시를 켤 수 없습니다. 진단을 먼저 중지하세요." if st == DIAGNOSIS
                                 else "측정을 시작하는 중이라 켜지 않았습니다.", "warn")
                return
            if self.engine.dual_running():
                # 같은 외장을 쓰는 예비 연결은 끄고 켬 (12-03 사용자: 예비 연결이 켜진 채로 VPN 감시가 왜 안 켜지는지 몰랐음.
                # VPN 감시는 예비 연결 기능 없이 외장을 바로 씀)
                if not self._ask("VPN 감시 켜기", "예비 연결이 켜져 있습니다. 둘 다 같은 외장 어댑터를 써서 함께 켤 수 없습니다.\n"
                                 "예비 연결을 끄고 VPN 감시를 켜시겠습니까?", "예비 연결 끄고 켜기", "취소"):
                    s.set_vpn_running(False)
                    return
                s.turn_dual_off()
                self._vpn_after_dual = server
                self.engine.stop_dual()
                s.set_vpn_running(False)
                s.vpn.setEnabled(False)
                s.set_vpn_status("예비 연결을 끄는 중… 끝나면 VPN 감시를 켭니다")
                s.set_dual_status("끄는 중… (전환돼 있으면 원래 Wi-Fi 로 되돌립니다)")
                return
            if not self.engine.start_vpn(server):
                s.set_vpn_running(False)
                busy = "예비 연결이 켜져 있어" if self.engine.dual_running() else "다른 작업 중이라"
                s.set_vpn_status(f"{busy} 켜지 않았습니다.", "warn")
                return
            s.set_vpn_running(True)
            s.set_vpn_status(f"켜는 중… ({server} 까지 응답 확인)")
        else:
            self.engine.stop_vpn()
            s.set_vpn_status("끄는 중… (예비에 있으면 되돌리고 출구 서버를 끕니다)")

    def _vpn_off(self):
        """설정 [VPN 끄기] · 알림 영역 메뉴: 감시가 멈춘 뒤 켜 둔 출구 서버를 끔."""
        if self.engine.vpn_off():
            self.settings_scr.set_vpn_off_busy()

    def _on_vpn(self, t, d):
        s = self.settings_scr
        if t == "vpn_options":
            s.set_vpn_options(d.get("data"), d.get("error"))
            return
        if t == "vpn_state":
            running = bool(d.get("running"))      # 도는 동안 예비 연결·탐색 측정은 막음 (같은 외장 어댑터)
            s.set_vpn_running(running)
            self.scan.set_locked(running or self.engine.dual_running())
            self._vpn_on = running                # 도는 동안 기준점 측정·진단 시작도 막음 (홈·진단 대기·기준점 화면)
            kept = None if running else d.get("kept")   # 감시는 멈췄지만 출구 서버를 켜 둠 (12-03): 켜 둔 동안도 측정 막음
            self._vpn_kept = kept
            s.set_vpn_kept(kept)
            self._sync_state()
            if running:
                self._vpn_info = {"server": d.get("server"), "backup": None}
                self._vpn_unplugged = False
            elif d.get("off"):                    # [VPN 끄기] 결과
                if d.get("error"):
                    s.set_vpn_status(f"VPN 을 끄지 못했습니다 · {d['error']}", "warn")
                    self.toast.show_text(f"VPN 을 끄지 못했습니다: {d['error']}", "warn")
                else:
                    s.set_vpn_status("")
                    self.toast.show_text("VPN(출구 서버)을 껐습니다.")
            elif getattr(self, "_vpn_unplugged", False):
                self._vpn_unplugged = False
                if kept:
                    s.set_vpn_status("외장 어댑터가 빠져 자동 넘기기를 멈췄습니다. VPN 은 계속 켜져 있습니다. "
                                     "다시 꽂은 뒤 VPN 감시를 켜세요.", "warn")
                    self.toast.show_text("외장 어댑터가 빠져 자동 넘기기를 멈췄습니다. VPN 은 계속 켜져 있습니다.", "warn")
                    # 창을 안 보고 있으면 Windows 알림 (12-03 사용자: 백그라운드에서 멈춘 걸 모르면 감시 없이 쓰게 됨)
                    self.notify("VPN 감시를 멈췄습니다", "외장 어댑터가 빠져 자동 넘기기를 멈췄습니다. VPN 은 계속 켜져 있습니다.",
                                warn=True)
                else:
                    s.set_vpn_status("외장 어댑터가 빠져 멈췄습니다. 출구 서버도 껐습니다. 다시 꽂은 뒤 켜세요.", "warn")
                    self.toast.show_text("외장 어댑터가 빠져 VPN 감시를 멈췄습니다.", "warn")
                    self.notify("VPN 감시를 멈췄습니다", "외장 어댑터가 빠져 멈추고 출구 서버를 껐습니다.", warn=True)
            elif d.get("error"):
                s.set_vpn_status(f"멈춤 · {d['error']}", "warn")
                self.toast.show_text(f"VPN 감시를 멈췄습니다: {d['error']}", "warn")
                self.notify("VPN 감시를 멈췄습니다", d["error"], warn=True)
            else:
                s.set_vpn_status("")
                self.toast.show_text("VPN 감시를 끄고 출구 서버를 껐습니다.")
            return
        if t != "vpn_event":
            return
        kind, data = d.get("kind"), d.get("data") or {}
        info = getattr(self, "_vpn_info", None) or {}
        server = info.get("server") or data.get("server") or "출구 서버"
        if kind == "start":
            info["backup"] = data.get("backup_ssid")
            info["no_backup"] = data.get("no_backup")
            self._vpn_info = info
            if info["no_backup"]:
                # 넘길 수 없는 상태 (외장이 Wi-Fi 에 안 붙음·도우미 못 띄움): 조용히 지켜보기만 하지 않고 알림 (12-03 최종 점검)
                title, text = "VPN 감시: 예비로 넘길 수 없습니다", f"{info['no_backup']}. 회선을 지켜보기만 합니다."
                self.toast.show_text(f"{title} · {text}", "warn")
                self.notify(title, text, warn=True)
        backup = info.get("backup")
        tail = f" · 예비: {backup}" if backup else " · 예비 없음 (넘기지 않음)" if info.get("no_backup") else ""
        if kind == "poll" and data.get("state") == "base":
            left = max(0, int((data.get("base_sec") or 120) - (data.get("elapsed") or 0)))
            s.set_vpn_status(f"켜짐 · {server} · 평소 상태 재는 중 ({left}초 남음){tail}", "ok")
        elif kind == "base":
            s.set_vpn_status(f"켜짐 · {server} · 지켜보는 중{tail}", "ok")
        elif kind == "poll":
            st = data.get("state")
            text = {"primary": "지켜보는 중", "backup": f"예비 사용 중 · {backup or '예비 Wi-Fi'}",
                    "try_switch": "예비로 넘겨서 확인 중", "try_return": "원래 Wi-Fi 로 돌아와 확인 중"}.get(st, "지켜보는 중")
            s.set_vpn_status(f"켜짐 · {server} · {text}" + (tail if st == "primary" else ""), "ok")
        elif kind == "switch" and data.get("done"):
            self._dual_notice("VPN: 예비 Wi-Fi 로 넘김",
                              f"지금 Wi-Fi 의 회선이 나빠 {backup or '예비 Wi-Fi'} 로 넘겼습니다. 연결은 끊기지 않습니다.")
        elif kind == "switch" and data.get("can_switch"):
            # 넘기려 했는데 못 넘김 (터널이 안 옮겨 감 등): 회선은 나쁜데 그대로라 알림 (12-03 사용자)
            title, text = "VPN: 예비로 넘기지 못했습니다", "지금 Wi-Fi 의 회선이 나쁜데 예비로 옮기지 못했습니다. 잠시 뒤 다시 시도합니다."
            self.toast.show_text(f"{title}: {text}", "warn")
            self.diag.timeline.add(title, text)
            self.notify(title, text, warn=True)
        elif kind == "return" and data.get("done"):
            self._dual_notice("VPN: 원래 Wi-Fi 로 복귀", "예비 Wi-Fi 가 응답하지 않아 원래 Wi-Fi 로 되돌렸습니다."
                              if data.get("forced") else "예비에서 원래 Wi-Fi 로 되돌렸습니다.")
        elif kind == "alert":
            # 문제로 판단했지만 넘길 곳이 없음 (예비 없음·예비가 응답 안 함): 넘긴 척하지 않고 알리기만
            title = "VPN: 회선이 나쁘지만 넘기지 않았습니다"
            text = f"{data.get('kind_ko') or '문제'}로 보입니다. {data.get('why') or '넘길 예비가 없습니다'}."
            self.toast.show_text(f"{title} · {text}", "warn")
            self.diag.timeline.add(title, text)
            self.notify(title, text, warn=True)

    def should_notify(self):
        """Windows 알림을 보낼 때인지: 창이 숨었거나 최소화됐거나 다른 창을 보고 있을 때 (11-23)."""
        return self.isHidden() or self.isMinimized() or not self.isActiveWindow()

    def notify(self, title, text, warn=False):
        """창을 안 보고 있을 때 Windows 알림 (설정 'Windows 알림'이 켜져 있고 알림 영역 아이콘이 있을 때). 보냈으면 True."""
        if not self.tray or not self.prefs.get("run/notify") or not self.should_notify():
            return False
        from PySide6.QtWidgets import QSystemTrayIcon
        self.tray.notify(title, text, QSystemTrayIcon.Warning if warn else QSystemTrayIcon.Information)
        return True

    def _dual_notice(self, title, text):
        """전환·복귀: 알림 + 판정 기록 한 줄 (창을 안 보고 있으면 Windows 알림)."""
        self.toast.show_text(f"{title}: {text}")
        self.diag.timeline.add(title, text)
        self.notify(title, text)

    def _helper_action(self, action):
        guid = (self.settings_scr.adapter or {}).get("guid")
        if action == "install" and not guid:
            return
        if self.engine.request_wifi_helper(action, guid):
            self.settings_scr.set_helper_busy(True)
            self.toast.show_text("관리자 권한 확인 창에서 '예'를 누르세요.")

    # ------------------------------------------------------------------ 탐색 (실험 기능)
    def _wifi_scan(self):
        if self.engine.request_wifi_scan():
            self.scan.set_busy("scan")

    AUTO_SEARCH_COOLDOWN_SEC = 300               # 자동 탐색을 한 번 한 뒤 이만큼은 다시 안 함 (문제가 이어져도 측정을 반복하지 않게)

    def _maybe_auto_search(self, r):
        """문제 발견 시 자동 탐색 (설정, 11-23 사용자 결정. 원클릭 버튼 대신): 확정 판정이 문제로 바뀌면 바로 빠른 측정.
        '측정 후 자동 전환'도 켜져 있으면 더 나은 곳으로 확인 없이 전환. 바꿔도 소용없는 판정(정상·내 트래픽 포화)은 빼고,
        예비 연결이 켜져 있으면 그쪽이 맡음 (VPN 감시가 켜져 있어도 건너뜀: 같은 외장을 쓰고, 감시가 넘김을 맡음).
        외장이 없으면 진단을 멈추고 지금 어댑터로 잰 뒤 진단을 다시 시작."""
        import time as _t
        from netdiag.analysis.rules import NORMAL, OWN_TRAFFIC, WARMUP
        from netdiag.engine import DIAGNOSIS as _D
        if not self.scan or not self.prefs.get("switch/auto_search") or r.verdict in (NORMAL, OWN_TRAFFIC, WARMUP) \
                or self.scan.locked:
            return
        if self.engine.dual_running() or self.engine.vpn_running() or self.engine.wifi_busy \
                or _t.time() - self._auto_last < self.AUTO_SEARCH_COOLDOWN_SEC:
            return
        if self.engine.experiment_running():     # 다른 창에서 실험 중이면 진단을 멈추거나 Wi-Fi 를 바꾸지 않음 (11-23)
            return
        self._auto_last = _t.time()
        from netdiag.ui import text as T
        msg = f"{T.verdict_name(r.verdict)} · 주변 Wi-Fi 를 측정합니다."
        self.toast.show_text(msg)
        self._auto_flow = True                   # 이 자동 탐색의 결과도 Windows 알림으로
        self.notify("더 나은 Wi-Fi 를 찾는 중", msg)
        # 진단을 멈추면 판정을 못 읽으므로 넘긴다 (12-02). 회선 문제 + 내장만 + 기억상 모두 같은 회선이면 재지 않음 (끊김만 생김)
        auto = dict(confirm=False, verdict=r.verdict, skip_if_same_line=True)
        if self.engine.wifi_external() is None and self.engine.state == _D:
            self._auto_resume = True
            self.ctl.stop(then=lambda: self._wifi_measure(**auto))
            return
        self._wifi_measure(**auto)

    def _wifi_measure(self, confirm=True, verdict=None, skip_if_same_line=False):
        from netdiag.engine import BASELINE as _B, DIAGNOSIS as _D
        if self.engine.state == _B:
            self.toast.show_text("기준점 측정 중에는 측정할 수 없습니다.", "warn")
            return
        ext = self.engine.wifi_external()            # 누를 때 확인 (스캔 뒤 외장을 뽑거나 꽂았을 수 있음)
        if not ext:
            if self.engine.state == _D:
                self.toast.show_text("진단 중에는 외장 어댑터 없이 측정할 수 없습니다. 진단을 멈춘 뒤 측정하세요.", "warn")
                return
            if confirm and not self._ask("빠른 측정", "후보 Wi-Fi 에 잠깐씩 연결해 잽니다. 측정하는 동안 인터넷이 잠깐씩 끊깁니다.\n"
                             "측정하시겠습니까?", yes="측정"):
                return
        self.scan.clear_measured()
        if self.engine.request_wifi_measure(share_password=self.prefs.get("switch/share_band_password"),
                                            verdict=verdict, skip_if_same_line=skip_if_same_line):
            self.scan.set_busy("measure")

    def _ask_password(self, ssids):
        """비밀번호 입력 창. 저장을 누르면 비밀번호, 취소면 None (테스트는 바꿔 끼움)."""
        from netdiag.ui.screens.scan import PasswordDialog
        dlg = PasswordDialog(ssids, self)
        return dlg.password() if dlg.exec() else None

    def _wifi_password(self, items):
        """고른 Wi-Fi 들에 입력한 비밀번호 (탐색 목록 우클릭·[비밀번호 적용], 11-23)."""
        pw = self._ask_password([s for s, _ in items])
        if pw is not None and self.engine.request_wifi_passwords(items, password=pw):
            self.scan.set_busy("password")

    def _ask_login(self, ssids, extra=()):
        """아이디·비밀번호 입력 창. 저장을 누르면 (아이디, 비밀번호[, 다른 대역에도 넣을지]), 취소면 None (테스트는 바꿔 끼움).
        extra: 같은 이름의 다른 대역 SSID 들 (있으면 체크칸)."""
        from netdiag.ui.screens.scan import PasswordDialog
        dlg = PasswordDialog(ssids, self, login=True, extra=extra)
        return (*dlg.login(), dlg.include_extra()) if dlg.exec() else None

    def _wifi_login(self, items):
        """고른 학교·회사 Wi-Fi 에 아이디·비밀번호 (11-23)."""
        from netdiag.experimental.creds import login_siblings
        names = [s for s, _ in items]
        extra = login_siblings(((self.scan.scan or {}).get("rows")) or [], names)
        got = self._ask_login(names, [s for s, _ in extra]) if extra else self._ask_login(names)
        also = extra if got and len(got) > 2 and got[2] else []
        if got and self.engine.request_wifi_passwords(items, password=got[1], username=got[0], extra=also):
            self.scan.set_busy("password")

    def _wifi_copy_password(self, items, source):
        """고른 Wi-Fi 들에 저장된 Wi-Fi(source)와 같은 비밀번호."""
        if self.engine.request_wifi_passwords(items, source=source):
            self.scan.set_busy("password")

    def _wifi_switch(self, best):
        if not best:
            return
        ext = self.engine.wifi_external()            # 누를 때 확인 (스캔 뒤 외장을 뽑거나 꽂았을 수 있음)
        text = f"{best['ssid']}(으)로 갈아타시겠습니까?" + ("" if ext else "\n갈아타는 동안 인터넷이 몇 초 끊길 수 있습니다.")
        if not self._ask("갈아타기", text, yes="갈아타기"):
            return
        if self.engine.request_wifi_switch(best):
            self.scan.set_busy("switch")

    def _on_wifi(self, t, d):
        if t == "wifi_progress":
            if d.get("step") is not None:            # 빠른 측정 단계 (줄 상태·위쪽 요약)
                self.scan.set_step(d["step"])
            else:
                self.scan.set_progress(d.get("text", ""))
        elif t == "wifi_scan":
            if d.get("error"):
                self.scan.show_error(f"Wi-Fi 목록을 읽지 못했습니다: {d['error']}")
            else:
                self.scan.set_scan(d["data"])
        elif t == "wifi_measured":
            if d.get("error"):
                self.scan.show_error(d["error"])
            elif (d.get("data") or {}).get("skipped") == "same_line":
                # 자동 탐색을 건너뜀: 후보를 빼지는 않았으니(11-21 결정) 사용자가 빠른 측정으로 직접 잴 수 있음
                self._auto_flow = False
                self.scan.clear_measured()
                msg = ("주변 Wi-Fi 가 모두 지난번에 지금과 같은 회선이라 자동 탐색을 건너뛰었습니다. "
                       "직접 재려면 탐색에서 빠른 측정을 누르세요.")
                self.toast.show_text(msg)
                self.notify("갈아탈 곳이 없을 가능성이 높습니다", msg)
            else:
                self.scan.set_measured(d["data"])
                if any(r.get("password_removed") for r in d["data"].get("results") or []):
                    self._rescan = True           # 지운 비밀번호 -> 목록에서 다시 '비밀번호 필요'
                dec = d["data"].get("decision") or {}
                if self.prefs.get("switch/auto_after_measure") and not self.scan.locked and dec.get("switch") \
                        and dec.get("best"):
                    self._pending_switch = dec["best"]      # 측정 작업이 끝나면(wifi_idle) 바로 갈아타기
                elif getattr(self, "_auto_flow", False):    # 자동 탐색 결과 (전환은 안 함)
                    self._auto_flow = False
                    if dec.get("switch") and dec.get("best"):
                        self.notify("더 나은 Wi-Fi 가 있습니다", f"{dec['best']['ssid']} · 탐색에서 전환할 수 있습니다.")
                    else:
                        self.notify("더 나은 Wi-Fi 를 찾지 못했습니다", "지금 Wi-Fi 를 그대로 씁니다.")
            if d.get("error"):
                self._auto_flow = False
        elif t == "wifi_password":
            data = d.get("data") or {}
            done, failed = data.get("ssids") or [], data.get("failed") or []
            if done:
                who = f"‘{done[0]}’" if len(done) == 1 else f"Wi-Fi {len(done)}개"
                src = f" (‘{data['source']}’ 와 같은 비밀번호)" if data.get("source") else ""
                what = "아이디·비밀번호" if data.get("login") else "비밀번호"
                self.toast.show_text(f"{who} {what}를 저장했습니다{src}. 빠른 측정에서 연결을 확인합니다.")
                self.scan.clear_selection()
                self._rescan = True               # 끝나면(wifi_idle) 목록을 새로 (이제 후보)
            if d.get("error") or failed:
                self.scan.show_error(d.get("error") or " / ".join(f"{s}: {w}" for s, w in failed))
        elif t == "wifi_switched":
            data = d.get("data") or {}
            auto, self._auto_flow = getattr(self, "_auto_flow", False), False
            if d.get("error") or not data.get("ok"):
                self.scan.show_error(d.get("error") or f"{data.get('ssid')}(으)로 갈아타지 못했습니다. 원래 네트워크로 돌아왔습니다.")
                if auto:
                    self.notify("Wi-Fi 를 바꾸지 못했습니다", "원래 Wi-Fi 로 돌아왔습니다.", warn=True)
            else:
                self.toast.show_text(f"{data['ssid']}(으)로 갈아탔습니다.")
                if auto:
                    self.notify("더 나은 Wi-Fi 로 전환했습니다", data["ssid"])
                self.scan.clear_measured()
                self._rescan = True               # 끝나면(wifi_idle) 목록을 새로
                self.ctl.request_network_info()
        elif t == "wifi_adapter":
            self.settings_scr.set_adapter(d.get("adapter"), d.get("helper"), error=d.get("error"),
                                          problems=d.get("problems") or [])
            self._driverless_notice(d.get("problems") or [])
            self._dual_follow_adapter(d.get("adapter"), d.get("error"))
            if not d.get("error"):
                now = (d.get("adapter") or {}).get("guid")
                if now and self._adapter_seen is False:      # 다시 꽂힘 -> 못 되돌린 설정 정리
                    self.engine.request_wifi_cleanup()
                self._adapter_seen = bool(now)
        elif t == "wifi_cleanup":
            r = d.get("data") or {}
            done = r.get("metrics", 0) + r.get("profiles", 0)
            if done:
                self.toast.show_text("지난번에 외장 어댑터가 빠져 못 되돌린 설정을 원래대로 돌렸습니다.")
            if r.get("vpn"):
                # 지난번에 프로그램이 강제로 끝나 켜진 채 남은 출구 서버 (모든 인터넷이 서버를 거치고 진단이 오판함)
                title, text = "VPN 출구 서버를 껐습니다", f"지난번에 프로그램이 갑자기 종료되어 켜진 채 남은 출구 서버({r['vpn']})를 껐습니다."
                self.toast.show_text(text)
                self.notify(title, text)
            elif r.get("vpn_left"):
                title = "VPN 출구 서버가 켜져 있습니다"
                text = f"지난번에 켠 출구 서버({r['vpn_left']})를 끄지 못했습니다. Tailscale 에서 출구 서버를 직접 끄세요."
                self.toast.show_text(text, "warn")
                self.notify(title, text, warn=True)
            self.settings_scr.pending_left = r.get("left_metrics", 0) + r.get("left_profiles", 0)
            if self.settings_scr.adapter is None:
                self.settings_scr.set_adapter(None, self.settings_scr.helper)
        elif t == "wifi_helper":
            data = d.get("data") or {}
            ok = not d.get("error") and data.get("ok")
            self.toast.show_text("완료했습니다." if ok else f"하지 못했습니다: {d.get('error') or data.get('why')}",
                                 "info" if ok else "warn")
            self._check_adapter()
        elif t == "wifi_idle":
            self.scan.set_busy(None)
            best, self._pending_switch = self._pending_switch, None
            if best and self.engine.request_wifi_switch(best):
                self.scan.set_busy("switch")
                return
            if self._auto_resume and d.get("kind") in ("measure", "switch"):   # 자동 탐색 때문에 멈춘 진단 다시 시작
                self._auto_resume = False
                self.ctl.start_diagnosis(None)
            if self._rescan:
                self._rescan = False
                self._wifi_scan()

    def _baseline_started(self, r):
        self._baseline_done = False
        self._base_result = True
        info = self.engine.session_info()
        self.base_run.start(r["name"], self.ctl.baseline_duration(), T.network_line(info["net"]) if info else "")
        self._sync_state()
        self._show(self.base_run)

    # ------------------------------------------------------------------ 확인 대화상자
    def _ask(self, title, text, yes="계속", no="취소"):
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(text)
        y = box.addButton(yes, QMessageBox.AcceptRole)
        box.addButton(no, QMessageBox.RejectRole)
        box.exec()
        return box.clickedButton() is y

    def _confirm_replace(self, typed, name, hidden=False):
        what = (f"목록에서 삭제한 ‘{name}’ 기준점의 기록이 남아 있습니다." if hidden else f"‘{name}’ 기준점이 이미 있습니다.")
        if self._ask("같은 이름의 기준점", f"{what}\n측정이 끝나면 기존 기록이 삭제되고 새 측정으로 교체됩니다. 계속하시겠습니까?"):
            self.ctl.start_baseline(typed, confirm_replace=True)

    def _toggle_favorite(self, name, on):
        self.ctl.set_favorite(name, on)
        self._refresh_home()                     # 순서가 바뀌므로 다시 그림 (실패해도 원래 상태로 되돌려 그림)

    def _hide_baseline(self, name):
        if self._ask("기준점 삭제", f"‘{name}’ 기준점을 목록에서 삭제하시겠습니까?\n\n삭제 후에는 진단에 사용되지 않으며, "
                     f"다시 사용하려면 10분간 새로 측정해야 합니다.", "삭제", "취소"):
            if self.ctl.hide_baseline(name):
                self.show_start()

    def _stop_baseline(self):
        if self._ask("기준점 측정 중단", "측정을 중단하시겠습니까? 기존 기준점은 유지됩니다.", "중단", "계속 측정"):
            self.base_run.stopping()
            self.ctl.stop()

    def _stop_diagnosis(self):
        """진단 중지 -> 진단 탭의 대기 화면 (11-22: 예전엔 시작 화면으로 갔음)."""
        self.diag.stopping()
        self.ctl.stop(then=self._after_diagnosis_stop)

    def _after_diagnosis_stop(self):
        self._sync_state()
        if self.stack.currentWidget() is self.diag:
            self.go("diag")

    def _recheck(self, before):
        self.diag.stopping()
        self.toast.show_text("같은 기준점으로 새 진단을 시작합니다 (첫 판정까지 약 1분).")
        self.ctl.restart_diagnosis(self.diag.current_name, before)

    def _change_baseline(self, name):
        if self._ask("비교 기준 변경", f"비교 기준을 ‘{name}’(으)로 변경하면 현재 진단을 종료하고 새 진단을 시작합니다. 계속하시겠습니까?"):
            self.diag.stopping()
            self.ctl.restart_diagnosis(name, None)
        else:
            self.diag.revert_combo()

    def showEvent(self, e):
        """처음 보일 때 Windows 11 제목 표시줄을 머리글과 같은 흰색 + 각진 모서리로 (winframe. 안 되는 Windows 면 그대로)."""
        super().showEvent(e)
        if not getattr(self, "_framed", False):
            self._framed = True
            if self.custom_frame:
                from netdiag.ui.winframe import enable_custom_frame
                enable_custom_frame(int(self.winId()))
                self._style_frame()

    def _driverless_notice(self, problems):
        """드라이버가 없는 USB 장치가 새로 보이면 한 번 알림 (11-23: 꽂았는데 아무 반응이 없어서 이유를 몰랐음)."""
        seen = getattr(self, "_driverless_seen", set())
        new = [p for p in problems if p.get("vid_pid") not in seen]
        self._driverless_seen = {p.get("vid_pid") for p in problems}     # 뽑으면 잊음 (다시 꽂으면 다시 알림)
        if not new:
            return
        from netdiag.experimental.devices import problem_text
        text = problem_text(new)
        self.toast.show_text(text, "warn")
        self.notify("외장 어댑터 드라이버 필요", text, warn=True)

    # ------------------------------------------------------------------ 휠로 다음·이전 칸 (11-25)
    def _scrolled(self, _v=None):
        import time
        self._drag.moved(time.monotonic())

    def wheelEvent(self, ev):
        """화면 안 어디서도 쓰지 않은 휠 (스크롤이 끝이거나 스크롤 없는 화면). 드롭다운 등이 쓴 휠은 여기 안 옴."""
        try:
            self._overscroll(ev)
        except Exception:                        # 화면 넘김은 덤 기능: 실패해도 그대로
            pass
        ev.ignore()

    def _target_widget(self, tab):
        """왼쪽 바 칸을 누르면 보일 화면 (go 와 같은 판단, 화면은 안 바꿈)."""
        if tab == "home":
            return self.home
        if tab == "diag":
            return self.diag if self.engine.state == DIAGNOSIS else self.idle
        if tab == "scan":
            return self.scan
        if tab == "base":
            return self.base_run if self.engine.state == BASELINE or self._base_result else self.first
        return None

    def _overscroll(self, ev):
        """끝에서 굴린 휠 → 다음(이전) 화면을 굴린 만큼 끌어올림 (scroll_nav)."""
        import time
        cur = self.stack.currentWidget()
        if not self.prefs.get("ui/wheel_nav") and self._peek is None:
            return                               # 설정에서 '휠로 화면 넘기기' 끔
        if cur is None or self._fade is not None or not self.anim_ms:
            return                               # 애니메이션을 끈 사용자는 끌기 없음 (바·방향키로 이동)
        pos = self.stack.mapFrom(self, ev.position().toPoint())
        if not self.stack.rect().contains(pos):
            return                               # 오른쪽 화면 위에서 굴린 것만 (왼쪽 바·머리글 X)
        dy = ev.angleDelta().y()
        if not dy:
            return
        direction = 1 if dy < 0 else -1
        self._drag.note(time.monotonic())        # 무시하는 신호도 '한 번의 굴림' 판단에는 셈 (관성으로 두 칸 넘지 않게)
        if self._peek is not None and self._peek.get("settling"):
            return                               # 놓아서 넘어가거나 돌아오는 중
        if self._peek is None:
            order = list(self.rail.btns)         # 홈 → 진단 → (탐색) → 기준점. 설정은 따로라 뺌
            tab = self.tab_of.get(cur)
            if tab not in order:
                return
            i = order.index(tab) + direction
            if not 0 <= i < len(order):
                return                           # 맨 위·맨 아래 칸
            target = self._target_widget(order[i])
            if target is None or target is cur:
                return
        now = time.monotonic()
        res = self._drag.push(direction, dy, now)
        if res is None:
            return
        t, started = res
        if started:
            cur_pm = cur.grab()
            if target in (self.home, self.idle):
                self._refresh_home()             # 바로 누를 때(go)처럼 목록을 새로 읽고 찍음 (넘어간 순간 내용이 바뀌지 않게)
            target.resize(self.stack.size())     # 아직 안 보인 화면도 지금 크기로 그려 둠
            if target.layout():
                target.layout().activate()
            fade = ScreenFade(self.stack, cur_pm, target.grab(), direction, 0, None,
                              on_step=self.rail.follow_to, interactive=True)
            self._freeze(cur)                    # 끄는 동안 아래 진짜 화면은 안 그림
            self._peek = {"tab": order[i], "fade": fade, "target": target}
            self.rail.peek(order[i])
        if t >= 1.0 or self._drag.auto():
            self._drag_release()                 # 많이 끌었으면 놓기를 기다리지 않고 바로 넘어감
        else:
            self._peek["fade"].glide(t, GLIDE_MS)
            self._release.start(int(self._drag.release_after() * 1000))

    def _drag_release(self):
        """휠을 놓음: 1/4 넘게 끌었으면 끝까지 넘어가고, 아니면 제자리로."""
        self._release.stop()
        pk = self._peek
        if pk is None:
            return
        go = self._drag.commit()
        pk["settling"] = True
        fade = pk["fade"]
        rest = (1.0 - fade.t) if go else fade.t
        fade.settle(1.0 if go else 0.0, int(self.anim_ms * max(0.35, rest)),
                    (lambda: self._drag_done(True)) if go else (lambda: self._drag_done(False)))

    def _drag_done(self, committed):
        import time
        pk, self._peek = self._peek, None
        self._drag.finish(time.monotonic(), committed)
        if pk is None:
            return
        self._thaw()                             # 진짜 화면을 먼저 깨우고 그다음 그림을 치움 (빈 바탕 번쩍임 방지)
        self.rail.end_follow()
        if committed:
            self.go(pk["tab"])                   # 진짜 화면 바꿈 (그림은 이미 끝 위치라 애니메이션 없이)
        pk["fade"].close_now()

    def _drag_cancel_now(self):
        self._release.stop()
        pk, self._peek = self._peek, None
        if pk is not None:
            import time
            self._thaw()
            pk["fade"].close_now()
            self.rail.end_follow()
            self._drag.finish(time.monotonic(), False)

    def nativeEvent(self, event_type, message):
        """Windows 메시지: 제목 표시줄 없애기(NCCALCSIZE), 끌기·크기 조절 영역 알려 주기(NCHITTEST),
        장치 꽂기·뽑기(WM_DEVICECHANGE) → 외장 어댑터 다시 확인 (드라이버가 없는 장치는 WLAN 알림이 안 와서, 11-23)."""
        if event_type == b"windows_generic_MSG" and self.scan is not None:
            from netdiag.ui.winframe import is_device_change
            if is_device_change(int(message)):
                self.ctl._mark_adapter_dirty()
        if self.custom_frame and event_type == b"windows_generic_MSG":
            from netdiag.ui.winframe import handle_message
            r = handle_message(int(message), self._hit_test)
            if r is not None:
                return True, r
        return super().nativeEvent(event_type, message)

    def _hit_test(self):
        """커서 위치 -> Windows 가 처리할 영역. 가장자리 = 크기 조절, 머리글의 빈 곳 = 끌기, 그 밖 = 앱."""
        from netdiag.ui import winframe as W
        pos = self.mapFromGlobal(QCursor.pos())
        x, y, w, h = pos.x(), pos.y(), self.width(), self.height()
        if not self.isMaximized():
            b = 6
            left, right, top, bottom = x < b, x >= w - b, y < b, y >= h - b
            for hit, code in (((top and left), W.HTTOPLEFT), ((top and right), W.HTTOPRIGHT),
                              ((bottom and left), W.HTBOTTOMLEFT), ((bottom and right), W.HTBOTTOMRIGHT),
                              (left, W.HTLEFT), (right, W.HTRIGHT), (top, W.HTTOP), (bottom, W.HTBOTTOM)):
                if hit:
                    return code
        header = self.header
        if not header.rect().contains(header.mapFrom(self, pos)):
            return W.HTCLIENT
        child = self.childAt(pos)
        while child is not None and child is not header:
            if isinstance(child, (QAbstractButton, QComboBox, QLineEdit)) or type(child).__name__ == "InfoIcon":
                return W.HTCLIENT                # 머리글 안의 버튼·드롭다운은 눌러야 하니 앱이 처리
            child = child.parentWidget()
        return W.HTCAPTION

    def changeEvent(self, e):
        """최대화하면 창이 테두리 두께만큼 화면 밖으로 나가서, 그만큼 안쪽으로 띄움. 창 버튼 그림(최대화/이전 크기)도 갱신."""
        super().changeEvent(e)
        from PySide6.QtCore import QEvent
        if e.type() == QEvent.WindowStateChange and self.custom_frame:
            m = 0
            if self.isMaximized():
                from netdiag.ui.winframe import frame_thickness
                m = round(frame_thickness(int(self.winId())) / self.devicePixelRatioF())
            self.shell.layout().setContentsMargins(m, m, m, m)
            for b in self.header.caption_btns:
                b.update()

    def _fit_screen(self, width, max_h=920, frac=0.92):
        """처음 크기: 가로 = width(최소 폭, 11-22), 세로 = 쓸 수 있는 화면의 92% (최대 920), 화면 가운데.
        11-21: 1360x920 고정이라 노트북(125% 배율, 1536x816)에서 아래가 화면 밖으로 나갔음."""
        from PySide6.QtGui import QGuiApplication
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            self.resize(width, max_h)
            return
        avail = screen.availableGeometry()
        w, h = width, min(max_h, int(avail.height() * frac))
        self.resize(w, h)
        self.move(avail.x() + (avail.width() - w) // 2, avail.y() + (avail.height() - h) // 2)

    # ------------------------------------------------------------------ 닫기
    def attach_tray(self, tray):
        """알림 영역 아이콘 연결. 창을 숨겨도 프로그램이 끝나지 않게 하고, 끝낼 때는 직접 quit."""
        self.tray = tray
        QApplication.instance().setQuitOnLastWindowClosed(False)

    def closeEvent(self, event):
        """측정 중이면 확인 → engine.stop() → stopped 이벤트까지 기다린 뒤 닫는다 (세션이 running 으로 남지 않게).
        알림 영역 아이콘이 있으면 측정 중 X 는 묻지 않고 창만 숨긴다 (측정 계속). 끝내기는 아이콘 메뉴 '완전히 종료'."""
        busy = self.ctl.measuring or self.engine.dual_running() or self.engine.vpn_running()
        if self.tray and self.prefs.get("run/background") and busy and not self.quit_requested \
                and not self._closing:
            event.ignore()
            self.tray.hide_window()
            return
        if self.ctl.starting:
            self.toast.show_text("시작 중입니다. 잠시 후 다시 시도하세요.", "warn")
            event.ignore()
            return
        if self.ctl.measuring and not self._closing:
            event.ignore()
            if self._ask("측정 중", "측정 중입니다. 종료하시겠습니까?", "종료", "계속 측정"):
                self._closing = True
                self.toast.show_text("측정 마무리 중…")
                self.ctl.stop(then=self.close)
            return
        if self.ctl.measuring:          # 마무리 중
            event.ignore()
            return
        if self.engine.dual_running():           # 예비 자동 전환: 전환돼 있으면 되돌리고 우선순위를 원래대로 한 뒤 끝냄
            self.toast.show_text("예비 연결을 끄는 중…")
            QApplication.processEvents()
            self.engine.stop_dual(wait=20)
        if self.engine.vpn_running():            # VPN 감시: 예비에 있으면 되돌리고, 차단 규칙·우선순위를 원래대로, 출구 서버 끄고 끝냄
            self.toast.show_text("VPN 감시를 끄는 중…")
            QApplication.processEvents()
            self.engine.stop_vpn(wait=40)
        if self.engine.vpn_kept():               # 감시가 멈춘 뒤 켜 둔 출구 서버: 앱을 끝내면 끔 (12-03 사용자 결정)
            self.toast.show_text("VPN 을 끄는 중…")
            QApplication.processEvents()
            self.engine.vpn_off(wait=15)
        event.accept()
        if self.tray:
            self.tray.remove()
            self._quit_app()

    def _quit_app(self):
        QApplication.instance().quit()
