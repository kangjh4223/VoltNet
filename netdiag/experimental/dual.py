"""이중 연결 (실험, wifi-dual): 내장·외장을 서로 다른 Wi-Fi 에 붙여 두고, 진단이 '느려짐'을 확정하면 우선순위를 바꿔
새 연결을 예비 쪽으로 보낸다. 원래 네트워크가 회복되면 되돌린다. 판단 로직은 여기 (순수 함수), 측정·실행은 cli.cmd_wifi_dual.

"Windows 는 끊겨야 바꾸지만 이 프로그램은 느려진 걸 알아채고 구간을 판정해서 미리 바꾼다" (2026-11-22 사용자 결정 3가지):
  1. 전환 근거 = **메인 진단 판정** (확정 판정, 같은 Wi-Fi, 최근). 판정별로 효과 있는 예비만 (cause.py 규칙):
     회선 문제 → 예비가 다른 회선(공인 IP)일 때만, DNS·공유기 끊김 → 다른 공유기, 혼잡·신호 → 다른 공유기 또는 다른 대역,
     내 트래픽 포화·정상·불확실 → 바꾸지 않음. 그리고 예비를 직접 재서 실제로 더 나을 때만.
  2. 복귀 = **자동**: 원래 네트워크를 출발 주소를 묶어 계속 가볍게 재서, 예비만큼 좋아진 상태가 몇 분 이어지면 되돌림.
     전환 뒤에는 메인 판정을 쓰지 않는다: 메인 진단은 시작할 때의 어댑터 기준이라 전환 뒤엔 공유기 ping·Wi-Fi 는 내장,
     외부 ping·DNS·TCP 는 기본 경로(외장)를 따라가 섞인다 → '정상'으로 보여 왕복 전환이 생길 수 있음.
  3. 예비 = **자동 (다른 회선 우선)**: 후보를 외장으로 재서 다른 회선 → 다른 공유기 → 점수 순 1등. --backup 으로 지정 가능.
주의: 이미 열린 연결(TCP)은 원래 어댑터에 남는다 (새 연결만 예비로). 같은 2.4GHz 채널 둘은 서로 방해한다.
"""
import statistics

from netdiag.analysis import status as mstatus
from netdiag.analysis.rules import CONGESTION, DISCONNECTED, ISP, NORMAL, OWN_TRAFFIC, WEAK_SIGNAL
from netdiag.experimental import cause

PRIMARY, BACKUP = "primary", "backup"
SEARCH = "search"
REFRESH = "refresh"

DEFAULT = {
    "window_sec": 60,          # 가벼운 측정의 최근 구간
    "min_samples": 10,         # 이보다 적으면 판단 안 함
    "confirm_polls": 2,        # 문제 판정 + 예비가 나음이 이만큼 연속이어야 전환 (5초 간격 → 10초)
    "better_ratio": 0.7,       # 예비 외부 p90 이 원래의 이 비율 이하 AND better_abs_ms 이상 빠르면 '확실히 나음'
    "better_abs_ms": 20.0,     # (11/22 실기: 조용할 때 22 → 12ms 도 '나음'이 됨 → 메인 판정처럼 배수 + 최소 차이. 외부 RTT 나쁨 abs 와 같은 값)
    "better_loss_pp": 4.0,     # 또는 외부 손실률이 이만큼(%p) 이상 적으면 (메인 판정의 외부 손실 기준과 같은 크기)
    "backup_loss_max": 5.0,    # 예비 자체 손실이 이보다 크면 안 감
    "recover_loss_max": 2.0,   # 복귀 조건: 원래 네트워크 외부 손실이 이 이하
    "recover_ratio": 1.2,      # 그리고 외부 p90 이 예비의 이 배 + recover_slack_ms 이하
    "recover_slack_ms": 10.0,
    "recover_sec": 180,        # 복귀 조건이 이만큼 이어져야 되돌림 (왕복 전환 막기)
    "min_backup_sec": 180,     # 전환 뒤 최소 이만큼은 예비에 머묾
    "cooldown_sec": 120,       # 되돌린 뒤 이만큼은 다시 전환 안 함
    "verdict_max_age_sec": 30,  # 메인 진단 판정이 이보다 오래되면 안 씀 (진단은 5초마다 판정)
    "ext_host": "1.1.1.1",      # 가벼운 측정 대상: 메인 진단(8.8.8.8)과 겹치지 않게 (8.8.8.8 은 같은 공인 IP 의 동시 ping 을 버림)
    "stagger_sec": 0.5,         # 원래·예비 ping 시작을 이만큼 엇갈림 (같은 공유기면 공인 IP 가 같아서 동시에 보내면 하나가 버려짐)
    "refresh_after_polls": 12,  # (미리 붙여 두기) 예비가 이만큼 연속(5초 x 12 = 1분) 끊겼거나 나쁘면 새 예비를 찾음
    "refresh_min_sec": 600,     # (미리 붙여 두기) 새 예비 찾기는 이 간격보다 자주 안 함 (외장 연결을 계속 흔들지 않게)
    "confirm_sec": 15,          # (문제 때만 방식) 고른 예비에 붙은 뒤 이만큼 재서 원래보다 확실히 나은지 확인
    "search_cooldown_sec": 300,  # (문제 때만·미리 붙여 두기) 찾아봤는데 나은 곳이 없으면 이만큼은 다시 안 찾음
}


