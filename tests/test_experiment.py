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
    ([], r"단계\(steps\)가 없어요"),
])
def test_plan_errors(tmp_path, steps, msg):
    with pytest.raises(ValueError, match=msg):
        load_plan(_plan(tmp_path, {"steps": steps}))


def test_bad_plan_exits_with_message(tmp_path):
    with pytest.raises(SystemExit, match="계획 파일을 읽을 수 없어요"):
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

    def label_start(self, scenario, expected, note=None):
        self.calls.append(("start", scenario, expected, note, self.clock.t))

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
        st.conn.execute("INSERT INTO window_results VALUES (?,?,?,?,?,?,?)",
                        (sid, ms(t0 + k), "{}", "{}", verdict, verdict, None))
    st.conn.execute("INSERT INTO window_results VALUES (?,?,?,?,?,?,?)",      # 판정 중은 평가 안 함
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
