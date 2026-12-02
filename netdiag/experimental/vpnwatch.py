"""VPN 을 켠 동안의 감시 + 예비 전환 (실험, 2026-12-02 사용자 결정). 판단은 여기(순수 함수), 측정·실행은 vpn_cli.cmd_wifi_vpn_watch.

왜 따로: VPN(Tailscale exit node)을 켜면 터널 밖 인터넷 통신이 막혀서 메인 진단(동결)의 외부·통신사 ping 이 100% 손실되고,
예비 연결(dual)의 '어댑터마다 인터넷을 직접 재기'도 막힌다. 그대로 두면 VPN 을 켠 동안 회선 장애에 대응할 수 없다.

VPN 을 켜도 잴 수 있는 것 세 가지로 길을 세 구간으로 나눈다 (12-02 실측: 모두 잼):
  공유기   : 지금 쓰는 어댑터 → 공유기 (같은 네트워크라 허용, 어댑터 주소에 묶어 잼)
  서버까지 : 노트북 → (지금 Wi-Fi 의 회선) → 서버 (서버의 터널 주소 ping = 터널 바깥 길이 그대로 드러남)
  인터넷   : 노트북 → 서버 → (서버의 회선) → 인터넷 (터널을 통한 외부 ping)
판단 (평소 = 감시를 시작하고 처음 base_sec 동안, 메인 진단의 기준점처럼):
  공유기 나쁨 → 'wifi' (Wi-Fi 문제)                → 예비로 넘김
  서버까지 나쁨 → 'line' (지금 Wi-Fi 의 회선 문제)   → 예비로 넘김 (터널이 예비 회선으로 옮겨 가서 열린 연결도 유지)
  인터넷만 나쁨 → 'server_line' (서버 쪽 회선 문제)  → 넘겨도 소용없음, 알림만
'나쁨' = 메인 진단과 같은 조건 (status.level_for, thresholds.json: 공유기는 gw_*, 서버까지·인터넷은 ext_*). 판정 코드는 안 건드림.

예비가 나은지 미리 잴 수 없다 (VPN 이 막음). 대신 VPN 을 켜면 넘어가도 연결이 안 끊기므로(멈춤 약 0.3초) **넘긴 뒤 확인**한다:
  넘긴 뒤 verify_sec 동안 서버까지·인터넷을 재서 넘기기 전보다 확실히 나으면 머물고, 아니면 되돌린다 (그러면 원인이 지금 Wi-Fi 가
  아니었던 것: 밖에서 쓰는 중 서버 쪽 회선 문제가 '서버까지'에도 보인 경우). 예비에 min_backup_sec 머문 뒤에는 원래로 돌아가
  verify_sec 재 보고, 원래가 평소대로면 그대로, 아니면 다시 예비로 (이것도 연결이 안 끊겨서 할 수 있음).
"""
from netdiag.analysis import status as mstatus

PRIMARY, BACKUP, TRY_SWITCH, TRY_RETURN = "primary", "backup", "try_switch", "try_return"
WIFI, LINE, SERVER_LINE, NORMAL = "wifi", "line", "server_line", "normal"
KIND_KO = {WIFI: "Wi-Fi 문제", LINE: "지금 Wi-Fi 의 회선 문제", SERVER_LINE: "서버 쪽 회선 문제", NORMAL: "정상"}

DEFAULT = {
    "window_sec": 60,         # 판단에 쓰는 최근 구간 (메인 진단과 같음)
    "base_sec": 120,          # 감시 시작 뒤 이만큼을 '평소'로 (12-02: 20초로는 평소 인터넷 p90 12ms 로 낙관적이라 34ms 에 '서버 쪽 문제' 오경보)
    "min_samples": 10,
    "confirm_polls": 3,       # 같은 문제가 이만큼(5초 간격) 이어져야 넘김 (메인 진단의 히스테리시스 3번과 같음)
    "verify_sec": 20,         # 넘긴 뒤·돌아온 뒤 이만큼 재서 확인
    "verify_min_samples": 12,
    "better_ratio": 0.7,      # 넘긴 뒤 서버까지 p90 이 이 비율 이하 AND better_abs_ms 이상 빨라지면 '나음' (dual 과 같은 값)
    "better_abs_ms": 20.0,
    "better_loss_pp": 4.0,    # 또는 손실이 이만큼 적으면
    "min_backup_sec": 180,    # 예비에 최소 이만큼 머문 뒤 원래로 돌아가 봄
    "retry_return_sec": 300,  # 돌아가 봤는데 아직 나쁘면 이만큼 뒤에 다시 돌아가 봄
    "cooldown_sec": 120,      # 넘겼다가 효과가 없어 되돌린 뒤 이만큼은 다시 안 넘김
    "ping_interval": 1.0,
    "ext_host": "1.1.1.1",
}


