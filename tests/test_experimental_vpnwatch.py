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
    assert vw.better(S(30, loss=12), S(30, loss=0, n=20))[0]                # 넘긴 뒤 손실이 거의 없음 (3판도 그대로)
    assert not vw.better(S(80), S(75, n=20))[0]
    assert not vw.better(S(80), S(35, n=5))[0]                              # 넘긴 뒤 측정이 적음


def test_loss_z_two_proportions():
    assert round(vw.loss_z(S(30, loss=23, n=35), S(30, loss=0, n=20)), 1) == 2.3
    assert vw.loss_z(S(30, loss=0, n=60), S(30, loss=0, n=20)) == 0.0
    assert vw.loss_z(S(30, loss=10, n=0), S(30, loss=0, n=20)) is None
    assert vw.loss_z(S(30, loss=20, n=60), S(30, loss=45, n=20)) < 0       # 넘긴 뒤가 더 나쁨


def test_compare_v3_needs_real_loss_difference():
    """3판 (12-03 실패 상황 b): 두 경로 모두 손실 30% 인데 20초 확인에서 우연히 44% → 24% 로 보여 '나음' → 지연만 늘어난 예비에 머묾.
    이제: 넘긴 뒤에도 손실이 있으면 약 99% 확실할 때만 '나음', 그 사이면 '애매함'(더 잼). 값은 실기 기록 그대로."""
    assert vw.compare(S(37, loss=44.1, n=59), S(84, loss=23.8, n=21))[0] == "unsure"    # b: 20초째
    assert vw.compare(S(37, loss=44.1, n=59), S(87, loss=22.6, n=31))[0] == "unsure"    # b: 30초째 (95% 였다면 '나음')
    assert vw.compare(S(37, loss=44.1, n=59), S(85, loss=26.8, n=41))[0] == "unsure"    # b: 40초째
    assert vw.compare(S(35, loss=22.9, n=35), S(60, loss=0, n=20))[0] == "yes"          # 실제 손실 시험: 넘긴 뒤 손실 없음
    assert vw.compare(S(3, loss=5, n=40), S(60, loss=0, n=20))[0] == "yes"              # a: 손실이 막 오르던 때 넘김
    assert vw.compare(S(30, loss=60, n=60), S(80, loss=10, n=20))[0] == "yes"           # 예비도 손실이 있지만 확실히 나음
    assert vw.compare(S(28, loss=20, n=60), S(85, loss=45, n=20))[0] == "no"            # 예비가 더 나쁨
    assert vw.compare(S(80), S(35, n=20))[0] == "yes"                                   # 응답 시간 비교는 그대로


def test_try_switch_waits_longer_when_unsure_then_returns():
    """애매하면 verify_max_sec(40초)까지 더 재고, 그래도 애매하면 되돌림 (2판은 20초에 '나음'으로 머묾)."""
    c = vw.Controller(dict(confirm_polls=1), now=0)
    before = S(37, loss=44, n=59)
    assert c.step(5, vw.LINE, "이유", before)[0] == "switch"
    assert c.step(25, None, "이유", S(84, loss=24, n=20))[0] is None and c.state == vw.TRY_SWITCH   # 2판은 여기서 머묾
    assert "더 확인" in c.step(35, None, "이유", S(85, loss=27, n=30))[1] and c.state == vw.TRY_SWITCH
    a, why = c.step(46, None, "이유", S(85, loss=27, n=41))
    assert a == "return" and c.state == vw.PRIMARY and "우연" in why


def test_try_switch_stays_when_later_clearly_better():
    c = vw.Controller(dict(confirm_polls=1), now=0)
    c.step(5, vw.LINE, "이유", S(37, loss=44, n=59))
    assert c.step(25, None, "이유", S(84, loss=24, n=20))[0] is None and c.state == vw.TRY_SWITCH
    assert c.step(35, None, "이유", S(80, loss=3, n=30))[0] is None and c.state == vw.BACKUP     # 그 뒤 손실이 거의 없어짐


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


def test_tunnel_moved_by_byte_share():
    from netdiag.experimental.vpn_cli import tunnel_moved
    b0 = {"Wi-Fi": 1000, "Wi-Fi 2": 1000}
    assert tunnel_moved(b0, {"Wi-Fi": 2000, "Wi-Fi 2": 9000}, "Wi-Fi 2", "Wi-Fi")[0] is True     # 12-03 옮겨 간 실행처럼
    assert tunnel_moved(b0, {"Wi-Fi": 9000, "Wi-Fi 2": 1500}, "Wi-Fi 2", "Wi-Fi")[0] is False    # 명령은 됐는데 내장에 남음
    assert tunnel_moved(b0, {"Wi-Fi": 1500, "Wi-Fi 2": 1200}, "Wi-Fi 2", "Wi-Fi")[0] is None     # 흐른 양이 적어 모름


def test_replies_after():
    from netdiag.experimental.vpn_cli import replies_after
    s = [(10.0, 30), (11.0, None), (12.0, None), (13.0, 31)]
    assert replies_after(s, 12.5)                     # 끊은 뒤 응답이 옴 = 서버가 집으로 보냄
    assert not replies_after(s, 13.0)                 # 그 뒤 응답 없음
    assert not replies_after([(14.0, None)], 12.5)    # 손실만
    assert not replies_after(None, 0)


