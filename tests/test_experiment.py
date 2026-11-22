"""실험 모드: plan 읽기, 단계 진행(가짜 시계), 라벨 기록, 단계 시작 후 제외(settle) 정확도."""
import json
import os

import pytest

from netdiag import cli
from netdiag.config import ROOT, load_config
from netdiag.engine import DIAGNOSIS, IDLE
from netdiag.storage.db import Storage, ms
from netdiag.tools.experiment import (ExperimentRunner, Step, auto_settle, banner, fmt_duration,
                                      live_accuracy_rows, load_plan)

HOME_PLAN = os.path.join(ROOT, "plans", "home_basic.json")


# ---------------------------------------------------------------- plan

def test_home_basic_plan():
    name, desc, steps = load_plan(HOME_PLAN)
    assert name == "home_basic" and desc
    assert [(s.scenario, s.expected, s.sec) for s in steps] == [
        ("normal", "정상", 180), ("weak_signal", "신호 약함", 180), ("normal", "정상", 120),
        ("own_traffic", "내 트래픽 포화", 180), ("normal", "정상", 120)]
    assert all(s.instruction for s in steps)


def _plan(tmp_path, data):
    p = tmp_path / "p.json"
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return str(p)


def test_plan_list_form_and_name_from_file(tmp_path):
    name, _, steps = load_plan(_plan(tmp_path, [{"scenario": "a", "expected": "정상", "sec": 5}]))
    assert name == "p" and steps == [Step("a", "정상", 5.0, "")]


@pytest.mark.parametrize("steps, msg", [
    ([{"scenario": "a", "expected": "느림", "sec": 5}], "기대 판정 '느림'"),
    ([{"scenario": "a", "expected": "정상"}], "sec 가 모두"),
    ([{"scenario": "a", "expected": "정상", "sec": 0}], "0보다 커야"),
    ([], r"단계\(steps\)가 없습니다"),
])
def test_plan_errors(tmp_path, steps, msg):
    with pytest.raises(ValueError, match=msg):
        load_plan(_plan(tmp_path, {"steps": steps}))


def test_bad_plan_exits_with_message(tmp_path):
    with pytest.raises(SystemExit, match="계획 파일을 읽을 수 없습니다"):
        cli.main(["--db", str(tmp_path / "t.db"), "experiment", "--plan", str(tmp_path / "없음.json")])


def test_helpers():
    assert auto_settle(load_config()) == 75
    assert [fmt_duration(x) for x in (180, 150, 40)] == ["3분", "2분 30초", "40초"]
    b = banner(2, 5, Step("weak_signal", "신호 약함", 180, "멀리 가세요.\n3분 머무세요."))
    assert "2/5단계" in b and "3분" in b and "신호 약함" in b and "    3분 머무세요." in b


# ---------------------------------------------------------------- 진행

class FakeEngine:
    def __init__(self, stop_after_sec=None, clock=None):
        self.state, self.calls = DIAGNOSIS, []
        self.stop_after_sec, self.clock = stop_after_sec, clock

    def label_start(self, scenario, expected, note=None, accept=None, repro_check=None):
        self.calls.append(("start", scenario, expected, note, self.clock.t) + ((accept,) if accept else ())
                          + ((repro_check,) if repro_check else ()))

    def label_end(self):
        self.calls.append(("end", self.clock.t))

    def set_sim_scenario(self, name):
        if name == "없는상황":
            raise ValueError("알 수 없는 시나리오")
        self.calls.append(("sim", name))


class FakeClock:
    def __init__(self):
        self.t = 0.0
        self.engine = None

    def __call__(self):
        return self.t

    def sleep(self, d):
        self.t += d
        e = self.engine
        if e and e.stop_after_sec is not None and self.t >= e.stop_after_sec:
            e.state = IDLE


def _runner(steps, answers, sim=False, stop_after_sec=None):
    clock = FakeClock()
    eng = FakeEngine(stop_after_sec, clock)
    clock.engine = eng
    said, asked = [], iter(answers)

    def ask(_prompt):
        try:
            return next(asked)
        except StopIteration:
            raise EOFError

    r = ExperimentRunner(eng, "t", steps, sim=sim, ask=ask, say=said.append, clock=clock, sleep=clock.sleep,
                         status=lambda: "판정 정상")
    return r, eng, said


STEPS = [Step("normal", "정상", 30), Step("weak_signal", "신호 약함", 40)]


def test_runner_records_each_step_label():
    r, eng, said = _runner(STEPS, ["", ""], sim=True)
    assert r.run() is True and r.completed == 2
    assert eng.calls == [
        ("sim", "normal"), ("start", "normal", "정상", "t 1/2", 0.0), ("end", 30.0),
        ("sim", "weak_signal"), ("start", "weak_signal", "신호 약함", "t 2/2", 30.0), ("end", 70.0)]
    text = "\n".join(said)
    assert "1/2단계" in text and "0:15 남음 · 판정 정상" in text and "✔ 2/2단계 끝" in text