def light_stats(samples, now, window_sec=60):
    """[(시각, rtt 또는 None)] → 최근 window 의 {n, loss_pct, p90} (순수 함수)."""
    w = [r for t, r in samples or [] if now - t <= window_sec]
    ok = sorted(r for r in w if r is not None)
    p90 = ok[min(len(ok) - 1, int(round(0.9 * (len(ok) - 1))))] if ok else None
    return {"n": len(w), "loss_pct": 100.0 * (len(w) - len(ok)) / len(w) if w else None, "p90": p90,
            "p50": statistics.median(ok) if ok else None}


def p90_recent(samples, now, window_sec=60):
    """[(시각, 값)] → 최근 window 값들의 p90 (light_stats 와 같은 방식). 없으면 None (순수 함수)."""
    v = sorted(x for t, x in samples or [] if now - t <= window_sec and x is not None)
    return v[min(len(v) - 1, int(round(0.9 * (len(v) - 1))))] if v else None


def fallback_verdict(gw, ext, traffic_mbps, main_cfg, min_samples=10):
    """메인 진단 판정을 못 쓸 때(DB 없음·진단 안 켬·오래됨·다른 Wi-Fi) 대신 쓰는 판정 (순수 함수, 2026-11-22 사용자 결정).
    원래 네트워크를 직접 잰 공유기·외부 ping(최근 60초)을 **일반 기준값**(thresholds.json default_baseline, 기준점이 없을 때
    메인 진단이 쓰는 값)과 메인과 같은 '나쁨' 조건(status.level_for)으로 비교해서, 원인 판정 이름으로 돌려준다:
    공유기 손실 ≥ 끊김 기준 → 공유기 연결 끊김, 나쁜 지표가 없으면 정상, 내 트래픽(1초 값 p90) ≥ 3Mbps 면 내 트래픽 포화,
    공유기 지표가 나쁘면 Wi-Fi 혼잡·간섭(신호·혼잡 구분은 못 함, 둘 다 '다른 대역도 됨'), 외부만 나쁘면 회선 문제.
    지터·DNS·TCP·신호는 안 봄 (가벼운 측정). 반환: (판정 또는 None, 이유)."""
    if (ext.get("n") or 0) < min_samples:
        return None, "직접 측정이 아직 적어요"
    metrics, base = main_cfg["metrics"], main_cfg.get("default_baseline") or {}
    cut = (main_cfg.get("rules") or {}).get("disconnect_loss_pct", 80)
    use_gw = bool(gw) and (gw.get("n") or 0) >= min_samples and gw.get("loss_pct") is not None
    if use_gw and gw["loss_pct"] >= cut:
        if ext.get("loss_pct") is not None and ext["loss_pct"] < cut:
            use_gw = False                  # 인터넷은 되는데 공유기만 ping 에 답을 안 함 (막아 둔 곳) → 공유기 지표 모름
        else:
            return DISCONNECTED, f"공유기 손실 {gw['loss_pct']:.0f}%"
    bad = []
    checks = [("외부 응답 p90", "ext_rtt_p90", ext.get("p90")), ("외부 손실", "ext_loss_pct", ext.get("loss_pct"))]
    if use_gw:
        checks = [("공유기 응답 p90", "gw_rtt_p90", gw.get("p90")), ("공유기 손실", "gw_loss_pct", gw.get("loss_pct"))] + checks
    for name, key, value in checks:
        if key in metrics and mstatus.level_for(value, base.get(key), metrics[key]) in (mstatus.BAD, mstatus.VERY_BAD):
            bad.append((name, key, value))
    if not bad:
        return NORMAL, "일반 기준값 안"
    txt = ", ".join(f"{n} {v:.0f}{'%' if 'loss' in k else 'ms'}" for n, k, v in bad)
    bg = ((metrics.get("bg_mbps") or {}).get("bad") or {}).get("value")
    if traffic_mbps is not None and bg is not None and traffic_mbps >= bg:
        return OWN_TRAFFIC, f"{txt} · 내 트래픽 {traffic_mbps:.0f}Mbps"
    if any(k.startswith("gw_") for _, k, _ in bad):
        return CONGESTION, txt
    return ISP, txt