def test_return_cut_waits_for_server_then_reconnects(monkeypatch):
    """되돌릴 때 예비를 끊고, 끊은 뒤 서버 응답이 오면(최소 시간 지난 뒤) 다시 붙인다 (12-03 back-cut 시험)."""
    from netdiag.experimental import probe_live as pl
    from netdiag.experimental import vpn_cli
    clock = {"t": 1000.0}
    calls = []
    monkeypatch.setattr(vpn_cli.time, "time", lambda: clock["t"])
    monkeypatch.setattr(vpn_cli.time, "sleep", lambda s: clock.__setitem__("t", clock["t"] + s))
    monkeypatch.setattr(pl, "disconnect", lambda a: calls.append(("disconnect", a)))
    monkeypatch.setattr(pl, "connect", lambda a, prof, ssid, timeout=0: calls.append(("connect", a, prof)) or (True, 1.8, None, ""))
    samples = [(999.0, 30)]

    def srv():                                         # 끊고 1초 뒤부터 응답이 다시 옴
        if clock["t"] >= 1001.0 and samples[-1][0] < clock["t"]:
            samples.append((clock["t"], 30))
        return samples
    r = vpn_cli._return_cut("Wi-Fi 2", "hot", "hot", srv)
    assert calls == [("disconnect", "Wi-Fi 2"), ("connect", "Wi-Fi 2", "hot")]
    assert r["server_back"] and r["reconnect_ok"]
    assert vpn_cli.RETURN_CUT_MIN <= r["off_sec"] < vpn_cli.RETURN_CUT_MIN + 1    # 바로 돌아와도 최소 시간은 끊어 둠

    clock["t"], calls[:] = 2000.0, []
    r = vpn_cli._return_cut("Wi-Fi 2", "hot", "hot", lambda: [(1999.0, 30), (2005.0, None)])   # 응답이 안 옴
    assert not r["server_back"] and r["off_sec"] >= vpn_cli.RETURN_CUT_MAX
    assert calls[-1][0] == "connect"                   # 그래도 예비는 다시 붙임


def test_confirm_move_uses_sent_bytes(monkeypatch):
    """넘김 확인은 보내는 바이트로 (12-03: 받는 쪽은 서버가 골라 집에 남아도, 보내는 쪽이 옮겨 갔으면 넘어간 것)."""
    from netdiag.experimental import vpn_cli
    monkeypatch.setattr(vpn_cli.time, "sleep", lambda s: None)
    rebinds = []
    monkeypatch.setattr(vpn_cli.vpn, "rebind", lambda: rebinds.append(1) or True)
    sent = iter([{"Wi-Fi 2": 0, "Wi-Fi": 0}, {"Wi-Fi 2": 9000, "Wi-Fi": 300}])
    monkeypatch.setattr(vpn_cli, "_nic_sent", lambda names: next(sent))
    monkeypatch.setattr(vpn_cli, "_nic_bytes", lambda names: (_ for _ in ()).throw(AssertionError("합계로 보면 안 됨")))
    ok, note = vpn_cli._confirm_move("Wi-Fi 2", "Wi-Fi")
    assert ok and "보내기" in note and not rebinds                  # 받는 쪽(합계)은 안 봄

    sent = iter([{"Wi-Fi 2": 0, "Wi-Fi": 0}, {"Wi-Fi 2": 100, "Wi-Fi": 9000},   # 보내기도 내장에 남음 → rebind 한 번 더
                 {"Wi-Fi 2": 0, "Wi-Fi": 0}, {"Wi-Fi 2": 150, "Wi-Fi": 9000}])
    monkeypatch.setattr(vpn_cli, "_nic_sent", lambda names: next(sent))
    ok, _ = vpn_cli._confirm_move("Wi-Fi 2", "Wi-Fi")
    assert not ok and len(rebinds) == 1

    sent = iter([{"Wi-Fi 2": 0, "Wi-Fi": 0}, {"Wi-Fi 2": 200, "Wi-Fi": 100}])       # 보낸 양이 아주 적으면 모름 → 막지 않음
    monkeypatch.setattr(vpn_cli, "_nic_sent", lambda names: next(sent))
    assert vpn_cli._confirm_move("Wi-Fi 2", "Wi-Fi")[0]


def test_cut_note_names_the_side():
    from netdiag.experimental.vpn_cli import _cut_note
    r = {"server_back": True, "off_sec": 2.1, "reconnect_ok": True, "reconnect_note": ""}
    assert _cut_note(r) == "서버가 집으로 보냄, 예비 2.1초 끊음 → 다시 연결 됨"
    assert _cut_note(r, "내장", "예비").startswith("서버가 예비로 보냄, 내장 2.1초")


def test_guard_body_firewall_command_is_narrow():
    """도우미의 수신 차단 명령: 대상 세 값만, 이름·포트·방향 고정, 시작·끝에 지움 (12-03)."""
    from netdiag.experimental.elevate import FW_RULE, _restore_block, guard_body
    body = guard_body()
    assert "@('none', 'self', 'other') -ccontains $p[1]" in body
    assert f"$fwName = '{FW_RULE}'; $fwPort = 41641" in body
    assert "-Direction Inbound -Protocol UDP -LocalPort $fwPort" in body
    assert body.count("Remove-NetFirewallRule") >= 3                 # 시작 + 명령마다 + 끝(복구 공통 부분)
    assert f"Get-NetFirewallRule -DisplayName '{FW_RULE}'" in _restore_block(0)


