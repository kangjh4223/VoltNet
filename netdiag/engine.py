"""Engine: 백엔드의 유일한 창구.

화면(콘솔이든 PyQt 든)은 Engine 의 메서드로 명령하고, Engine.events 큐에서 알림을 꺼내 그린다.
Engine 은 화면을 직접 건드리지 않는다 (측정 스레드에서 UI 를 건드리면 PyQt 가 죽는다).

알림 종류 (Event.type)
  tick               1초마다. data: items(이번 1초에 들어온 측정값), state
  baseline_progress  data: elapsed, duration
  baseline_done      data: ok, message, name, baseline_id
  diagnosis_started  data: session_id, baseline(이름 또는 None), uses_default
  window             5초마다 판정. data: result(WindowResult)
  verdict_change     data: event_id, result
  explanation        data: event_id(None = 정상 + 신호 약함 알림), text, ok
  network_change     data: old, new
  probe_note         프로브가 측정 방식을 바꿈 (예: 외부 ping 대상 변경). data: message
  clock_jump         절전 복귀 등
  stopped            data: kind, session_id
  error              data: message
  notice             알림 문구. data: message (예: 시작할 때 지난번 비정상 종료 세션을 정리함)
  network_info       request_network_info() 결과. data: info(NetworkInfo 또는 None), wifi(dict 또는 None),
                     from_session(측정 중이라 세션 정보를 돌려줌), error

읽기 전용 조회 (화면용, 측정·판정 동작은 바꾸지 않음)
  request_network_info(), baseline_overview(), match_baseline(net), session_info(),
  recent_diagnosis()
"""
import dataclasses
import queue
import threading
import time
from collections import namedtuple

from netdiag.analysis.analyzer import Analyzer
from netdiag.analysis.rules import WARMUP
from netdiag.analysis.stats import stats_options, window_stats
from netdiag.baseline.service import compute_baseline
from netdiag.config import day_type, normalize_name, place_from_name, slot_distance, time_slot
from netdiag.explain.llm import Explainer, build_payload
from netdiag.messages import polish
from netdiag.models import ProbeNote, SlowSample
from netdiag.pipeline.window import WindowBuilder
from netdiag.storage.db import sec

Event = namedtuple("Event", "type data")

IDLE, BASELINE, DIAGNOSIS = "대기", "기준 측정 중", "진단 중"
FLUSH_SEC = 5.0
CLOCK_JUMP_SEC = 3.0


