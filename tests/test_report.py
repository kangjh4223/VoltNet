"""2차 실험 표시(--phase), 동결 확인, 보고서 표 (1차/2차 나누기)."""
import subprocess
import time

import pytest

from netdiag import cli
from netdiag.baseline.service import compute_baseline
from netdiag.config import load_config
from netdiag.probes.sim import generate
from netdiag.storage.db import Storage
from netdiag.tools.experiment import FROZEN_PATHS, freeze_status, phase_note, session_phase
from netdiag.tools.replay import replay
from netdiag.tools.report import collect, summarize, to_markdown, write_report

CFG = load_config()


# ---------------------------------------------------------------- 1차/2차 표시
def test_phase_note_and_session_phase():
    assert phase_note(2, "config-v1", "96d1bfc") == "2차(config-v1) @ 96d1bfc"
    assert phase_note(1) == "1차(조정용)"
    assert session_phase("실험: home_basic / 2차(config-v1) @ 96d1bfc") == 2
    assert session_phase("실험: home_basic / 실험 1차(조정용)") == 1
    assert session_phase(None) == 1


def _fake_git(head_rc=0, tag_rc=0, changed=""):
    def run(cmd, **kw):
        args = cmd[3:]
        if args[:2] == ["rev-parse", "--short"]:
            return subprocess.CompletedProcess(cmd, head_rc, "96d1bfc\n", "")
        if args[:2] == ["rev-parse", "--verify"]:
            return subprocess.CompletedProcess(cmd, tag_rc, "", "")
        assert args[0] == "diff" and args[2] == "config-v1" and tuple(args[4:]) == FROZEN_PATHS
        return subprocess.CompletedProcess(cmd, 0, changed, "")
    return run


def test_freeze_status():
    assert freeze_status(run=_fake_git()) == (True, "96d1bfc", "동결 대상 파일이 config-v1 와 같아요.")
    same, commit, msg = freeze_status(run=_fake_git(changed="config/thresholds.json\n"))
    assert same is False and "config/thresholds.json" in msg
    assert freeze_status(run=_fake_git(tag_rc=1))[0] is None
    assert freeze_status(run=_fake_git(head_rc=128))[0] is None

    def boom(*a, **k):
        raise FileNotFoundError("git")
    assert freeze_status(run=boom)[0] is None


def test_phase2_refuses_when_frozen_files_changed(monkeypatch, tmp_path, capsys):
    import netdiag.tools.experiment as ex
    monkeypatch.setattr(ex, "freeze_status", lambda tag: (False, "abc1234", "바뀌었어요: netdiag/analysis/rules.py"))
    monkeypatch.setattr("builtins.input", lambda p: "n")
    plan = tmp_path / "p.json"
    plan.write_text('{"steps": [{"scenario": "n", "expected": "정상", "sec": 1}]}', encoding="utf-8")
    with pytest.raises(SystemExit, match="시작하지 않았어요"):
        cli.main(["--db", str(tmp_path / "t.db"), "experiment", "--plan", str(plan), "--sim", "--phase", "2"])
    assert "동결된 버전으로만" in capsys.readouterr().out


# ---------------------------------------------------------------- 보고서
def _session(st, note, plan, seed, live=True):
    """sim 측정값으로 진단 세션 하나 (라벨 + 실시간 판정 기록)."""
    t0 = time.time() - 5000 - seed * 1000
    base_items, _ = generate([("normal", 600)], t0 - 1200, seed=seed)
    bsid = st.create_session("baseline", CFG, place="집")
    st.insert_items(bsid, base_items)
    b = compute_baseline(base_items, CFG)
    st.finish_session(bsid, "completed", availability=b.availability)
    bid = st.save_baseline(f"집-{seed}", "집", "오후", "주말", "SIM_WiFi", bsid, b.stats, b.availability)
    sid = st.create_session("diagnosis", CFG, baseline_id=bid)
    items, labels = generate(plan, t0, seed=seed + 100)
    st.insert_items(sid, items)
    if live:
        for r in replay(items, CFG, b.stats, b.availability):
            st.insert_window_result(sid, r)
    for s, e, sc, ex in labels:
        st.add_label(sid, s, e, sc, ex)
    st.append_session_note(sid, note)
    return sid


@pytest.fixture
def two_phase_db(tmp_path):
    st = Storage(str(tmp_path / "t.db"))
    s1 = _session(st, "실험: a / 1차(조정용)", [("normal", 180), ("congestion", 180)], seed=1)
    s2 = _session(st, "실험: a / 2차(config-v1) @ 96d1bfc", [("normal", 180), ("weak_signal", 180)], seed=2)
    return st, s1, s2


def test_report_splits_phases(two_phase_db):
    st, s1, s2 = two_phase_db
    rows = collect(st, CFG, settle_sec=75)
    assert {(r["session"], r["phase"]) for r in rows} == {(s1, 1), (s2, 2)}
    summary = summarize(rows)
    assert set(summary) == {1, 2} and summary[2]["sessions"] == [s2]
    for d in summary.values():
        c, w = d["total"]["personal"]
        assert w > 0 and c == d["total"]["live"][0]            # 같은 코드로 기록했으니 실시간 = 재생
        assert d["fp"]["personal"][1] > 0                       # 정상 구간 윈도우가 있음
    md = to_markdown(summary, 75)
    assert "## 1차 (조정용)" in md and "## 2차 (동결 버전)" in md and "혼동 행렬" in md
    assert md.index("## 1차") < md.index("## 2차")


def test_report_files_and_cli(two_phase_db, tmp_path, capsys):
    st, s1, s2 = two_phase_db
    out = tmp_path / "rep"
    summary, files = write_report(st, CFG, str(out), 75)
    assert sorted(p.name for p in out.iterdir()) == ["confusion.csv", "report.md", "steps.csv", "summary.csv"]
    head = (out / "steps.csv").read_text(encoding="utf-8-sig").splitlines()[0]
    assert head.startswith("phase,session,plan,scenario,accept,repro,live_correct")
    db = st.conn.execute("PRAGMA database_list").fetchone()[2]
    cli.main(["--db", db, "report", "--out", str(tmp_path / "rep2"), "--session", str(s2)])
    text = capsys.readouterr().out
    assert "2차 (동결 버전)" in text and "1차" not in text.split("저장:")[0]


def test_report_says_which_result_to_use(two_phase_db):
    st, _, _ = two_phase_db
    md = to_markdown(summarize(collect(st, CFG, 75)), 75)
    assert "1차는 규칙 변경 전 실시간 판정이 섞여 있어 **재생 결과**를 기준으로" in md
    assert "2차는 동결 버전(config-v1)으로 돌렸으므로 **실시간 결과**로 본다" in md
