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

2판 (vpnwatch-v2, 2026-12-03 사용자 결정): 위 셋 중 하나라도 나쁜데 **노트북 자신의 트래픽**(1초 값의 p90)이 많으면
  → 'own_traffic' (내 사용량 때문일 수 있음) → 넘기지 않고 알림만. 메인 진단의 '내 트래픽 포화'(config-v4: 트래픽 많음 AND
  성능 지표 하나라도 나쁨)와 같은 생각. 경계는 메인의 '매우 많음'(thresholds.json bg_mbps.very_bad.value = 10Mbps, own_traffic_level).
  메인의 '많음'(bad, 3Mbps)이 아닌 이유 (1판 기록을 2판으로 다시 판정, 결과를 보고 정함 → 2판은 새 실험으로만 평가):
  가만히 둔 VPN 실험(12-02 22:33)에서도 노트북 트래픽이 꾸준히 2~5Mbps 라 3Mbps 면 정답 '넘김' 단계가 '내 사용량'으로 바뀜
  (넘길지 274/274 → 259/274). 10Mbps 면 바뀐 13개가 모두 노트북이 실제로 50Mbps 를 받던 70초뿐 (261/274).
  메인 진단 kNN 사례(1,500개)에서 '내 트래픽 포화' 윈도우는 모두 34Mbps 이상, '회선 문제'는 99% 가 3Mbps 미만이라 10 도 잘 가름.
  공유기 끊김(손실 80% 이상)은 그대로 Wi-Fi.
  트래픽은 **터널(Tailscale 가상 어댑터)** 기준 (같은 날 사용자 결정): 출구 서버를 켜면 노트북의 인터넷 통신이 모두 여기를 지나므로
  '내가 회선을 쓰는 양'만 잡히고, 집 안 기기끼리 통신처럼 회선을 안 쓰는 트래픽은 빠짐. 실제 어댑터 값은 기록에만 (phys_mbps).
  계기: 1판은 노트북이 직접 받는 다운로드로 서버까지가 느려져도 '지금 회선 문제'로 보고 넘겼다 (넘겨도 같은 다운로드가 따라가서 소용없음).
  한계: 다른 기기가 회선을 채우는 중에 노트북도 많이 쓰면 내 탓으로 봄 (메인 진단 v4 와 같은 한계).

예비가 나은지 미리 잴 수 없다 (VPN 이 막음). 대신 VPN 을 켜면 넘어가도 연결이 안 끊기므로(멈춤 약 0.3초) **넘긴 뒤 확인**한다:
  넘긴 뒤 verify_sec 동안 서버까지·인터넷을 재서 넘기기 전보다 확실히 나으면 머물고, 아니면 되돌린다 (그러면 원인이 지금 Wi-Fi 가
  아니었던 것: 밖에서 쓰는 중 서버 쪽 회선 문제가 '서버까지'에도 보인 경우). 예비에 min_backup_sec 머문 뒤에는 원래로 돌아가
  verify_sec 재 보고, 원래가 평소대로면 그대로, 아니면 다시 예비로 (이것도 연결이 안 끊겨서 할 수 있음).

3판 (vpnwatch-v3, 2026-12-03 사용자 결정): '넘긴 뒤 나은지'의 손실 비교를 **우연이 아닌 차이**일 때만 '나음'으로.
  계기 (실패 상황 b 실기, reports/vpn-watch-live/both-bad-summary.md): 두 경로 모두 손실 30% 인데 두 번째 넘김에서
  20초 확인 동안 손실이 우연히 44% → 24% 로 보여 '예비가 나아서 머묾' → 손실은 같고 지연만 7 → 85ms 인 예비에 4분 넘게 머묾.
  '손실 4%p 이상 줄어듦'은 ping 20개 남짓의 우연 차이(30% 손실이면 ±10%p 정도)보다 작았다.
  손실이 better_loss_pp 이상 줄었을 때:
  - 예비 손실이 거의 없으면(ok_loss_pct 4% 이하, 메인 진단 외부 손실 '나쁨' 경계와 같은 값) '나음' (2판과 같음)
  - 예비도 손실이 있으면 **두 비율 비교(합친 비율로 본 z) ≥ better_loss_z(2.58, 약 99%)** 일 때만 '나음'.
    엄격한 이유: 넘기기 직전 값은 마침 나빠 보일 때 잡힌 값이라 높게 나오기 쉽고(그래서 넘김), 여러 번 들여다보면 우연히 넘기 쉬움.
    b 의 실제 ping 으로 다시 돌려 보면 95% 로는 30초째(23% vs 44%, z 1.96)에 여전히 '나음'
  - 그 사이(줄어 보이지만 확신이 모자람)면 바로 되돌리지 않고 verify_max_sec(40초)까지 더 잼. 그래도 모자라면 '낫지 않음'
  오늘 실기 기록 재실행: 23% → 0%(실제 손실 시험), 5% → 0%(a, 손실이 막 오르던 때 넘김)는 '나음' 그대로, b 의 44% → 24% 는 '낫지 않음'
  - 응답 시간 비교(better_ratio·better_abs_ms)와 '넘기기 전엔 응답이 없었음'은 그대로. 넘기기 판단(judge)도 그대로
  - 지연이 늘어난 것은 따지지 않음: 실제 손실 시험에서 예비는 3.8 → 60ms 로 늘었어도 손실 23% → 0% 라 머무는 것이 맞았음
  2판 결과를 보고 고친 판이라 3판은 새 실기로만 평가한다 (2판 기록은 그대로)
