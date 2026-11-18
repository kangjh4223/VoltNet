"""Engine 과 화면 사이. Engine.events 를 0.2초마다 비워 Qt 신호로 넘기고, 느린 명령은 백그라운드에서 부른다.

- 측정 스레드에서 화면을 건드리지 않는다 (설계 결정 11). 백그라운드 결과도 큐에 넣었다가 타이머(화면 스레드)에서 처리.
- start_baseline / start_diagnosis 는 시작할 때 PowerShell 을 불러 1~2초 걸려서 백그라운드로 (Engine 은 그대로).
"""
import queue
import threading

from PySide6.QtCore import QObject, QTimer, Signal

from netdiag.engine import BASELINE, DIAGNOSIS, IDLE

PUMP_MS = 200


class AppController(QObject):
    event = Signal(object)              # Engine Event (type, data)
    toast = Signal(str, str)            # 문구, 종류(info | warn)
    busy = Signal(bool)                 # 시작 준비 중 (버튼 비활성화 + '준비 중…')
    baselineStarted = Signal(object)    # start_baseline 결과 dict
    baselineNeedsConfirm = Signal(str, str, bool)   # 입력한 이름, 기준 이름, 목록에서 지운 기준인지 (같은 이름 교체 확인)
    diagnosisStarted = Signal(int)
    startFailed = Signal(str)

    def __init__(self, engine, cfg, sim=False, baseline_sec=None, parent=None):
        super().__init__(parent)
        self.engine, self.cfg, self.sim, self.baseline_sec = engine, cfg, sim, baseline_sec
        self.starting = False
        self.restart_before = None      # [조치 후 다시 확인] 전의 판정 요약 (조치 전후 비교용)
        self._posts = queue.Queue()
        self._after_stop = []
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.pump)
        self.timer.start(PUMP_MS)

    # ------------------------------------------------------------------ 상태
    @property
    def measuring(self):
        return self.engine.state in (BASELINE, DIAGNOSIS)

    def baseline_duration(self):
        return self.baseline_sec or self.cfg["baseline"]["duration_sec"]

    # ------------------------------------------------------------------ 이벤트 펌프 (화면 스레드)
    def pump(self):
        while True:
            try:
                fn = self._posts.get_nowait()
            except queue.Empty:
                break
            fn()
        while True:
            try:
                ev = self.engine.events.get_nowait()
            except queue.Empty:
                break
            self._toast_for(ev)
            self.event.emit(ev)
            if ev.type == "stopped":
                callbacks, self._after_stop = self._after_stop, []
                for cb in callbacks:
                    cb()

    def _toast_for(self, ev):
        t, d = ev.type, ev.data
        in_baseline = self.engine.state == BASELINE or (t == "stopped" and d.get("kind") == "baseline")
        if t == "error":
            self.toast.emit(d.get("message", "문제가 생겼어요."), "warn")
        elif t == "network_change" and not in_baseline:      # 기준 측정 중이면 error 이벤트가 따로 옴
            self.toast.emit("Wi-Fi 가 바뀌어서 판정을 처음부터 다시 시작해요.", "warn")
        elif t == "clock_jump" and not in_baseline:
            self.toast.emit("절전에서 깨어나서 판정을 처음부터 다시 시작해요.", "warn")
        elif t in ("probe_note", "notice"):
            self.toast.emit(d.get("message", ""), "info")

    def _bg(self, fn, on_done, on_error):
        def run():
            try:
                r = fn()
            except Exception as e:                   # 화면 스레드에서 알림
                self._posts.put(lambda e=e: on_error(e))
                return
            self._posts.put(lambda: on_done(r))
        threading.Thread(target=run, daemon=True, name="ui-start").start()

    def _set_busy(self, v):
        self.starting = v
        self.busy.emit(v)

    def _failed(self, e):
        self._set_busy(False)
        self.startFailed.emit(str(e) if isinstance(e, (ValueError, RuntimeError)) else f"시작하지 못했어요: {e!r}")

    # ------------------------------------------------------------------ 명령
    def request_network_info(self):
        self.engine.request_network_info()

    def start_baseline(self, name, confirm_replace=False):
        if self.starting:
            return
        self._set_busy(True)

        def done(r):
            self._set_busy(False)
            if r["needs_confirm"]:
                self.baselineNeedsConfirm.emit(name, r["name"], bool(r.get("hidden")))
            else:
                self.baselineStarted.emit(r)
        self._bg(lambda: self.engine.start_baseline(name, confirm_replace=confirm_replace,
                                                    duration_sec=self.baseline_sec), done, self._failed)

    def set_favorite(self, name, favorite):
        """즐겨찾기 켜기/끄기. DB 한 줄이라 바로 부른다. -> 성공 여부 (실패 이유는 알림으로)."""
        try:
            self.engine.set_favorite(name, favorite)
        except ValueError as e:
            self.toast.emit(str(e), "warn")
            return False
        return True

    def hide_baseline(self, name):
        """목록에서 기준 지우기 (숨기기). DB 한 줄이라 바로 부른다. -> 성공 여부 (실패 이유는 알림으로)."""
        if self.starting:
            return False
        try:
            self.engine.hide_baseline(name)
        except (ValueError, RuntimeError) as e:
            self.toast.emit(str(e), "warn")
            return False
        self.toast.emit(f"‘{name}’ 기준을 목록에서 지웠어요.", "info")
        return True

    def start_diagnosis(self, baseline_name=None):
        if self.starting:
            return
        self._set_busy(True)

        def done(sid):
            self._set_busy(False)
            self.diagnosisStarted.emit(sid)
        self._bg(lambda: self.engine.start_diagnosis(baseline_name), done, self._failed)

    def stop(self, then=None):
        """측정을 멈추고 stopped 이벤트까지 기다린 뒤 then() (세션이 running 으로 남지 않게)."""
        if self.engine.state == IDLE:
            if then:
                then()
            return
        if then:
            self._after_stop.append(then)
        self.engine.stop()

    def restart_diagnosis(self, baseline_name, before=None):
        """[조치 후 다시 확인] / 진단 중 기준 변경: 지금 진단을 끝내고 새 진단을 시작한다."""
        self.restart_before = before
        self.stop(then=lambda: self.start_diagnosis(baseline_name))

    def mark_discomfort(self):
        if self.engine.mark_discomfort() is not None:
            self.toast.emit("기록했어요. 나중에 이 시점의 상태를 다시 볼 수 있어요.", "info")

    def set_sim_scenario(self, name):
        if self.engine.set_sim_scenario(name):
            self.toast.emit(f"(시뮬레이션) 상황을 '{name}' 로 바꿨어요.", "info")
