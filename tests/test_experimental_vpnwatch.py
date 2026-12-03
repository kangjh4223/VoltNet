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
