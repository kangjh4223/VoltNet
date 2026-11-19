"""기준 이름 (설계 결정 2): 자유 이름 + 추천 이름, 시간대·요일은 자동 기록만, 자동 선택 규칙, 실험에 쓰인 기준 보호."""
import time

import pytest

from netdiag import cli
from netdiag.baseline.service import compute_baseline
from netdiag.config import (load_config, measured_label, normalize_name, place_from_name, slot_distance,
                            suggest_name, time_slot)
from netdiag.engine import Engine
from netdiag.models import NetworkInfo
from netdiag.probes.sim import SimProbeSet, generate
from netdiag.storage.db import Storage

CFG = load_config()


def _ts(h, d=15):
    return time.mktime((2026, 11, d, h, 0, 0, 0, 0, -1))


def _baseline(st, name, ssid="Home", slot="오후", day="주말", measured=None):
    """기준 하나 (측정 세션 started_at = measured)."""
    sid = st.create_session("baseline", CFG, place=place_from_name(name))
    items, _ = generate([("normal", 600)], time.time() - 3000, seed=1)
    st.insert_items(sid, items)
    res = compute_baseline(st.load_items(sid), CFG)
    st.finish_session(sid, "completed", availability=res.availability)
    if measured is not None:
        st._q("UPDATE sessions SET started_at=? WHERE id=?", (int(measured * 1000), sid))
    return st.save_baseline(name, place_from_name(name), slot, day, ssid, sid, res.stats, res.availability)


# ---------------------------------------------------------------- 순수 함수
def test_name_helpers():
    assert normalize_name("  도서관  저녁 ") == "도서관  저녁"            # 앞뒤만 정리, 가운데는 그대로
    assert place_from_name("도서관 저녁") == "도서관" and place_from_name("집") == "집"
    assert place_from_name("집-오후-주말") == "집"                       # 예전 이름
    assert place_from_name("카페 2층 오후 주말") == "카페 2층"
    assert place_from_name("저녁") == "저녁"                             # 이름이 시간대뿐이면 그대로
    assert suggest_name("집", _ts(14)) == "집 오후" and suggest_name(None, _ts(20)) == "새 장소 저녁"
    assert slot_distance("오후", "오후") == 0 and slot_distance("오후", "저녁") == 1
    assert slot_distance("새벽", "저녁") == 1 and slot_distance("오전", "저녁") == 2   # 원으로 돎
    assert measured_label(_ts(14), "오후") == "11/15 오후 측정" and measured_label(None) == "측정 시각 모름"


# ---------------------------------------------------------------- 기준 측정 시작
def test_start_baseline_free_name_strip_and_replace_confirm():
    st = Storage(":memory:")
    eng = Engine(st, CFG, lambda: SimProbeSet("normal", seed=1))
    with pytest.raises(ValueError, match="기준 이름을 입력해 주세요"):
        eng.start_baseline("   ")
    r = eng.start_baseline("  도서관 저녁 ", duration_sec=30)
    assert r["name"] == "도서관 저녁" and not r["needs_confirm"]
    assert eng._ctx["place"] == "도서관" and eng._ctx["slot"] == time_slot(time.time())   # 시간대는 자동 기록
    eng.stop()
    eng._thread.join(10)
    _baseline(st, "집")
    assert eng.start_baseline("집") == {"needs_confirm": True, "name": "집", "hidden": False}             # 같은 이름이면 교체 확인


def test_baseline_used_in_experiment_is_not_replaced():
    st = Storage(":memory:")
    eng = Engine(st, CFG, lambda: SimProbeSet("normal", seed=1))
    bid = _baseline(st, "집-오후-주말")                                  # 예전 이름 그대로 유지
    d1 = st.create_session("diagnosis", CFG, baseline_id=bid)
    st.add_label(d1, 0, 1, "normal", "정상")                             # 정답 라벨 있음 → 실험
    d2 = st.create_session("diagnosis", CFG, baseline_id=bid)
    st.append_session_note(d2, "실험: home_basic / 2차(config-v1) @ abc")   # 라벨 없이 멈춘 2차 세션도 실험
    st.create_session("diagnosis", CFG, baseline_id=bid)                # 그냥 진단은 실험 아님
    assert st.experiment_sessions(bid) == [d1, d2]
    with pytest.raises(ValueError, match=f"실험\\(세션 {d1}, {d2}\\)에 쓰여서 교체할 수 없어요"):
        eng.start_baseline("집-오후-주말", confirm_replace=True)
    assert {b["name"]: b["experiment_sessions"] for b in eng.baseline_overview()} == {"집-오후-주말": [d1, d2]}