def stats(samples, since, now):
    """[(시각, rtt|None)] 중 since~now → {n, loss_pct, p90, p50} (순수 함수, dual.light_stats 와 같은 계산)."""
    import statistics
    w = [r for t, r in samples or [] if since <= t <= now]
    ok = sorted(r for r in w if r is not None)
    return {"n": len(w), "loss_pct": 100.0 * (len(w) - len(ok)) / len(w) if w else None,
            "p90": ok[min(len(ok) - 1, int(round(0.9 * (len(ok) - 1))))] if ok else None,
            "p50": statistics.median(ok) if ok else None}


def make_base(gw, srv, ext):
    """'평소' (처음 base_sec 의 통계) → status.level_for 가 읽는 형식 {key: {median, p90}} (순수 함수)."""
    def b(v):
        return None if v is None else {"median": v, "p90": v}
    return {"gw_rtt_p90": b(gw.get("p90")), "gw_loss_pct": b(gw.get("loss_pct")),
            "srv_rtt_p90": b(srv.get("p90")), "srv_loss_pct": b(srv.get("loss_pct")),
            "ext_rtt_p90": b(ext.get("p90")), "ext_loss_pct": b(ext.get("loss_pct"))}


def _bad(value, base, rule):
    return mstatus.level_for(value, base, rule) in (mstatus.BAD, mstatus.VERY_BAD)


def judge(gw, srv, ext, base, metrics, disconnect_cut=80, min_samples=10):
    """세 구간 통계 + 평소 → (kind | None, 이유) (순수 함수). None = 아직 판단 못 함.
    metrics: thresholds.json 의 metrics (gw_rtt_p90·gw_loss_pct·ext_rtt_p90·ext_loss_pct 규칙을 씀)."""
    if (srv.get("n") or 0) < min_samples or (ext.get("n") or 0) < min_samples:
        return None, "측정이 아직 적어요"
    if gw and (gw.get("n") or 0) >= min_samples and gw.get("loss_pct") is not None and gw["loss_pct"] >= disconnect_cut:
        return WIFI, f"공유기 손실 {gw['loss_pct']:.0f}%"
    bad_gw = [f"공유기 응답 p90 {gw['p90']:.0f}ms"] if gw and _bad(gw.get("p90"), base.get("gw_rtt_p90"), metrics["gw_rtt_p90"]) else []
    if gw and _bad(gw.get("loss_pct"), base.get("gw_loss_pct"), metrics["gw_loss_pct"]):
        bad_gw.append(f"공유기 손실 {gw['loss_pct']:.0f}%")
    if bad_gw:
        return WIFI, ", ".join(bad_gw)
    bad_srv = []
    if _bad(srv.get("p90"), base.get("srv_rtt_p90"), metrics["ext_rtt_p90"]):
        bad_srv.append(f"서버까지 응답 p90 {srv['p90']:.0f}ms")
    if _bad(srv.get("loss_pct"), base.get("srv_loss_pct"), metrics["ext_loss_pct"]):
        bad_srv.append(f"서버까지 손실 {srv['loss_pct']:.0f}%")
    if bad_srv:
        return LINE, ", ".join(bad_srv)
    bad_ext = []
    if _bad(ext.get("p90"), base.get("ext_rtt_p90"), metrics["ext_rtt_p90"]):
        bad_ext.append(f"인터넷 응답 p90 {ext['p90']:.0f}ms")
    if _bad(ext.get("loss_pct"), base.get("ext_loss_pct"), metrics["ext_loss_pct"]):
        bad_ext.append(f"인터넷 손실 {ext['loss_pct']:.0f}%")
    if bad_ext:
        return SERVER_LINE, ", ".join(bad_ext)
    return NORMAL, "평소 범위 안"