def backup_fits(mode, info):
    """판정 방식(cause)에 이 예비가 효과 있는지 (순수 함수). info: {same_router, same_radio, same_line}."""
    if mode == cause.OTHER_LINE:
        return info.get("same_line") is False          # 다른 회선이 확인돼야 (모르면 안 감)
    if mode == cause.OTHER_ROUTER:
        return not info.get("same_router")
    if mode == cause.OTHER_RADIO:
        return not info.get("same_radio")
    return False                                        # STAY: 바꾸지 않음


def backup_better(primary, backup, cfg=DEFAULT):
    """예비(외부 ping)가 원래보다 확실히 나은지 (순수 함수). 반환: (bool, 이유)."""
    if (backup.get("n") or 0) < cfg["min_samples"] or (primary.get("n") or 0) < cfg["min_samples"]:
        return False, "측정이 아직 적어요"
    if backup["loss_pct"] is None or backup["loss_pct"] > cfg["backup_loss_max"]:
        return False, f"예비도 손실이 많아요 ({backup['loss_pct']:.0f}%)" if backup["loss_pct"] is not None else "예비 응답 없음"
    if primary["loss_pct"] is not None and primary["loss_pct"] - backup["loss_pct"] >= cfg["better_loss_pp"]:
        return True, f"외부 손실 {primary['loss_pct']:.0f}% → 예비 {backup['loss_pct']:.0f}%"
    if primary.get("p90") is not None and backup.get("p90") is not None \
            and backup["p90"] <= primary["p90"] * cfg["better_ratio"] \
            and primary["p90"] - backup["p90"] >= cfg.get("better_abs_ms", 0):
        return True, f"외부 응답 p90 {primary['p90']:.0f}ms → 예비 {backup['p90']:.0f}ms"
    if primary.get("p90") is None and backup.get("p90") is not None:
        return True, "원래 네트워크가 외부 응답이 없어요"
    return False, "예비가 확실히 낫지 않아요"


def primary_recovered(primary, backup, cfg=DEFAULT):
    """원래 네트워크가 예비만큼 좋아졌는지 (순수 함수)."""
    if (primary.get("n") or 0) < cfg["min_samples"] or primary.get("loss_pct") is None or primary.get("p90") is None:
        return False
    if primary["loss_pct"] > cfg["recover_loss_max"]:
        return False
    ref = backup.get("p90")
    return ref is None or primary["p90"] <= ref * cfg["recover_ratio"] + cfg["recover_slack_ms"]


class Controller:
    """전환 상태 기계 (순수: 시각·판정·측정값을 받아 할 일을 돌려줌). step(...) → (할 일 'switch'|'return'|None, 이유)."""

    def __init__(self, cfg=None, now=0.0):
        self.cfg = dict(DEFAULT, **(cfg or {}))
        self.state, self.streak = PRIMARY, 0
        self.switched_at, self.returned_at, self.recover_since = None, None, None

    def force_primary(self, now):
        """밖의 이유(메인 기능이 기준점 측정을 시작함 등)로 원래 네트워크로 되돌렸을 때. 되돌린 뒤 기다림도 같이."""
        self.state, self.returned_at, self.recover_since, self.streak = PRIMARY, now, None, 0

    def step(self, now, verdict, mode, fits, primary, backup):
        c = self.cfg
        if self.state == PRIMARY:
            if self.returned_at is not None and now - self.returned_at < c["cooldown_sec"]:
                self.streak = 0
                return None, "되돌린 지 얼마 안 돼서 기다려요"
            if not verdict or mode == cause.STAY:
                self.streak = 0
                return None, "진단 판정상 바꿀 이유가 없어요" if verdict else "쓸 수 있는 진단 판정이 없어요"
            if not fits:
                self.streak = 0
                return None, "예비가 이 원인에는 효과가 없어요"
            ok, why = backup_better(primary, backup, c)
            if not ok:
                self.streak = 0
                return None, why
            self.streak += 1
            if self.streak < c["confirm_polls"]:
                return None, f"확인 중 ({self.streak}/{c['confirm_polls']}): {why}"
            self.state, self.switched_at, self.streak, self.recover_since = BACKUP, now, 0, None
            return "switch", f"{verdict} · {why}"
        # BACKUP: 메인 판정은 섞여서 안 씀. 원래 네트워크를 직접 잰 값으로만
        if primary_recovered(primary, backup, c):
            self.recover_since = self.recover_since if self.recover_since is not None else now
        else:
            self.recover_since = None
            return None, "원래 네트워크가 아직 회복되지 않았어요"
        if now - self.switched_at < c["min_backup_sec"]:
            return None, "예비로 바꾼 지 얼마 안 돼서 머물러요"
        if now - self.recover_since < c["recover_sec"]:
            return None, f"원래 네트워크 회복 확인 중 ({now - self.recover_since:.0f}/{c['recover_sec']}초)"
        self.state, self.returned_at, self.recover_since = PRIMARY, now, None
        return "return", "원래 네트워크가 회복됐어요"



