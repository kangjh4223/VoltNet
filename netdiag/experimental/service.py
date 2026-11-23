"""화면(Engine)용 실험 기능 창구: Wi-Fi 탐색(스캔) / 측정 / 갈아타기 (2026-11-22, 화면 '탐색' 칸).

콘솔 명령(wifi-scan / wifi-probe / wifi-switch, cli.py)의 함수를 그대로 쓴다 (측정·점수·판단 규칙이 같게).
명령이 콘솔에 찍던 진행 문구는 progress(줄) 로 넘긴다 (화면 진행 표시). 오래 걸리니 Engine 이 백그라운드에서 부른다.

- 측정 어댑터: 외장 어댑터가 꽂혀 있으면 그걸로 재고(지금 연결은 안 끊김, 갈아탈 때도 끊김 없이), 없으면 지금 어댑터로
  (재는 동안 인터넷이 잠깐씩 끊김 → 화면이 먼저 확인받음)
- 진단 판정이 있으면 원인에 맞는 후보만 잰다 (cause.py, wifi-switch 와 같음). 판정상 '바꿀 이유 없음'(정상·내 트래픽)이어도
  사용자가 직접 누른 측정이라 재기는 한다 (같은 전파만 빼는 기본 방식)
- 메인 기능과 겹침(기준점 측정 중, 진단 중 + 지금 어댑터로 재기)은 cli.main_conflict 규칙 그대로 (Engine 상태를 넘김)
"""
import contextlib
import io
import sys
import threading
import time
import types

class _Lines(io.TextIOBase):
    """print 를 줄 단위로 progress 에 넘긴다 (end='' 로 이어 찍는 '연결 중… 6.2초' 도 한 줄로 모아서)."""

    def __init__(self, progress):
        self.progress, self.buf, self.busy = progress, "", False

    def write(self, s):
        self.buf += s
        while "\n" in self.buf:
            line, self.buf = self.buf.split("\n", 1)
            if line.strip():
                self.busy = True                 # progress 안에서 print 하면 원래 stdout 으로 (되돌아와 끝없이 돌지 않게)
                try:
                    self.progress(line.strip())
                finally:
                    self.busy = False
        return len(s)

    def flush(self):
        pass


class _Router(io.TextIOBase):
    """sys.stdout 자리에 하나만: 가로채는 중인 스레드의 print 는 그 스레드의 _Lines 로, 나머지는 원래 stdout 으로.
    (예비 자동 전환은 몇 시간씩 돌아서, 전역 잠금으로 가로채면 그동안 탐색 측정이 막혔음, 11-22)"""

    def __init__(self, orig):
        self.orig, self.sinks = orig, {}

    def write(self, s):
        sink = self.sinks.get(threading.get_ident())
        if sink is not None and not sink.busy:
            return sink.write(s)
        return self.orig.write(s) if self.orig else len(s)

    def flush(self):
        if self.orig:
            try:
                self.orig.flush()
            except Exception:
                pass


_router_lock = threading.Lock()


@contextlib.contextmanager
def _captured(progress):
    out = _Lines(progress or (lambda _l: None))
    with _router_lock:
        if not isinstance(sys.stdout, _Router):
            sys.stdout = _Router(sys.stdout)
        router = sys.stdout
        router.sinks[threading.get_ident()] = out
    try:
        yield
    finally:
        router.sinks.pop(threading.get_ident(), None)
        if out.buf.strip():
            out.progress(out.buf.strip())


def _args(iface, probe_iface=None, **kw):
    """cli 명령과 같은 기본값 (cli._common_args)."""
    a = dict(iface=iface, probe_iface=probe_iface, no_metric_guard=False, profile=None, max=None, no_download=False,
             no_scan=False, no_group=False, open=False, auto_portal=True, switch_config=None,
             save="reports/experimental", verbose=False, no_memo=False, db=None, dry_run=False,
             min_gain=None, min_gain_abs=None, no_seamless=False, cause="none")
    a.update(kw)
    return types.SimpleNamespace(**a)


