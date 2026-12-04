"""이중 연결 판단 (실험, dual.py): 메인 진단 판정으로 전환, 원래 네트워크 직접 측정으로 복귀. 실제 네트워크 X."""
from netdiag.analysis.rules import CONGESTION, ISP, NORMAL, OWN_TRAFFIC
from netdiag.experimental import cause, dual

BAD = {"n": 60, "loss_pct": 10.0, "p90": 120.0, "p50": 115.0}       # 11/21 스팀 다운로드 때 집 회선 모양
GOOD = {"n": 60, "loss_pct": 0.0, "p90": 72.0, "p50": 69.0}         # 같은 때 핫스팟
QUIET = {"n": 60, "loss_pct": 0.0, "p90": 35.0, "p50": 33.0}        # 조용한 집 회선


def test_light_stats():
    s = [(100 + i, float(30 + i)) for i in range(20)] + [(121, None), (122, None), (10, 999.0)]
    st = dual.light_stats(s, 122, 60)
    assert st["n"] == 22 and round(st["loss_pct"], 1) == 9.1 and st["p90"] == 47.0     # 60초 밖(10초)은 뺌
    assert dual.light_stats([], 0)["n"] == 0


def test_backup_fits_by_cause():
    other_line = {"same_router": False, "same_radio": False, "same_line": False}
    shared = {"same_router": False, "same_radio": False, "same_line": True}          # 집 Wi-Fi 공유 핫스팟
    other_band = {"same_router": True, "same_radio": False, "same_line": True}
    assert dual.backup_fits(cause.OTHER_LINE, other_line) and not dual.backup_fits(cause.OTHER_LINE, shared)
    assert not dual.backup_fits(cause.OTHER_LINE, dict(other_line, same_line=None))   # 회선 모르면 안 감
    assert dual.backup_fits(cause.OTHER_RADIO, other_band) and not dual.backup_fits(cause.OTHER_ROUTER, other_band)
    assert not dual.backup_fits(cause.STAY, other_line)


def test_backup_better():
    assert dual.backup_better(BAD, GOOD)[0]
    assert not dual.backup_better(QUIET, GOOD)[0]                                    # 조용한 집이 더 좋음
    assert not dual.backup_better(BAD, dict(GOOD, loss_pct=8.0))[0]                  # 예비도 손실 많음
    assert not dual.backup_better(BAD, dict(GOOD, n=3))[0]


def test_controller_switches_after_confirm_and_returns_after_recovery():
    c = dual.Controller({"min_backup_sec": 100, "recover_sec": 60, "cooldown_sec": 50})
    mode = cause.policy_for(ISP)[0]
    assert c.step(0, ISP, mode, True, BAD, GOOD)[0] is None                          # 1/2 확인 중
    a, why = c.step(5, ISP, mode, True, BAD, GOOD)
    assert a == "switch" and ISP in why and c.state == dual.BACKUP
    # 전환 뒤에는 메인 판정을 안 봄 (섞여서 '정상'이어도 바로 안 돌아감)
    assert c.step(10, NORMAL, cause.STAY, False, BAD, GOOD)[0] is None
    assert c.step(50, None, cause.STAY, False, QUIET, GOOD)[0] is None               # 회복 시작, 최소 머무는 시간 전
    assert c.step(105, None, cause.STAY, False, QUIET, GOOD)[0] is None              # 회복 60초 안 됨 (50→105)
    assert c.step(111, None, cause.STAY, False, QUIET, GOOD)[0] == "return"
    assert c.state == dual.PRIMARY
    assert c.step(120, ISP, mode, True, BAD, GOOD)[0] is None                        # 되돌린 직후 기다림
    assert "기다려요" in c.step(130, ISP, mode, True, BAD, GOOD)[1]


def test_controller_does_not_switch_without_reason():
    c = dual.Controller()
    for verdict, fits in ((None, True), (OWN_TRAFFIC, True), (NORMAL, True), (CONGESTION, False)):
        mode = cause.policy_for(verdict)[0]
        for t in range(5):
            assert c.step(t * 5, verdict, mode, fits, BAD, GOOD)[0] is None
    c2 = dual.Controller()
    mode = cause.policy_for(ISP)[0]
    c2.step(0, ISP, mode, True, BAD, GOOD)
    c2.step(5, ISP, mode, True, BAD, dict(GOOD, loss_pct=9.0))                       # 한 번 끊기면 다시 처음부터
    assert c2.step(10, ISP, mode, True, BAD, GOOD)[0] is None