def test_set_block_writes_command_and_reads_result(tmp_path, monkeypatch):
    from netdiag.experimental import elevate
    g = elevate.MetricGuard("Wi-Fi 2")
    g.active, g.dir = True, str(tmp_path)
    monkeypatch.setattr(elevate.time, "sleep", lambda s: (tmp_path / "fw_ok_1").touch())
    assert g.set_block("other") and g.block == "other"
    assert (tmp_path / "fw").read_text() == "1,other"
    assert not g.set_block("everything")                             # 정해진 세 값 말고는 보내지도 않음


def test_block_wait_waits_for_server(monkeypatch):
    from netdiag.experimental import vpn_cli
    clock = {"t": 100.0}
    monkeypatch.setattr(vpn_cli.time, "time", lambda: clock["t"])
    monkeypatch.setattr(vpn_cli.time, "sleep", lambda s: clock.__setitem__("t", clock["t"] + s))

    class G:
        def set_block(self, target):
            self.target = target
            return True
    g = G()
    r = vpn_cli._block_wait(g, "self", lambda: [(99.0, 30), (103.0, 31)])
    assert g.target == "self" and r["ok"] and r["server_back"] and 2.0 <= r["wait_sec"] < 4
    assert vpn_cli._block_note(r, "예비", "집").startswith("예비 수신 차단 → 서버가 집으로 보냄")


def test_watch_loop_emits_events_and_stops(monkeypatch):
    """화면이 쓰는 실제 감시 반복문(cmd_wifi_vpn_watch)을 가짜 시계·ping·도우미로: start → base → poll(판단 kind 포함)
    → switch 알림이 나오고 stop_event 로 멈춤 (12-03: 알림 함수 인자 이름이 'kind' 와 겹쳐 실기에서 멈췄던 것)."""
    import types
    from netdiag.experimental import elevate, vpn_cli
    from netdiag.experimental import probe_live as pl
    clock = {"t": 1000.0}
    monkeypatch.setattr(vpn_cli.time, "time", lambda: clock["t"])
    monkeypatch.setattr(vpn_cli.time, "sleep", lambda s: clock.__setitem__("t", clock["t"] + s))

    class Pinger:
        def __init__(self, src, dst, interval):
            self.src, self.dst, self.t0 = src, dst, clock["t"]

        @property
        def samples(self):
            return {"idle": [(float(t), 10.0) for t in range(int(self.t0), int(clock["t"]))]}

        def start(self):
            pass

        def stop(self):
            pass

    class Traffic:
        tunnel, out, out_phys = "Tailscale", [], []

        def __init__(self, names):
            pass

        def start(self):
            pass

        def stop(self):
            pass

        def record(self, rel):
            return {}

    class Guard:
        def __init__(self, *a, **k):
            self.active, self.note, self.via, self.block = True, "가짜", "task", None

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def set_metric(self, m):
            return True

        def set_block(self, target):
            self.block = target
            return True

    class Stop:
        n = 0

        def wait(self, sec):
            clock["t"] += sec
            Stop.n += 1
            return Stop.n > 14

    st = {"exit_node": {"name": "srv", "online": True, "ip": "100.64.0.9"},
          "options": [{"name": "srv", "ip": "100.64.0.9", "online": True, "os": "linux"}]}
    monkeypatch.setattr(vpn_cli.vpn, "status", lambda: st)
    monkeypatch.setattr(vpn_cli.vpn, "rebind", lambda: True)
    monkeypatch.setattr(vpn_cli, "_server_close_enough", lambda *a: True)
    monkeypatch.setattr(vpn_cli, "_Traffic", Traffic)
    monkeypatch.setattr(vpn_cli, "_confirm_move", lambda to, frm: (True, "보내기 몫 99%"))
    monkeypatch.setattr(vpn_cli, "_block_wait", lambda g, target, s: {"block": target, "ok": True, "server_back": True,
                                                                       "wait_sec": 2.0})
    monkeypatch.setattr(vpn_cli, "_save_rec", lambda *a: None)
    monkeypatch.setattr(pl, "Pinger", Pinger)
    monkeypatch.setattr(pl, "ip_config", lambda a: ("192.168.0.2", "192.168.0.1", None))
    monkeypatch.setattr(pl, "wifi_state", lambda a: {"connected": True, "ssid": "s-" + a, "profile": "s-" + a, "guid": "g"})
    monkeypatch.setattr(elevate, "MetricGuard", Guard)
    monkeypatch.setattr(elevate, "current_metrics", lambda a: [{"metric": 35}])
    events = []
    args = types.SimpleNamespace(iface="Wi-Fi", probe_iface="Wi-Fi 2", minutes=None, dry_run=False, keep_backup=False,
                                 keep_primary=False, no_block=False, fast=True, fake_kind="line", fake_after=0.0,
                                 fake_until=None, save=None, switch_config=None, stop_event=Stop(),
                                 on_event=lambda k, d: events.append((k, d)))
    assert vpn_cli.cmd_wifi_vpn_watch(args) == 0
    kinds = [k for k, _ in events]
    assert kinds[0] == "start" and events[0][1]["method"] == "block" and events[0][1]["backup_ssid"] == "s-Wi-Fi 2"
    assert "base" in kinds
    polls = [d for k, d in events if k == "poll" and d.get("state") != "base"]
    assert polls and polls[0]["kind"] == "line"                      # 판단 kind 가 알림에 실림 (예전엔 여기서 TypeError)
    assert ("switch" in kinds) and next(d for k, d in events if k == "switch")["done"]