"""
from netdiag.analysis import status as mstatus

PRIMARY, BACKUP, TRY_SWITCH, TRY_RETURN = "primary", "backup", "try_switch", "try_return"
WIFI, LINE, SERVER_LINE, NORMAL = "wifi", "line", "server_line", "normal"
OWN_TRAFFIC = "own_traffic"
KIND_KO = {WIFI: "Wi-Fi 문제", LINE: "지금 Wi-Fi 의 회선 문제", SERVER_LINE: "서버 쪽 회선 문제", NORMAL: "정상",
           OWN_TRAFFIC: "내 사용량 때문일 수 있음"}
RULE_VERSION = "vpnwatch-v3"

DEFAULT = {
    "window_sec": 60,         # 판단에 쓰는 최근 구간 (메인 진단과 같음)
    "base_sec": 120,          # 감시 시작 뒤 이만큼을 '평소'로 (12-02: 20초로는 평소 인터넷 p90 12ms 로 낙관적이라 34ms 에 '서버 쪽 문제' 오경보)
    "min_samples": 10,
    "confirm_polls": 3,       # 같은 문제가 이만큼(5초 간격) 이어져야 넘김 (메인 진단의 히스테리시스 3번과 같음)
    "verify_sec": 20,         # 넘긴 뒤·돌아온 뒤 이만큼 재서 확인
    "verify_min_samples": 12,
    "better_ratio": 0.7,      # 넘긴 뒤 서버까지 p90 이 이 비율 이하 AND better_abs_ms 이상 빨라지면 '나음' (dual 과 같은 값)
    "better_abs_ms": 20.0,
    "better_loss_pp": 4.0,    # 또는 손실이 이만큼 적고
    "ok_loss_pct": 4.0,       # 3판: 넘긴 뒤 손실이 이 이하면 그 자체로 '나음' (메인 진단 외부 손실 '나쁨' 경계 +4%p 와 같은 값)
    "better_loss_z": 2.58,    # 3판: 넘긴 뒤에도 손실이 있으면 차이가 우연이 아닐 때만 (두 비율 비교 z 가 이 값 이상, 약 99%)
    "verify_max_sec": 40,     # 3판: 손실이 줄어 보이는데 확신이 모자라면 이때까지 더 잼
    "min_backup_sec": 180,    # 예비에 최소 이만큼 머문 뒤 원래로 돌아가 봄
    "retry_return_sec": 300,  # 돌아가 봤는데 아직 나쁘면 이만큼 뒤에 다시 돌아가 봄
    "cooldown_sec": 120,      # 넘겼다가 효과가 없어 되돌린 뒤 이만큼은 다시 안 넘김
    "ping_interval": 1.0,
    "ext_host": "1.1.1.1",
    "own_traffic_level": "very_bad",   # 2판: 내 기기 트래픽이 bg_mbps 의 이 단계 이상이면 '내 사용량' ('bad' = 3Mbps, 'very_bad' = 10Mbps)
}


def stats(samples, since, now):
    """[(시각, rtt|None)] 중 since~now → {n, loss_pct, p90, p50} (순수 함수, dual.light_stats 와 같은 계산)."""
    import statistics
    w = [r for t, r in samples or [] if since <= t <= now]
    ok = sorted(r for r in w if r is not None)
    return {"n": len(w), "loss_pct": 100.0 * (len(w) - len(ok)) / len(w) if w else None,
            "p90": ok[min(len(ok) - 1, int(round(0.9 * (len(ok) - 1))))] if ok else None,
            "p50": statistics.median(ok) if ok else None}


def tunnel_nic(names):
    """어댑터 이름 목록 → Tailscale 가상 어댑터 이름 (없으면 None, 순수 함수). 노트북이 인터넷으로 주고받는 양을 재는 곳 (2판)."""
    for n in names or []:
        if n and n.lower().startswith("tailscale"):
            return n
    return None


def traffic_mbps(counts, since, now):
    """[(시각, 누적 바이트)] 중 since~now → 이웃한 두 값 사이의 Mbps 목록의 p90 (순수 함수). 값이 2개 미만이면 None.
    메인 진단의 내 기기 트래픽(bg_mbps)과 같은 '1초 값의 p90' (1초마다 잰 누적 바이트를 넣으면 같음).
    누적 값이 줄면(어댑터가 바뀜·카운터 초기화) 그 칸은 버린다."""
    from netdiag.analysis.stats import percentile
    pts = [(t, b) for t, b in counts or [] if since <= t <= now and b is not None]
    rates = [(b1 - b0) * 8 / 1e6 / (t1 - t0) for (t0, b0), (t1, b1) in zip(pts, pts[1:]) if t1 > t0 and b1 >= b0]
    return percentile(rates, 90) if rates else None


def make_base(gw, srv, ext):
    """'평소' (처음 base_sec 의 통계) → status.level_for 가 읽는 형식 {key: {median, p90}} (순수 함수)."""
    def b(v):
        return None if v is None else {"median": v, "p90": v}
    return {"gw_rtt_p90": b(gw.get("p90")), "gw_loss_pct": b(gw.get("loss_pct")),
            "srv_rtt_p90": b(srv.get("p90")), "srv_loss_pct": b(srv.get("loss_pct")),
            "ext_rtt_p90": b(ext.get("p90")), "ext_loss_pct": b(ext.get("loss_pct"))}


def _bad(value, base, rule):
    return mstatus.level_for(value, base, rule) in (mstatus.BAD, mstatus.VERY_BAD)


def _own_heavy(mbps, rule, level):
    got = mstatus.level_for(mbps, None, rule)
    return got == mstatus.VERY_BAD if level == "very_bad" else got in (mstatus.BAD, mstatus.VERY_BAD)


def judge(gw, srv, ext, base, metrics, disconnect_cut=80, min_samples=10, own_mbps=None, own_level="very_bad"):
    """세 구간 통계 + 평소 → (kind | None, 이유) (순수 함수). None = 아직 판단 못 함.
    metrics: thresholds.json 의 metrics (gw_rtt_p90·gw_loss_pct·ext_rtt_p90·ext_loss_pct·bg_mbps 규칙을 씀).
    own_mbps: 노트북 트래픽 1초 값의 p90 (traffic_mbps). None 이면 1판과 같음 (트래픽을 모름).
    own_level: own_mbps 가 bg_mbps 의 이 단계('bad' | 'very_bad') 이상이면 '내 사용량'."""
    if (srv.get("n") or 0) < min_samples or (ext.get("n") or 0) < min_samples:
        return None, "측정이 아직 적어요"
    if gw and (gw.get("n") or 0) >= min_samples and gw.get("loss_pct") is not None and gw["loss_pct"] >= disconnect_cut:
        return WIFI, f"공유기 손실 {gw['loss_pct']:.0f}%"
    bad_gw = [f"공유기 응답 p90 {gw['p90']:.0f}ms"] if gw and _bad(gw.get("p90"), base.get("gw_rtt_p90"), metrics["gw_rtt_p90"]) else []
    if gw and _bad(gw.get("loss_pct"), base.get("gw_loss_pct"), metrics["gw_loss_pct"]):
        bad_gw.append(f"공유기 손실 {gw['loss_pct']:.0f}%")
    bad_srv = []
    if _bad(srv.get("p90"), base.get("srv_rtt_p90"), metrics["ext_rtt_p90"]):
        bad_srv.append(f"서버까지 응답 p90 {srv['p90']:.0f}ms")
    if _bad(srv.get("loss_pct"), base.get("srv_loss_pct"), metrics["ext_loss_pct"]):
        bad_srv.append(f"서버까지 손실 {srv['loss_pct']:.0f}%")
    bad_ext = []
    if _bad(ext.get("p90"), base.get("ext_rtt_p90"), metrics["ext_rtt_p90"]):
        bad_ext.append(f"인터넷 응답 p90 {ext['p90']:.0f}ms")
    if _bad(ext.get("loss_pct"), base.get("ext_loss_pct"), metrics["ext_loss_pct"]):
        bad_ext.append(f"인터넷 손실 {ext['loss_pct']:.0f}%")
    bad_any = bad_gw + bad_srv + bad_ext
    if bad_any and "bg_mbps" in metrics and _own_heavy(own_mbps, metrics["bg_mbps"], own_level):
        return OWN_TRAFFIC, f"내 기기 트래픽 {own_mbps:.1f}Mbps + " + ", ".join(bad_any)
    if bad_gw:
        return WIFI, ", ".join(bad_gw)
    if bad_srv:
        return LINE, ", ".join(bad_srv)
    if bad_ext:
        return SERVER_LINE, ", ".join(bad_ext)
    return NORMAL, "평소 범위 안"


def loss_z(before, after):
    """두 구간의 손실 비율 차이가 우연이 아닌 정도 (순수 함수): 합친 비율로 본 두 비율 비교 z = (전 - 후) / 표준오차.
    개수(n)·손실률이 없으면 None. 두 구간 모두 손실 0 이거나 모두 100% 면 0."""
    bn, an = before.get("n") or 0, after.get("n") or 0
    bl, al = before.get("loss_pct"), after.get("loss_pct")
    if not bn or not an or bl is None or al is None:
        return None
    b, a = bl / 100.0, al / 100.0
    pool = (b * bn + a * an) / (bn + an)
    se = (pool * (1 - pool) * (1.0 / bn + 1.0 / an)) ** 0.5
    return (b - a) / se if se > 0 else 0.0


def compare(before, after, cfg=DEFAULT):
    """넘긴 뒤(after)가 넘기기 전(before)보다 확실히 나은지 (서버까지 구간, 순수 함수).
    반환 ('yes' | 'no' | 'unsure', 이유). unsure = 손실이 줄어 보이지만 우연일 수 있음 (3판: 더 재 볼 것)."""
    cfg = dict(DEFAULT, **(cfg or {}))
    if (after.get("n") or 0) < cfg["verify_min_samples"]:
        return "no", "넘긴 뒤 측정이 적어요"
    bp, ap = before.get("p90"), after.get("p90")
    if bp is not None and ap is not None and ap <= bp * cfg["better_ratio"] and bp - ap >= cfg["better_abs_ms"]:
        return "yes", f"서버까지 응답 p90 {bp:.0f}ms → {ap:.0f}ms"
    if bp is None and ap is not None:
        return "yes", "넘기기 전엔 서버까지 응답이 없었어요"
    bl, al = before.get("loss_pct"), after.get("loss_pct")
    if bl is not None and al is not None and bl - al >= cfg["better_loss_pp"]:
        z = loss_z(before, after)
        if al <= cfg["ok_loss_pct"] or (z is not None and z >= cfg["better_loss_z"]):
            return "yes", f"서버까지 손실 {bl:.0f}% → {al:.0f}%"
        return "unsure", f"서버까지 손실 {bl:.0f}% → {al:.0f}% 지만 우연일 수 있어요"
    return "no", "넘겼는데 확실히 낫지 않아요"


def better(before, after, cfg=DEFAULT):
    """compare 의 예/아니오만 (확신이 모자라면 '낫지 않음'). 반환 (bool, 이유)."""
    v, reason = compare(before, after, cfg)
    return v == "yes", reason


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
            if kind == OWN_TRAFFIC:
                self.streak = 0
                return None, (f"느려졌지만 이 노트북의 사용량이 많아서({why}) 그 때문일 수 있어요. "
                              "Wi-Fi 를 바꿔도 같은 다운로드가 따라가서 그대로 둬요")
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
            v, reason = compare(self.before or {}, srv_recent or {}, c)
            if v == "unsure" and now - self.since < c["verify_max_sec"]:
                return None, f"예비로 넘긴 뒤 더 확인 중: {reason} ({now - self.since:.0f}/{c['verify_max_sec']}초)"
            if v == "yes":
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
        if kind == OWN_TRAFFIC:              # 내 사용량 때문이면 원래 회선 탓인지 알 수 없음 → 넘기지 않음 (PRIMARY 에서와 같게)
            self._go(PRIMARY, now)
            return None, f"원래로 돌아왔는데 이 노트북의 사용량이 많아서({why}) 회선 탓인지 알 수 없어요. 그대로 둬요"
        if kind is None:
            return None, why
        self._go(BACKUP, now)
        self.next_return = now + c["retry_return_sec"]
        return "switch", f"원래 네트워크가 아직 나빠요 ({KIND_KO.get(kind, kind)} · {why}) → 다시 예비로"