def test_recovery_interrupted_resets():
    c = dual.Controller({"min_backup_sec": 0, "recover_sec": 60})
    c.state, c.switched_at = dual.BACKUP, 0
    c.step(10, None, None, False, QUIET, GOOD)
    c.step(40, None, None, False, BAD, GOOD)                                         # 다시 나빠짐
    assert c.step(80, None, None, False, QUIET, GOOD)[0] is None                     # 회복 시간 처음부터
    assert c.step(140, None, None, False, QUIET, GOOD)[0] == "return"


def test_choose_backup_prefers_other_line_then_other_router():
    pr = ("00:5e:53:be:8", "2.4")
    res = [{"ssid": "home", "was_connected": True, "postscore": 90, "radio": pr},
           {"ssid": "home_5G", "postscore": 95, "radio": ("00:5e:53:be:8", "5"), "line": {"same_as_current": True}},
           {"ssid": "hotspot_shared", "postscore": 92, "radio": ("1a:00:5e:00:53:6", "5"), "line": {"same_as_current": True}},
           {"ssid": "hotspot_lte", "postscore": 60, "radio": ("2b:fb:03:13:ef:6", "5"), "line": {"same_as_current": False}},
           {"ssid": "same_radio", "postscore": 99, "radio": pr}]
    assert dual.choose_backup(res, pr)["ssid"] == "hotspot_lte"                      # 점수보다 다른 회선 먼저
    assert dual.choose_backup(res[:3], pr)["ssid"] == "hotspot_shared"               # 다음은 다른 공유기
    assert dual.choose_backup(res[:2], pr)["ssid"] == "home_5G"                      # 같은 공유기 다른 대역
    assert dual.choose_backup(res[:1], pr) is None
    info = dual.backup_info(res[1], pr)
    assert info == {"same_router": True, "same_radio": False, "same_line": True}


def test_choose_backup_by_score_for_congestion_and_weak_signal():
    """혼잡·신호 약함은 같은 공유기의 다른 대역으로도 풀려서 점수 순 (11-29 집: 핫스팟 72점 대신 5G 87점)."""
    from netdiag.analysis.rules import CONGESTION, ISP, UNCERTAIN, WEAK_SIGNAL
    pr = ("00:5e:53:be:8", "2.4")
    res = [{"ssid": "home_2.4G", "was_connected": True, "postscore": 57, "radio": pr},
           {"ssid": "home_5G", "postscore": 85, "radio": ("00:5e:53:be:8", "5"), "line": {"same_as_current": True}},
           {"ssid": "hotspot", "postscore": 72, "radio": ("1a:00:5e:00:53:6", "5"), "line": {"same_as_current": False}},
           {"ssid": "same_radio", "postscore": 99, "radio": pr}]
    assert dual.choose_backup(res, pr, CONGESTION)["ssid"] == "home_5G"
    assert dual.choose_backup(res, pr, WEAK_SIGNAL)["ssid"] == "home_5G"
    assert dual.choose_backup(res, pr, ISP)["ssid"] == "hotspot"            # 회선 문제는 그대로 다른 회선 먼저
    assert dual.choose_backup(res, pr, UNCERTAIN)["ssid"] == "hotspot"      # 그 밖(불확실·판정 없음)도 예전 순서
    assert dual.choose_backup(res, pr)["ssid"] == "hotspot"
    assert dual.choose_backup(res[:1] + res[3:], pr, CONGESTION) is None     # 같은 전파뿐이면 없음


def test_standby_prefers_same_router_other_band():
    """미리 붙여 둘 예비(원인 모름)는 같은 공유기의 다른 대역 먼저, 없으면 점수 순 (11-30 사용자 결정)."""
    pr = ("00:5e:53:be:8", "2.4")
    home5 = {"ssid": "home_5G", "postscore": 80, "radio": ("00:5e:53:be:8", "5"), "line": {"same_as_current": True}}
    hot = {"ssid": "hotspot", "postscore": 90, "radio": ("1a:00:5e:00:53:6", "5"), "line": {"same_as_current": False}}
    cafe = {"ssid": "neighbor", "postscore": 70, "radio": ("3c:aa:00:00:00:1", "2.4"), "line": {"same_as_current": None}}
    cur = {"ssid": "home_2.4G", "was_connected": True, "postscore": 60, "radio": pr}
    assert dual.choose_backup([cur, home5, hot, cafe], pr, standby=True)["ssid"] == "home_5G"   # 점수가 낮아도 다른 대역 먼저
    assert dual.choose_backup([cur, hot, cafe], pr, standby=True)["ssid"] == "hotspot"          # 없으면 점수 순
    assert dual.choose_backup([cur, home5, hot], pr)["ssid"] == "hotspot"                       # 문제 때 찾기(판정 없음)는 예전 순서