# ---------------------------------------------------------------- 도는 중에 무언가 죽었을 때 (12-03 최종 점검)

def _run_watch(monkeypatch, rtt, minutes=14, guard_active=True, helper_ok=lambda t: True, backup_connected=True, ipcfg=None,
               offline_from=None):
    """실제 감시 반복문(cmd_wifi_vpn_watch)을 가짜 시계·ping·도우미로 돌린다 (판단·넘김 순서는 진짜 코드).
    rtt(key, t, on_backup, src) → ms | None. key: gw(원래 공유기) / bgw(예비 공유기) / srv(서버까지) / ext(인터넷), t = 감시 시작 뒤 초.
    offline_from: 이 초부터 Tailscale 이 출구 서버를 '연결 안 됨'으로 표시 (None 이면 늘 연결됨).
    반환 (rc, [(t, kind, data)], world, args). world: on_backup(터널이 실제로 있는 곳), block(남은 수신 차단), calls(도우미 호출),
    status_calls(감시가 서버 상태를 읽은 시각)."""
    import types
    from netdiag.experimental import elevate, vpn_cli
    from netdiag.experimental import probe_live as pl
    clock = {"t": 1000.0}
    world = {"on_backup": False, "t0": None, "block": None, "calls": [], "restored": 0, "status_calls": []}
    monkeypatch.setattr(vpn_cli.time, "time", lambda: clock["t"])
    monkeypatch.setattr(vpn_cli.time, "sleep", lambda s: clock.__setitem__("t", clock["t"] + s))

    def rel():
        return clock["t"] - (world["t0"] if world["t0"] is not None else clock["t"])

    class Pinger:
        def __init__(self, src, dst, interval):
            self.src, self.dst = src, dst
            self.key = "srv" if dst.startswith("100.") else "ext" if dst == "1.1.1.1" else "bgw" if src.startswith("10.") else "gw"
            self._s, self._last = [], clock["t"]

        @property
        def samples(self):
            while self._last < clock["t"]:
                self._last += 1.0
                self._s.append((self._last, rtt(self.key, self._last - (world["t0"] or self._last), world["on_backup"], self.src)))
            return {"idle": self._s}

        @samples.setter
        def samples(self, v):
            self._s = list(v.get("idle") or [])

        def start(self):
            pass

        def stop(self):
            pass

    class Traffic:
        tunnel, out, out_phys = "Tailscale", [], []

        def __init__(self, names):
            pass

        def start(self):
            pass

        def stop(self):
            pass

        def record(self, r):
            return {}

    class Guard:
        def __init__(self, *a, **k):
            self.active, self.note, self.via, self.block, self.restored = guard_active, "가짜", "task", None, None

        def __enter__(self):
            return self

        def __exit__(self, *a):
            world["calls"].append("exit")
            return False

        def set_metric(self, m):
            ok = helper_ok(rel())
            world["calls"].append(f"metric {m} {'ok' if ok else 'fail'}")
            if ok:
                world["on_backup"] = m < 100
            return ok

        def set_block(self, target):
            ok = helper_ok(rel())
            world["calls"].append(f"block {target} {'ok' if ok else 'fail'}")
            if ok:
                self.block = world["block"] = target
            return ok

    class Stop:
        def wait(self, sec):
            if world["t0"] is None:
                world["t0"] = clock["t"]
            clock["t"] += sec
            return rel() > minutes * 60

    def restore(guard, alias):
        world["restored"] += 1
        world["on_backup"], world["block"] = False, "none"
        return True, "되돌렸습니다"

    st = {"exit_node": {"name": "srv", "online": True, "ip": "100.64.0.9"},
          "options": [{"name": "srv", "ip": "100.64.0.9", "online": True, "os": "linux"}]}
    ipcfg = ipcfg or (lambda a, t: ("10.0.0.2", "10.0.0.1", None) if a == "Wi-Fi 2" else ("192.168.0.2", "192.168.0.1", None))
    def status():
        if world["t0"] is None:
            return st
        world["status_calls"].append(round(rel()))
        on = offline_from is None or rel() < offline_from
        return dict(st, running=True, exit_node=dict(st["exit_node"], online=on))

    monkeypatch.setattr(vpn_cli.vpn, "status", status)
    monkeypatch.setattr(vpn_cli.vpn, "rebind", lambda: True)
    monkeypatch.setattr(vpn_cli, "_server_close_enough", lambda *a: True)
    monkeypatch.setattr(vpn_cli, "_Traffic", Traffic)
    monkeypatch.setattr(vpn_cli, "_confirm_move", lambda to, frm: (True, "보내기 몫 99%"))
    monkeypatch.setattr(vpn_cli, "_restore_dead_helper", restore)
    monkeypatch.setattr(vpn_cli, "_save_rec", lambda *a: None)
    monkeypatch.setattr(pl, "Pinger", Pinger)
    monkeypatch.setattr(pl, "ip_config", lambda a: ipcfg(a, rel()))
    monkeypatch.setattr(pl, "wifi_state", lambda a: {"connected": backup_connected or a != "Wi-Fi 2", "ssid": "s-" + a,
                                                     "profile": "s-" + a, "guid": "g"})
    monkeypatch.setattr(elevate, "MetricGuard", Guard)
    monkeypatch.setattr(elevate, "current_metrics", lambda a: [{"metric": 35}])
    events = []
    args = types.SimpleNamespace(iface="Wi-Fi", probe_iface="Wi-Fi 2", minutes=None, dry_run=False, keep_backup=False,
                                 keep_primary=False, no_block=False, fast=False, fake_kind=None, fake_after=0.0,
                                 fake_until=None, save=None, switch_config=None, stop_event=Stop(),
                                 on_event=lambda k, d: events.append((round(rel()), k, d)))
    rc = vpn_cli.cmd_wifi_vpn_watch(args)
    return rc, events, world, args


