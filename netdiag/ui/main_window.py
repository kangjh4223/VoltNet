"""메인 창: 상태에 따라 화면 전환, 확인 대화상자, 잠깐 뜨는 알림, 측정 중 닫기 처리."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import (QAbstractButton, QApplication, QComboBox, QLineEdit, QMainWindow, QMessageBox,
                               QStackedWidget)

from netdiag.ui import text as T
from netdiag.ui.screens.baseline_run import BaselineRunScreen
from netdiag.ui.screens.diagnosis import DiagnosisScreen
from netdiag.ui.screens.first_run import FirstRunScreen
from netdiag.ui.screens.home import HomeScreen
from netdiag.ui.widgets.common import Toast


class MainWindow(QMainWindow):
    def __init__(self, controller, sim_scenarios=None, settings=None):
        super().__init__()
        self.ctl = controller
        self.engine = controller.engine
        self.setWindowTitle("기준 비교 네트워크 진단")
        # Windows: 제목 표시줄을 없애고 머리글이 그 자리 (창 버튼·끌기는 직접, 나머지 창 기능은 winframe 이 되살림)
        self.custom_frame = QGuiApplication.platformName() == "windows"
        if self.custom_frame:
            self.setWindowFlag(Qt.FramelessWindowHint, True)
        self._fit_screen()
        self.net_info, self.wifi, self.line = None, None, None
        self._closing = False
        self.tray = None                 # 알림 영역 아이콘 (attach_tray). 있으면 측정 중 X 는 창만 숨김
        self.quit_requested = False      # 아이콘 메뉴 '완전히 종료'
        self._baseline_done = False

        dur = controller.baseline_duration()
        self.first = FirstRunScreen(dur)
        self.home = HomeScreen(dur)
        T.configure(controller.cfg)
        self.base_run = BaselineRunScreen(controller.cfg.get("rssi_source", "signal_pct"))
        self.diag = DiagnosisScreen(controller.cfg, sim_scenarios, settings)
        self.stack = QStackedWidget()
        for w in (self.first, self.home, self.base_run, self.diag):
            self.stack.addWidget(w)
        self.setCentralWidget(self.stack)
        show_caption = self.custom_frame or QGuiApplication.platformName() == "offscreen"   # 캡처 화면에도 보이게
        for w in (self.first, self.home, self.base_run, self.diag):
            w.header.caption.setVisible(show_caption)
        self.toast = Toast(self)

        # 화면 -> 명령
        self.first.startBaseline.connect(lambda name: self.ctl.start_baseline(name))
        self.first.diagnoseWithoutBaseline.connect(lambda: self.ctl.start_diagnosis(None))
        self.first.back.connect(self.show_start)
        self.home.startDiagnosis.connect(self.ctl.start_diagnosis)
        self.home.newBaseline.connect(self.show_new_baseline)
        self.home.hideBaseline.connect(self._hide_baseline)
        self.home.favoriteToggled.connect(self._toggle_favorite)
        self.base_run.stopRequested.connect(self._stop_baseline)
        self.base_run.goDiagnosis.connect(lambda: self.ctl.start_diagnosis(None))
        self.base_run.goHome.connect(self.show_start)
        self.base_run.retry.connect(self.show_new_baseline)
        self.diag.stopRequested.connect(self._stop_diagnosis)
        self.diag.recheckRequested.connect(self._recheck)
        self.diag.baselineChangeRequested.connect(self._change_baseline)
        self.diag.simScenario.connect(self.ctl.set_sim_scenario)

        # controller -> 화면
        self.ctl.event.connect(self.on_event)
        self.ctl.toast.connect(self.toast.show_text)
        self.ctl.busy.connect(self._busy)
        self.ctl.baselineStarted.connect(self._baseline_started)
        self.ctl.baselineNeedsConfirm.connect(self._confirm_replace)
        self.ctl.startFailed.connect(lambda msg: self.toast.show_text(msg, "warn"))

        self.show_start()
        self.ctl.request_network_info()

    # ------------------------------------------------------------------ 화면 전환
    def show_start(self):
        ov = self.engine.baseline_overview()
        if ov:
            self._refresh_home(ov)
            self.stack.setCurrentWidget(self.home)
        else:
            self.first.set_mode(first=True, count=0)
            self._prepare_name()
            self.stack.setCurrentWidget(self.first)

    def show_new_baseline(self):
        self.first.set_mode(first=False, count=len(self.engine.baseline_overview()))
        self._prepare_name()
        self.stack.setCurrentWidget(self.first)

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
        self.diag.set_busy(busy)

    # ------------------------------------------------------------------ 이벤트
    def on_event(self, ev):
        t, d = ev.type, ev.data
        if t == "network_info":
            info = d.get("info")
            if not d.get("from_session") and not (info and info.ssid) and self.ctl.net_settling:
                for scr in (self.home, self.first):              # Wi-Fi 전환 중: 잠깐 '없음'이 와도 안내는 바꾸지 않음
                    scr.header.subtitle.setText("Wi-Fi 확인 중…")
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
            if self.stack.currentWidget() is self.home:
                self._refresh_home()
        elif t == "baseline_progress":
            self.base_run.on_progress(d["elapsed"], d["duration"])
        elif t == "tick":
            if self.stack.currentWidget() is self.base_run:
                self.base_run.on_tick(d.get("items", []))
            elif self.stack.currentWidget() is self.diag:
                self.diag.on_event(ev)
        elif t == "baseline_done":
            self._baseline_done = True
            self.base_run.on_done(d["ok"], d["message"])
        elif t == "diagnosis_started":
            self.diag.begin(self.engine.session_info(), self.engine.baseline_overview(), self.ctl.restart_before)
            self.ctl.restart_before = None
            self.stack.setCurrentWidget(self.diag)
        elif t == "network_change" and self.stack.currentWidget() is self.diag and d.get("new"):
            self.diag.header.subtitle.setText(f"Wi-Fi · {d['new']}")       # 진단 중 Wi-Fi 가 바뀌면 머리글도 (판정은 다시 시작)
        elif t in ("window", "verdict_change", "explanation"):
            self.diag.on_event(ev)
        elif t == "stopped":
            self.diag.on_event(ev)
            if d.get("kind") == "baseline" and not self._baseline_done:
                self.base_run.on_done(False, "기준점 측정이 중단되었습니다. 기존 기준점은 유지됩니다.")

    def _baseline_started(self, r):
        self._baseline_done = False
        info = self.engine.session_info()
        self.base_run.start(r["name"], self.ctl.baseline_duration(), T.network_line(info["net"]) if info else "")
        self.stack.setCurrentWidget(self.base_run)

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
        self.diag.stopping()
        self.ctl.stop(then=self.show_start)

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
                from netdiag.ui import theme
                from netdiag.ui.winframe import enable_custom_frame, style_window
                enable_custom_frame(int(self.winId()))
                style_window(int(self.winId()), theme.CARD, theme.TEXT, theme.BORDER)   # 각진 모서리·테두리 색

    def nativeEvent(self, event_type, message):
        """Windows 메시지: 제목 표시줄 없애기(NCCALCSIZE), 끌기·크기 조절 영역 알려 주기(NCHITTEST)."""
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
        header = getattr(self.stack.currentWidget(), "header", None)
        if header is None or not header.rect().contains(header.mapFrom(self, pos)):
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
            self.stack.setContentsMargins(m, m, m, m)
            for w in (self.first, self.home, self.base_run, self.diag):
                for b in w.header.caption_btns:
                    b.update()

    def _fit_screen(self, max_w=1360, max_h=920, frac=0.92):
        """처음 크기: 쓸 수 있는 화면의 92% (최대 1360x920), 가운데. 11-21: 1360x920 고정이라 노트북(125% 배율,
        1536x816)에서 아래가 화면 밖으로 나갔음."""
        from PySide6.QtGui import QGuiApplication
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            self.resize(max_w, max_h)
            return
        avail = screen.availableGeometry()
        w, h = min(max_w, int(avail.width() * frac)), min(max_h, int(avail.height() * frac))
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
        if self.tray and self.ctl.measuring and not self.quit_requested and not self._closing:
            event.ignore()
            self.tray.hide_window()
            return
        if self.ctl.starting:
            self.toast.show_text("시작 중입니다. 잠시 후 다시 시도하십시오.", "warn")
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
        event.accept()
        if self.tray:
            self.tray.remove()
            self._quit_app()

    def _quit_app(self):
        QApplication.instance().quit()
