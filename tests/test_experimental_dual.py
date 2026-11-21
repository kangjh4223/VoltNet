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
    pr = ("09:a5:0b:be:8", "2.4")
    res = [{"ssid": "home", "was_connected": True, "postscore": 90, "radio": pr},
           {"ssid": "home_5G", "postscore": 95, "radio": ("09:a5:0b:be:8", "5"), "line": {"same_as_current": True}},
           {"ssid": "hotspot_shared", "postscore": 92, "radio": ("1a:fb:03:13:ef:6", "5"), "line": {"same_as_current": True}},
           {"ssid": "hotspot_lte", "postscore": 60, "radio": ("2b:fb:03:13:ef:6", "5"), "line": {"same_as_current": False}},
           {"ssid": "same_radio", "postscore": 99, "radio": pr}]
    assert dual.choose_backup(res, pr)["ssid"] == "hotspot_lte"                      # 점수보다 다른 회선 먼저
    assert dual.choose_backup(res[:3], pr)["ssid"] == "hotspot_shared"               # 다음은 다른 공유기
    assert dual.choose_backup(res[:2], pr)["ssid"] == "home_5G"                      # 같은 공유기 다른 대역
    assert dual.choose_backup(res[:1], pr) is None
    info = dual.backup_info(res[1], pr)
    assert info == {"same_router": True, "same_radio": False, "same_line": True}