def _rtt(primary_bad=(None, None), server_dead_from=None, backup_dead_from=None):
    """평소: 공유기 3·예비 공유기 8ms, 서버까지 원래 40 / 예비 80ms. primary_bad=(from, to): 그동안 원래 회선으로는 250ms."""
    def rtt(key, t, on_backup, src):
        if server_dead_from is not None and t >= server_dead_from and key in ("srv", "ext"):
            return None                                  # 출구 서버가 죽음: 어느 회선으로도 응답 없음
        if backup_dead_from is not None and t >= backup_dead_from and (key == "bgw" or (on_backup and key in ("srv", "ext"))):
            return None                                  # 예비(핫스팟)가 꺼짐
        a, b = primary_bad
        if not on_backup and a is not None and a <= t < (b if b is not None else 1e9) and key in ("srv", "ext"):
            return 250.0
        return {"gw": 3.0, "bgw": 8.0, "srv": 80.0 if on_backup else 40.0, "ext": 85.0 if on_backup else 45.0}[key]
    return rtt


def _acts(events, kind):
    return [(t, d) for t, k, d in events if k == kind]


def test_no_reply_needs_enough_samples():
    from netdiag.experimental.vpn_cli import no_reply
    assert no_reply(S(None, loss=100.0, n=10), 10)
    assert not no_reply(S(None, loss=100.0, n=9), 10)                # 아직 적게 보냄
    assert not no_reply(S(40, loss=90.0, n=60), 10)                  # 하나라도 왔으면 죽은 것이 아님
    assert not no_reply({"n": 0, "loss_pct": None, "p90": None}, 0)


def test_watch_stops_when_exit_server_dies(monkeypatch):
    """출구 서버가 죽으면 인터넷이 통째로 막힌다. 예전: '회선 문제'로 넘김 → '낫지 않음' → 복귀를 계속 되풀이 (VPN 은 켜진 채).
    이제: 예비에서도 원래에서도 응답이 하나도 없으면 멈추고 이유를 알림 (화면은 출구 서버를 끔)."""
    rc, events, world, args = _run_watch(monkeypatch, _rtt(server_dead_from=300))
    assert rc == 2 and "어느 쪽으로도 응답하지 않습니다" in args.stop_reason and args.stop_server_dead
    assert len(_acts(events, "switch")) == 1                         # 예비로 한 번 넘겨 확인해 본 뒤에 멈춤 (되풀이 안 함)
    assert max(t for t, _, _ in events) < 300 + 120                  # 죽은 지 2분 안에
    assert not world["on_backup"] and world["block"] == "none"       # 원래 Wi-Fi 로 돌아와 있고 수신 차단도 풀림


def test_server_offline_reads_tailscale_state():
    from netdiag.experimental.vpn_cli import server_offline
    assert server_offline({"running": True, "exit_node": {"name": "s", "online": False}})
    assert not server_offline({"running": True, "exit_node": {"name": "s", "online": True}})
    assert not server_offline({"running": False, "exit_node": {"name": "s", "online": False}})   # 상태를 못 읽음
    assert not server_offline({"running": True, "exit_node": None})
    assert not server_offline(None)


