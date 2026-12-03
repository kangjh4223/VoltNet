"""VPN 감시 정확도 실험 (experimental/vpn_exp.py) 의 순수 함수."""
import json

import pytest

from netdiag.experimental import vpn_exp as ve
from netdiag.experimental import vpnwatch as vw


def test_netem_script_internet_skips_tunnel_udp():
    s = ve.netem_script({"where": "internet", "delay_ms": 150}, "ens3", 41641, 300, "voltnet-netem-1")
    assert "priomap " + " ".join(["1"] * 16) in s          # 기본은 netem 칸(1:2)
    assert "sport 41641 0xffff flowid 1:1" in s           # 터널 UDP 는 그대로 칸
    assert "netem delay 150ms" in s
    assert "--on-active=300" in s and "qdisc del dev ens3 root" in s   # 안전 예약


def test_netem_script_tunnel_only_tunnel_udp():
    s = ve.netem_script({"where": "tunnel", "loss_pct": 10}, "ens3", 41641, 300, "u")
    assert "priomap " + " ".join(["0"] * 16) in s
    assert "flowid 1:2" in s and "netem loss 10%" in s


def test_netem_script_rejects_bad_spec():
    with pytest.raises(ValueError):
        ve.netem_script({"where": "both", "delay_ms": 1}, "ens3", 1, 1, "u")
    with pytest.raises(ValueError):
        ve.netem_script({"where": "internet"}, "ens3", 1, 1, "u")


def test_parse_ping_counts_lost():
    text = ("64 bytes from 1.1.1.1: icmp_seq=1 ttl=58 time=1.41 ms\n"
            "64 bytes from 1.1.1.1: icmp_seq=3 ttl=58 time=2.60 ms\n"
            "64 bytes from 1.1.1.1: icmp_seq=4 ttl=58 time=152 ms\n"
            "4 packets transmitted, 3 received, 25% packet loss, time 300ms\n")
    r = ve.parse_ping(text)
    assert r == {"n": 4, "ok": 3, "loss_pct": 25.0, "median": 2.6}
    assert ve.parse_ping("")["n"] == 0


def test_repro_delay_and_loss():
    normal = {"median": 2.0}
    assert ve.repro_ok("server_internet", {"delay_ms": 150}, normal, {"n": 100, "median": 152.0})[0] is True
    assert ve.repro_ok("server_internet", {"delay_ms": 150}, normal, {"n": 100, "median": 50.0})[0] is False
    assert ve.repro_ok("server_internet", {"loss_pct": 10}, normal, {"n": 100, "loss_pct": 9.0})[0] is True
    assert ve.repro_ok("server_internet", {"loss_pct": 10}, normal, {"n": 100, "loss_pct": 2.0})[0] is False
    assert ve.repro_ok("none", None, None, None)[0] is None
    assert ve.repro_ok("server_internet", {"delay_ms": 150}, normal, None)[0] is None


def test_repro_any_for_steam():
    spec = {"delay_ms": 20, "loss_pct": 4, "any": True}
    normal = {"median": 5.0}
    assert ve.repro_ok("home_line", spec, normal, {"n": 100, "median": 6.0, "loss_pct": 3.0})[0] is True   # 손실만
    assert ve.repro_ok("home_line", spec, normal, {"n": 100, "median": 30.0, "loss_pct": 0.0})[0] is True  # 지연만
    assert ve.repro_ok("home_line", spec, normal, {"n": 100, "median": 6.0, "loss_pct": 0.0})[0] is False


def test_confirmed_needs_three_in_a_row():
    k = ["normal", "normal", "normal", "line", "line", "normal", "line", "line", "line", None, "line"]
    assert ve.confirmed(k) == [None, None, "normal", "normal", "normal", "normal", "normal", "normal",
                               "line", "line", "line"]


def _rec(kinds_by_step, step_sec=200, base_done=120.0):
    polls, steps, t = [], [], 0.0
    for i, (expected, kinds) in enumerate(kinds_by_step):
        steps.append({"i": i, "scenario": f"s{i}", "expected": expected, "start": t, "end": t + step_sec,
                      "repro": {"ok": True}})
        for j, k in enumerate(kinds):
            polls.append({"t": t + 5 * (j + 1), "step": i, "kind": k})
        t += step_sec
    return {"base_done": base_done, "steps": steps, "polls": polls}


def test_evaluate_settle_and_switch_accuracy():
    # 단계 0 (정상, 0~200초): 평소 재기 120초 + 15초 전은 뺌. 단계 1 (서버 쪽, 200~400초): 앞 75초는 뺌
    rec = _rec([("normal", ["normal"] * 39),
                ("server_line", ["line"] * 20 + ["server_line"] * 19)])
    rows = ve.evaluate(rec)
    r0, r1 = rows
    assert r0["n"] == len([j for j in range(39) if 5 * (j + 1) >= 135]) and r0["correct"] == r0["n"]
    # 단계 1: 평가 = 275초 이후 (j >= 14). line 은 j<20, server_line 은 j=20 부터라 3번째인 j=22 부터 확정
    assert r1["n"] == 39 - 14
    assert r1["correct"] == 39 - 22
    assert r1["counts"]["line"] == 22 - 14
    assert r1["correct_switch"] == r1["correct"]                       # line 이면 넘김 = 틀림
    t = ve.totals(rows)
    assert t["n"] == r0["n"] + r1["n"] and t["failed_steps"] == 0