class WifiService:
    available = sys.platform == "win32"

    def __init__(self, switch_config=None):
        self.switch_config = switch_config

    # ------------------------------------------------------------------ 어댑터
    def adapters(self):
        """(지금 어댑터 이름, 외장 어댑터 이름 또는 None). 지금 어댑터 = 인터넷이 나가는 무선 어댑터 (없으면 'Wi-Fi')."""
        from netdiag.experimental import probe_live as pl
        from netdiag.experimental.wlanapi import Wlan
        with Wlan() as w:
            names = [pl.alias_of_guid(it["guid_str"]) for it in w.interfaces()]
        names = [n for n in names if n]
        route = pl.default_route()
        main = route if route in names else ("Wi-Fi" if "Wi-Fi" in names else (names[0] if names else "Wi-Fi"))
        ext = next((n for n in names if n != main), None)
        return main, ext

    def adapter_info(self):
        """외장 어댑터 인식 상태 (설정 화면): {name, description, state, ssid, guid} 또는 None(없음)."""
        from netdiag.experimental import probe_live as pl
        from netdiag.experimental.wlanapi import Wlan
        with Wlan() as w:
            its = w.interfaces()
        named = [(pl.alias_of_guid(it["guid_str"]), it) for it in its]
        names = [n for n, _ in named if n]
        route = pl.default_route()
        main = route if route in names else ("Wi-Fi" if "Wi-Fi" in names else (names[0] if names else None))
        for n, it in named:
            if n and n != main:
                st = pl.wifi_state(n)
                return {"name": n, "description": it["description"], "state": it["state"],
                        "ssid": st.get("ssid") if st.get("connected") else None, "guid": it["guid_str"]}
        return None

    def helper_status(self, guid=None):
        """UAC 없이 쓰기(작업 스케줄러 도우미) 상태: {installed, current, allowed}."""
        from netdiag.experimental import taskhelper
        from netdiag.experimental.pending import norm_guid
        st = taskhelper.status()
        return {"installed": bool(st["registered"] and st["files"]), "current": bool(st["script_current"]),
                "allowed": bool(guid) and norm_guid(guid) in st["guids"]}

    def helper_install(self, guid):
        """설치 (UAC 1번). 이미 허용된 어댑터는 그대로 두고 이 어댑터를 더함. 반환 {ok, why}."""
        from netdiag.experimental import taskhelper
        ok, why = taskhelper.install(sorted(set(taskhelper.status()["guids"]) | {guid}))
        return {"ok": ok, "why": why}

    def helper_remove(self):
        from netdiag.experimental import taskhelper
        ok, why = taskhelper.remove()
        return {"ok": ok, "why": why}

    # ------------------------------------------------------------------ 못 되돌린 설정 정리
    def cleanup(self, progress=None):
        """지난번에 외장이 뽑혀 못 되돌린 우선순위·못 지운 임시 프로필을 정리 (cli.cleanup_leftovers 그대로, 11-23).
        화면이 앱을 켤 때·외장을 다시 꽂았을 때·갈아타기 전에 부름. 반환 {metrics, profiles: 되돌린/지운 개수,
        left_metrics, left_profiles: 아직 남은 개수(그 어댑터가 없어서)}. 남은 게 없으면 아무것도 안 함 (관리자 권한도 안 부름)."""
        from netdiag.experimental import pending
        from netdiag.experimental.cli import cleanup_leftovers
        before = pending.load()
        out = {"metrics": 0, "profiles": 0, "left_metrics": 0, "left_profiles": 0}
        if not before["metrics"] and not before["profiles"]:
            return out
        with _captured(progress):
            cleanup_leftovers()
        after = pending.load()
        out.update(metrics=len(before["metrics"]) - len(after["metrics"]),
                   profiles=len(before["profiles"]) - len(after["profiles"]),
                   left_metrics=len(after["metrics"]), left_profiles=len(after["profiles"]))
        return out

    # ------------------------------------------------------------------ 스캔
    def scan(self):
        """주변 네트워크. 반환 {iface, external, current(지금 연결 상태), rows(cli 의 후보 행, 연결 전 점수 순)}."""
        from netdiag.experimental import probe_live as pl
        from netdiag.experimental.cli import _scan_rows, remember_scan
        from netdiag.experimental.scan import load_switch_config
        cfg = load_switch_config(self.switch_config)
        iface, ext = self.adapters()
        cur = pl.wifi_state(iface)
        _, rows = _scan_rows(cur.get("description"), cfg, True)
        remember_scan(_args(iface), rows)
        return {"iface": iface, "external": ext, "current": cur, "rows": rows, "time": time.time()}

    # ------------------------------------------------------------------ 측정
    def measure(self, verdict=None, act=None, use_external=True, progress=None):
        """후보를 짧게 재서 점수 (cli wifi-probe 와 같음) + 갈아탈지 판단 (choose_switch, 원인 규칙 반영).
        act: 메인 기능 상태 {kind, live, ext_target} (Engine 이 넘김). 반환 {results, decision, mode, external}.
        못 하면 RuntimeError(이유)."""
        from netdiag.experimental import cause
        from netdiag.experimental import probe_live as pl
        from netdiag.experimental.cli import (_band, _cleanup, _measure_phase, _prepare, _restore, cause_targets,
                                              mark_cause_exclusions)
        from netdiag.experimental.probe import choose_switch
        from netdiag.experimental.scan import load_switch_config, router_key
        cfg = load_switch_config(self.switch_config)
        iface, ext = self.adapters()
        args = _args(iface, ext if use_external else None, main_act=act)
        mode = cause.policy_for(verdict)[0] if verdict else cause.DEFAULT[0]
        if mode == cause.STAY:
            mode = cause.DEFAULT[0]
        created, results = [], []
        with _captured(progress):
            try:
                alias, orig_ssid, orig_profile, targets, _route = _prepare(args, cfg)
            except SystemExit as e:
                raise RuntimeError(str(e.code) if e.code else "측정을 시작하지 못했습니다")
            w0 = pl.wifi_state(alias)
            cur_router, cur_band = router_key(w0.get("bssid")), _band(w0.get("band"))
            targets, dropped = cause_targets(targets, mode, cur_router, cur_band)
            for r, why in dropped:
                print(f"  (뺌) {r['ssid']}: {why}")
            try:
                results = _measure_phase(alias, targets, cfg, args, time.perf_counter(), created)
            finally:
                if not args.probe_iface:
                    _restore(alias, orig_profile, orig_ssid, cfg)
                _cleanup(created)
            mark_cause_exclusions(results, mode, cur_router, cur_band)
        return {"results": results, "decision": choose_switch(results, cfg["switch"]), "mode": mode,
                "external": args.probe_iface, "time": time.time()}

    # ------------------------------------------------------------------ 예비 자동 전환 (이중 연결)
    def run_dual(self, stop_event, on_event=None, progress=None, db=None):
        """wifi-dual (문제 때만 방식)을 stop_event 가 켜질 때까지 돌린다 (끝나면 우선순위·외장을 원래대로).
        on_event(kind, data): watching / search / switch / return / hold. 다운로드 측정은 뺌 (예비가 핫스팟이면 데이터).
        못 하면 RuntimeError."""
        from netdiag.experimental.cli import cmd_wifi_dual
        iface, ext = self.adapters()
        if not ext:
            raise RuntimeError("외장 어댑터가 인식되지 않았습니다")
        args = _args(iface, ext, backup=None, minutes=None, standby=False, ready=True, no_download=True, db=db,
                     stop_event=stop_event, on_event=on_event)   # 화면은 미리 붙여 두기 + 보완 (11-23 사용자 결정)
        with _captured(progress):
            try:
                cmd_wifi_dual(args)
            except SystemExit as e:
                raise RuntimeError(str(e.code) if e.code else "예비 자동 전환을 시작하지 못했습니다")

    # ------------------------------------------------------------------ 갈아타기
    def switch(self, best, act=None, progress=None):
        """best(측정 결과 행)로 갈아탄다. 외장이 있으면 끊김 없이 (cli._seamless_switch), 없으면 보통 방식.
        반환 {ok, ssid, seamless}. 못 하면 RuntimeError."""
        from netdiag.experimental import probe_live as pl
        from netdiag.experimental.cli import (_cleanup, _measure_phase, _restore, _seamless_switch, _switch_internal,
                                              main_conflict)
        from netdiag.experimental.scan import load_switch_config
        cfg = load_switch_config(self.switch_config)
        iface, ext = self.adapters()
        args = _args(iface, ext, main_act=act)
        busy = main_conflict(args, cfg, act=act)
        if busy:
            raise RuntimeError(busy)
        self.cleanup(progress)                   # 측정을 안 거치는 경로라 여기서도 (지난번에 못 되돌린 우선순위 등)
        w0 = pl.wifi_state(iface)
        orig = (w0.get("profile"), w0.get("ssid") if w0.get("connected") else None)
        created, st = [], {"ok": False, "seamless": None}
        with _captured(progress):
            try:
                if ext:
                    def then(_results, ctx):
                        st["ok"], st["seamless"] = _seamless_switch(iface, ctx["meas"], ctx["guard"], best, cfg, args,
                                                                    created, orig)
                    _measure_phase(iface, [], cfg, args, time.perf_counter(), created, then=then, probe_first=False)
                else:
                    st["ok"] = _switch_internal(iface, best, cfg, args, created)
                if not st["ok"]:
                    _restore(iface, *orig, cfg)
            finally:
                _cleanup(created, keep=(iface, best.get("profile")) if st["ok"] else None)
        return {"ok": st["ok"], "ssid": best.get("ssid"), "seamless": st["seamless"],
                "now": pl.wifi_state(iface).get("ssid")}


