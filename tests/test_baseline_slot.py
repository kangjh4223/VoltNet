"""기준 이름의 시간대·요일: 기본은 시계로 자동, 사용자가 바꿀 수 있음(다르면 확인) — 설계 결정 2."""
import time

import pytest

from netdiag import cli
from netdiag.config import (DAYS, SLOTS, baseline_name, check_slot_day, custom_slot_day_message, day_type,
                            load_config, measured_slot_day, time_slot)
from netdiag.engine import Engine
from netdiag.probes.sim import SimProbeSet
from netdiag.storage.db import Storage

CFG = {**load_config(), "llm": {"provider": "none"}}
MON_15 = time.mktime((2026, 11, 16, 15, 0, 0, 0, 0, -1))      # 월요일 오후


def _other(values, cur):
    return values[(values.index(cur) + 1) % len(values)]


def test_name_and_messages():
    assert baseline_name("도서관", MON_15) == "도서관-오후-평일"
    assert baseline_name(" 도서관 ", MON_15, "저녁", "주말") == "도서관-저녁-주말"
    assert custom_slot_day_message(None, None, MON_15) is None
    assert custom_slot_day_message("오후", "평일", MON_15) is None
    assert custom_slot_day_message("저녁", None, MON_15) == \
        "지금은 오후인데 저녁으로 저장할까요? 기준은 측정하는 시간의 네트워크 상태로 저장돼요."
    m = custom_slot_day_message(None, "주말", MON_15)
    assert m.startswith("오늘은 평일인데 주말로 저장할까요?") and m.endswith("공휴일이면 주말로 저장해도 돼요.")
    assert custom_slot_day_message("저녁", "주말", MON_15).startswith("지금은 평일 오후인데 주말 저녁으로 저장할까요?")
    sun = MON_15 - 86400
    assert "공휴일" not in custom_slot_day_message(None, "평일", sun)    # 주말 → 평일은 공휴일 안내 없음
    with pytest.raises(ValueError):
        check_slot_day("밤", None)
    with pytest.raises(ValueError):
        check_slot_day(None, "휴일")


def test_measured_slot_day():
    assert measured_slot_day("오후", "평일", MON_15) is None
    assert measured_slot_day("저녁", "평일", MON_15) == ("오후", "평일")
    assert measured_slot_day("저녁", "평일", None) is None


def _engine(st=None):
    return Engine(st or Storage(":memory:"), CFG, lambda: SimProbeSet("normal", seed=1))


def _stop(eng):
    eng.stop()
    end = time.time() + 10
    while time.time() < end:
        if eng.events.get(timeout=end - time.time()).type == "stopped":
            return


def test_engine_default_is_automatic_no_confirm():
    eng = _engine()
    r = eng.start_baseline("집", duration_sec=30)
    now = time.time()
    assert not r["needs_confirm"] and r["name"] == f"집-{time_slot(now)}-{day_type(now)}" and not r["custom"]
    _stop(eng)


def test_engine_custom_slot_asks_first_then_saves_with_note():
    st = Storage(":memory:")
    eng = _engine(st)
    now = time.time()
    slot = _other(SLOTS, time_slot(now))
    r = eng.start_baseline("집", duration_sec=30, slot=slot)
    assert r["needs_confirm"] and r["kind"] == "custom" and r["name"] == f"집-{slot}-{day_type(now)}"
    assert f"인데 {slot}" in r["message"] and st.list_sessions() == []          # 확인 전에는 시작 안 함
    r = eng.start_baseline("집", duration_sec=30, slot=slot, confirm_custom=True)
    assert not r["needs_confirm"] and r["custom"] and eng._ctx["slot"] == slot
    note = st.get_session(r["session_id"])["note"]
    assert f"직접 고름: {slot}·{day_type(now)}" in note and f"자동 값 {time_slot(now)}" in note
    _stop(eng)
    with pytest.raises(ValueError):
        eng.start_baseline("집", slot="밤")


def test_custom_confirm_comes_before_replace_and_overview_marks_it():
    st = Storage(":memory:")
    now = time.time()
    slot, day = _other(SLOTS, time_slot(now)), _other(DAYS, day_type(now))
    sid = st.create_session("baseline", CFG, place="집")
    st.finish_session(sid, "completed")
    st.save_baseline(f"집-{slot}-{day}", "집", slot, day, "SIM_WiFi", sid, {}, {"gw": True, "ext": True})
    eng = _engine(st)
    r = eng.start_baseline("집", slot=slot, day=day)
    assert r["kind"] == "custom"
    r = eng.start_baseline("집", slot=slot, day=day, confirm_custom=True)
    assert r["kind"] == "replace" and r["slot"] == slot and r["day"] == day
    [b] = eng.baseline_overview()
    assert b["measured_slot_day"] == (time_slot(now), day_type(now))       # 세션 시작 시각의 자동 값과 다름


def test_cli_slot_day_asks_and_respects_answer(monkeypatch, tmp_path, capsys):
    now = time.time()
    slot = _other(SLOTS, time_slot(now))
    db = str(tmp_path / "t.db")
    monkeypatch.setattr("builtins.input", lambda p: "n")
    cli.main(["--db", db, "baseline", "--place", "카페", "--sim", "--slot", slot])
    out = capsys.readouterr().out
    assert f"인데 {slot}으로 저장할까요?" in out and "기준 측정 시작" not in out
    assert Storage(db).list_sessions() == []
    with pytest.raises(SystemExit):
        cli.main(["--db", db, "baseline", "--place", "카페", "--sim", "--slot", "밤"])   # argparse choices