def test_totals_drop_failed_repro():
    rec = _rec([("normal", ["normal"] * 39), ("line", ["normal"] * 39)])
    rec["steps"][1]["repro"] = {"ok": False}
    rows = ve.evaluate(rec)
    t = ve.totals(rows)
    assert t["failed_steps"] == 1 and t["n"] == rows[0]["n"]


def test_switch_only_counts_line_and_wifi():
    rec = _rec([("normal", ["normal"] * 39), ("line", ["wifi"] * 39)])
    rows = ve.evaluate(rec)
    assert rows[1]["correct"] == 0 and rows[1]["correct_switch"] == rows[1]["n"] > 0


def test_plans_are_valid():
    for name in ("plans/vpn_watch.json", "plans/vpn_watch_steam.json", "plans/vpn_watch_own.json"):
        with open(name, encoding="utf-8") as f:
            plan = json.load(f)
        assert plan["steps"][0]["sec"] >= 120 + ve.SETTLE_SEC     # 첫 단계 안에서 평소 재기가 끝남
        for s in plan["steps"]:
            assert s["expected"] in ("normal", "line", "server_line", "wifi", "own_traffic")
            assert set(s.get("accept") or [s["expected"]]) <= set(vw.KIND_KO)
            if s.get("netem"):
                ve.netem_script(s["netem"], "ens3", 41641, 10, "u")


def test_exit_node_restored_when_run_ends_early(monkeypatch):
    """서버에 못 닿아 일찍 끝나도 출구 서버를 실험 전 상태(끔)로 되돌린다 (12-02: 켠 채 끝나 인터넷이 막혔음)."""
    from types import SimpleNamespace
    from netdiag.experimental import vpn
    state = {"node": None, "calls": []}
    monkeypatch.setattr(vpn, "status", lambda: {"exit_node": {"name": state["node"]} if state["node"] else None})
    monkeypatch.setattr(vpn, "clear_exit_node", lambda: (state.update(node=None), state["calls"].append("clear"))
                        and (True, "") or (True, ""))

    def fake_run(args):
        state["node"] = "measurement-central"          # 켠 뒤
        raise RuntimeError("서버 연결 시간 초과")
    monkeypatch.setattr(ve, "_run_exp", fake_run)
    with pytest.raises(RuntimeError):
        ve.cmd_wifi_vpn_exp(SimpleNamespace())
    assert state["calls"] == ["clear"] and state["node"] is None


def test_restore_noop_when_unchanged():
    assert ve.restore_exit_node("sonserver", "sonserver") is None


def test_parse_ping_korean_locale():
    """한국어 로캘 리눅스 ping 출력도 읽는다 (12-02 집 서버: 모든 응답을 손실로 읽어 재현 확인이 '손실 100%'로 될 뻔)."""
    text = ("PING 1.1.1.1 (1.1.1.1) 자료의 56(84) 바이트.\n"
            "64 바이트 (1.1.1.1에서): icmp_seq=1 ttl=55 시간=95.0 ms\n"
            "64 바이트 (1.1.1.1에서): icmp_seq=2 ttl=55 시간=97.6 ms\n\n"
            "--- 1.1.1.1 ping 통계 ---\n"
            "3 패킷이 전송됨, 2 수신됨, 33% packet loss, time 100ms\n")
    assert ve.parse_ping(text) == {"n": 3, "ok": 2, "loss_pct": 33.3, "median": 96.3}


def test_own_download_step_is_no_switch_and_repro_by_traffic():
    with open("plans/vpn_watch_own.json", encoding="utf-8") as f:
        st = {s["scenario"]: s for s in json.load(f)["steps"]}
    own = st["own_download"]
    assert not any(ve.should_switch(a) for a in own["accept"])          # 정답 = 넘기지 않음
    assert own["repro"] == "laptop_traffic" and st["home_line_steam"]["expected"] == "line"
    assert ve.laptop_traffic_ok([20, 30, None, 40], 10)[0] is True
    assert ve.laptop_traffic_ok([2, 3, 50], 10)[0] is False             # 잠깐 튄 것만으로는 재현 아님
    assert ve.laptop_traffic_ok([], 10)[0] is None


def test_evaluate_own_traffic_step():
    rec = _rec([("normal", ["normal"] * 39), ("own", ["own_traffic"] * 39)])
    rec["steps"][1]["accept"] = ["own_traffic", "normal"]
    rows = ve.evaluate(rec)
    assert rows[1]["correct"] == rows[1]["n"] > 0 and rows[1]["correct_switch"] == rows[1]["n"]