MAIN_CFG = {   # thresholds.json 의 해당 부분 (일반 기준값 + 나쁨 조건)
    "metrics": {"gw_rtt_p90": {"dir": "up", "mode": "ratio", "bad": {"ratio": 2.0, "abs": 10}, "very_bad": {"ratio": 3.0, "abs": 30}},
                "gw_loss_pct": {"dir": "up", "mode": "diff", "bad": {"abs": 3}, "very_bad": {"abs": 10}},
                "ext_rtt_p90": {"dir": "up", "mode": "ratio", "bad": {"ratio": 1.5, "abs": 20}, "very_bad": {"ratio": 2.0, "abs": 50}},
                "ext_loss_pct": {"dir": "up", "mode": "diff", "bad": {"abs": 4}, "very_bad": {"abs": 10}},
                "bg_mbps": {"dir": "up", "mode": "absolute", "bad": {"value": 3.0}, "very_bad": {"value": 10.0}}},
    "default_baseline": {"gw_rtt_p90": {"median": 5, "p90": 15}, "gw_loss_pct": {"median": 0, "p90": 1},
                         "ext_rtt_p90": {"median": 40, "p90": 70}, "ext_loss_pct": {"median": 0, "p90": 1}},
    "rules": {"disconnect_loss_pct": 80},
}
GW_OK = {"n": 60, "loss_pct": 0.0, "p90": 4.0}


def test_fallback_verdict_uses_default_baseline():
    assert dual.fallback_verdict(GW_OK, QUIET, 0.1, MAIN_CFG)[0] == NORMAL
    v, why = dual.fallback_verdict(GW_OK, BAD, 0.2, MAIN_CFG)                 # 집 회선 꽉 참 (외부 손실 10%, p90 120)
    assert v == ISP and "외부 손실 10%" in why
    assert dual.fallback_verdict(GW_OK, BAD, 40.0, MAIN_CFG)[0] == OWN_TRAFFIC  # 노트북이 받는 중이면 내 탓
    assert dual.fallback_verdict(GW_OK, dict(QUIET, p90=100.0), 0, MAIN_CFG)[0] == NORMAL   # 105ms 미만은 정상
    assert dual.fallback_verdict(dict(GW_OK, p90=45.0), BAD, 0, MAIN_CFG)[0] == CONGESTION  # 공유기 구간부터 나쁨
    assert dual.fallback_verdict(GW_OK, dict(QUIET, n=5), 0, MAIN_CFG)[0] is None


def test_fallback_verdict_gateway_loss():
    from netdiag.analysis.rules import DISCONNECTED
    dead = {"n": 60, "loss_pct": 100.0, "p90": None}
    assert dual.fallback_verdict(dead, {"n": 60, "loss_pct": 100.0, "p90": None}, 0, MAIN_CFG)[0] == DISCONNECTED
    assert dual.fallback_verdict(dead, QUIET, 0, MAIN_CFG)[0] == NORMAL       # 공유기만 ping 을 막음 → 공유기 지표 모름
    assert dual.fallback_verdict(None, BAD, 0, MAIN_CFG)[0] == ISP            # 공유기 측정 없음


def test_fallback_matches_frozen_thresholds():
    from netdiag.config import load_config
    cfg = load_config()
    for k, v in MAIN_CFG["default_baseline"].items():
        assert cfg["default_baseline"][k] == v
    for k, v in MAIN_CFG["metrics"].items():
        assert {a: b for a, b in cfg["metrics"][k].items() if not a.startswith("_")} == v


def test_p90_recent():
    s = [(100 + i, float(i)) for i in range(11)] + [(0, 999.0)]
    assert dual.p90_recent(s, 110, 60) == 9.0 and dual.p90_recent([], 0) is None


def test_force_primary_waits_cooldown():
    c = dual.Controller({"cooldown_sec": 50})
    c.state, c.switched_at = dual.BACKUP, 0
    c.force_primary(100)
    assert c.state == dual.PRIMARY
    mode = cause.policy_for(ISP)[0]
    assert "기다려요" in c.step(120, ISP, mode, True, BAD, GOOD)[1]


