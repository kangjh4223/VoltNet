"""메인 창: 상태에 따라 화면 전환, 확인 대화상자, 잠깐 뜨는 알림, 측정 중 닫기 처리."""
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox, QStackedWidget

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
        self.resize(1360, 920)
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
            if d.get("info") is not None and not d.get("from_session"):
                self.net_info, self.wifi, self.line = d["info"], d.get("wifi"), d.get("line")
            line = (T.network_line(d.get("info"), d.get("wifi"), d.get("line")) if d.get("info")
                    else "Wi-Fi 연결을 확인하지 못했어요")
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
        elif t in ("window", "verdict_change", "explanation"):
            self.diag.on_event(ev)
        elif t == "stopped":
            self.diag.on_event(ev)
            if d.get("kind") == "baseline" and not self._baseline_done:
                self.base_run.on_done(False, "기준 측정이 중단됐어요. 기존 기준은 그대로예요.")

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
        what = (f"예전에 목록에서 지운 ‘{name}’ 기준의 기록이 남아 있어요." if hidden else f"‘{name}’ 기준이 이미 있어요.")
        if self._ask("같은 이름의 기준", f"{what} 새로 측정하면 측정이 끝난 뒤 이전 기록은 삭제되고 "
                     f"새 기준으로 바뀌어요. 계속할까요?"):
            self.ctl.start_baseline(typed, confirm_replace=True)

    def _toggle_favorite(self, name, on):
        self.ctl.set_favorite(name, on)
        self._refresh_home()                     # 순서가 바뀌므로 다시 그림 (실패해도 원래 상태로 되돌려 그림)

    def _hide_baseline(self, name):
        if self._ask("기준 지우기", f"‘{name}’ 기준을 목록에서 지울까요?\n\n이 장소에서 진단할 때 이 기준과 비교하지 않아요. "
                     f"다시 쓰려면 새로 10분 측정해야 해요.", "지우기", "취소"):
            if self.ctl.hide_baseline(name):
                self.show_start()

    def _stop_baseline(self):
        if self._ask("기준 측정 중단", "측정을 중단할까요? 기존 기준은 그대로 남아요.", "중단", "계속 측정"):
            self.base_run.stopping()
            self.ctl.stop()

    def _stop_diagnosis(self):
        self.diag.stopping()
        self.ctl.stop(then=self.show_start)

    def _recheck(self, before):
        self.diag.stopping()
        self.toast.show_text("같은 기준으로 새 진단을 시작해요. 첫 판정까지 약 1분 걸려요.")
        self.ctl.restart_diagnosis(self.diag.current_name, before)

    def _change_baseline(self, name):
        if self._ask("비교 기준 바꾸기", f"비교 기준을 ‘{name}’ 로 바꾸면 지금 진단을 끝내고 새 진단을 시작해요. 계속할까요?"):
            self.diag.stopping()
            self.ctl.restart_diagnosis(name, None)
        else:
            self.diag.revert_combo()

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
            self.toast.show_text("시작하는 중이에요. 잠시 후 다시 닫아 주세요.", "warn")
            event.ignore()
            return
        if self.ctl.measuring and not self._closing:
            event.ignore()
            if self._ask("측정 중", "측정 중이에요. 종료할까요?", "종료", "계속 측정"):
                self._closing = True
                self.toast.show_text("측정을 마무리하고 있어요…")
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