class SimWifiService:
    """시뮬레이션·테스트용 (Windows·실제 Wi-Fi 없이 화면 흐름 확인). 정해진 목록과 측정 결과를 돌려준다."""
    available = True

    ROWS = [
        {"ssid": "SIM_WiFi", "prescore": 56.0, "connected": True, "eligible": True, "open": False,
         "profile": "SIM_WiFi", "reason": "", "best": {"rssi_dbm": -45, "band": "2.4", "channel": 6}},
        {"ssid": "SIM_WiFi_5G", "prescore": 61.5, "connected": False, "eligible": True, "open": False,
         "profile": "SIM_WiFi_5G", "reason": "", "best": {"rssi_dbm": -52, "band": "5", "channel": 149}},
        {"ssid": "SIM_Hotspot", "prescore": 48.2, "connected": False, "eligible": True, "open": False,
         "profile": "SIM_Hotspot", "reason": "", "best": {"rssi_dbm": -40, "band": "5", "channel": 36}},
        {"ssid": "Cafe_Free", "prescore": 30.1, "connected": False, "eligible": False, "open": True,
         "profile": None, "reason": "저장된 비밀번호 없음", "best": {"rssi_dbm": -78, "band": "2.4", "channel": 1}},
    ]
    SCORES = {"SIM_WiFi": 70.5, "SIM_WiFi_5G": 88.9, "SIM_Hotspot": 72.8}

    def __init__(self, delay=0.3, external=None):
        self.delay, self.external, self.current, self.helper = delay, external, "SIM_WiFi", False

    def adapters(self):
        return "Wi-Fi", self.external

    pending = None                               # 테스트: {"metrics": 1, ...} 처럼 정리 결과를 흉내

    def cleanup(self, progress=None):
        out = {"metrics": 0, "profiles": 0, "left_metrics": 0, "left_profiles": 0}
        if self.pending:
            if self.external:
                out.update(metrics=self.pending.get("metrics", 0), profiles=self.pending.get("profiles", 0))
                self.pending = None
            else:
                out.update(left_metrics=self.pending.get("metrics", 0), left_profiles=self.pending.get("profiles", 0))
        return out

    def adapter_info(self):
        return ({"name": self.external, "description": "SIM USB Wi-Fi", "state": "connected", "ssid": None,
                 "guid": "00000000-0000-0000-0000-000000000002"} if self.external else None)

    def helper_status(self, guid=None):
        return {"installed": self.helper, "current": self.helper, "allowed": self.helper and bool(guid)}

    def helper_install(self, guid):
        time.sleep(self.delay)
        self.helper = True
        return {"ok": True, "why": ""}

    def helper_remove(self):
        time.sleep(self.delay)
        self.helper = False
        return {"ok": True, "why": ""}

    def _rows(self):
        return [dict(r, connected=r["ssid"] == self.current) for r in self.ROWS]

    def scan(self):
        time.sleep(self.delay)
        return {"iface": "Wi-Fi", "external": self.external, "current": {"ssid": self.current, "connected": True,
                "band": "2.4GHz", "signal_pct": 90}, "rows": self._rows(), "time": time.time()}

    def measure(self, verdict=None, act=None, use_external=True, progress=None):
        if act and act.get("live") and act.get("kind") == "baseline":
            raise RuntimeError("메인 기능이 기준점을 측정하는 중이에요. 기준점 측정이 끝난 뒤에 실행해 주세요")
        results = []
        for r in self._rows():
            if not r["eligible"]:
                continue
            time.sleep(self.delay)
            if progress:
                progress(f"{r['ssid']} 연결 중… 점수 {self.SCORES.get(r['ssid'])}")
            results.append({"ssid": r["ssid"], "profile": r["profile"], "was_connected": r["connected"],
                            "postscore": self.SCORES.get(r["ssid"]),
                            "line": {"same_as_current": r["ssid"] != "SIM_Hotspot", "isp": "SIM 통신사"}})
        from netdiag.experimental.probe import choose_switch
        return {"results": results, "decision": choose_switch(results, {"min_gain_pct": 0, "min_gain_abs": 10}),
                "mode": "other_radio", "external": self.external, "time": time.time()}

    def run_dual(self, stop_event, on_event=None, progress=None, db=None):
        """시뮬레이션: 지켜보다가 (dual_script 가 있으면) 정해진 사건을 차례로 알림."""
        if not self.external:
            raise RuntimeError("외장 어댑터가 인식되지 않았습니다")
        if on_event:
            on_event("watching", {"backup": None})
        for kind, data in getattr(self, "dual_script", []):
            if stop_event.wait(self.delay):
                return
            if on_event:
                on_event(kind, data)
        stop_event.wait()

    def switch(self, best, act=None, progress=None):
        time.sleep(self.delay)
        if progress:
            progress(f"{best['ssid']} 로 갈아타는 중… 완료")
        self.current = best["ssid"]
        return {"ok": True, "ssid": best["ssid"], "seamless": None, "now": self.current}
