"""허용 판정 목록(accept): 정답은 '원인을 알아챘는가' 기준. 재현 조건(측정값)과는 독립.

멀어지기 단계: '신호 약함' 또는 '정상 + 신호 약함 경고(weak_signal)'면 정답.
그 밖(혼잡, 회선, 복합·불확실, 경고 없는 정상)은 오답.
"""
import json
import os
from collections import namedtuple

import pytest

from netdiag.analysis.analyzer import WindowResult
from netdiag.analysis.rules import Verdict
from netdiag.config import ROOT
from netdiag.storage.db import Storage, ms
from netdiag.tools.experiment import WindowVerdict, live_accuracy_rows, load_plan
from netdiag.tools.replay import accuracy, matches, outcome, print_accuracy, validate_accept

ACCEPT = ["신호 약함", "정상+weak_signal"]


def _wr(ts, verdict, raw_label=None, **detail):
    raw = Verdict(raw_label or verdict, None, [], detail)
    return WindowResult(ts, {}, {}, raw, verdict)


def test_matches_and_outcome():
    assert matches("정상+weak_signal", "정상", ("weak_signal",))
    assert not matches("정상+weak_signal", "정상", ())
    assert matches("정상", "정상", ("weak_signal",))                 # 플래그 없는 '정상'은 상세와 무관
    assert outcome(_wr(0, "정상", weak_signal=True)) == ("정상", ("weak_signal",))
    # 확정 판정이 아직 이전 판정이면(히스테리시스) 원판정 상세는 안 씀
    assert outcome(_wr(0, "정상", raw_label="신호 약함", weak_signal=True)) == ("정상", ())
    assert outcome(WindowVerdict(0, "정상", {"busy": True})) == ("정상", ("busy",))


def test_validate_accept():
    assert validate_accept("정상+weak_signal") == "정상+weak_signal"
    with pytest.raises(ValueError, match="판정은"):
        validate_accept("느림")
    with pytest.raises(ValueError, match="상세는"):
        validate_accept("정상+fast")


def test_accuracy_with_accept_list(capsys):
    results = ([_wr(t, "정상", weak_signal=True) for t in range(0, 40, 5)]     # 8 정답 (경고 있음)
               + [_wr(t, "신호 약함") for t in range(40, 60, 5)]              # 4 정답
               + [_wr(t, "정상") for t in range(60, 70, 5)]                   # 2 오답 (경고 없음)
               + [_wr(t, "Wi-Fi 혼잡·간섭") for t in range(70, 80, 5)])        # 2 오답
    [row] = accuracy(results, [(0, 100, "weak_signal", "신호 약함", "재현됨", "-", ACCEPT)])
    assert (row["windows"], row["correct"]) == (16, 12)
    assert row["wrong"] == {"정상": 2, "Wi-Fi 혼잡·간섭": 2}
    assert row["confusion"]["정상+weak_signal"] == 8
    # accept 가 없으면 예전처럼 expected 만 정답
    [old] = accuracy(results, [(0, 100, "weak_signal", "신호 약함")])
    assert old["correct"] == 4
    print_accuracy([row])
    out = capsys.readouterr().out
    assert "신호 약함|정상+weak_signal" in out and "{'정상': 2, 'Wi-Fi 혼잡·간섭': 2}" in out


def test_normal_step_counts_normal_with_flags_as_correct():
    results = [_wr(0, "정상", busy=True), _wr(5, "정상", weak_signal=True), _wr(10, "정상")]
    [row] = accuracy(results, [(0, 20, "normal", "정상")])
    assert row["correct"] == 3 and row["wrong"] == {}


