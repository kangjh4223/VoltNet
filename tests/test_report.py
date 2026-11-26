"""동결 실험 표시(--phase 2·3), 동결 확인, 보고서 표 (1차/2차/3차 나누기)."""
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


def _fake_git(head_rc=0, tag_rc=0, changed="", tag="config-v1"):
    def run(cmd, **kw):
        args = cmd[3:]
        if args[:2] == ["rev-parse", "--short"]:
            return subprocess.CompletedProcess(cmd, head_rc, "96d1bfc\n", "")
        if args[:2] == ["rev-parse", "--verify"]:
            return subprocess.CompletedProcess(cmd, tag_rc, "", "")
        assert args[0] == "diff" and args[2] == tag and tuple(args[4:]) == FROZEN_PATHS
        return subprocess.CompletedProcess(cmd, 0, changed, "")
    return run


def test_freeze_status():
    assert freeze_status("config-v1", run=_fake_git()) == (True, "96d1bfc", "동결 대상 파일이 config-v1 와 같습니다.")
    assert freeze_status(run=_fake_git(tag="config-v5"))[0] is True              # 기본 = 지금 차수의 태그 (config-v5, 11-26)
    same, commit, msg = freeze_status("config-v1", run=_fake_git(changed="config/thresholds.json\n"))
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
    with pytest.raises(SystemExit, match="시작하지 않았습니다"):
        cli.main(["--db", str(tmp_path / "t.db"), "experiment", "--plan", str(plan), "--sim", "--phase", "2",
                  "--baseline", "집"])
    assert "동결된 버전(config-v1)으로만" in capsys.readouterr().out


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
    assert "## 1차 (조정용)" in md and "## 2차 (동결 config-v1)" in md and "혼동 행렬" in md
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
    assert "2차 (동결 config-v1)" in text and "1차" not in text.split("저장:")[0]


def test_report_says_which_result_to_use(two_phase_db):
    st, _, _ = two_phase_db
    md = to_markdown(summarize(collect(st, CFG, 75)), 75)
    assert "1차는 규칙 변경 전 실시간 판정이 섞여 있어 **재생 결과**를 기준으로" in md
    assert "2차(config-v1)·3차(config-v2)는 동결 버전으로 돌렸으므로 **실시간 결과**로 본다" in md


# ---------------------------------------------------------------- 실험 조건 (다른 Wi-Fi 기준, 초기화 표시)
def test_phase2_session_on_other_wifi_is_excluded_and_resets_flagged(two_phase_db, tmp_path):
    st, s1, s2 = two_phase_db
    s3 = _session(st, "실험: a / 2차(config-v1) @ 96d1bfc", [("normal", 180)], seed=3)
    st._q("UPDATE sessions SET ssid='SIM_WiFi' WHERE id IN (?, ?)", (s1, s2))
    st._q("UPDATE sessions SET ssid='Other_5G' WHERE id=?", (s3,))       # 기준은 SIM_WiFi 에서 잼
    st._q("UPDATE sessions SET ssid='Other_5G' WHERE id=?", (s1,))       # 1차는 제외 대상 아님
    st.insert_event(s2, time.time(), "clock_jump")
    st.insert_event(s2, time.time(), "network_change", note="a -> b")
    summary = summarize(collect(st, CFG, settle_sec=75))
    d2 = summary[2]
    assert d2["sessions"] == [s2] and list(d2["excluded"]) == [s3]
    assert "다른 Wi-Fi 기준 사용 = 실험 조건 위반" in d2["excluded"][s3]
    assert d2["flags"] == {s2: ["시계 점프(절전 복귀 등) 1번", "Wi-Fi 바뀜 1번"]}
    assert s1 in summary[1]["sessions"] and not summary[1]["excluded"]
    md = to_markdown(summary, 75)
    assert f"- 세션 {s3}: 다른 Wi-Fi 기준 사용" in md and "Other_5G" not in md and "SIM_WiFi" not in md
    assert f"- 세션 {s2}: 시계 점프(절전 복귀 등) 1번, Wi-Fi 바뀜 1번" in md
    _, files = write_report(st, CFG, str(tmp_path / "r"), 75)
    steps = (tmp_path / "r" / "steps.csv").read_text(encoding="utf-8-sig")
    assert steps.splitlines()[0].endswith(",excluded,flags") and "실험 조건 위반" in steps


def test_phase2_condition():
    from netdiag.tools.experiment import phase2_condition
    b = {"name": "집-오후-주말", "ssid": "Home"}
    assert phase2_condition(b, "Home") is None
    assert "다른 Wi-Fi(Home)" in phase2_condition(b, "Phone")
    assert "기준이 없습니다" in phase2_condition(None, "Phone")
    assert "연결되어 있지 않아요" in phase2_condition(b, None)
    assert phase2_condition({"name": "x", "ssid": None}, "Home") is None   # 기준의 Wi-Fi 를 모르면 막지 않음