def test_on_demand_searches_only_after_confirmed_problem():
    # 처음 구상 (11/22 사용자 결정): 평소엔 외장을 안 쓰다가 문제가 확정되면 그때 찾기
    c = dual.OnDemand({"min_backup_sec": 100, "recover_sec": 60, "cooldown_sec": 50, "search_cooldown_sec": 300})
    mode = cause.policy_for(ISP)[0]
    for v in (None, NORMAL, OWN_TRAFFIC):                                     # 바꿀 이유 없음 → 찾지도 않음
        assert c.step(0, v, cause.policy_for(v)[0], True, BAD, {})[0] is None
    assert c.step(5, ISP, mode, True, BAD, {})[0] is None                     # 1/2 확인 중
    a, why = c.step(10, ISP, mode, True, BAD, {})
    assert a == dual.SEARCH and ISP in why
    c.found(40, False)                                                        # 나은 곳 없음 → 5분 쉼
    assert c.state == dual.PRIMARY
    for t in (45, 50, 300):
        assert c.step(t, ISP, mode, True, BAD, {})[0] is None
    assert "다시" in c.step(300, ISP, mode, True, BAD, {})[1]
    c.step(345, ISP, mode, True, BAD, {})
    assert c.step(350, ISP, mode, True, BAD, {})[0] == dual.SEARCH            # 쉰 뒤 다시 찾음
    c.found(380, True)                                                        # 전환
    assert c.state == dual.BACKUP
    assert c.step(400, NORMAL, cause.STAY, True, QUIET, GOOD)[0] is None      # 최소 머묾
    assert c.step(470, None, None, True, QUIET, GOOD)[0] is None              # 회복 확인 중
    assert c.step(545, None, None, True, QUIET, GOOD)[0] == "return"
    assert c.state == dual.PRIMARY
    assert c.step(560, ISP, mode, True, BAD, {})[0] is None                   # 되돌린 직후 기다림 (cooldown)


def test_standby_controller_still_available():
    # 예전 방식(--standby)은 그대로: 예비가 확실히 나으면 바로 전환
    c = dual.Controller()
    mode = cause.policy_for(ISP)[0]
    c.step(0, ISP, mode, True, BAD, GOOD)
    assert c.step(5, ISP, mode, True, BAD, GOOD)[0] == "switch"


def test_backup_better_needs_absolute_gain():
    quiet = {"n": 60, "loss_pct": 0.0, "p90": 22.0}
    assert not dual.backup_better(quiet, {"n": 15, "loss_pct": 0.0, "p90": 12.0})[0]   # 11/22 실기: 10ms 차이는 '나음' 아님
    assert dual.backup_better(dict(quiet, p90=145.0), {"n": 15, "loss_pct": 0.0, "p90": 37.0})[0]


def test_ready_switches_fast_when_backup_is_better():
    # 미리 붙여 두기 (화면의 '예비 연결', 11-23): 붙여 둔 예비가 확실히 나으면 바로 (2번 확인, 약 10초)
    c = dual.Ready()
    mode = cause.policy_for(ISP)[0]
    assert c.step(0, ISP, mode, True, BAD, GOOD)[0] is None
    assert c.step(5, ISP, mode, True, BAD, GOOD)[0] == "switch" and c.state == dual.BACKUP


def test_ready_searches_when_backup_does_not_help():
    c = dual.Ready({"search_cooldown_sec": 300})
    mode = cause.policy_for(ISP)[0]
    assert c.step(0, ISP, mode, False, BAD, GOOD)[0] is None            # 예비가 같은 회선이라 효과 없음
    a, why = c.step(5, ISP, mode, False, BAD, GOOD)
    assert a == dual.SEARCH and ISP in why
    c.found(10, False)                                                    # 못 찾음 -> 5분 쉼
    for t in (15, 20, 300):
        assert c.step(t, ISP, mode, False, BAD, GOOD)[0] is None
    assert c.step(310, ISP, mode, False, BAD, GOOD)[0] == dual.SEARCH     # 쉬는 동안 문제가 이어졌으면 끝나자마자 다시
    c2 = dual.Ready()                                                     # 예비가 없어도 문제면 찾음
    c2.step(0, ISP, mode, True, BAD, {})
    assert c2.step(5, ISP, mode, True, BAD, {})[0] == dual.SEARCH
    assert dual.Ready().step(0, NORMAL, cause.STAY, True, QUIET, {})[0] is None   # 문제 없으면 안 찾음


def test_ready_refreshes_dead_backup():
    c = dual.Ready({"refresh_after_polls": 3, "refresh_min_sec": 600})
    dead = {"n": 60, "loss_pct": 100.0, "p90": None}
    assert c.step(0, NORMAL, cause.STAY, True, QUIET, GOOD)[0] is None   # 예비 정상
    assert c.step(5, NORMAL, cause.STAY, True, QUIET, dead)[0] is None
    assert c.step(10, NORMAL, cause.STAY, True, QUIET, dead)[0] is None
    assert c.step(15, NORMAL, cause.STAY, True, QUIET, dead)[0] == dual.REFRESH
    for t in (20, 25, 30, 35):                                            # 10분 안에는 다시 안 함
        assert c.step(t, NORMAL, cause.STAY, True, QUIET, dead)[0] is None