def test_label_accept_is_stored_and_live_accuracy_uses_detail(tmp_path):
    st = Storage(":memory:")
    sid = st.create_session("diagnosis", {})
    t0 = 1_700_000_000.0
    for k, (verdict, raw, detail) in enumerate([
            ("정상", "정상", {"weak_signal": True, "rx_rate": 360}),     # 정답
            ("정상", "정상", {}),                                       # 오답: 경고 없음
            ("신호 약함", "신호 약함", {}),                              # 정답
            ("정상", "신호 약함", {"weak_signal": True})]):              # 오답: 원판정과 확정이 다르면 상세 무시
        st.insert_window_result(sid, _wr(t0 + 5 * k, verdict, raw_label=raw, **detail))
    lid = st.add_label(sid, t0, t0 + 30, "weak_signal", "신호 약함", accept=ACCEPT)
    assert st.get_label(lid)["accept"] == ACCEPT
    [row] = live_accuracy_rows(st, sid)
    assert (row["windows"], row["correct"], row["accept"]) == (4, 2, ACCEPT)

    st.update_label(lid, accept=[])                                 # 목록 지우기 -> expected 하나
    assert st.get_label(lid)["accept"] is None


def test_old_window_rows_without_detail_still_evaluate():
    st = Storage(":memory:")
    sid = st.create_session("diagnosis", {})
    st.conn.execute("""INSERT INTO window_results(session_id, ts, stats_json, status_json, raw_verdict, verdict)
                       VALUES (?,?,?,?,?,?)""", (sid, ms(10), "{}", "{}", "정상", "정상"))
    st.conn.commit()
    st.add_label(sid, 0, 20, "normal", "정상")
    assert live_accuracy_rows(st, sid)[0]["correct"] == 1


def test_migration_adds_accept_and_detail_columns(tmp_path):
    path = str(tmp_path / "old.db")
    st = Storage(path)
    st.conn.execute("ALTER TABLE ground_truth DROP COLUMN accept_json")
    st.conn.execute("ALTER TABLE window_results DROP COLUMN detail_json")
    st.conn.commit()
    st.conn.close()
    st = Storage(path)
    sid = st.create_session("diagnosis", {})
    st.insert_window_result(sid, _wr(1, "정상", weak_signal=True))
    assert st.get_window_verdicts(sid)[0][3] == {"weak_signal": True}


def _plan(tmp_path, steps):
    p = tmp_path / "p.json"
    p.write_text(json.dumps({"steps": steps}, ensure_ascii=False), encoding="utf-8")
    return str(p)


def test_plan_accept(tmp_path):
    _, _, [s] = load_plan(_plan(tmp_path, [{"scenario": "w", "expected": "신호 약함", "sec": 5, "accept": ACCEPT}]))
    assert s.accept == ACCEPT
    with pytest.raises(ValueError, match="1번째 단계: 허용 판정 '정상\\+x'"):
        load_plan(_plan(tmp_path, [{"scenario": "w", "expected": "정상", "sec": 5, "accept": ["정상+x"]}]))
    with pytest.raises(ValueError, match="판정 목록이어야"):
        load_plan(_plan(tmp_path, [{"scenario": "w", "expected": "정상", "sec": 5, "accept": "정상"}]))


def test_shipped_plans():
    _, _, home = load_plan(os.path.join(ROOT, "plans", "home_basic.json"))
    assert home[1].expected == "신호 약함" and home[1].accept == ACCEPT
    assert all(s.accept is None for i, s in enumerate(home) if i != 1)
    name, _, hot = load_plan(os.path.join(ROOT, "plans", "hotspot.json"))
    assert name == "hotspot"
    assert [(s.scenario, s.expected, s.sec) for s in hot] == [
        ("normal", "정상", 180), ("own_traffic", "내 트래픽 포화", 180), ("normal", "정상", 120)]


def test_runner_passes_accept_to_engine():
    from netdiag.engine import DIAGNOSIS
    from netdiag.tools.experiment import ExperimentRunner, Step
    calls = []
    Eng = namedtuple("Eng", "state label_start label_end set_sim_scenario")
    eng = Eng(DIAGNOSIS, lambda sc, ex, note=None, accept=None, repro_check=None: calls.append(accept), lambda: None, lambda n: None)
    t = [0.0]
    r = ExperimentRunner(eng, "t", [Step("w", "신호 약함", 2, "", ACCEPT)], ask=lambda p: "", say=lambda m: None,
                         clock=lambda: t[0], sleep=lambda d: t.__setitem__(0, t[0] + d))
    assert r.run() is True and calls == [ACCEPT]