def test_phase2_requires_baseline_name_and_same_wifi(monkeypatch, tmp_path):
    import netdiag.tools.experiment as ex
    monkeypatch.setattr(ex, "freeze_status", lambda tag: (True, "abc1234", "같아요"))
    plan = tmp_path / "p.json"
    plan.write_text('{"steps": [{"scenario": "n", "expected": "정상", "sec": 1}]}', encoding="utf-8")
    db = str(tmp_path / "t.db")
    run = ["--db", db, "experiment", "--plan", str(plan), "--sim", "--phase", "2"]
    with pytest.raises(SystemExit, match="비교 기준을 직접 정해야 합니다: --baseline"):
        cli.main(run)                                                   # 2차는 자동 선택 안 함
    with pytest.raises(SystemExit, match="‘없는기준’ 이라는 기준이 없습니다"):
        cli.main(run + ["--baseline", "없는기준"])
    st = Storage(db)
    st.save_baseline("핫스팟-오후-주말", "핫스팟", "오후", "주말", "iPhone", None, {}, {"gw": True, "ext": True})
    with pytest.raises(SystemExit, match=r"다른 Wi-Fi\(iPhone\)"):
        cli.main(run + ["--baseline", "핫스팟-오후-주말"])
    assert st.list_sessions("diagnosis") == []                           # 세션을 만들지 않음


# ---------------------------------------------------------------- 개인 기준 vs 고정 기준 요약 (맨 위)
def _row(phase, sid, sc, pc, fc, w=9, repro=None, fixed_conf=None, gap=()):
    return {"phase": phase, "session": sid, "plan": "hotspot", "scenario": sc, "expected": "정상", "accept": ["정상"],
            "repro": repro, "repro_note": "", "personal_confusion": {"정상": pc}, "fixed_confusion": fixed_conf or {},
            "live_w": w, "live_c": pc, "personal_w": w, "personal_c": pc, "fixed_w": w, "fixed_c": fc,
            "excluded": None, "flags": [], "baseline_gap": list(gap)}


def test_personal_vs_fixed_summary_at_top():
    from netdiag.analysis.reproduction import NOT_REPRODUCED
    from netdiag.tools.report import personal_vs_fixed
    gap = [("외부 RTT(p90)", 136.8, 205.2, 70, 105.0, "ms")]
    rows = [_row(2, 19, "normal", 9, 0, fixed_conf={"회선(통신사) 문제": 9}, gap=gap),
            _row(2, 16, "normal", 9, 9),                                         # 같으면 안 나옴
            _row(2, 16, "upload", 5, 0, repro=NOT_REPRODUCED)]                   # 재현 실패는 안 나옴
    summary = summarize(rows)
    diffs = personal_vs_fixed(summary)
    assert [(r["session"], r["scenario"]) for r in diffs] == [(19, "normal")]
    md = to_markdown(summary, 75)
    top = md.index("## 개인 기준 vs 고정 기준: 결과가 갈린 곳")
    assert top < md.index("## 2차 (동결 config-v1)")
    assert "| 2차 | 19 | hotspot | normal | 정상 | 100% (9/9) | 0% (0/9) | 회선(통신사) 문제 9 |" in md
    assert "- 세션 19: 외부 RTT(p90) 평소 136.8ms(나쁨 경계 205.2ms) ↔ 일반 70ms(경계 105.0ms)" in md
    assert "두 방식의 재생 결과가 다른 단계가 없습니다." in to_markdown(summarize([_row(2, 16, "normal", 9, 9)]), 75)


def test_baseline_gaps_uses_ratio_metrics_and_status_formula(two_phase_db):
    from netdiag.tools.report import baseline_gaps
    st, s1, _ = two_phase_db
    s = st.get_session(s1)
    bid = s["baseline_id"]
    st._q("UPDATE baseline_stats SET p90=8 WHERE baseline_id=? AND metric='gw_rtt_p90'", (bid,))
    st._q("UPDATE baseline_stats SET p90=1.7 WHERE baseline_id=? AND metric='gw_loss_pct'", (bid,))
    gaps = {g[0]: g for g in baseline_gaps(st, s, CFG)}
    assert gaps["공유기 RTT(p90)"] == ("공유기 RTT(p90)", 8.0, 18.0, 15, 30.0, "ms")   # max(8x2, 8+10) ↔ max(15x2, 15+10)
    assert "공유기 손실률" not in gaps                                                  # 차이 방식 지표는 안 봄
    assert baseline_gaps(st, {**s, "baseline_id": None}, CFG) == []


