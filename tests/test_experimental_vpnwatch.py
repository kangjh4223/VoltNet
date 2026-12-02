"""VPN 을 켠 동안의 감시 (12-02): 세 구간 판단 + 넘긴 뒤 확인 상태 기계 (순수 함수)."""
from netdiag.config import load_config
from netdiag.experimental import vpnwatch as vw

M = load_config()["metrics"]


def S(p90, loss=0.0, n=60):
    return {"n": n, "loss_pct": loss, "p90": p90, "p50": p90}


BASE = vw.make_base(S(5), S(30), S(45))      # 평소: 공유기 5ms, 서버까지 30ms, 인터넷 45ms


def test_stats_window():
    s = vw.stats([(0, 10), (1, None), (2, 30), (50, 99)], 0, 10)
    assert s["n"] == 3 and round(s["loss_pct"]) == 33 and s["p90"] == 30


def test_judge_segments():
    assert vw.judge(S(5), S(30), S(45), BASE, M)[0] == vw.NORMAL
    assert vw.judge(S(40), S(70), S(90), BASE, M)[0] == vw.WIFI            # 공유기가 나쁘면 Wi-Fi 먼저
    assert vw.judge(S(5, loss=90), S(30), S(45), BASE, M)[0] == vw.WIFI    # 공유기 끊김
    assert vw.judge(S(5), S(80), S(95), BASE, M)[0] == vw.LINE             # 서버까지 나쁨 (인터넷도 따라 나쁨)
    assert vw.judge(S(5), S(30, loss=10), S(45), BASE, M)[0] == vw.LINE    # 서버까지 손실
    kind, why = vw.judge(S(5), S(30), S(120), BASE, M)
    assert kind == vw.SERVER_LINE and "인터넷" in why                       # 서버까지 정상, 인터넷만 나쁨
    assert vw.judge(S(5), S(30, n=3), S(45), BASE, M)[0] is None            # 측정이 적음
    assert vw.judge(None, S(80), S(95), BASE, M)[0] == vw.LINE              # 공유기를 못 재도 판단


def test_better_after_switch():
    assert vw.better(S(80), S(35, n=20))[0]
    assert vw.better(S(30, loss=12), S(30, loss=0, n=20))[0]
    assert not vw.better(S(80), S(75, n=20))[0]
    assert not vw.better(S(80), S(35, n=5))[0]                              # 넘긴 뒤 측정이 적음


def run(ctl, seq):
    """[(초, kind, srv)] → 할 일 목록."""
    out = []
    for t, kind, srv in seq:
        a, why = ctl.step(t, kind, "이유", srv)
        out.append((t, ctl.state, a))
    return out


def test_line_problem_switch_then_stay_then_try_return():
    c = vw.Controller(dict(confirm_polls=3, verify_sec=20, min_backup_sec=180, retry_return_sec=300), now=0)
    seq = [(5, vw.LINE, S(80)), (10, vw.LINE, S(80)), (15, vw.LINE, S(80)),          # 3번 이어져서 넘김
           (25, None, S(30, n=10)), (36, None, S(30, n=20)),                          # 확인: 서버까지가 나아짐 → 머묾
           (100, None, S(30)), (216, None, S(30)),                                    # 머물다 원래로 돌아가 봄
           (230, vw.NORMAL, S(30, n=14)), (240, vw.NORMAL, S(30, n=20))]               # 확인 끝, 평소대로 → 원래 그대로
    r = run(c, seq)
    assert r[2] == (15, vw.TRY_SWITCH, "switch")
    assert r[4] == (36, vw.BACKUP, None)
    assert r[6] == (216, vw.TRY_RETURN, "return")
    assert r[-1] == (240, vw.PRIMARY, None)


def test_switch_not_better_returns_with_cooldown():
    c = vw.Controller(dict(confirm_polls=2, verify_sec=20, cooldown_sec=120), now=0)
    r = run(c, [(5, vw.LINE, S(80)), (10, vw.LINE, S(80)), (31, None, S(78, n=20)),   # 넘겼는데 그대로 → 되돌림
                (40, vw.LINE, S(80)), (45, vw.LINE, S(80))])                           # 기다리는 중이라 다시 안 넘김
    assert r[1][2] == "switch" and r[2] == (31, vw.PRIMARY, "return")
    assert all(a is None for _, _, a in r[3:])


def test_try_return_still_bad_goes_back():
    c = vw.Controller(dict(confirm_polls=1, verify_sec=20, min_backup_sec=60, retry_return_sec=300), now=0)
    r = run(c, [(5, vw.WIFI, S(80)), (26, None, S(30, n=20)), (90, None, S(30)),
                (100, vw.WIFI, S(80, n=10)), (111, vw.WIFI, S(80, n=20))])
    assert r[2] == (90, vw.TRY_RETURN, "return")
    assert r[-1] == (111, vw.BACKUP, "switch") and c.next_return == 411


def test_server_line_never_switches():
    c = vw.Controller(dict(confirm_polls=1), now=0)
    r = run(c, [(5, vw.SERVER_LINE, S(30)), (10, vw.SERVER_LINE, S(30)), (15, vw.NORMAL, S(30))])
    assert all(a is None for _, _, a in r) and c.state == vw.PRIMARY
    assert "서버 쪽 회선" in c.step(20, vw.SERVER_LINE, "인터넷 응답", S(30))[1]