# ---------------------------------------------------------------- 다른 기기 트래픽 (home_congestion)
def test_home_congestion_plan():
    name, _, steps = load_plan(os.path.join(ROOT, "plans", "home_congestion.json"))
    assert name == "home_congestion"
    assert [(s.scenario, s.sec) for s in steps] == [
        ("normal", 180), ("other_download", 180), ("normal", 120), ("other_upload", 180), ("normal", 120)]
    for s in (steps[1], steps[3]):
        assert s.accept == ["Wi-Fi 혼잡·간섭", "정상", "회선(통신사) 문제"] and s.repro == "other_traffic"
        assert "같은 Wi-Fi 에 연결했는지 확인하세요" in s.instruction
    assert all(s.repro is None for s in (steps[0], steps[2], steps[4]))


def test_plan_repro_validation(tmp_path):
    with pytest.raises(ValueError, match="재현 확인 종류"):
        load_plan(_plan(tmp_path, [{"scenario": "x", "expected": "정상", "sec": 5, "repro": "phone"}]))


def test_other_traffic_reproduction():
    from netdiag.analysis import reproduction as rp
    from netdiag.config import load_config
    cfg = load_config()
    assert rp.check("Wi-Fi 혼잡·간섭", {"bg_mbps": 0.4}, None, cfg, kind="other_traffic")[0] == rp.REPRODUCED
    status, note = rp.check("Wi-Fi 혼잡·간섭", {"bg_mbps": 12.0}, None, cfg, kind="other_traffic")
    assert status == rp.NOT_REPRODUCED and "노트북에서도" in note
    assert rp.check("Wi-Fi 혼잡·간섭", {}, None, cfg, kind="other_traffic")[0] == rp.NO_DATA
    assert rp.check("Wi-Fi 혼잡·간섭", {"bg_mbps": 0.4}, None, cfg)[0] == rp.NOT_CHECKED   # 종류 없으면 기대 판정으로
    assert rp.kind_for("신호 약함") == "weak_signal" and rp.kind_for("정상") == "none"


def test_repro_check_is_stored_and_used_by_check_step():
    from netdiag.analysis.reproduction import REPRODUCED
    from netdiag.config import load_config
    from netdiag.models import TrafficSample
    from netdiag.tools.experiment import check_step
    cfg = load_config()
    st = Storage(":memory:")
    sid = st.create_session("diagnosis", cfg)
    t0 = 1_700_000_000.0
    st.insert_items(sid, [TrafficSample(t0 + k, 200.0, 50.0) for k in range(181)])   # 노트북은 0.25Mbps
    lid = st.add_label(sid, t0, t0 + 180, "other_download", "Wi-Fi 혼잡·간섭",
                       accept=["Wi-Fi 혼잡·간섭", "정상"], repro_check="other_traffic")
    assert st.get_label(lid)["repro_check"] == "other_traffic"
    status, note = check_step(st, sid, lid, cfg)
    assert status == REPRODUCED and "0.2Mbps" in note


def test_engine_label_keeps_repro_check():
    from netdiag.config import load_config
    from netdiag.engine import Engine
    st = Storage(":memory:")
    eng = Engine(st, load_config(), probe_factory=None)
    sid = st.create_session("diagnosis", {})
    eng._ctx = {"session_id": sid}
    eng.label_start("other_upload", "Wi-Fi 혼잡·간섭", note="t 4/5", accept=["Wi-Fi 혼잡·간섭", "정상"],
                    repro_check="other_traffic")
    lid = eng.label_end()
    lab = st.get_label(lid)
    assert (lab["repro_check"], lab["accept"], lab["note"]) == ("other_traffic", ["Wi-Fi 혼잡·간섭", "정상"], "t 4/5")