def test_runner_quit_before_step_records_nothing_more():
    r, eng, _ = _runner(STEPS, ["", "q"])
    assert r.run() is False and r.completed == 1
    assert [c[0] for c in eng.calls] == ["start", "end"]          # 2단계 라벨은 시작 안 함


def test_runner_eof_is_quit():
    r, eng, _ = _runner(STEPS, [])
    assert r.run() is False and eng.calls == []


def test_runner_closes_label_when_engine_stops():
    r, eng, said = _runner(STEPS, ["", ""], stop_after_sec=45)    # 2단계 도중 진단이 멈춤
    assert r.run() is False and r.completed == 1
    assert eng.calls[-1] == ("end", 45.0)                          # 진행한 부분은 기록
    assert any("진단이 멈춰서" in s for s in said)


def test_runner_closes_label_on_ctrl_c():
    r, eng, _ = _runner(STEPS, ["", ""])

    def boom(_d):
        raise KeyboardInterrupt

    r.sleep = boom
    with pytest.raises(KeyboardInterrupt):
        r.run()
    assert eng.calls[-1][0] == "end"


def test_runner_sim_unknown_scenario_still_runs():
    r, eng, said = _runner([Step("없는상황", "정상", 5)], [""], sim=True)
    assert r.run() is True and any("알 수 없는" in s for s in said)


# ---------------------------------------------------------------- 평가

def test_live_accuracy_with_settle():
    st = Storage(":memory:")
    sid = st.create_session("diagnosis", {})
    t0 = 1_700_000_000.0
    # 0~200초 '신호 약함' 단계: 처음 75초는 아직 '정상'(윈도우가 이전 상황), 그 뒤로 '신호 약함'
    for k in range(0, 201, 5):
        verdict = "정상" if k < 75 else "신호 약함"
        st.conn.execute("INSERT INTO window_results(session_id, ts, stats_json, status_json, raw_verdict, verdict, confidence) VALUES (?,?,?,?,?,?,?)",
                        (sid, ms(t0 + k), "{}", "{}", verdict, verdict, None))
    st.conn.execute("INSERT INTO window_results(session_id, ts, stats_json, status_json, raw_verdict, verdict, confidence) VALUES (?,?,?,?,?,?,?)",      # 판정 중은 평가 안 함
                    (sid, ms(t0 - 5), "{}", "{}", "판정 중", "판정 중", None))
    st.conn.commit()
    st.add_label(sid, t0, t0 + 200, "weak_signal", "신호 약함", note="t 1/1")

    all_rows = live_accuracy_rows(st, sid, 0)[0]
    assert all_rows["windows"] == 41 and all_rows["correct"] == 26
    settled = live_accuracy_rows(st, sid, 75)[0]
    assert settled["windows"] == 26 and settled["correct"] == 26 and settled["accuracy"] == 1.0
    assert st.get_labels(sid)[0]["note"] == "t 1/1"


def test_evaluate_and_replay_accept_settle(tmp_path, capsys):
    db = str(tmp_path / "t.db")
    st = Storage(db)
    sid = st.create_session("diagnosis", {})
    st.add_label(sid, 0, 100, "normal", "정상")
    cli.main(["--db", db, "evaluate", "--session", str(sid), "--settle"])
    assert "75초 제외" in capsys.readouterr().out
    cli.main(["--db", db, "replay", "--session", str(sid), "--settle", "30"])
    assert "30초 제외" in capsys.readouterr().out


# ---------------------------------------------------------------- 상황 재현 확인

def _windows(st, sid, t0, sec, stats_fn, verdict="정상"):
    for k in range(0, int(sec) + 1, 5):
        st.conn.execute("INSERT OR REPLACE INTO window_results(session_id, ts, stats_json, status_json, raw_verdict, verdict, confidence) VALUES (?,?,?,?,?,?,?)",
                        (sid, ms(t0 + k), json.dumps(stats_fn(k)), "{}", verdict, verdict, None))
    st.conn.commit()


def _slow(st, sid, t0, sec, pct_fn, rssi=-39.0):
    from netdiag.models import SlowSample
    st.insert_items(sid, [SlowSample(ts=t0 + k, connected=True, rssi_dbm=rssi, signal_pct=pct_fn(k),
                                     rssi_source="netsh_rssi", rx_rate_mbps=1201.0) for k in range(0, int(sec) + 1, 5)])


