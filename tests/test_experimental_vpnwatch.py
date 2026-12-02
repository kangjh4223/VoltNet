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


# ---- 2판 (vpnwatch-v2): 노트북 자기 트래픽이 많으면 넘기지 않음

def test_traffic_mbps_p90_of_second_rates():
    mb = 1_000_000 / 8                                   # 1Mbps 1초 = 125,000 바이트
    pts = [(t, int(t * 2 * mb)) for t in range(0, 11)]   # 꾸준히 2Mbps
    assert round(vw.traffic_mbps(pts, 0, 10), 3) == 2.0
    assert vw.traffic_mbps(pts[:1], 0, 10) is None       # 값 하나로는 못 냄
    assert vw.traffic_mbps([(0, 500), (1, 100), (2, 100)], 0, 2) == 0.0   # 누적이 줄어든 칸은 버림


def test_judge_own_traffic_threshold_from_config():
    cut = M["bg_mbps"]["very_bad"]["value"]              # thresholds.json '매우 많음' (10Mbps), 코드에 숫자를 안 씀
    assert vw.DEFAULT["own_traffic_level"] == "very_bad"
    kind, why = vw.judge(S(5), S(80), S(95), BASE, M, own_mbps=cut + 1)
    assert kind == vw.OWN_TRAFFIC and "내 기기 트래픽" in why and "서버까지" in why
    assert vw.judge(S(5), S(80), S(95), BASE, M, own_mbps=cut - 1)[0] == vw.LINE     # 적으면 1판 그대로
    assert vw.judge(S(5), S(80), S(95), BASE, M)[0] == vw.LINE                       # 트래픽을 모르면 1판 그대로
    assert vw.judge(S(40), S(30), S(45), BASE, M, own_mbps=cut + 1)[0] == vw.OWN_TRAFFIC   # 공유기만 나빠도 (메인 v4 'any')
    assert vw.judge(S(5), S(30), S(120), BASE, M, own_mbps=cut + 1)[0] == vw.OWN_TRAFFIC   # 인터넷만 나빠도
    assert vw.judge(S(5), S(30), S(45), BASE, M, own_mbps=50)[0] == vw.NORMAL        # 많이 써도 안 느리면 정상
    assert vw.judge(S(5, loss=90), S(80), S(95), BASE, M, own_mbps=50)[0] == vw.WIFI  # 공유기 끊김은 그대로
    mid = M["bg_mbps"]["bad"]["value"] + 0.5                                         # '많음'이지만 '매우 많음'은 아님
    assert vw.judge(S(5), S(80), S(95), BASE, M, own_mbps=mid)[0] == vw.LINE
    assert vw.judge(S(5), S(80), S(95), BASE, M, own_mbps=mid, own_level="bad")[0] == vw.OWN_TRAFFIC


def test_own_traffic_never_switches():
    c = vw.Controller(dict(confirm_polls=2), now=0)
    r = run(c, [(5, vw.LINE, S(80)), (10, vw.OWN_TRAFFIC, S(80)), (15, vw.LINE, S(80)),
                (20, vw.OWN_TRAFFIC, S(80)), (25, vw.OWN_TRAFFIC, S(80))])
    assert all(a is None for _, _, a in r) and c.state == vw.PRIMARY       # 사이에 끼면 연속 횟수도 다시 셈
    assert "사용량" in c.step(30, vw.OWN_TRAFFIC, "내 기기 트래픽 20Mbps", S(80))[1]


def test_try_return_own_traffic_stays_primary():
    c = vw.Controller(dict(confirm_polls=1, verify_sec=20, min_backup_sec=60), now=0)
    r = run(c, [(5, vw.LINE, S(80)), (26, None, S(30, n=20)), (90, None, S(30)),
                (111, vw.OWN_TRAFFIC, S(80, n=20))])
    assert r[2] == (90, vw.TRY_RETURN, "return")
    assert r[-1] == (111, vw.PRIMARY, None)


def test_tunnel_nic_picks_tailscale_adapter():
    assert vw.tunnel_nic(["Wi-Fi", "Tailscale", "Wi-Fi 2"]) == "Tailscale"
    assert vw.tunnel_nic(["Wi-Fi", "tailscale0"]) == "tailscale0"
    assert vw.tunnel_nic(["Wi-Fi", "Wi-Fi 2"]) is None


def test_traffic_judges_on_tunnel_and_keeps_physical(monkeypatch):
    from netdiag.experimental import vpn_cli
    counts = {"Wi-Fi": 1000, "Wi-Fi 2": 50, "Tailscale": 700}
    monkeypatch.setattr(vpn_cli, "_nic_names", lambda: list(counts))
    monkeypatch.setattr(vpn_cli, "_nic_bytes", lambda names: {n: counts[n] for n in names if n in counts})
    tr = vpn_cli._Traffic(["Wi-Fi", "Wi-Fi 2"])
    assert tr.source == "tunnel" and tr.tunnel == "Tailscale"
    tr.sample()
    assert tr.out[-1][1] == 700 and tr.out_phys[-1][1] == 1050                # 판정 = 터널, 기록 = 실제 어댑터 합
    rec = tr.record(lambda t: 0)
    assert rec["source"] == "tunnel" and rec["judge"] == [(0, 700)] and rec["physical"] == [(0, 1050)]

    monkeypatch.setattr(vpn_cli, "_nic_names", lambda: ["Wi-Fi"])                       # 터널 어댑터가 없으면 실제 어댑터로
    tr2 = vpn_cli._Traffic(["Wi-Fi"])
    assert tr2.source == "physical"