class Engine:
    LINE_TTL_SEC = 600          # 회선 정보(공인 IP·통신사) 캐시: 같은 Wi-Fi·공유기면 10분 동안 다시 안 물어봄

    def __init__(self, storage, cfg, probe_factory, explainer=None, line_lookup=None, wifi=None):
        self.storage = storage
        self.cfg = cfg
        self.probe_factory = probe_factory
        self.explainer = explainer or Explainer(cfg)
        # 회선 정보 조회 함수 (lineinfo.line_info). None 이면 조회 안 함 (시뮬레이션·테스트는 네트워크 요청 X).
        # 표시용이라 판정에는 안 쓴다 (동결 규칙: analysis/·probes/ 그대로)
        self.line_lookup = line_lookup
        self._line_cache = {}
        # 실험 기능 창구 (Wi-Fi 탐색·측정·갈아타기, experimental/service.py). None 이면 화면에 '탐색' 칸이 없음.
        # 판정과 무관 (측정은 실험 기능이 따로 하고, 진단 판정은 원인에 맞는 후보를 고르는 데만 읽음)
        self.wifi = wifi
        self.wifi_busy = None              # 'scan' | 'measure' | 'switch' (한 번에 하나)
        self._dual_thread, self._dual_stop = None, None   # 예비 자동 전환 (설정 스위치, 외장 어댑터 필요)
        self._vpn_thread, self._vpn_stop = None, None     # VPN 감시 (설정 'VPN', 12-03. 예비 자동 전환과 동시에 안 돌림)
        self.events = queue.Queue()
        self.state = IDLE
        self._lock = threading.RLock()
        self._ctx = None
        self._thread = None
        self._stop_evt = threading.Event()
        self._probes = None
        self._open_label = None
        self.current_verdict = None
        self.verdict_since = None          # 지금 판정이 확정된 시각 (화면의 '…째 지속')
        # 지난번에 측정 중 프로그램이 꺼져 'running' 으로 남은 세션 정리 (측정값·라벨은 그대로)
        self.recovered = storage.abort_stale_sessions()
        if self.recovered:
            ids = ", ".join(str(r[0]) for r in self.recovered)
            self._emit("notice", message=f"지난번 측정 중 프로그램이 종료된 기록을 '중단'으로 정리했습니다 (세션 {ids}).")

    # ------------------------------------------------------------------ 명령
    def start_baseline(self, name, confirm_replace=False, duration_sec=None):
        """기준 측정 시작. name 은 사용자가 정한 기준 이름 (앞뒤 공백만 정리, 설계 결정 2).
        시간대·요일은 측정 시각으로 자동 기록만 한다 (baselines.time_slot/day_type, 자동 선택에 씀).
        같은 이름의 기준이 있으면 confirm_replace=True 일 때만 진행 (성공하면 이전 기록 삭제).
        실험에 쓰인 기준은 교체하지 않는다 (ValueError)."""
        with self._lock:
            self._require_idle()
            self._require_no_vpn("기준점을 측정")
            name = normalize_name(name)
            if not name:
                raise ValueError("기준점 이름을 입력하세요.")
            place = place_from_name(name)
            now = time.time()
            existing = self.storage.get_baseline(name)
            if existing:
                used = self.storage.experiment_sessions(existing["id"])
                if used:
                    raise ValueError(f"‘{name}’ 기준점은 실험(세션 {', '.join(map(str, used))})에 사용되어 교체할 수 없습니다. "
                                     "다른 이름으로 측정하세요.")
                if not confirm_replace:
                    return {"needs_confirm": True, "name": name, "hidden": bool(existing.get("hidden"))}
            probes = self.probe_factory()
            net = probes.network_info()
            self._hint_isp_name(probes, net)
            sid = self.storage.create_session("baseline", self.cfg, place=place, net=dataclasses.asdict(net),
                                              ext_target=getattr(probes, "ext_target", None),
                                              isp_target=getattr(probes, "isp_target", None),
                                              isp_kind=getattr(probes, "isp_kind", None))
            self._ctx = dict(kind="baseline", session_id=sid, name=name, place=place, start=now,
                             slot=time_slot(now), day=day_type(now), net=net,
                             duration=duration_sec or self.cfg["baseline"]["duration_sec"])
            self._launch(probes, BASELINE)
            return {"needs_confirm": False, "name": name, "session_id": sid, "replacing": bool(existing)}

    def start_diagnosis(self, baseline_name_=None):
        """baseline_name_ 이 없으면 지금 Wi-Fi(SSID)와 시간대에 맞는 기준을 자동으로 고른다."""
        with self._lock:
            self._require_idle()
            self._require_no_vpn("진단")
            probes = self.probe_factory()
            net = probes.network_info()
            b = self.storage.get_baseline(baseline_name_) if baseline_name_ else self._auto_baseline(net)
            if baseline_name_ and b is None:
                raise ValueError(f"‘{baseline_name_}’ 기준점이 없습니다. 저장된 기준점 이름을 확인하세요.")
            stats = self.storage.get_baseline_stats(b["id"]) if b else None
            availability = {"gw": bool(b["gw_ping_ok"]), "ext": bool(b["ext_ping_ok"]),
                            "isp": bool(b.get("isp_ping_ok", 1))} if b else None
            if b and hasattr(probes, "set_ext_target"):
                probes.set_ext_target(b["ext_target"])     # 기준과 같은 외부 ping 대상으로 비교
            if b and b.get("isp_target") and hasattr(probes, "set_isp_target"):
                probes.set_isp_target(b["isp_target"], b.get("isp_kind"))   # config-v5: 기준점과 같은 통신사 구간 대상
            else:
                self._hint_isp_name(probes, net)
            sid = self.storage.create_session("diagnosis", self.cfg, baseline_id=b["id"] if b else None,
                                              place=b["place"] if b else None, net=dataclasses.asdict(net),
                                              ext_target=getattr(probes, "ext_target", None),
                                              isp_target=getattr(probes, "isp_target", None),
                                              isp_kind=getattr(probes, "isp_kind", None))
            now = time.time()
            self._ctx = dict(kind="diagnosis", session_id=sid, start=now, net=net, slot=time_slot(now),
                             analyzer=Analyzer(self.cfg, stats, availability), baseline=b)
            self.current_verdict = None
            self.verdict_since = None
            ctx = self._ctx
            if self.line_lookup:                       # 회선 정보는 기다리지 않고 뒤에서 (안내 문구에 통신사 이름)
                threading.Thread(target=lambda: ctx.__setitem__("line", self.line_info(net)),
                                 daemon=True, name="line-info").start()
            self._launch(probes, DIAGNOSIS)
            self._emit("diagnosis_started", session_id=sid, baseline=b["name"] if b else None,
                       uses_default=b is None)
            return sid

    def stop(self):
        self._stop_evt.set()

    def wait(self, timeout=None):
        if self._thread:
            self._thread.join(timeout)

    def mark_discomfort(self, note=None):
        ctx = self._ctx
        if not ctx or ctx["kind"] != "diagnosis":
            return None
        return self.storage.insert_event(ctx["session_id"], time.time(), "user_mark",
                                         to_verdict=self.current_verdict, note=note)

    def label_start(self, scenario, expected, note=None, accept=None, repro_check=None):
        """실험용: 지금부터 '이 상황'이라고 표시 (ground_truth). 끝(label_end)에서 DB 에 기록된다.
        accept: 허용 판정 목록 (예: ["신호 약함", "정상+weak_signal"]). 없으면 expected 하나.
        repro_check: 재현 확인 종류 (analysis.reproduction.KINDS). 없으면 기대 판정으로."""
        self.label_end()
        self._open_label = (time.time(), scenario, expected, note, accept, repro_check)

    def label_end(self):
        ctx, lab = self._ctx, self._open_label
        self._open_label = None
        if ctx and lab:
            return self.storage.add_label(ctx["session_id"], lab[0], time.time(), lab[1], lab[2], note=lab[3],
                                          accept=lab[4], repro_check=lab[5])
        return None

    def set_sim_scenario(self, name):
        """시뮬레이션 모드에서만: 측정 상황 바꾸기."""
        if self._probes and hasattr(self._probes, "set_scenario"):
            self._probes.set_scenario(name)
            return True
        return False

    def list_baselines(self):
        return self.storage.list_baselines(visible_only=True)

    def set_favorite(self, name, favorite=True):
        """기준 즐겨찾기 켜기/끄기 (DB 한 줄). 시작 화면 표의 순서에만 쓰이고 판정·자동 선택과는 무관해서
        측정 중에도 된다."""
        b = self.storage.get_baseline(name)
        if b is None or b.get("hidden"):
            raise ValueError(f"‘{name}’ 기준점이 없습니다.")
        self.storage.set_baseline_favorite(b["id"], favorite)
        return b["id"]

    def hide_baseline(self, name):
        """기준을 목록에서 지운다 (숨기기). 측정값·통계·진단 세션 연결은 그대로 두어 재생·보고서는 바뀌지 않는다.
        숨긴 기준은 시작 화면 목록·드롭다운·자동 선택에서 빠지고, 같은 이름으로 다시 측정하면 다시 보인다.
        실험에 쓰인 기준은 지우지 않는다 (교체 보호와 같은 이유). 측정 중·시작 준비 중에는 안 된다.
        DB 한 줄만 바꾸므로 화면 스레드에서 바로 불러도 된다 (시작 명령이 잠금을 잡고 있으면 기다리지 않고 거절)."""
        if not self._lock.acquire(blocking=False):
            raise RuntimeError("측정을 준비하고 있습니다. 잠시 후 다시 시도하세요.")
        try:
            self._require_idle()
            b = self.storage.get_baseline(name)
            if b is None or b.get("hidden"):
                raise ValueError(f"‘{name}’ 기준점이 없습니다.")
            used = self.storage.experiment_sessions(b["id"])
            if used:
                raise ValueError(f"‘{name}’ 기준점은 실험(세션 {', '.join(map(str, used))})에 사용되어 삭제할 수 없습니다.")
            self.storage.set_baseline_hidden(b["id"], True)
            return b["id"]
        finally:
            self._lock.release()

    # ------------------------------------------------------------------ 읽기 전용 조회 (화면용)
    def request_network_info(self):
        """지금 연결된 네트워크를 network_info 이벤트로 보낸다 (바로 돌아옴).
        측정 중이면 세션의 네트워크 정보를 바로 보내고, 아니면 백그라운드에서 조회한다 (netsh·PowerShell 이 느려서)."""
        ctx = self._ctx
        if ctx:
            self._emit("network_info", info=ctx["net"], wifi=None, from_session=True, error=None,
                       line=ctx.get("line"))
            return

        def work():
            try:
                probes = self.probe_factory()
                info = probes.network_info()
                wifi = _wifi_snapshot(probes)
            except Exception as e:                  # 조회 실패도 화면에는 알린다
                self._emit("network_info", info=None, wifi=None, from_session=False, error=repr(e))
                return
            # Wi-Fi 정보는 바로 보내고, 통신사는 조회가 끝나면 같은 이벤트를 한 번 더 (인터넷이 끊긴 곳에서는 조회가
            # 시간 초과까지 몇 초 걸려서, 기다리면 화면 Wi-Fi 줄이 그동안 '확인하는 중…'으로 남았다)
            cached = self.line_info(info, cached_only=True)
            self._emit("network_info", info=info, wifi=wifi, from_session=False, error=None, line=cached)
            if cached is None and self.line_lookup:
                line = self.line_info(info)
                if line:
                    self._emit("network_info", info=info, wifi=wifi, from_session=False, error=None, line=line)

        threading.Thread(target=work, daemon=True, name="network-info").start()

    # ------------------------------------------------------------------ Wi-Fi 탐색 (실험 기능, 화면 '탐색' 칸)
    def main_activity(self):
        """실험 기능이 메인 기능과 겹치지 않게 넘기는 지금 상태 (cli.main_conflict 와 같은 모양)."""
        kind = {BASELINE: "baseline", DIAGNOSIS: "diagnosis"}.get(self.state)
        return {"kind": kind, "live": kind is not None,
                "ext_target": getattr(self._probes, "ext_target", None) if kind else None}

    def _wifi_job(self, kind, work, done_event):
        """실험 기능 작업을 백그라운드에서. 끝나면 done_event 이벤트 (data 또는 error). 진행 문구는 wifi_progress."""
        if self.wifi is None:
            self._emit(done_event, error="이 환경에서는 Wi-Fi 탐색을 쓸 수 없습니다.")
            return False
        with self._lock:
            if self.wifi_busy:
                return False
            self.wifi_busy = kind

        def run():
            try:
                data = work(lambda x: self._emit("wifi_progress", kind=kind, step=x) if isinstance(x, dict)
                            else self._emit("wifi_progress", kind=kind, text=x))   # dict = 측정 단계(줄 상태), 글자 = 진행 문구
                self._emit(done_event, data=data, error=None)
            except Exception as e:                 # 실패도 화면에 (예외 메시지는 사용자용 문장)
                self._emit(done_event, data=None, error=str(e) or repr(e))
            finally:
                self.wifi_busy = None
                self._emit("wifi_idle", kind=kind)

        threading.Thread(target=run, daemon=True, name=f"wifi-{kind}").start()
        return True

    def wifi_external(self):
        """지금 꽂혀 있는 외장 어댑터 이름 (없으면 None). 누를 때마다 확인 (스캔 때 값은 그 뒤 뽑거나 꽂으면 틀림).
        WLAN 인터페이스 목록만 읽어서 빠름."""
        if self.wifi is None:
            return None
        try:
            return self.wifi.adapters()[1]
        except Exception:
            return None

    def request_wifi_adapter(self):
        """외장 어댑터 인식 상태 + UAC 없이 쓰기 상태를 wifi_adapter 이벤트로 (설정 화면, 백그라운드. 측정 중이어도 됨)."""
        if self.wifi is None:
            return False

        def run():
            try:
                ad = self.wifi.adapter_info()
                helper = self.wifi.helper_status(ad["guid"] if ad else None)
                problems = []
                if ad is None:                       # 외장이 안 보이면: 꽂았는데 드라이버가 없는지 (11-23)
                    try:
                        problems = self.wifi.driverless()
                    except Exception:
                        problems = []
                self._emit("wifi_adapter", adapter=ad, helper=helper, error=None, problems=problems)
            except Exception as e:
                self._emit("wifi_adapter", adapter=None, helper=None, error=str(e) or repr(e))

        threading.Thread(target=run, daemon=True, name="wifi-adapter").start()
        return True

    def request_wifi_cleanup(self):
        """못 되돌린 외장 설정 정리 (앱을 켤 때·외장을 다시 꽂았을 때, 11-23). 결과는 wifi_cleanup 이벤트. 측정 중이면 거기서 함."""
        if self.wifi is None or self.dual_running() or self.vpn_running():
            return False
        return self._wifi_job("cleanup", lambda p: self.wifi.cleanup(p), "wifi_cleanup")

    def request_wifi_helper(self, action, guid=None):
        """UAC 없이 쓰기 설치('install', guid 필요) / 제거('remove'). 결과는 wifi_helper 이벤트 (UAC 창이 한 번 뜸)."""
        if action == "install":
            return self._wifi_job("helper", lambda _p: self.wifi.helper_install(guid), "wifi_helper")
        return self._wifi_job("helper", lambda _p: self.wifi.helper_remove(), "wifi_helper")

    # ---- 예비 자동 전환 (설정, 11-22): 실험 기능 wifi-dual 의 '문제 때만' 방식을 백그라운드에서 끌 때까지
    def dual_running(self):
        return self._dual_thread is not None and self._dual_thread.is_alive()

    def start_dual(self):
        """켜기. 진단 판정은 같은 DB 에서 읽고(진단이 없으면 직접 측정 + 일반 기준값), 문제가 확정되면 외장으로 나은 곳을 찾아
        새 연결을 넘기고 회복되면 되돌린다. 이벤트: dual_state(running, error) / dual_event(kind, data) / dual_progress(text)."""
        if self.wifi is None or self.dual_running() or self.vpn_running():
            return False
        stop = threading.Event()
        self._dual_stop = stop
        db = getattr(self.storage, "path", None)

        def run():
            self._emit("dual_state", running=True, error=None)
            err = None
            try:
                self.wifi.run_dual(stop, on_event=lambda k, d: self._emit("dual_event", kind=k, data=d),
                                   progress=lambda line: self._emit("dual_progress", text=line),
                                   db=None if db in (None, ":memory:") else db)
            except Exception as e:
                err = str(e) or repr(e)
            finally:
                self._emit("dual_state", running=False, error=err)

        self._dual_thread = threading.Thread(target=run, daemon=True, name="wifi-dual")
        self._dual_thread.start()
        return True

    def stop_dual(self, wait=0.0):
        """끄기 (전환돼 있으면 원래대로 되돌리고 끝남). wait 초까지 기다림 (프로그램 종료 때)."""
        if self._dual_stop is not None:
            self._dual_stop.set()
        t = self._dual_thread
        if t is not None and wait:
            t.join(wait)
        return not (t is not None and t.is_alive())

    # ---- VPN 감시 (설정 'VPN', 12-03): 출구 서버를 켜고 wifi-vpn-watch 를 끌 때까지. 외장이 있으면 예비로 넘기고 되돌림
    def vpn_running(self):
        return self._vpn_thread is not None and self._vpn_thread.is_alive()

    def request_vpn_options(self):
        """출구 서버 목록을 vpn_options 이벤트로 (설정 화면, 백그라운드: tailscale status 가 잠깐 걸림)."""
        if self.wifi is None or not hasattr(self.wifi, "vpn_options"):
            return False

        def run():
            try:
                self._emit("vpn_options", data=self.wifi.vpn_options(), error=None)
            except Exception as e:
                self._emit("vpn_options", data=None, error=str(e) or repr(e))

        threading.Thread(target=run, daemon=True, name="vpn-options").start()
        return True

    def start_vpn(self, server):
        """켜기. 이벤트: vpn_state(running, error, server) / vpn_event(kind, data) / vpn_progress(text).
        예비 자동 전환·탐색 작업과 같은 외장 어댑터를 쓰므로 그것들이 도는 중이면 False.
        기준점 측정·진단 중(시작하는 중 포함)에도 False (12-03 사용자 결정): 출구 서버를 켜면 터널 밖 인터넷 통신이 막혀
        메인 측정의 외부·통신사 ping 이 모두 손실된다 (틀린 기준점이 저장되고 진단은 '회선 문제'로 오판).
        반대쪽은 start_baseline·start_diagnosis 가 막는다 (_require_no_vpn). 둘 다 같은 잠금 안에서 확인."""
        if self.wifi is None or not hasattr(self.wifi, "run_vpn_watch") or self.vpn_running() or self.dual_running() \
                or self.wifi_busy:
            return False
        if not self._lock.acquire(timeout=0.5):      # 측정을 시작하는 중 (화면 스레드를 오래 기다리게 하지 않음)
            return False
        try:
            if self.state != IDLE:
                return False
            return self._start_vpn_thread(server)
        finally:
            self._lock.release()

    def _start_vpn_thread(self, server):
        stop = threading.Event()
        self._vpn_stop = stop

        def run():
            self._emit("vpn_state", running=True, error=None, server=server)
            err = None
            try:
                self.wifi.run_vpn_watch(server, stop, on_event=lambda k, d: self._emit("vpn_event", kind=k, data=d),
                                        progress=lambda line: self._emit("vpn_progress", text=line))
            except Exception as e:
                err = str(e) or repr(e)
            finally:
                # kept: 감시는 멈췄지만 출구 서버를 켜 둠 (서버는 살아 있는데 외장 뽑힘 등, 12-03 사용자 결정)
                self._emit("vpn_state", running=False, error=err, server=server,
                           kept=self.wifi.vpn_kept() if hasattr(self.wifi, "vpn_kept") else None)   # 스레드 안: vpn_running() 이 아직 참

        self._vpn_thread = threading.Thread(target=run, daemon=True, name="vpn-watch")
        self._vpn_thread.start()
        return True

    def stop_vpn(self, wait=0.0, keep_exit=False):
        """끄기 (예비에 있으면 집으로 되돌리고, 출구 서버를 끄고 끝남). wait 초까지 기다림 (프로그램 종료 때).
        keep_exit: 감시만 멈추고 출구 서버는 켜 둠 (외장이 뽑혔을 때, 12-03)."""
        if self._vpn_stop is not None:
            if keep_exit and not self._vpn_stop.is_set():
                self._vpn_stop.keep_exit = True
            self._vpn_stop.set()
        t = self._vpn_thread
        if t is not None and wait:
            t.join(wait)
        return not (t is not None and t.is_alive())

    def vpn_kept(self):
        """감시가 멈춘 뒤 켜 둔 출구 서버 이름 (없으면 None). 감시가 도는 중이면 None."""
        if self.wifi is None or not hasattr(self.wifi, "vpn_kept") or self.vpn_running():
            return None
        return self.wifi.vpn_kept()

    def vpn_off(self, wait=0.0):
        """켜 둔 출구 서버 끄기 (설정 [VPN 끄기]·앱 종료). 뒤에서 끄고 vpn_state(running=False, kept=…, error=…) 이벤트.
        wait 초까지 기다림. 켜 둔 것이 없으면 False."""
        if self.vpn_running() or not self.vpn_kept():
            return False
        server = self.vpn_kept()

        def run():
            err = None
            try:
                ok, msg = self.wifi.vpn_off()
                if not ok:
                    err = f"출구 서버를 끄지 못했습니다 {msg}".strip()
            except Exception as e:
                err = str(e) or repr(e)
            self._emit("vpn_state", running=False, error=err, server=server, kept=self.vpn_kept(), off=True)

        t = threading.Thread(target=run, daemon=True, name="vpn-off")
        t.start()
        if wait:
            t.join(wait)
        return True

    def experiment_running(self):
        """다른 창(콘솔 experiment)에서 실험 세션이 진행 중인지 (같은 DB, 읽기 전용, 11-23). 화면의 자동 탐색이 실험을 흔들지 않게."""
        if self.wifi is None:
            return False
        try:
            from netdiag.experimental.cause import live_experiment
            return bool(live_experiment(getattr(self.storage, "path", None)))
        except Exception:
            return False

    def request_wifi_scan(self):
        return self._wifi_job("scan", lambda _p: self.wifi.scan(), "wifi_scan")

    def request_wifi_passwords(self, items, password=None, source=None, username=None, extra=()):
        """고른 Wi-Fi 여러 개에 같은 비밀번호 (11-23). items: [(SSID, 인증 방식)]. password(입력한 것) 또는
        source(저장된 Wi-Fi 이름: 그 암호화된 비밀번호를 옮김) 중 하나. username 을 주면 아이디·비밀번호 Wi-Fi(학교·회사).
        결과는 wifi_password 이벤트
        {data: {ssids: 저장한 것, failed: [(SSID, 이유)], source}} (비밀번호는 이벤트·DB 에 안 넣음).
        extra: 아이디·비밀번호를 같이 넣을 같은 이름의 다른 대역 [(SSID, 인증 방식)] (12-02). 이미 저장된 곳은 건드리지 않음."""
        items, extra = list(items), list(extra or ())

        def work(_p):
            done, failed = [], []
            for ssid, auth in items:
                try:
                    if username is not None:
                        self.wifi.add_login(ssid, auth, username, password)
                    elif source:
                        self.wifi.copy_password(ssid, auth, source)
                    else:
                        self.wifi.add_password(ssid, auth, password)
                    done.append(ssid)
                except Exception as e:
                    failed.append((ssid, str(e) or repr(e)))
            for ssid, auth in extra:
                try:
                    if (self.wifi.add_login(ssid, auth, username, password, overwrite=False) or {}).get("adapters"):
                        done.append(ssid)
                except Exception as e:
                    failed.append((ssid, str(e) or repr(e)))
            return {"ssids": done, "failed": failed, "source": source, "login": username is not None}

        return self._wifi_job("password", work, "wifi_password")

    def request_wifi_measure(self, use_external=True, share_password=False, verdict=None, skip_if_same_line=False):
        """verdict: 진단을 멈춘 뒤 재는 자동 탐색이 넘기는 판정 (멈추면 current_verdict 를 못 씀. 12-02: 예전엔 이 판정이 사라져
        회선 문제인데도 같은 공유기 후보까지 쟀음). skip_if_same_line: service.measure 참고 (자동 탐색만)."""
        if self.dual_running() or self.vpn_running():   # 외장 어댑터를 예비 자동 전환·VPN 감시가 쓰는 중
            what = "예비 연결이" if self.dual_running() else "VPN 감시가"
            self._emit("wifi_measured", data=None, error=f"{what} 켜져 있어 측정할 수 없습니다. 설정에서 끈 뒤 측정하세요.")
            return False
        act = self.main_activity()
        if verdict is None:
            verdict = self.current_verdict if self.state == DIAGNOSIS else None
        return self._wifi_job("measure", lambda p: self.wifi.measure(verdict, act, use_external, p,
                                                                     share_password=share_password,
                                                                     skip_if_same_line=skip_if_same_line),
                              "wifi_measured")

    def request_wifi_switch(self, best):
        if self.dual_running() or self.vpn_running():
            what = "예비 연결이" if self.dual_running() else "VPN 감시가"
            self._emit("wifi_switched", data=None, error=f"{what} 켜져 있어 전환할 수 없습니다. 설정에서 끈 뒤 하세요.")
            return False
        act = self.main_activity()
        return self._wifi_job("switch", lambda p: self.wifi.switch(best, act, p), "wifi_switched")

    LINE_FAIL_TTL_SEC = 60      # 조회 실패(인터넷 끊김 등)도 잠깐 기억해서 새로 고칠 때마다 시간 초과를 기다리지 않게

    def _hint_isp_name(self, probes, net):
        """통신사 구간 대상을 고를 때 쓸 통신사 이름 (config-v5). 기다리지 않게 캐시에 있을 때만 넘긴다.
        없으면 프로브가 어댑터 DNS → 경로 찾기 순으로 고른다 (probes/isp.py)."""
        if hasattr(probes, "isp_name"):
            line = self.line_info(net, cached_only=True)
            probes.isp_name = (line or {}).get("isp")

    def line_info(self, net, cached_only=False):
        """지금 회선 정보 {isp, ...} 또는 None (조회 안 함·실패). 같은 Wi-Fi·공유기면 LINE_TTL_SEC 동안 캐시,
        실패는 LINE_FAIL_TTL_SEC 동안. cached_only=True 면 캐시만 본다 (조회 안 함, 바로 돌아옴).
        느릴 수 있어서(요청 2번, 몇백 ms, 끊긴 곳에서는 시간 초과 몇 초) 백그라운드 스레드에서 부른다.
        공인 IP 는 메모리에만 (DB 에는 안 넣음)."""
        if not self.line_lookup or net is None:
            return None
        key = (getattr(net, "ssid", None), getattr(net, "gateway", None))
        hit = self._line_cache.get(key)
        if hit and time.time() - hit[0] < (self.LINE_TTL_SEC if hit[1] else self.LINE_FAIL_TTL_SEC):
            return hit[1]
        if cached_only:
            return None
        try:
            line = self.line_lookup() or None
        except Exception:
            line = None
        self._line_cache[key] = (time.time(), line)
        return line

    def baseline_overview(self):
        """저장된 기준 목록 + 화면에 보일 요약 (DB 만 읽음). 목록에서 지운(숨긴) 기준은 뺀다."""
        out = []
        for b in self.storage.list_baselines(visible_only=True):
            s = self.storage.baseline_session(b["id"])
            out.append({
                "id": b["id"], "name": b["name"], "place": b["place"], "ssid": b["ssid"],
                "time_slot": b["time_slot"], "day_type": b["day_type"], "ext_target": b["ext_target"],
                "gw_ping_ok": bool(b["gw_ping_ok"]), "ext_ping_ok": bool(b["ext_ping_ok"]),
                "favorite": bool(b.get("favorite")),
                "measured_at": sec(b["measured_at"]),
                "duration_sec": (s["ended_at"] - s["started_at"]) / 1000.0 if s and s["ended_at"] else None,
                "stats": self.storage.get_baseline_stats(b["id"]),
                "experiment_sessions": self.storage.experiment_sessions(b["id"]),   # 있으면 교체 불가
            })
        return out

    def match_baseline(self, net, now=None):
        """지금 네트워크(SSID)에 맞는 기준. -> {"baseline": 기준 또는 None, "exact": 기록된 측정 시간대가 지금과 같은지}
        진단을 시작할 때 자동으로 고르는 규칙과 같다 (설계 결정 2):
          같은 Wi-Fi 의 기준만 후보 → 기록된 측정 시간대가 지금과 같은 것(없으면 가까운 것) → 그래도 여럿이면 최근 측정."""
        now = time.time() if now is None else now
        cands = [b for b in self.storage.list_baselines(visible_only=True) if net and net.ssid and b["ssid"] == net.ssid]
        if not cands:
            return {"baseline": None, "exact": False}
        slot = time_slot(now)
        best = min(cands, key=lambda b: (slot_distance(b["time_slot"], slot), -(b["measured_at"] or b["updated_at"])))
        return {"baseline": best, "exact": best["time_slot"] == slot}

    def session_info(self):
        """진행 중인 세션 요약 (메모리만 읽음). 없으면 None."""
        ctx = self._ctx
        if not ctx:
            return None
        info = {"kind": ctx["kind"], "session_id": ctx["session_id"], "start": ctx["start"], "net": ctx["net"],
                "ext_target": getattr(self._probes, "ext_target", None), "state": self.state}
        if ctx["kind"] == "baseline":
            info.update(name=ctx["name"], duration=ctx["duration"])
        else:
            an, b = ctx["analyzer"], ctx.get("baseline")
            info.update(line=ctx.get("line"))
            info.update(baseline_name=b["name"] if b else None, uses_default=an.uses_default,
                        baseline_stats=an.baseline, availability=an._effective_availability(),
                        verdict=self.current_verdict, verdict_since=self.verdict_since)
        return info

    def recent_diagnosis(self):
        """가장 최근에 끝난 진단 -> {session_id, started_at, place, verdict} 또는 None (DB 만 읽음)."""
        for s in self.storage.list_sessions("diagnosis"):
            if s["status"] == "running":
                continue
            ev = [e for e in self.storage.list_events(s["id"]) if e["type"] == "verdict_change"]
            return {"session_id": s["id"], "started_at": sec(s["started_at"]), "place": s["place"],
                    "verdict": ev[-1]["to_verdict"] if ev else None}
        return None

    # ------------------------------------------------------------------ 내부
    def _require_idle(self):
        if self.state != IDLE:
            raise RuntimeError(f"현재 {self.state}입니다. 먼저 중지하세요.")

    def _require_no_vpn(self, what):
        """VPN 감시가 도는 동안에는 메인 측정을 시작하지 않는다 (12-03 사용자 결정, start_vpn 참고).
        감시 스레드는 '꺼짐' 이벤트를 보낸 직후 끝나므로, 화면이 그 이벤트를 보고 바로 시작해도 되게 잠깐 기다려 본다."""
        t = self._vpn_thread
        if t is not None and t.is_alive():
            t.join(0.5)
        if self.vpn_running():
            raise RuntimeError(f"VPN 감시 중에는 {what}할 수 없습니다. 설정에서 VPN 감시를 끈 뒤 다시 하세요.")
        if self.vpn_kept():                     # 감시는 멈췄어도 출구 서버가 켜져 있으면 같은 문제 (외부 ping 이 터널을 탐)
            raise RuntimeError(f"VPN 이 켜져 있어 {what}할 수 없습니다. 설정에서 VPN 을 끈 뒤 다시 하세요.")

    def _emit(self, type_, **data):
        self.events.put(Event(type_, data))

    def _auto_baseline(self, net):
        return self.match_baseline(net)["baseline"]

    def _launch(self, probes, state):
        self._probes = probes
        self.state = state
        self._stop_evt.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="engine")
        self._thread.start()

    def _run(self):
        ctx, probes = self._ctx, self._probes
        q = queue.Queue()
        builder = WindowBuilder(self.cfg["window_sec"])
        pending = []
        last_flush = last_step = time.time()
        last_wall, last_mono = time.time(), time.monotonic()
        ssid0 = ctx["net"].ssid
        result_status = "completed"
        try:
            probes.start(q)
            while not self._stop_evt.wait(1.0):
                now, mono = time.time(), time.monotonic()

                # 절전 복귀 / 시계 변경 감지: 실제 시각과 단조 시계가 따로 움직였으면 윈도우를 비운다
                if abs((now - last_wall) - (mono - last_mono)) > CLOCK_JUMP_SEC:
                    builder.reset()
                    if ctx["kind"] == "diagnosis":
                        ctx["analyzer"].reset()
                        self.storage.insert_event(ctx["session_id"], now, "clock_jump")
                    else:
                        result_status = "aborted"
                        self._emit("error", message="측정 중 절전 모드가 감지되어 기준점 측정을 중단했습니다.")
                        break
                    self._emit("clock_jump")
                last_wall, last_mono = now, mono

                items = self._take_notes(ctx, _drain(q))
                for x in items:
                    builder.add(x)
                    if isinstance(x, SlowSample) and x.ssid and ssid0 and x.ssid != ssid0:
                        self._on_network_change(ctx, builder, ssid0, x.ssid, now)
                        ssid0 = x.ssid
                pending.extend(items)
                self._emit("tick", items=items, state=self.state)

                if now - last_flush >= FLUSH_SEC:
                    self.storage.insert_items(ctx["session_id"], pending)
                    pending, last_flush = [], now

                if ctx["kind"] == "baseline":
                    if ctx.get("abort"):
                        result_status = "aborted"
                        break
                    elapsed = now - ctx["start"]
                    self._emit("baseline_progress", elapsed=elapsed, duration=ctx["duration"])
                    if now - last_step >= self.cfg["step_sec"] - 1e-6:
                        last_step = now
                        self._baseline_window(builder, now)
                    if elapsed >= ctx["duration"]:
                        break
                elif now - last_step >= self.cfg["step_sec"] - 1e-6:
                    last_step = now
                    self._step(ctx, builder, now)
            else:
                result_status = "aborted" if ctx["kind"] == "baseline" else "completed"
        except Exception as e:                      # 엔진이 조용히 죽지 않게
            result_status = "aborted"
            self._emit("error", message=f"엔진 오류: {e!r}")
        finally:
            probes.stop()
            self.storage.insert_items(ctx["session_id"], pending + self._take_notes(ctx, _drain(q)))
            self._finish(ctx, result_status)

    def _baseline_window(self, builder, now):
        """기준점 측정 화면의 지표 숫자: 진단과 같은 60초 윈도우 통계 (11-22, 표시용).
        저장하지 않고 기준 계산(baseline/, 저장된 측정값으로 따로)과도 무관. 실패해도 측정은 계속."""
        try:
            stats = window_stats(builder.snapshot(now), **stats_options(self.cfg))
        except Exception:
            return
        self._emit("baseline_window", ts=now, stats=stats)

    def _take_notes(self, ctx, items):
        """ProbeNote 는 측정값이 아니므로 골라내서 sessions.note 에 남기고, 나머지만 돌려준다.

        외부 ping 대상이 바뀌었으면 세션의 ext_target 을 고치고, 진단 중인데 기준의 대상과 달라졌으면
        이후 외부 ping 지표를 '모름'으로 돌린다 (RTT 가 대상마다 달라 비교할 수 없으므로. TCP 로 대신 판정).
        """
        rest = []
        for x in items:
            if isinstance(x, ProbeNote):
                msg = x.message
                if getattr(x, "peer_targets", None):
                    self.storage.set_session_peers(ctx["session_id"], x.peer_targets)
                if getattr(x, "isp_target", None):
                    self.storage.set_session_isp_target(ctx["session_id"], x.isp_target, x.isp_kind)
                    b = ctx.get("baseline")
                    if ctx.get("kind") == "diagnosis" and b and b.get("isp_target") and b["isp_target"] != x.isp_target:
                        ctx["analyzer"].mark_unavailable("isp")
                        msg += " 기준점과 대상이 달라 통신사 구간 지표는 '모름'으로 둡니다."
                if x.ext_target:
                    self.storage.set_session_ext_target(ctx["session_id"], x.ext_target)
                    b = ctx.get("baseline")
                    if ctx.get("kind") == "diagnosis" and b and b["ext_target"] != x.ext_target:
                        ctx["analyzer"].mark_unavailable("ext")
                        msg += (f" 기준점은 {b['ext_target']}(으)로 측정되어 외부 ping 지표는 '모름'으로 두고 "
                                f"TCP 연결 시간으로 대신 판정합니다.")
                stamp = time.strftime("%H:%M:%S", time.localtime(x.ts))
                self.storage.append_session_note(ctx["session_id"], f"[{stamp}] {msg}")
                self._emit("probe_note", message=polish(msg))   # 화면·콘솔 문체로 (DB 기록은 그대로)
            else:
                rest.append(x)
        return rest

    def _step(self, ctx, builder, now):
        res = ctx["analyzer"].step(builder.snapshot(now), now)
        self.storage.insert_window_result(ctx["session_id"], res)
        self._emit("window", result=res)
        if res.changed and res.verdict != WARMUP:
            self.current_verdict = res.verdict
            self.verdict_since = now
            eid = self.storage.insert_event(ctx["session_id"], now, "verdict_change",
                                            from_verdict=res.previous, to_verdict=res.verdict,
                                            confidence=res.confidence, snapshot=res.status)
            self._emit("verdict_change", event_id=eid, result=res)
            if res.verdict != "정상":
                threading.Thread(target=self._explain, args=(ctx, eid, res), daemon=True).start()
        # 정상인데 신호만 약함(detail.weak_signal)이 히스테리시스 횟수만큼 이어지면 한 번 알린다
        weak = res.verdict == res.raw.label == "정상" and res.raw.detail.get("weak_signal")
        ctx["weak_run"] = ctx.get("weak_run", 0) + 1 if weak else 0
        if ctx["weak_run"] == self.cfg["hysteresis_n"]:
            threading.Thread(target=self._explain, args=(ctx, None, res), daemon=True).start()

    def _explain(self, ctx, event_id, res):
        """event_id 가 None 이면 판정 변경이 아닌 알림(정상 + 신호 약함)이라 events 에는 남기지 않는다."""
        payload = build_payload(res, band=ctx["net"].band, time_desc=ctx.get("slot"),
                                isp=(ctx.get("line") or {}).get("isp"))
        r = self.explainer.explain(payload)
        if event_id is not None:
            self.storage.update_event_llm(event_id, r["model"], r["prompt_version"], payload, r["text"],
                                          r["latency_ms"], r["ok"], r["fallback"], error=r.get("error"))
        self._emit("explanation", event_id=event_id, text=r["text"], ok=r["ok"], error=r.get("error"))

    def _on_network_change(self, ctx, builder, old, new, now):
        builder.reset()
        self._emit("network_change", old=old, new=new)
        if ctx["kind"] == "diagnosis":
            ctx["analyzer"].reset()
            self.storage.insert_event(ctx["session_id"], now, "network_change", note=f"{old} -> {new}")
        else:
            ctx["abort"] = True
            self._emit("error", message="기준점 측정 중 Wi-Fi 가 바뀌어 측정을 중단했습니다.")

    def _finish(self, ctx, status):
        sid = ctx["session_id"]
        try:
            if ctx["kind"] == "baseline":
                if status == "completed":
                    self._finish_baseline(ctx)
                else:
                    self.storage.finish_session(sid, "aborted")
                    self._emit("baseline_done", ok=False, message="기준점 측정이 중단되었습니다. 기존 기준점은 유지됩니다.",
                               name=ctx["name"], baseline_id=None)
            else:
                self.label_end()
                self.storage.finish_session(sid, "completed",
                                            availability=ctx["analyzer"].availability or {})
        finally:
            # _ctx 를 먼저 비우고 IDLE 로 (잠금 안에서). 예전 순서(IDLE → _ctx=None)는 그 사이에 다른 스레드가
            # 새 측정을 시작하면(_require_idle 통과 → 새 _ctx) 방금 만든 새 _ctx 를 None 으로 지울 수 있었다.
            with self._lock:
                if self._ctx is ctx:
                    self._ctx = None
                    self.state = IDLE
            self._emit("stopped", kind=ctx["kind"], session_id=sid)

    def _finish_baseline(self, ctx):
        sid = ctx["session_id"]
        res = compute_baseline(self.storage.load_items(sid), self.cfg)
        if not res.ok:
            self.storage.finish_session(sid, "rejected", note=res.message, availability=res.availability)
            self._emit("baseline_done", ok=False, message=polish(res.message) + " 기존 기준점은 유지됩니다.",
                       name=ctx["name"], baseline_id=None)
            return
        self.storage.finish_session(sid, "completed", availability=res.availability)
        bid = self.storage.save_baseline(ctx["name"], ctx["place"], ctx["slot"], ctx["day"], ctx["net"].ssid,
                                         sid, res.stats, res.availability)
        note = ""
        if not res.availability.get("gw", True):
            note = " (이 네트워크는 공유기 ping 이 막혀 있어 해당 지표는 판정에서 제외됩니다)"
        self._emit("baseline_done", ok=True, message=polish(res.message) + note, name=ctx["name"], baseline_id=bid)


def _wifi_snapshot(probes):
    """화면의 '신호 양호' 표시용. 실제 측정 프로브면 기존 get_wifi() 를 한 번 부른다 (probes/ 는 고치지 않음).
    시뮬레이션 등 다른 프로브는 None."""
    if type(probes).__module__ != "netdiag.probes.live":
        return None
    from netdiag.probes.live import get_wifi
    w = get_wifi()
    return {"signal_pct": w.get("signal_pct"), "connected": w.get("connected")}


def _drain(q):
    out = []
    while True:
        try:
            out.append(q.get_nowait())
        except queue.Empty:
            return out
