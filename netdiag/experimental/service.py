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

from netdiag.config import experimental_save_dir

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
             save=experimental_save_dir(), verbose=False, no_memo=False, db=None, dry_run=False,
             min_gain=None, min_gain_abs=None, no_seamless=False, cause="none", force=False)
    a.update(kw)
    return types.SimpleNamespace(**a)


def vpn_keep_after(rc, stop_reason, server_dead, keep_requested):
    """VPN 감시가 끝난 뒤 출구 서버를 켜 둘지 (12-03 사용자 결정, 순수).
    - 스스로 멈춤(rc != 0, 이유 있음): 이유가 '출구 서버 응답 없음'이면 끔(켜 두면 인터넷이 막힘), 아니면 켜 둠
      (외장 뽑힘·원래 Wi-Fi 바뀜·도우미 멈춤·우선순위 못 바꿈: 서버는 살아 있어 VPN 은 쓸 수 있음)
    - 멈춤 요청으로 끝남(rc == 0): 요청이 '켜 둔 채 멈춤'(외장 뽑힘)이면 켜 둠, 사용자가 끄거나 앱 종료면 끔
    - 시작을 못 함(rc != 0, 이유 없음)·오류: 끔"""
    if rc:
        return bool(stop_reason) and not server_dead
    return rc == 0 and bool(keep_requested)