def test_replace_updates_recorded_slot():
    st = Storage(":memory:")
    _baseline(st, "집", slot="오전", day="평일")
    _baseline(st, "집", slot="저녁", day="주말")                         # 같은 이름 재측정
    [b] = st.list_baselines()
    assert (b["time_slot"], b["day_type"]) == ("저녁", "주말")


# ---------------------------------------------------------------- 자동 선택
def test_match_prefers_same_slot_then_nearest_then_recent():
    st = Storage(":memory:")
    eng = Engine(st, CFG, None)
    home = NetworkInfo(ssid="Home")
    _baseline(st, "카페 오후", ssid="Cafe", slot="오후", measured=_ts(14))       # 다른 Wi-Fi 는 후보 아님
    _baseline(st, "집 오전", slot="오전", measured=_ts(9))
    _baseline(st, "집 저녁", slot="저녁", measured=_ts(19, d=10))
    m = eng.match_baseline(home, now=_ts(20))
    assert m["baseline"]["name"] == "집 저녁" and m["exact"] is True
    m = eng.match_baseline(home, now=_ts(14))                            # 오후: 오전·저녁 모두 거리 1 → 최근 것
    assert m["baseline"]["name"] == "집 오전" and m["exact"] is False
    _baseline(st, "집 저녁 다시", slot="저녁", measured=_ts(19, d=14))
    assert eng.match_baseline(home, now=_ts(21))["baseline"]["name"] == "집 저녁 다시"   # 같은 시간대 여럿 → 최근
    assert eng.match_baseline(NetworkInfo(ssid="없음"))["baseline"] is None


def test_suggest_name_uses_place_of_same_wifi():
    st = Storage(":memory:")
    eng = Engine(st, CFG, None)
    assert eng.suggest_baseline_name(NetworkInfo(ssid="Home"), now=_ts(14)) == {"name": "새 장소 오후", "known": False}
    _baseline(st, "집-오후-주말", measured=_ts(14, d=10))
    _baseline(st, "우리집 저녁", measured=_ts(19, d=14))
    assert eng.suggest_baseline_name(NetworkInfo(ssid="Home"), now=_ts(8)) == {"name": "우리집 오전", "known": True}
    assert eng.suggest_baseline_name(None, now=_ts(8))["name"] == "새 장소 오전"


def test_start_diagnosis_unknown_name_is_an_error():
    eng = Engine(Storage(":memory:"), CFG, lambda: SimProbeSet("normal", seed=1))
    with pytest.raises(ValueError, match="‘오타’ 이라는 기준이 없어요"):
        eng.start_diagnosis("오타")
    assert eng._ctx is None


# ---------------------------------------------------------------- CLI
def test_cli_baseline_name_and_place_compat(monkeypatch, tmp_path):
    got = []

    def fake(self, name, confirm_replace=False, duration_sec=None):
        got.append(name)
        raise ValueError("멈춤")
    monkeypatch.setattr(Engine, "start_baseline", fake)
    db = str(tmp_path / "t.db")
    for argv in (["--name", "  도서관 저녁 "], ["--place", "도서관"]):
        with pytest.raises(SystemExit, match="멈춤"):
            cli.main(["--db", db, "baseline", "--sim", *argv])
    assert got[0] == "  도서관 저녁 "                                    # 정리는 Engine 이 함
    assert got[1].startswith("도서관-") and got[1].count("-") == 2       # 예전 방식 이름
    with pytest.raises(SystemExit):
        cli.main(["--db", db, "baseline", "--sim"])                      # 둘 중 하나는 꼭