def better(before, after, cfg=DEFAULT):
    """넘긴 뒤(after)가 넘기기 전(before)보다 확실히 나은지 (서버까지 구간, 순수 함수). 반환 (bool, 이유)."""
    if (after.get("n") or 0) < cfg["verify_min_samples"]:
        return False, "넘긴 뒤 측정이 적어요"
    bl, al = before.get("loss_pct"), after.get("loss_pct")
    if bl is not None and al is not None and bl - al >= cfg["better_loss_pp"]:
        return True, f"서버까지 손실 {bl:.0f}% → {al:.0f}%"
    bp, ap = before.get("p90"), after.get("p90")
    if bp is not None and ap is not None and ap <= bp * cfg["better_ratio"] and bp - ap >= cfg["better_abs_ms"]:
        return True, f"서버까지 응답 p90 {bp:.0f}ms → {ap:.0f}ms"
    if bp is None and ap is not None:
        return True, "넘기기 전엔 서버까지 응답이 없었어요"
    return False, "넘겼는데 확실히 낫지 않아요"


class Controller:
    """VPN 감시 상태 기계 (순수: 시각·판단·구간 통계를 받아 할 일을 돌려줌).
    step(now, kind, why, srv_recent) → (할 일 'switch' | 'return' | None, 이유).
    srv_recent: 지금 상태가 시작된 뒤(since)의 서버까지 통계 (확인 단계에서 씀). since 는 self.since."""

    def __init__(self, cfg=None, now=0.0):
        self.cfg = dict(DEFAULT, **(cfg or {}))
        self.state, self.since, self.streak = PRIMARY, now, 0
        self.before = None              # 넘기기 직전 서버까지 통계 (확인 비교용)
        self.cooldown_until, self.next_return = 0.0, None
        self.server_noted = False

    def _go(self, state, now):
        self.state, self.since, self.streak = state, now, 0

    def step(self, now, kind, why, srv_recent=None):
        c = self.cfg
        if self.state == PRIMARY:
            if kind == SERVER_LINE:
                self.streak = 0
                first = not self.server_noted
                self.server_noted = True
                return (None, f"서버 쪽 회선 문제로 보여요 ({why}). Wi-Fi 를 바꿔도 소용없어서 그대로 둬요"
                        + ("" if first else " (계속)"))
            self.server_noted = False
            if kind not in (WIFI, LINE):
                self.streak = 0
                return None, "바꿀 이유가 없어요" if kind else why
            if now < self.cooldown_until:
                self.streak = 0
                return None, "예비로 넘겼다가 효과가 없어 되돌린 지 얼마 안 돼서 기다려요"
            self.streak += 1
            if self.streak < c["confirm_polls"]:
                return None, f"확인 중 ({self.streak}/{c['confirm_polls']}): {KIND_KO[kind]} · {why}"
            self.before = srv_recent
            self._go(TRY_SWITCH, now)
            return "switch", f"{KIND_KO[kind]} · {why} → 예비로 넘겨서 확인"
        if self.state == TRY_SWITCH:
            if now - self.since < c["verify_sec"]:
                return None, f"예비로 넘긴 뒤 확인 중 ({now - self.since:.0f}/{c['verify_sec']}초)"
            ok, reason = better(self.before or {}, srv_recent or {}, c)
            if ok:
                self._go(BACKUP, now)
                self.next_return = now + c["min_backup_sec"]
                return None, f"예비가 나아서 머물러요: {reason}"
            self._go(PRIMARY, now)
            self.cooldown_until = now + c["cooldown_sec"]
            return "return", f"{reason} → 원래로 되돌려요 (원인이 지금 Wi-Fi 가 아니었던 것으로 봄: 서버 쪽일 수 있음)"
        if self.state == BACKUP:
            if now < self.next_return:
                return None, f"예비 사용 중 (원래로 돌아가 보기까지 {self.next_return - now:.0f}초)"
            self._go(TRY_RETURN, now)
            return "return", "원래 네트워크가 회복됐는지 돌아가서 확인해요 (VPN 이라 연결은 안 끊김)"
        # TRY_RETURN: 원래로 돌아와서 verify_sec 동안 평소 기준으로 판단
        if now - self.since < c["verify_sec"]:
            return None, f"원래로 돌아와 확인 중 ({now - self.since:.0f}/{c['verify_sec']}초)"
        if kind == NORMAL:
            self._go(PRIMARY, now)
            return None, "원래 네트워크가 평소대로라 그대로 써요"
        if kind is None:
            return None, why
        self._go(BACKUP, now)
        self.next_return = now + c["retry_return_sec"]
        return "switch", f"원래 네트워크가 아직 나빠요 ({KIND_KO.get(kind, kind)} · {why}) → 다시 예비로"