# ---------------------------------------------------------------- 동결 버전 여러 개 (2차 = config-v1, 3차 = config-v2)
def test_phase_tags_v2():
    from netdiag.tools.experiment import FREEZE_TAGS
    assert FREEZE_TAGS == {2: "config-v1", 3: "config-v2", 4: "config-v5"}   # 11-26: 4차 = v5 (v4 는 중간 버전)
    assert phase_note(2) == "2차(config-v1)" and phase_note(3, commit="abc") == "3차(config-v2) @ abc"
    assert session_phase("실험: home_congestion / 3차(config-v2) @ abc") == 3
    assert session_phase("실험: a / 실험 1차(조정용): 메모에 2차 라는 말") == 1      # '2차(' 표시만 셈


def test_report_replays_frozen_session_with_its_own_config(tmp_path):
    """기준값을 새 버전으로 고쳐도 이전 차수 세션의 재생은 그 세션이 실제로 쓴 설정으로 (결과가 안 바뀜)."""
    import copy
    import json
    from netdiag.tools.report import replay_config
    st = Storage(str(tmp_path / "t.db"))
    s1 = _session(st, "실험: a / 1차(조정용)", [("normal", 180)], seed=1)
    s2 = _session(st, "실험: a / 2차(config-v1) @ 96d1bfc", [("normal", 180), ("congestion", 180)], seed=2)
    s3 = _session(st, "실험: a / 3차(config-v2) @ abc", [("normal", 180)], seed=3)
    newer = copy.deepcopy(CFG)                                    # '새 버전': 혼잡을 못 잡을 만큼 느슨하게
    for m in ("gw_rtt_p90", "gw_loss_pct", "gw_jitter"):
        newer["metrics"][m]["bad"]["abs"] = 1e6
        newer["metrics"][m]["very_bad"]["abs"] = 1e6
    get = {s["id"]: s for s in st.list_sessions("diagnosis")}
    assert replay_config(get[s1], newer) is newer                                   # 1차는 지금 설정
    assert json.dumps(replay_config(get[s2], newer), sort_keys=True) == json.dumps(CFG, sort_keys=True)
    rows = collect(st, newer, settle_sec=75)
    assert {(r["session"], r["phase"]) for r in rows} == {(s1, 1), (s2, 2), (s2, 2), (s3, 3)}
    summary = summarize(rows)
    assert set(summary) == {1, 2, 3}
    cong = [r for r in rows if r["session"] == s2 and r["scenario"] == "congestion"][0]
    assert cong["personal_c"] == cong["personal_w"] > 0          # 세션이 쓴 설정(CFG)으로 재생 → 혼잡을 잡음
    md = to_markdown(summary, 75)
    assert "## 2차 (동결 config-v1)" in md and "## 3차 (동결 config-v2)" in md


def test_report_replays_v1_v3_sessions_with_rtt_own_traffic_rule():
    """v4 의 '내 트래픽 포화' 규칙(any)은 지금 설정에만 있다. 예전 동결 세션 설정에는 칸이 없으니 재생은 rtt 로."""
    import json
    from netdiag.config import load_config
    from netdiag.tools.report import replay_config
    cfg = load_config()
    old = json.loads(json.dumps(cfg))
    del old["rules"]["own_traffic_symptoms"]
    s2 = {"note": "실험: hotspot / 2차(config-v1) @ abc", "config_json": json.dumps(old)}
    assert replay_config(s2, cfg)["rules"]["own_traffic_symptoms"] == "rtt"
    s4 = {"note": "실험: own_download / 4차(config-v4) @ abc", "config_json": json.dumps(cfg)}
    assert replay_config(s4, cfg)["rules"]["own_traffic_symptoms"] == "any"
    assert cfg["rules"]["own_traffic_symptoms"] == "any"                  # 지금 설정은 건드리지 않음
    assert replay_config({"note": "1차(조정용)"}, cfg) is cfg


def test_report_replays_v4_sessions_without_v5_segment_exception():
    """config-v5 구간 비교(2·4번 예외)는 지금 설정에만 있다. 칸이 없는 예전 동결 세션 재생은 예외 없이 (결과가 안 바뀜)."""
    import json
    from netdiag.config import load_config
    from netdiag.tools.report import replay_config
    cfg = load_config()
    old = json.loads(json.dumps(cfg))
    for k in [k for k in old["rules"] if k.startswith("segment") or k == "_segment"]:
        del old["rules"][k]
    s4 = {"note": "실험: own_download / 4차(config-v4) @ abc", "config_json": json.dumps(old)}
    assert not any(k.startswith("segment") for k in replay_config(s4, cfg)["rules"])
    s5 = {"note": "실험: own_download / 4차(config-v5) @ abc", "config_json": json.dumps(cfg)}
    assert replay_config(s5, cfg)["rules"]["segment_ratio"] == cfg["rules"]["segment_ratio"]
    assert cfg["rules"]["segment_ratio"] == 2                              # 지금 설정은 건드리지 않음