class WifiService:
    available = sys.platform == "win32"

    def __init__(self, switch_config=None):
        self.switch_config = switch_config
        self._last_rows = None                   # 마지막 스캔 행 (같은 공유기 다른 대역 찾기에 씀)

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

    def driverless(self):
        """외장이 안 보일 때: 드라이버가 없는 USB 장치 (설정 화면 안내, 11-23)."""
        from netdiag.experimental import probe_live as pl
        return pl.driverless_usb()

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
        left_metrics, left_profiles: 아직 남은 개수(그 어댑터가 없어서)}. 남은 게 없으면 아무것도 안 함 (관리자 권한도 안 부름).
        + (12-03) 지난 실행의 VPN 감시가 켠 채 끝난 출구 서버도 끔: vpn = 끈 서버 이름, vpn_left = 끄지 못한 서버 이름."""
        from netdiag.experimental import pending, vpn
        from netdiag.experimental.cli import cleanup_leftovers
        before = pending.load()
        out = {"metrics": 0, "profiles": 0, "left_metrics": 0, "left_profiles": 0, "vpn": None, "vpn_left": None}
        if not getattr(self, "_vpn_active", False) and not getattr(self, "_vpn_kept", None):
            out["vpn"], out["vpn_left"] = vpn.clear_leftover_exit_node()   # 감시가 멈춘 뒤 일부러 켜 둔 것은 빼고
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
        self._last_rows = rows
        return {"iface": iface, "external": ext, "current": cur, "rows": rows, "time": time.time(),
                "saved_psk": self._saved_psk(iface),
                "ext_profiles": sorted(self._profiles(ext)) if ext else []}   # 외장에 저장된 이름 (로그인 입력 대상)

    def _saved_psk(self, iface):
        """비밀번호 하나로 붙는 저장된 Wi-Fi 프로필 이름 (다른 Wi-Fi 에 같은 비밀번호 쓰기 목록). 못 읽으면 []."""
        from netdiag.experimental import creds
        from netdiag.experimental import probe_live as pl
        out = []
        try:
            for n in pl.profile_names(iface):
                try:
                    if creds.has_shared_key(pl.profile_xml(iface, n)):
                        out.append(n)
                except Exception:
                    continue
        except Exception:
            return []
        return out

    # ------------------------------------------------------------------ 측정
    def measure(self, verdict=None, act=None, use_external=True, progress=None, share_password=False,
                skip_if_same_line=False):
        """후보를 짧게 재서 점수 (cli wifi-probe 와 같음) + 갈아탈지 판단 (choose_switch, 원인 규칙 반영).
        act: 메인 기능 상태 {kind, live, ext_target} (Engine 이 넘김). 반환 {results, decision, mode, external}.
        share_password: 같은 공유기 다른 대역에 저장된 비밀번호로 시도 (설정, 11-23).
        skip_if_same_line: 자동 탐색용 (12-02). 회선 문제 + 내장만 + 기억상 후보가 모두 같은 회선이면 재지 않고
        {skipped: 'same_line', same: [SSID]} 로 돌아옴 (재면 후보마다 끊김만 생김. 빼지는 않으니 사용자가 빠른 측정으로 잴 수 있음).
        새로 만든 프로필(비밀번호 입력·다른 대역)은 붙으면 확인, 못 붙으면 지움 (_settle_added). 못 하면 RuntimeError(이유)."""
        from netdiag.experimental import cause
        from netdiag.experimental import probe_live as pl
        from netdiag.experimental.cli import (_band, _cleanup, _measure_phase, _memo, _prepare, _restore, cause_targets,
                                              current_line_id, mark_cause_exclusions, only_same_line)
        from netdiag.experimental.probe import choose_switch
        from netdiag.experimental.scan import load_switch_config, router_key
        cfg = load_switch_config(self.switch_config)
        iface, ext = self.adapters()
        args = _args(iface, ext if use_external else None, main_act=act,
                     on_step=(lambda d: progress(d)) if progress else None)   # 구조화된 진행 (dict, 화면 줄 상태용)
        mode = cause.policy_for(verdict)[0] if verdict else cause.DEFAULT[0]
        if mode == cause.STAY:
            mode = cause.DEFAULT[0]
        created, results, shared = [], [], []
        with _captured(progress):
            if share_password:
                shared = self._share_siblings(iface)
            try:
                alias, orig_ssid, orig_profile, targets, _route = _prepare(args, cfg)
            except SystemExit as e:
                raise RuntimeError(str(e.code) if e.code else "측정을 시작하지 못했습니다")
            w0 = pl.wifi_state(alias)
            cur_router, cur_band = router_key(w0.get("bssid")), _band(w0.get("band"))
            targets, dropped = cause_targets(targets, mode, cur_router, cur_band)
            for r, why in dropped:
                print(f"  (뺌) {r['ssid']}: {why}")
            if skip_if_same_line and mode == cause.OTHER_LINE and not args.probe_iface:
                memo = _memo(args)
                same = only_same_line(targets, memo, current_line_id(memo, alias))
                if same:
                    _cleanup(created)
                    return {"results": [], "decision": None, "mode": mode, "external": None, "time": time.time(),
                            "skipped": "same_line", "same": same}
            try:
                results = _measure_phase(alias, targets, cfg, args, time.perf_counter(), created)
            finally:
                if not args.probe_iface:
                    _restore(alias, orig_profile, orig_ssid, cfg)
                _cleanup(created)
                self._settle_added(iface, results, shared)
            mark_cause_exclusions(results, mode, cur_router, cur_band)
        return {"results": results, "decision": choose_switch(results, cfg["switch"]), "mode": mode,
                "external": args.probe_iface, "time": time.time()}

    # ------------------------------------------------------------------ 연결 정보 입력 (11-23)
    def add_password(self, ssid, auth, password):
        """저장 안 된 Wi-Fi 에 비밀번호를 넣어 Windows 프로필로 등록 (이 사용자, 수동 연결). 비밀번호는 Windows 가 보관하고
        여기서는 어디에도 남기지 않는다. 다음 빠른 측정에서 붙으면 확인, 못 붙으면 지운다. 반환 {ok, ssid}. 못 하면 RuntimeError."""
        from netdiag.experimental import added, creds
        from netdiag.experimental import probe_live as pl
        kind = creds.password_kind(auth)
        if kind == "enterprise":
            raise RuntimeError("아이디·비밀번호로 로그인하는 Wi-Fi(학교·회사)는 아직 입력할 수 없습니다.")
        if kind == "open":
            raise RuntimeError("비밀번호가 없는 Wi-Fi 입니다.")
        if kind != "psk":
            raise RuntimeError("이 Wi-Fi 의 보안 방식은 아직 지원하지 않습니다.")
        why = creds.password_problem(password)
        if why:
            raise RuntimeError(why)
        iface, _ext = self.adapters()
        ok, why = pl.set_profile_xml(iface, creds.psk_profile_xml(ssid, auth, password))
        if not ok:
            raise RuntimeError(f"Windows 가 이 정보를 저장하지 않았습니다 ({why})")
        added.add(ssid, ssid, pl.wifi_state(iface).get("guid"), "password")
        return {"ok": True, "ssid": ssid}

    def add_login(self, ssid, auth, username, password, overwrite=True):
        """아이디·비밀번호로 로그인하는 Wi-Fi(학교·회사, PEAP)를 Windows 프로필로 (이 사용자, 수동 연결). 아이디·비밀번호는
        Windows 가 보관하고 여기서는 남기지 않는다. 확인·삭제는 비밀번호와 같음.
        내장·외장 중 **그 Wi-Fi 프로필이 없는 어댑터마다** 만든다 (12-02: 예전엔 내장에만 → 외장으로 잴 수 없었음).
        어댑터가 WPA3-Enterprise 를 지원하지 않으면 WPA2-Enterprise 로 다시 시도 (학교 AP 는 둘 다 받는 겸용,
        외장 MediaTek USB 는 WPA3 기업용 미지원. 12-02 학교 실기).
        overwrite=False (같은 이름의 다른 대역에 같이 넣을 때): 두 어댑터에 다 있으면 건드리지 않음 (adapters 빈 목록).
        반환 {ok, ssid, adapters: [(어댑터, 쓴 인증 방식)]}. 하나도 못 만들면 RuntimeError."""
        from netdiag.experimental import creds
        from netdiag.experimental import probe_live as pl
        if creds.password_kind(auth) != "enterprise":
            raise RuntimeError("아이디가 필요 없는 Wi-Fi 입니다. 비밀번호만 입력하세요.")
        why = creds.login_problem(username, password)
        if why:
            raise RuntimeError(why)
        iface, ext = self.adapters()
        targets = [a for a in (iface, ext) if a and ssid not in self._profiles(a)]
        if not targets:                              # 둘 다 이미 있음 -> 내장 것을 새 입력으로 바꿈 (예전과 같음)
            if not overwrite:
                return {"ok": True, "ssid": ssid, "adapters": []}
            targets = [iface]
        user_xml = creds.eap_user_xml(username, password)
        trust = self._trust_for(ssid, (iface, ext))
        made, errors = [], []
        for alias in targets:
            ok, why, used = self._set_login(alias, ssid, auth, user_xml, trust)
            if ok:
                made.append((alias, used))
            else:
                errors.append(why)
        if not made:
            raise RuntimeError(errors[0] if errors else "Windows 가 이 정보를 저장하지 않았습니다")
        return {"ok": True, "ssid": ssid, "adapters": made}

    @staticmethod
    def _profiles(alias):
        from netdiag.experimental import probe_live as pl
        try:
            return set(pl.profile_names(alias))
        except Exception:
            return set()

    @staticmethod
    def _trust_for(ssid, adapters):
        """같은 Wi-Fi 또는 같은 이름의 다른 대역의 저장된 아이디·비밀번호 프로필 중, 사용자가 이미 학교 서버 인증서를
        받아들인 것(creds.server_trust)의 XML. 같은 이름을 먼저. 새 프로필을 이것을 본떠 만들면 Windows 가 다시 묻지 않는다.
        없으면 None (그때는 새로 짜고, 처음 연결 때 Windows 가 물음)."""
        from netdiag.experimental import creds
        from netdiag.experimental import probe_live as pl
        base = creds.band_base(ssid)
        found = []
        for alias in [a for a in adapters if a]:
            for name in WifiService._profiles(alias):
                if name != ssid and creds.band_base(name) != base:
                    continue
                try:
                    x = pl.profile_xml(alias, name)
                except Exception:
                    x = None
                if creds.server_trust(x):
                    found.append((name != ssid, x))
        found.sort(key=lambda x: x[0])
        return found[0][1] if found else None

    @staticmethod
    def _set_login(alias, ssid, auth, user_xml, trust=None):
        """한 어댑터에 PEAP 프로필 + 아이디·비밀번호. 반환 (성공, 실패 이유, 쓴 인증 방식)."""
        from netdiag.experimental import added, creds
        from netdiag.experimental import probe_live as pl
        why = ""
        for a in creds.enterprise_auth_tries(auth):
            xml = (creds.retarget_enterprise_xml(trust, ssid, a) if trust else None) or creds.peap_profile_xml(ssid, a)
            ok, why = pl.set_profile_xml(alias, xml, all_users=True)
            if ok:
                break
        else:
            return False, f"Windows 가 이 정보를 저장하지 않았습니다 ({why})", None
        ok, why = pl.set_login(alias, ssid, user_xml)
        if not ok:
            pl.delete_profile(alias, ssid)
            return False, f"Windows 가 아이디·비밀번호를 저장하지 않았습니다 ({why})", None
        added.add(ssid, ssid, pl.wifi_state(alias).get("guid"), "login")
        return True, "", a

    def copy_password(self, ssid, auth, source):
        """저장된 Wi-Fi(source 프로필)와 같은 비밀번호로 ssid 프로필을 만든다 (암호화된 키를 그대로 옮김, 평문을 안 봄).
        다음 빠른 측정에서 붙으면 확인, 못 붙으면 지운다. 반환 {ok, ssid, source}. 못 하면 RuntimeError."""
        from netdiag.experimental import added, creds
        from netdiag.experimental import probe_live as pl
        if creds.password_kind(auth) == "enterprise":
            raise RuntimeError("아이디·비밀번호로 로그인하는 Wi-Fi(학교·회사)는 아직 입력할 수 없습니다.")
        iface, _ext = self.adapters()
        try:
            xml = creds.retarget_profile_xml(pl.profile_xml(iface, source), ssid, auth)
        except Exception:
            xml = None
        if not xml:
            raise RuntimeError(f"‘{source}’ 의 비밀번호를 읽지 못했습니다.")
        ok, why = pl.set_profile_xml(iface, xml)
        if not ok:
            raise RuntimeError(f"Windows 가 이 정보를 저장하지 않았습니다 ({why})")
        added.add(ssid, ssid, pl.wifi_state(iface).get("guid"), f"sibling:{source}")
        return {"ok": True, "ssid": ssid, "source": source}

    def _share_siblings(self, iface):
        """같은 공유기 다른 대역: 저장된 프로필의 암호화된 비밀번호를 옮겨 새 프로필 (확인 전). 반환 만든 SSID 목록."""
        from netdiag.experimental import added, creds
        from netdiag.experimental import probe_live as pl
        rows = self._last_rows
        if rows is None:
            try:
                rows = self.scan()["rows"]
            except Exception:
                return []
        made = []
        for ssid, src in creds.siblings(rows).items():
            try:
                xml = creds.retarget_profile_xml(pl.profile_xml(iface, src), ssid)
            except Exception:
                xml = None
            if not xml:
                continue
            ok, _why = pl.set_profile_xml(iface, xml)
            if ok:
                added.add(ssid, ssid, pl.wifi_state(iface).get("guid"), f"sibling:{src}")
                made.append(ssid)
                print(f"  {ssid}: '{src}' 와 같은 비밀번호로 시도합니다")
        return made

    def _settle_added(self, iface, results, shared=()):
        """새로 만든 프로필 정리: 붙었으면 확인(기록에서 뺌), 비밀번호 탓으로 못 붙었으면 지우고 결과에 이유.
        이번에 다른 대역용으로 만들었는데 재지 않은 것도 지운다 (확인 안 된 프로필을 남기지 않게).
        외장 어댑터가 보안 방식을 지원하지 않는 등 어댑터 탓이면 그대로 둔다 (내장으로는 될 수 있음)."""
        from netdiag.experimental import added
        from netdiag.experimental import probe_live as pl
        seen = set()
        for rec in results:
            a = added.get(rec.get("ssid"))
            if not a:
                continue
            seen.add(rec["ssid"])
            if rec.get("connect_ok"):
                added.drop(rec["ssid"])
                continue
            note = str(rec.get("note") or "")
            if rec.get("invalid") or rec.get("from_memo") or "지원하지 않" in note or "Enterprise" in note \
                    or "로그인하는" in note or "사라짐" in note:
                continue
            for e in added.entries(rec["ssid"]):     # 이번에 만든 어댑터마다 (내장·외장에 같이 만든 아이디·비밀번호)
                pl.delete_profile(pl.alias_of_guid(e.get("guid")) or iface, e["profile"])
            added.drop(rec["ssid"])
            src = a.get("source", "")
            rec["note"] = (f"'{src.split(':', 1)[1]}' 와 같은 비밀번호로는 연결되지 않았습니다" if src.startswith("sibling:")
                           else "연결하지 못해 입력한 아이디·비밀번호를 지웠습니다. 확인하고 다시 입력하세요" if src == "login"
                           else "연결하지 못해 입력한 비밀번호를 지웠습니다. 비밀번호를 확인하고 다시 입력하세요")
            rec["password_removed"] = True
        for ssid in shared:
            a = added.get(ssid)
            if ssid not in seen and a:
                pl.delete_profile(iface, a["profile"])
                added.drop(ssid)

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

    # ------------------------------------------------------------------ VPN 감시 (12-03, 설정 'VPN')
    def vpn_options(self):
        """{installed, running, servers: [{name, online, os}], current, max_ms} — 화면의 출구 서버 목록 (읽기만)."""
        from netdiag.experimental import vpn
        from netdiag.experimental.scan import load_switch_config
        st = vpn.status()
        lim = vpn.vpn_limits(load_switch_config(self.switch_config))
        return {"installed": st.get("installed", False), "running": st.get("running", False),
                "servers": [{"name": o["name"], "online": o["online"], "os": o["os"]} for o in st.get("options") or []],
                "current": (st.get("exit_node") or {}).get("name"), "max_ms": lim["max_ms"]}

    def run_vpn_watch(self, server, stop_event, on_event=None, progress=None):
        """출구 서버(server)를 켜고 VPN 감시(wifi-vpn-watch)를 stop_event 가 켜질 때까지 돌린 뒤 출구 서버를 끈다.
        외장 어댑터가 있으면 예비로 쓴다 (떠나는 쪽 수신 차단 방식, 관리자 도우미 필요). 못 하면 RuntimeError.
        on_event(kind, data): start / base / poll / switch / return (vpn_cli.cmd_wifi_vpn_watch).
        (12-03 사용자 결정) 감시가 멈춰도 출구 서버가 살아 있으면 VPN 은 켜 둔다: 스스로 멈췄는데 이유가 서버 응답 없음이
        아닐 때(외장 뽑힘·Wi-Fi 바뀜·도우미 멈춤 등), 또는 stop_event.keep_exit 가 켜진 채 멈춤을 받았을 때(외장 뽑힘).
        켜 둔 서버는 vpn_kept() 로 알 수 있고 vpn_off() 로 끈다. 표시 파일은 남겨서 앱이 강제로 끝나도 다음 실행이 끈다."""
        from netdiag.experimental import vpn
        from netdiag.experimental.vpn_cli import _server_close_enough, cmd_wifi_vpn_watch
        last = {"line": ""}

        def prog(line):
            last["line"] = line
            if progress:
                progress(line)
        iface, ext = self.adapters()
        if not ext:                              # 예비(외장)로 넘기는 기능이라 내장만 있으면 켜지 않음 (12-03 사용자)
            raise RuntimeError("외장 어댑터가 인식되지 않았습니다")
        args = types.SimpleNamespace(iface=iface, probe_iface=ext, minutes=None, dry_run=False, keep_backup=False,
                                     keep_primary=False, no_block=False, fast=False, fake_kind=None, fake_after=60.0,
                                     fake_until=None, save=experimental_save_dir(), switch_config=self.switch_config,
                                     stop_event=stop_event, on_event=on_event)
        with _captured(prog):
            st = vpn.status()
            if not st.get("installed"):
                raise RuntimeError("Tailscale 이 설치되어 있지 않습니다")
            if not st.get("running"):
                raise RuntimeError("Tailscale 에 로그인되어 있지 않습니다")
            names = [o["name"] for o in st.get("options") or [] if o["online"]]
            if server not in names:
                raise RuntimeError(f"출구 서버 {server} 가 꺼져 있거나 목록에 없습니다" if server else "켜져 있는 출구 서버가 없습니다")
            if not _server_close_enough(st, server, args):
                raise RuntimeError(last["line"] or "출구 서버가 너무 멉니다")
            self._vpn_kept = None
            self._vpn_active = True              # 도는 동안에는 정리(cleanup)가 이 출구 서버를 '남은 것'으로 보고 끄지 않게
            vpn.mark_exit_on(server)             # 강제로 끝나도 다음 실행이 끌 수 있게 (vpn.clear_leftover_exit_node)
            rc, keep = None, False
            try:
                ok, msg = vpn.use_exit_node(server)
                if not ok or not (vpn.wait_exit_node(True).get("exit_node") or {}).get("online"):
                    raise RuntimeError(f"출구 서버를 켜지 못했습니다 {msg}".strip())
                rc = cmd_wifi_vpn_watch(args)
                keep = vpn_keep_after(rc, getattr(args, "stop_reason", None), getattr(args, "stop_server_dead", False),
                                      getattr(stop_event, "keep_exit", False))
            finally:
                # 켜 둘 이유가 없으면 끔 (켠 채 끝나면 서버가 죽었을 때 인터넷이 막힘, 12-02 겪음). 끈 것이 확인될 때만 표시를 지움.
                # 오류로 끝나면(rc 없음) 늘 끔
                if keep:
                    self._vpn_kept = server
                elif vpn.clear_exit_node()[0]:
                    vpn.clear_exit_mark()
                self._vpn_active = False
            if rc:
                why = getattr(args, "stop_reason", None)   # 도는 중에 스스로 멈춘 이유 (서버·도우미가 죽음, Wi-Fi 가 바뀜)
                tail = f"VPN({server})은 계속 켜져 있습니다." if keep else "출구 서버를 껐습니다."
                raise RuntimeError(f"{why} {tail}" if why
                                   else (last["line"] or "VPN 감시를 시작하지 못했습니다"))

    def vpn_kept(self):
        """감시가 멈춘 뒤 켜 둔 출구 서버 이름 (없으면 None)."""
        return getattr(self, "_vpn_kept", None)

    def vpn_off(self):
        """켜 둔 출구 서버를 끈다 (설정 [VPN 끄기]·앱 종료). 반환 (성공, 메시지)."""
        from netdiag.experimental import vpn
        ok, msg = vpn.clear_exit_node()
        if ok:
            vpn.clear_exit_mark()
            self._vpn_kept = None
        return ok, msg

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
        {"ssid": "Neighbor_WiFi", "prescore": 44.0, "connected": False, "eligible": False, "open": False,
         "auth": "rsna_psk", "profile": None, "reason": "저장된 비밀번호 없음",
         "best": {"rssi_dbm": -60, "band": "5", "channel": 44}},
        {"ssid": "Shop_WiFi", "prescore": 35.0, "connected": False, "eligible": False, "open": False,
         "auth": "rsna_psk", "profile": None, "reason": "저장된 비밀번호 없음",
         "best": {"rssi_dbm": -66, "band": "2.4", "channel": 11}},
        {"ssid": "School", "prescore": 33.0, "connected": False, "eligible": False, "open": False,
         "auth": "wpa3_ent", "profile": None, "reason": "저장된 비밀번호 없음",
         "best": {"rssi_dbm": -70, "band": "5", "channel": 100}},
    ]
    SCORES = {"SIM_WiFi": 70.5, "SIM_WiFi_5G": 88.9, "SIM_Hotspot": 72.8, "Neighbor_WiFi": 80.0, "Shop_WiFi": 60.0, "School": 55.0}

    def __init__(self, delay=0.3, external=None):
        self.delay, self.external, self.current, self.helper = delay, external, "SIM_WiFi", False

    def adapters(self):
        return "Wi-Fi", self.external

    pending = None                               # 테스트: {"metrics": 1, ...} 처럼 정리 결과를 흉내

    def cleanup(self, progress=None):
        out = {"metrics": 0, "profiles": 0, "left_metrics": 0, "left_profiles": 0, "vpn": None, "vpn_left": None}
        if self.pending:
            out["vpn"] = self.pending.pop("vpn", None)       # 지난 실행이 켠 채 끝난 출구 서버를 끔 (한 번만)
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

    problems = ()                                # 시뮬레이션: 드라이버 없는 USB 장치

    def driverless(self):
        return list(self.problems)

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
                "band": "2.4GHz", "signal_pct": 90}, "rows": self._rows_now(), "time": time.time(),
                "saved_psk": sorted(self.SIM_PASSWORDS),
                "ext_profiles": [r["ssid"] for r in self._rows_now() if r.get("profile")] if self.external else []}

    passwords = None                             # 시뮬레이션: 입력한 비밀번호가 맞는지 {ssid: 맞는 비밀번호}

    def add_password(self, ssid, auth, password):
        from netdiag.experimental import creds
        time.sleep(self.delay)
        if creds.password_kind(auth) == "enterprise":
            raise RuntimeError("아이디·비밀번호로 로그인하는 Wi-Fi(학교·회사)는 아직 입력할 수 없습니다.")
        why = creds.password_problem(password)
        if why:
            raise RuntimeError(why)
        self.entered = dict(getattr(self, "entered", {}), **{ssid: password})
        return {"ok": True, "ssid": ssid}

    logins = None                                # 시뮬레이션: 맞는 아이디·비밀번호 {ssid: (아이디, 비밀번호)}

    def add_login(self, ssid, auth, username, password, overwrite=True):
        from netdiag.experimental import creds
        time.sleep(self.delay)
        if not overwrite and ssid in getattr(self, "entered", {}):
            return {"ok": True, "ssid": ssid, "adapters": []}
        why = creds.login_problem(username, password)
        if why:
            raise RuntimeError(why)
        self.entered = dict(getattr(self, "entered", {}), **{ssid: (username, password)})
        return {"ok": True, "ssid": ssid, "adapters": [("Wi-Fi", auth)]}

    SIM_PASSWORDS = {"SIM_WiFi": "sim-home-pw", "SIM_WiFi_5G": "sim-home-pw", "SIM_Hotspot": "sim-phone-pw"}

    def copy_password(self, ssid, auth, source):
        time.sleep(self.delay)
        if source not in self.SIM_PASSWORDS:
            raise RuntimeError(f"‘{source}’ 의 비밀번호를 읽지 못했습니다.")
        self.entered = dict(getattr(self, "entered", {}), **{ssid: self.SIM_PASSWORDS[source]})
        return {"ok": True, "ssid": ssid, "source": source}

    def _rows_now(self):
        rows = self._rows()
        for r in rows:
            if r["ssid"] in getattr(self, "entered", {}):
                r.update(profile=r["ssid"], eligible=True, reason="")
        return rows

    def measure(self, verdict=None, act=None, use_external=True, progress=None, share_password=False,
                skip_if_same_line=False):
        if act and act.get("live") and act.get("kind") == "baseline":
            raise RuntimeError("메인 기능이 기준점을 측정하는 중이에요. 기준점 측정이 끝난 뒤에 실행해 주세요")
        from netdiag.experimental import cause
        # 시뮬레이션: same_line_only = [SSID] 를 넣어 두면 '기억상 모두 같은 회선' 으로 봄 (테스트용)
        if skip_if_same_line and getattr(self, "same_line_only", None) and not (use_external and self.external) \
                and verdict and cause.policy_for(verdict)[0] == cause.OTHER_LINE:
            return {"results": [], "decision": None, "mode": cause.OTHER_LINE, "external": None, "time": time.time(),
                    "skipped": "same_line", "same": list(self.same_line_only)}
        results = []
        plan = [r["ssid"] for r in self._rows_now() if r["eligible"]]
        if progress:
            progress({"phase": "plan", "ssids": plan})
        for r in self._rows_now():
            if not r["eligible"]:
                continue
            if progress:
                progress({"phase": "start", "i": plan.index(r["ssid"]) + 1, "n": len(plan), "ssid": r["ssid"]})
            entered = getattr(self, "entered", {})
            want = {**(self.passwords or {}), **(self.logins or {})}
            if r["ssid"] in entered and want.get(r["ssid"]) != entered[r["ssid"]]:
                was = entered.pop(r["ssid"])
                results.append({"ssid": r["ssid"], "profile": r["ssid"], "was_connected": False, "connect_ok": False,
                                "postscore": None, "password_removed": True,
                                "note": ("연결하지 못해 입력한 아이디·비밀번호를 지웠습니다. 확인하고 다시 입력하세요"
                                         if isinstance(was, tuple) else
                                         "연결하지 못해 입력한 비밀번호를 지웠습니다. 비밀번호를 확인하고 다시 입력하세요")})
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

    SIM_VPN_SERVERS = [{"name": "sim-exit", "online": True, "os": "linux"},
                       {"name": "sim-far", "online": False, "os": "linux"}]

    def vpn_options(self):
        return {"installed": True, "running": True, "servers": list(self.SIM_VPN_SERVERS),
                "current": getattr(self, "vpn_on", None), "max_ms": 30}

    def run_vpn_watch(self, server, stop_event, on_event=None, progress=None):
        """시뮬레이션: 평소 재기 → (vpn_script 가 있으면) 정해진 사건을 차례로 → 끌 때까지 지켜봄."""
        if not self.external:
            raise RuntimeError("외장 어댑터가 인식되지 않았습니다")
        if server not in [s["name"] for s in self.SIM_VPN_SERVERS if s["online"]]:
            raise RuntimeError(f"출구 서버 {server} 가 꺼져 있거나 목록에 없습니다")
        self.vpn_on = server
        self.vpn_kept_server = None
        try:
            if on_event:
                on_event("start", dict({"server": server, "backup": self.external, "backup_ssid": "SIM_Hotspot"
                                        if self.external else None, "base_sec": 120,
                                        "method": "block" if self.external else None}, **getattr(self, "vpn_start", {})))
                on_event("poll", {"state": "base", "elapsed": 0, "base_sec": 120})
            for kind, data in getattr(self, "vpn_script", []):
                if stop_event.wait(self.delay):
                    return
                if on_event:
                    on_event(kind, data)
            stop_event.wait()
        finally:
            if getattr(stop_event, "keep_exit", False):    # 외장 뽑힘: 출구 서버는 켜 둠 (WifiService 와 같게)
                self.vpn_kept_server = server
            else:
                self.vpn_on = None

    def vpn_kept(self):
        return getattr(self, "vpn_kept_server", None)

    def vpn_off(self):
        self.vpn_kept_server = self.vpn_on = None
        return True, ""

    def switch(self, best, act=None, progress=None):
        time.sleep(self.delay)
        if progress:
            progress(f"{best['ssid']} 로 갈아타는 중… 완료")
        self.current = best["ssid"]
        return {"ok": True, "ssid": best["ssid"], "seamless": None, "now": self.current}