def test_watch_stops_at_once_when_tailscale_says_server_offline(monkeypatch):
    """12-03 실패 상황 c: 집 서버의 Tailscale 을 멈춤 → 6초 뒤 인터넷 끊김, 22초 뒤 Tailscale 이 '연결 안 됨'. 예전 감시는
    '회선 문제'로 예비로 넘겨 보고, 돌아와 본 뒤에야 멈춰서 약 75초 끊김. 이제: '연결 안 됨'을 본 다음 점검에서 바로 멈춤.
    실제 순서대로 넘기기(+17초)가 '연결 안 됨'(+22초)보다 먼저라 한 번은 넘기지만 돌아와 보는 단계는 없음."""
    rc, events, world, args = _run_watch(monkeypatch, _rtt(server_dead_from=300), offline_from=322)
    assert rc == 2 and "연결 끊김으로 표시" in args.stop_reason and args.stop_server_dead
    assert len(_acts(events, "switch")) <= 1 and not _acts(events, "return")
    assert max(t for t, _, _ in events) <= 335                       # '연결 안 됨' 다음 점검 안에 (예전 방식은 +75초쯤)
    assert not world["on_backup"]                                    # 끝낼 때 원래로 돌려놓음
    assert "block self ok" not in world["calls"] and world["calls"][-1] == "exit"   # 죽은 서버를 집으로 돌리려 기다리지 않음
    assert world["status_calls"] and min(world["status_calls"]) >= 300   # 서버 응답이 올 때는 상태를 안 읽음


def test_watch_does_not_switch_when_server_already_offline(monkeypatch):
    """서버가 '연결 안 됨'으로 표시된 뒤에 응답이 끊긴 것을 보면 넘겨 보지도 않음."""
    rc, events, world, args = _run_watch(monkeypatch, _rtt(server_dead_from=300), offline_from=290)
    assert rc == 2 and "연결 끊김으로 표시" in args.stop_reason and args.stop_server_dead
    assert not _acts(events, "switch") and world["block"] is None and not world["on_backup"]


def test_watch_ignores_offline_flag_while_server_still_replies(monkeypatch):
    """Tailscale 이 '연결 안 됨'이라도 서버까지 응답이 오면 멈추지 않음 (제어 서버와의 연결만 끊긴 경우 등)."""
    rc, events, world, args = _run_watch(monkeypatch, _rtt(), minutes=8, offline_from=200)
    assert rc == 0 and not getattr(args, "stop_reason", None)
    assert not world["status_calls"]


def test_watch_returns_at_once_when_backup_dies(monkeypatch):
    """예비에 있는 동안 예비(핫스팟)가 죽음. 예전: 돌아가 볼 시각(3~5분)까지 끊긴 채, 그 뒤에도 원래가 평소보다 느리면 죽은
    예비로 다시 넘김. 이제: 바로 원래로 돌아가고, 한동안 넘기지 않고 알리기만."""
    rc, events, world, args = _run_watch(monkeypatch, _rtt(primary_bad=(200, None), backup_dead_from=400))
    switches, returns = _acts(events, "switch"), _acts(events, "return")
    assert rc == 0 and len(switches) == 1 and switches[0][0] < 260   # 회선 문제로 한 번 넘김
    assert len(returns) == 1 and returns[0][1]["forced"] and returns[0][1]["done"] and 400 < returns[0][0] <= 430
    alerts = _acts(events, "alert")
    assert alerts and "예비 Wi-Fi" in alerts[0][1]["why"]            # 원래가 아직 나쁘지만 죽은 예비로 넘기지 않고 알림
    assert not world["on_backup"] and world["block"] == "none"


def test_watch_stops_when_helper_dies(monkeypatch):
    """관리자 도우미가 죽으면(작업 스케줄러 2시간 제한) 되돌릴 수 없다. 예전: 알림 없이 예비에 남고 끌 때도 복구 실패(약 1분 대기).
    이제: 멈추고 알림 + 죽은 도우미를 기다리지 않고 복구 전용 도우미로 우선순위·차단 규칙을 되돌림."""
    rc, events, world, args = _run_watch(monkeypatch, _rtt(primary_bad=(200, 600)), minutes=16,
                                         helper_ok=lambda t: t < 300)
    assert rc == 2 and "관리자 도우미가 동작하지 않아" in args.stop_reason and "되돌리지 못했습니다" in args.stop_reason
    assert not args.stop_server_dead                                  # 서버는 살아 있음 → 화면은 VPN 을 켜 둠
    assert "되돌렸습니다" in args.stop_reason                         # 복구 전용 도우미의 결과도 알림에
    assert world["restored"] == 1 and not world["on_backup"] and world["block"] == "none"
    failed = [c for c in world["calls"] if c.endswith("fail")]
    assert failed == ["metric 500 fail"] * 2                         # 한 번 다시 해 보고 멈춤. 죽은 도우미에 차단 명령을 보내며 기다리지 않음
    assert not _acts(events, "return")                               # 못 되돌렸는데 '복귀' 알림을 내지 않음


def test_watch_only_alerts_and_does_not_pretend_to_switch(monkeypatch):
    """넘길 수 없는 상태(외장이 Wi-Fi 에 안 붙음 / 도우미 못 띄움). 예전: 말없이 지켜보기만 하고, 문제가 생기면 상태만
    '예비로 넘겨서 확인 중'으로 바뀜. 이제: 시작할 때 이유를 알리고, 문제는 알림만 (상태는 그대로)."""
    for kw, text in ((dict(backup_connected=False), "연결되어 있지 않습니다"), (dict(guard_active=False), "도우미를 시작하지 못했습니다")):
        rc, events, world, args = _run_watch(monkeypatch, _rtt(primary_bad=(200, None)), minutes=9, **kw)
        start = _acts(events, "start")[0][1]
        assert rc == 0 and text in start["no_backup"] and start["backup"] is None
        assert not _acts(events, "switch") and not _acts(events, "return")
        alerts = _acts(events, "alert")
        assert 1 <= len(alerts) <= 2 and alerts[0][1]["kind"] == "line" and text in alerts[0][1]["why"]   # 5분에 한 번
        assert {d["state"] for _, d in _acts(events, "poll")} <= {"base", "primary"}
    # 넘길 곳이 없는데 서버가 죽으면: 1분쯤 응답이 하나도 없을 때 멈춤
    rc, events, world, args = _run_watch(monkeypatch, _rtt(server_dead_from=300), backup_connected=False)
    assert rc == 2 and "넘길 예비도 없습니다" in args.stop_reason and args.stop_server_dead and max(t for t, _, _ in events) < 300 + 120