def test_check_step_uses_measurements_inside_step_only():
    """재현 확인은 단계 안의 원래 측정값으로 윈도우를 다시 계산한다 (저장된 판정·윈도우 행은 안 읽음).
    netsh Rssi 는 -39 에 멈춰 있어도 신호 % 로 판단한다 (rssi_source=signal_pct)."""
    from netdiag.analysis.reproduction import NOT_REPRODUCED, REPRODUCED
    from netdiag.tools.experiment import check_step
    cfg = load_config()
    st = Storage(":memory:")
    sid = st.create_session("diagnosis", cfg)
    t0 = 1_700_000_000.0
    _slow(st, sid, t0 - 300, 290, lambda k: 95)                  # 이전 단계: 가까이 (95% = -52.5)
    _slow(st, sid, t0, 180, lambda k: 95 if k < 20 else 60)     # 멀어지기: 처음 20초만 가까이, 그 뒤 60% = -70
    lid = st.add_label(sid, t0, t0 + 180, "weak_signal", "신호 약함")
    status, note = check_step(st, sid, lid, cfg)
    assert status == REPRODUCED and "-70dBm" in note
    assert st.get_label(lid)["repro"] == REPRODUCED

    _slow(st, sid, t0 + 300, 180, lambda k: 80)                 # 80% = -60: 덜 멀어짐
    lid2 = st.add_label(sid, t0 + 300, t0 + 480, "weak_signal", "신호 약함")
    assert check_step(st, sid, lid2, cfg)[0] == NOT_REPRODUCED

    cfg_netsh = {**cfg, "rssi_source": "netsh_rssi"}            # 예전 방식이면 멈춘 -39 때문에 재현 실패
    assert check_step(st, sid, lid, cfg_netsh)[0] == NOT_REPRODUCED


def test_failed_reproduction_excluded_from_total(capsys):
    from netdiag.analysis.reproduction import NOT_CHECKED, NOT_REPRODUCED
    from netdiag.tools.replay import print_accuracy, summarize_accuracy
    st = Storage(":memory:")
    sid = st.create_session("diagnosis", {})
    t0 = 1_700_000_000.0
    _windows(st, sid, t0, 100, lambda k: {}, verdict="정상")            # 정상 구간: 다 맞음
    _windows(st, sid, t0 + 200, 100, lambda k: {}, verdict="정상")      # 멀어지기: 신호가 안 떨어져 '정상'
    a = st.add_label(sid, t0, t0 + 100, "normal", "정상")
    b = st.add_label(sid, t0 + 200, t0 + 300, "weak_signal", "신호 약함")
    st.set_label_repro(a, NOT_CHECKED, "-")
    st.set_label_repro(b, NOT_REPRODUCED, "신호 중앙값 -58dBm")
    rows = live_accuracy_rows(st, sid, 0)
    assert rows[1]["repro"] == NOT_REPRODUCED and rows[1]["accuracy"] == 0
    assert summarize_accuracy(rows) == (21, 21, 1)                        # 실패 구간은 전체에서 빠짐
    print_accuracy(rows, "t")
    out = capsys.readouterr().out
    assert "✘ 실패" in out and "100%   (재현 실패 구간 제외)" in out and "재현 실패 1구간" in out
    assert "신호 중앙값 -58dBm" in out


def test_runner_calls_step_end_with_label_id():
    r, eng, said = _runner(STEPS, ["", ""])
    ids = iter([11, 12])
    eng.label_end = lambda: (eng.calls.append(("end", eng.clock.t)), next(ids))[1]
    seen = []
    r.on_step_end = lambda lid, i, step: (seen.append((lid, i, step.expected)), f"재현 확인 {lid}")[1]
    assert r.run() is True
    assert seen == [(11, 1, "정상"), (12, 2, "신호 약함")] and "재현 확인 12" in said


def test_runner_checks_partial_step_on_stop():
    r, eng, said = _runner(STEPS, ["", ""], stop_after_sec=45)
    eng.label_end = lambda: 7
    seen = []
    r.on_step_end = lambda lid, i, step: seen.append((lid, i)) or None
    assert r.run() is False and seen == [(7, 1), (7, 2)]


def test_migration_adds_repro_columns(tmp_path):
    path = str(tmp_path / "old.db")
    st = Storage(path)
    for col in ("repro", "repro_note"):
        st.conn.execute(f"ALTER TABLE ground_truth DROP COLUMN {col}")
    st.conn.commit()
    st.conn.close()
    st = Storage(path)
    sid = st.create_session("diagnosis", {})
    lid = st.add_label(sid, 0, 10, "a", "정상")
    st.set_label_repro(lid, "재현됨", "근거")
    assert st.get_label(lid)["repro"] == "재현됨"


def test_own_download_repro_and_plan():
    """config-v4 '내 다운로드' 단계: 재현 = 노트북 트래픽 3Mbps 이상만 (성능 지표는 안 봄, 순환 평가 방지)."""
    from netdiag.analysis import reproduction as rp
    from netdiag.config import load_config
    cfg = load_config()
    assert rp.check("내 트래픽 포화", {"bg_mbps": 86.0, "gw_rtt_p90": 6.0}, None, cfg, kind="own_download")[0] == rp.REPRODUCED
    st, why = rp.check("내 트래픽 포화", {"bg_mbps": 1.0}, None, cfg, kind="own_download")
    assert st == rp.NOT_REPRODUCED and "다운로드" in why
    assert rp.check("내 트래픽 포화", {}, None, cfg, kind="own_download")[0] == rp.NO_DATA
    name, _, steps = load_plan(os.path.join(ROOT, "plans", "own_download.json"))
    dl = steps[1]
    assert name == "own_download" and dl.repro == "own_download" and dl.accept == ["내 트래픽 포화", "정상+busy"]
    assert [s.expected for s in steps] == ["정상", "내 트래픽 포화", "정상"]
