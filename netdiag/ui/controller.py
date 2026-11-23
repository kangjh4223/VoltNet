"""Engine 과 화면 사이. Engine.events 를 0.2초마다 비워 Qt 신호로 넘기고, 느린 명령은 백그라운드에서 부른다.

- 측정 스레드에서 화면을 건드리지 않는다 (설계 결정 11). 백그라운드 결과도 큐에 넣었다가 타이머(화면 스레드)에서 처리.
- start_baseline / start_diagnosis 는 시작할 때 PowerShell 을 불러 1~2초 걸려서 백그라운드로 (Engine 은 그대로).
"""
import queue
import threading
import time

from PySide6.QtCore import QObject, QTimer, Signal

from netdiag.engine import BASELINE, DIAGNOSIS, IDLE

PUMP_MS = 200


ADAPTER_RECHECK_SEC = 3.0     # 어댑터 알림 뒤 한 번 더 확인 (장치 인식이 늦을 때)
NET_POLL_SEC = 30            # 알림이 될 때 주기 확인 (같은 Wi-Fi 의 신호 세기 표시)
NET_POLL_FALLBACK_SEC = 5    # 알림을 못 쓸 때 (Windows 아님·WLAN 서비스 없음)
NET_SETTLE_SEC = 12          # 알림 뒤 이만큼은 NET_SETTLE_STEP 마다 다시 읽음: 알림이 새 연결의 주소·경로가 잡히기 전에 와서
NET_SETTLE_STEP = 2          #   첫 조회가 'Wi-Fi 없음'으로 나왔음 (11-22 실제 전환 012345_5G -> 012345)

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
        # Wi-Fi 정보 다시 읽기 (11-22): Windows 알림이 오면 바로, 그 밖에는 NET_POLL_SEC 마다 (신호 세기 표시용).
        # 측정 중이 아닐 때만 (측정 중 Wi-Fi 변경은 Engine 이 측정값으로 감지). start_net_watch() 를 불러야 켜짐 (실제 실행만)
        self.watcher, self._net_dirty, self._net_last, self.net_poll_sec = None, False, time.time(), None
        # 외장 어댑터 다시 읽기 (11-23): 꽂기·뽑기·연결 변화 알림이 오면 바로 + 3초 뒤 한 번 더 (장치 인식이 늦을 때)
        self._adapter_due = []
        self._settle_until = 0.0

    # ------------------------------------------------------------------ 상태
    @property
    def measuring(self):
        return self.engine.state in (BASELINE, DIAGNOSIS)

    def baseline_duration(self):
        return self.baseline_sec or self.cfg["baseline"]["duration_sec"]

    # ------------------------------------------------------------------ 이벤트 펌프 (화면 스레드)
    def start_net_watch(self):
        """Wi-Fi 변경 알림 등록 + 주기 확인 켜기. 알림을 못 쓰면 짧은 주기로만. -> 알림 사용 여부."""
        from netdiag.netwatch import WlanWatcher
        self.watcher = WlanWatcher(self._mark_net_dirty, self._mark_adapter_dirty)
        ok = self.watcher.start()
        self.net_poll_sec = NET_POLL_SEC if ok else NET_POLL_FALLBACK_SEC
        return ok

    def stop_net_watch(self):
        if self.watcher:
            self.watcher.stop()
        self.net_poll_sec = None

    def _mark_adapter_dirty(self):
        now = time.time()                        # WLAN 서비스 스레드: 목록에 시각만 넣음 (pump 가 처리)
        self._adapter_due = [now, now + ADAPTER_RECHECK_SEC]

    def _check_adapter(self, now=None):
        """pump 에서: 예정된 시각이 지났으면 외장 어댑터 상태를 다시 요청 (실험 기능 창구가 있을 때만, 측정 중에도)."""
        if not self._adapter_due or getattr(self.engine, "wifi", None) is None:
            return False
        now = now or time.time()
        due = [t for t in self._adapter_due if t > now]
        if len(due) == len(self._adapter_due):
            return False
        self._adapter_due = due
        self.engine.request_wifi_adapter()
        return True

    def _mark_net_dirty(self):
        self._net_dirty = True                   # WLAN 서비스 스레드에서 옴: 깃발만 (화면 스레드의 pump 가 처리)

    @property
    def net_settling(self):
        """Wi-Fi 알림 직후 (새 연결이 자리 잡는 중): 이때 'Wi-Fi 없음'은 잠깐일 수 있어 '확인 중'으로 보여 줌."""
        return time.time() < self._settle_until

    def _check_network(self, now=None):
        """pump 에서: 알림이 왔으면 바로 + 그 뒤 12초는 2초마다, 그 밖에는 주기마다 Wi-Fi 정보를 다시 요청
        (측정·시작 준비 중이면 미룸)."""
        if self.net_poll_sec is None or self.measuring or self.starting:
            return False
        now = now or time.time()
        if self._net_dirty:
            self._settle_until = now + NET_SETTLE_SEC
        step = NET_SETTLE_STEP if now < self._settle_until else self.net_poll_sec
        if not self._net_dirty and now - self._net_last < step:
            return False
        self._net_dirty, self._net_last = False, now
        self.engine.request_network_info()
        return True

    def pump(self):
        self._check_network()
        self._check_adapter()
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
            self.toast.emit(d.get("message", "오류가 발생했습니다."), "warn")
        elif t == "network_change" and not in_baseline:      # 기준 측정 중이면 error 이벤트가 따로 옴
            self.toast.emit("Wi-Fi 가 변경되어 판정을 다시 시작합니다.", "warn")
        elif t == "clock_jump" and not in_baseline:
            self.toast.emit("절전 모드 해제로 판정을 다시 시작합니다.", "warn")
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
        self.startFailed.emit(str(e) if isinstance(e, (ValueError, RuntimeError)) else f"시작하지 못했습니다: {e!r}")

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
        self.toast.emit(f"‘{name}’ 기준점을 목록에서 삭제했습니다.", "info")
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

    def set_sim_scenario(self, name):
        if self.engine.set_sim_scenario(name):
            self.toast.emit(f"(시뮬레이션) 상황을 '{name}'(으)로 변경했습니다.", "info")