def test_watch_stops_when_primary_network_changes(monkeypatch):
    """원래 Wi-Fi 가 다른 네트워크로 바뀌면 공유기 ping 이 옛 주소에 묶여 모두 실패한다. 예전: 'Wi-Fi 문제'로 넘김·복귀를 되풀이.
    이제: 다른 네트워크면 멈추고 알림, 같은 네트워크에서 주소만 바뀌었으면 공유기 측정만 새 주소로 다시 시작."""
    def old_addr_dead(key, t, on_backup, src):
        return None if key == "gw" and src == "192.168.0.2" and t >= 300 else _rtt()(key, t, on_backup, src)

    def cfg(new):
        return lambda a, t: ("10.0.0.2", "10.0.0.1", None) if a == "Wi-Fi 2" else new if t >= 300 else ("192.168.0.2", "192.168.0.1", None)
    rc, events, world, args = _run_watch(monkeypatch, old_addr_dead, minutes=9, ipcfg=cfg(("172.16.5.9", "172.16.5.1", None)))
    assert rc == 2 and "다른 네트워크로 바뀌어" in args.stop_reason and not _acts(events, "switch")
    assert not args.stop_server_dead
    assert max(t for t, _, _ in events) < 300 + 30
    rc, events, world, args = _run_watch(monkeypatch, old_addr_dead, minutes=9, ipcfg=cfg(("192.168.0.7", "192.168.0.1", None)))
    assert rc == 0 and not _acts(events, "switch") and not _acts(events, "alert")
    assert _acts(events, "poll")[-1][1]["kind"] == "normal"          # 새 주소로 다시 재서 평소대로


def test_service_turns_exit_node_off_and_reports_why_watch_stopped(monkeypatch, tmp_path):
    """감시가 스스로 멈추면(서버·도우미가 죽음 등) 화면 쪽 서비스가 출구 서버를 끄고 그 이유를 오류로 올린다.
    도는 동안에는 '이 프로그램이 켠 출구 서버' 표시가 있고, 끈 뒤에는 없다."""
    import threading

    import pytest
    from netdiag.experimental import service, vpn, vpn_cli
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    cleared, seen = [], []
    st = {"installed": True, "running": True, "options": [{"name": "srv", "online": True, "ip": "100.64.0.9", "os": "linux"}]}
    monkeypatch.setattr(vpn, "status", lambda: st)
    monkeypatch.setattr(vpn, "use_exit_node", lambda name: (True, ""))
    monkeypatch.setattr(vpn, "wait_exit_node", lambda on: {"exit_node": {"online": True}})
    monkeypatch.setattr(vpn, "clear_exit_node", lambda: cleared.append(1) or (True, ""))
    monkeypatch.setattr(vpn_cli, "_server_close_enough", lambda *a: True)
    svc = service.WifiService()

    def watch(args):
        seen.append((vpn.exit_mark(), svc.cleanup()["vpn"]))         # 도는 중: 표시 있음, 정리가 이 출구 서버를 끄지 않음
        args.stop_reason = "출구 서버가 원래 Wi-Fi 와 예비 Wi-Fi 어느 쪽으로도 응답하지 않습니다."
        args.stop_server_dead = True
        return 2
    monkeypatch.setattr(vpn_cli, "cmd_wifi_vpn_watch", watch)
    monkeypatch.setattr(svc, "adapters", lambda: ("Wi-Fi", "Wi-Fi 2"))
    with pytest.raises(RuntimeError, match="어느 쪽으로도 응답하지 않습니다. 출구 서버를 껐습니다."):
        svc.run_vpn_watch("srv", threading.Event())
    assert cleared == [1] and seen == [("srv", None)] and vpn.exit_mark() is None


def test_vpn_keep_after_rules():
    """감시가 끝난 뒤 출구 서버를 켜 둘지 (12-03 사용자 결정): 서버가 살아 있는데 멈췄으면 켜 둠."""
    from netdiag.experimental.service import vpn_keep_after
    assert vpn_keep_after(2, "원래 Wi-Fi 가 다른 네트워크로 바뀌어…", False, False)      # 스스로 멈춤, 서버 살아 있음
    assert not vpn_keep_after(2, "출구 서버가 … 응답하지 않습니다.", True, False)        # 서버 응답 없음 → 끔
    assert not vpn_keep_after(2, None, False, False)                                   # 시작 못 함
    assert vpn_keep_after(0, None, False, True)                                        # 외장 뽑힘으로 멈춤 요청
    assert not vpn_keep_after(0, None, False, False)                                   # 사용자 끄기·앱 종료
    assert not vpn_keep_after(None, None, False, True)                                 # 오류로 끝남