class OnDemand(Controller):
    """문제 때만 찾기 (wifi-dual 기본, 2026-11-22 사용자 결정 = 처음 구상): 평소엔 외장을 쓰지 않고(연결·측정 없음) 원래
    네트워크만 지켜보다가, 진단이 문제를 확정하면 'search' 를 돌려준다 → 부르는 쪽이 외장으로 원인에 맞는 후보를 재고
    예비에 붙여 잠깐 잰 뒤 확실히 나으면 전환하고 found(now, True), 아니면 found(now, False) (search_cooldown_sec 동안 다시
    안 찾음). 전환 뒤 복귀는 Controller 와 같음 (원래 네트워크 직접 측정, 최소 머묾, 회복 유지 시간).
    예비를 붙여 두고 늘 재는 예전 방식은 Controller (wifi-dual --standby): 전환이 빠른 대신 외장이 늘 연결돼 있음."""

    def __init__(self, cfg=None, now=0.0):
        super().__init__(cfg, now)
        self.searched_at = None

    def step(self, now, verdict, mode, fits=True, primary=None, backup=None):
        if self.state == BACKUP:
            return super().step(now, verdict, mode, fits, primary, backup or {})
        c = self.cfg
        if self.returned_at is not None and now - self.returned_at < c["cooldown_sec"]:
            self.streak = 0
            return None, "되돌린 지 얼마 안 돼서 기다려요"
        if self.searched_at is not None and now - self.searched_at < c["search_cooldown_sec"]:
            self.streak = 0
            return None, f"방금 찾아봤는데 나은 곳이 없었어요 ({c['search_cooldown_sec'] - (now - self.searched_at):.0f}초 뒤 다시)"
        if not verdict or mode == cause.STAY:
            self.streak = 0
            return None, "진단 판정상 바꿀 이유가 없어요" if verdict else "쓸 수 있는 진단 판정이 없어요"
        self.streak += 1
        if self.streak < c["confirm_polls"]:
            return None, f"확인 중 ({self.streak}/{c['confirm_polls']})"
        self.streak = 0
        return SEARCH, f"{verdict} → 외장으로 나은 곳 찾기"

    def found(self, now, switched):
        if switched:
            self.state, self.switched_at, self.recover_since = BACKUP, now, None
        else:
            self.searched_at = now

class Ready(Controller):
    """미리 붙여 두기 + 보완 (화면의 '예비 연결', 2026-11-23 사용자 결정): 켜면 바로 외장으로 찾아 가장 나은 예비에 붙여 두고
    지켜본다 (전환이 빠름, --standby 와 같음). 그 위에 두 가지:
    - 문제가 확정됐는데 붙여 둔 예비가 이 원인에 효과 없거나 확실히 낫지 않으면(예비가 없어도) 다른 후보를 다시 찾음 → SEARCH
      (부르는 쪽이 찾고 found(now, 전환했는지). 못 찾으면 search_cooldown_sec 동안 다시 안 찾음)
    - 예비가 끊겼거나 나쁜 상태(응답 적음·손실 > backup_loss_max)가 refresh_after_polls 번 이어지면 새 예비를 찾음 → REFRESH
      (refresh_min_sec 간격). 전환 뒤 복귀는 Controller 와 같음."""

    def __init__(self, cfg=None, now=0.0):
        super().__init__(cfg, now)
        self.searched_at, self.refreshed_at, self.problem, self.bad_backup = None, None, 0, 0

    def _backup_ok(self, backup):
        c = self.cfg
        return (backup.get("n") or 0) >= c["min_samples"] and backup.get("loss_pct") is not None \
            and backup["loss_pct"] <= c["backup_loss_max"]

    def step(self, now, verdict, mode, fits=True, primary=None, backup=None):
        backup = backup or {}
        if self.state == BACKUP:
            return super().step(now, verdict, mode, fits, primary, backup)
        c = self.cfg
        action, why = super().step(now, verdict, mode, fits, primary, backup)
        if action:                                         # 붙여 둔 예비로 전환
            self.problem = self.bad_backup = 0
            return action, why
        cooling = self.returned_at is not None and now - self.returned_at < c["cooldown_sec"]
        problem = bool(verdict) and mode != cause.STAY and not cooling
        better = fits and backup_better(primary or {}, backup, c)[0]
        # 문제인데 붙여 둔 예비로는 안 됨 -> 다른 후보 찾기
        self.problem = self.problem + 1 if problem and not better else 0
        if self.problem >= c["confirm_polls"]:
            if self.searched_at is None or now - self.searched_at >= c["search_cooldown_sec"]:
                self.problem = 0
                return SEARCH, f"{verdict} · 예비로는 나아지지 않아 다른 곳을 찾기"
            why = f"방금 찾아봤는데 나은 곳이 없었어요 ({c['search_cooldown_sec'] - (now - self.searched_at):.0f}초 뒤 다시)"
        # 예비가 끊겼거나 나쁨 -> 새 예비
        self.bad_backup = 0 if self._backup_ok(backup) else self.bad_backup + 1
        if self.bad_backup >= c["refresh_after_polls"] and \
                (self.refreshed_at is None or now - self.refreshed_at >= c["refresh_min_sec"]):
            self.bad_backup, self.refreshed_at = 0, now
            return REFRESH, "예비가 끊겼거나 나빠서 새 예비를 찾기"
        return None, why

    def found(self, now, switched):
        if switched:
            self.state, self.switched_at, self.recover_since, self.streak = BACKUP, now, None, 0
        else:
            self.searched_at = now