def test_service_keeps_exit_node_when_server_alive_and_turns_off_later(monkeypatch, tmp_path):
    """서버는 살아 있는데 감시가 멈춤(Wi-Fi 바뀜·외장 뽑힘) → 출구 서버를 켜 둠. 정리(외장 다시 꽂기)는 끄지 않고,
    vpn_off() 로 끔. 표시 파일은 남겨서 강제 종료돼도 다음 실행이 끔."""
    import threading

    import pytest
    from netdiag.experimental import service, vpn, vpn_cli
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    cleared = []
    st = {"installed": True, "running": True, "state": "Running", "exit_node": {"name": "srv", "online": True},
          "options": [{"name": "srv", "online": True, "ip": "100.64.0.9", "os": "linux"}]}
    monkeypatch.setattr(vpn, "status", lambda: st)
    monkeypatch.setattr(vpn, "use_exit_node", lambda name: (True, ""))
    monkeypatch.setattr(vpn, "wait_exit_node", lambda on: {"exit_node": {"online": True}})
    monkeypatch.setattr(vpn, "clear_exit_node", lambda: cleared.append(1) or (True, ""))
    monkeypatch.setattr(vpn_cli, "_server_close_enough", lambda *a: True)
    svc = service.WifiService()
    monkeypatch.setattr(svc, "adapters", lambda: ("Wi-Fi", "Wi-Fi 2"))

    def halt(args):
        args.stop_reason, args.stop_server_dead = "원래 Wi-Fi 가 다른 네트워크로 바뀌어 평소 기준이 맞지 않습니다.", False
        return 2
    monkeypatch.setattr(vpn_cli, "cmd_wifi_vpn_watch", halt)
    with pytest.raises(RuntimeError, match=r"VPN\(srv\)은 계속 켜져 있습니다"):
        svc.run_vpn_watch("srv", threading.Event())
    assert not cleared and svc.vpn_kept() == "srv" and vpn.exit_mark() == "srv"
    assert svc.cleanup()["vpn"] is None and not cleared               # 외장을 다시 꽂아 정리해도 그대로
    assert svc.vpn_off() == (True, "") and cleared == [1] and svc.vpn_kept() is None and vpn.exit_mark() is None

    stop = threading.Event()                                         # 외장 뽑힘: 멈춤 요청 + 켜 두기
    monkeypatch.setattr(vpn_cli, "cmd_wifi_vpn_watch", lambda args: (stop.wait(), 0)[1])
    stop.keep_exit = True
    stop.set()
    svc.run_vpn_watch("srv", stop)
    assert cleared == [1] and svc.vpn_kept() == "srv"
    stop2 = threading.Event()                                        # 다시 켰다가 사용자가 끔 → 끔
    stop2.set()
    svc.run_vpn_watch("srv", stop2)
    assert cleared == [1, 1] and svc.vpn_kept() is None and vpn.exit_mark() is None


def test_leftover_exit_node_is_turned_off_on_next_start(monkeypatch, tmp_path):
    """VPN 감시가 출구 서버를 켠 채 프로그램이 강제로 끝남 → 다음 실행의 정리가 꺼 줌 (12-03 최종 점검).
    표시의 서버가 지금 켜져 있을 때만 끄고, 사용자가 직접 켠 출구 서버(표시 없음·다른 서버)는 건드리지 않는다."""
    from netdiag.experimental import service, vpn
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    cleared, now = [], {"st": {"state": "Running", "exit_node": {"name": "srv"}}, "off_ok": True}
    monkeypatch.setattr(vpn, "status", lambda: now["st"])
    monkeypatch.setattr(vpn, "clear_exit_node", lambda: cleared.append(1) or (now["off_ok"], ""))
    svc = service.WifiService()
    assert svc.cleanup()["vpn"] is None and not cleared              # 표시 없음: 사용자가 켠 것이라 그대로 둠
    vpn.mark_exit_on("srv")                                          # (지난 실행이 켜고 강제 종료됨)
    now["off_ok"] = False
    r = svc.cleanup()
    assert r["vpn"] is None and r["vpn_left"] == "srv" and vpn.exit_mark() == "srv"   # 끄지 못하면 표시를 남겨 다음에 다시
    now["off_ok"] = True
    assert svc.cleanup()["vpn"] == "srv" and len(cleared) == 2 and vpn.exit_mark() is None
    assert svc.cleanup()["vpn"] is None and len(cleared) == 2        # 한 번만
    vpn.mark_exit_on("srv")
    now["st"] = {"state": "Running", "exit_node": {"name": "other"}}  # 그 뒤 사용자가 다른 서버로 바꿈
    assert svc.cleanup()["vpn"] is None and len(cleared) == 2 and vpn.exit_mark() is None
    vpn.mark_exit_on("srv")
    now["st"] = {"state": "Error", "exit_node": None}                # Tailscale 상태를 못 읽음: 표시를 남김
    assert svc.cleanup()["vpn_left"] == "srv" and vpn.exit_mark() == "srv"