SCORE_FIRST = (CONGESTION, WEAK_SIGNAL)   # 다른 회선 먼저 대신 점수 순


def choose_backup(results, primary_radio, verdict=None, standby=False):
    """외장으로 잰 후보 중 예비 고르기 (순수 함수): 인터넷 되는 것 중 지금과 같은 전파(같은 공유기·대역)는 빼고,
    다른 회선 → 다른 공유기 → 회선 모름 순, 그 안에서 점수 높은 순. 없으면 None.

    verdict 가 Wi-Fi 혼잡·간섭·신호 약함이면 회선·공유기 순서 없이 **점수 순** (2026-11-30 사용자 결정): 이 둘은 같은 공유기의
    다른 대역만으로도 풀리는데, 다른 회선 먼저면 느린 휴대폰 핫스팟으로 감. 11-29 집 혼잡 비교 기록 재생: 같은 공유기 5G 87점 대신
    핫스팟 72점을 골랐음 (점수 순이면 85.5점, 갈아타기 방식과 같음). 회선 문제는 다른 회선이어야 하니 그대로.

    standby: 원인을 모르고 미리 붙여 둘 예비 (--standby, 화면의 '예비 연결'의 처음·새로 고르기). **같은 공유기의 다른 대역 먼저**,
    없으면 점수 순 (2026-11-30 사용자 결정, 예전: 다른 회선 먼저). 더 흔할 신호·혼잡을 더 잘 고치고(11-29 혼잡: 5G 87 vs 핫스팟 72점),
    붙여 두는 동안 휴대폰 배터리·데이터가 안 듦. 회선 문제가 확정되면 이 예비는 효과가 없어서(backup_fits) Ready 가 원인에 맞는
    후보(다른 회선)를 다시 찾는다 (SEARCH)."""
    pr, pb = (primary_radio or (None, None))
    cand = [r for r in results if r.get("postscore") is not None and not r.get("invalid") and not r.get("was_connected")
            and r.get("radio") and tuple(r["radio"]) != (pr, pb)]
    if not cand:
        return None

    if verdict in SCORE_FIRST:
        return max(cand, key=lambda r: r["postscore"])
    if standby and verdict is None:
        return min(cand, key=lambda r: (0 if pr is not None and r["radio"][0] == pr else 1, -r["postscore"]))

    def rank(r):
        same_line = (r.get("line") or {}).get("same_as_current")
        same_router = pr is not None and r["radio"][0] == pr
        return (0 if same_line is False else 2 if same_line is True else 1, 1 if same_router else 0, -r["postscore"])
    return sorted(cand, key=rank)[0]


def backup_info(rec, primary_radio):
    """예비 후보 측정 결과 → backup_fits 에 넣을 정보 (순수 함수)."""
    pr, pb = primary_radio or (None, None)
    rk, band = rec.get("radio") or (None, None)
    return {"same_router": bool(pr and rk == pr), "same_radio": bool(pr and rk == pr and band == pb),
            "same_line": (rec.get("line") or {}).get("same_as_current")}
