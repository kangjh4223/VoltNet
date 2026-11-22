"""기준 목록에서 지우기 (숨기기): 측정값·통계·진단 세션 연결은 그대로, 화면 목록·드롭다운·자동 선택에서만 빠짐.
+ 즐겨찾기: 보이는 순서에만 쓰고 자동 선택과는 무관."""
import sqlite3
import time

import pytest

from netdiag.baseline.service import compute_baseline
from netdiag.config import load_config, place_from_name, time_slot
from netdiag.engine import Engine
from netdiag.models import NetworkInfo
from netdiag.probes.sim import SimProbeSet, generate
from netdiag.storage.db import Storage

CFG = {**load_config(), "llm": {"provider": "none"}}


def _baseline(st, name, ssid="Home", slot=None):
    sid = st.create_session("baseline", CFG, place=place_from_name(name))
    items, _ = generate([("normal", 600)], time.time() - 3000, seed=1)
    st.insert_items(sid, items)
    res = compute_baseline(st.load_items(sid), CFG)
    st.finish_session(sid, "completed", availability=res.availability)
    return st.save_baseline(name, place_from_name(name), slot or time_slot(time.time()), "주말", ssid, sid,
                            res.stats, res.availability)


def test_hide_keeps_data_and_links_but_leaves_lists():
    st = Storage(":memory:")
    cafe = _baseline(st, "카페 오후")
    _baseline(st, "집 오후")
    diag = st.create_session("diagnosis", CFG, baseline_id=cafe)        # 라벨 없는 진단 (실험 아님)
    eng = Engine(st, CFG, None)
    assert eng.match_baseline(NetworkInfo(ssid="Home"))["baseline"]["name"] in ("카페 오후", "집 오후")

    assert eng.hide_baseline("카페 오후") == cafe
    assert [b["name"] for b in eng.baseline_overview()] == ["집 오후"]
    assert [b["name"] for b in eng.list_baselines()] == ["집 오후"]
    assert eng.match_baseline(NetworkInfo(ssid="Home"))["baseline"]["name"] == "집 오후"     # 자동 선택에서 빠짐
    # 지우지 않음: 행·통계·기준 측정 세션·진단 세션 연결이 그대로 (재생·보고서가 안 바뀜)
    assert {b["name"] for b in st.list_baselines()} == {"카페 오후", "집 오후"}
    assert st.get_baseline("카페 오후")["hidden"] == 1
    assert "gw_rtt_p90" in st.get_baseline_stats(cafe)
    assert st.baseline_session(cafe) is not None
    assert st.get_session(diag)["baseline_id"] == cafe

    with pytest.raises(ValueError, match="기준점이 없습니다"):
        eng.hide_baseline("카페 오후")                                  # 이미 지움
    with pytest.raises(ValueError, match="기준점이 없습니다"):
        eng.hide_baseline("없는 기준")


def test_hide_refuses_experiment_baseline():
    st = Storage(":memory:")
    bid = _baseline(st, "집-오후-주말")
    d = st.create_session("diagnosis", CFG, baseline_id=bid)
    st.add_label(d, 0, 1, "normal", "정상")
    eng = Engine(st, CFG, None)
    with pytest.raises(ValueError, match=f"실험\\(세션 {d}\\)에 사용되어 삭제할 수 없습니다"):
        eng.hide_baseline("집-오후-주말")
    assert not st.get_baseline("집-오후-주말")["hidden"]


def test_hide_refused_while_measuring():
    st = Storage(":memory:")
    _baseline(st, "카페 오후", ssid="SIM_WiFi")
    eng = Engine(st, CFG, lambda: SimProbeSet("normal", seed=1))
    eng.start_diagnosis()
    try:
        with pytest.raises(RuntimeError):
            eng.hide_baseline("카페 오후")
    finally:
        eng.stop()
        eng._thread.join(10)
    assert not st.get_baseline("카페 오후")["hidden"]


def test_remeasure_same_name_unhides():
    st = Storage(":memory:")
    _baseline(st, "카페 오후")
    eng = Engine(st, CFG, lambda: SimProbeSet("normal", seed=1))
    eng.hide_baseline("카페 오후")
    r = eng.start_baseline("카페 오후")
    assert r == {"needs_confirm": True, "name": "카페 오후", "hidden": True}    # 화면이 '예전에 지운 기준' 이라고 알림
    _baseline(st, "카페 오후")                                           # 같은 이름으로 새로 측정 성공
    assert [b["name"] for b in eng.baseline_overview()] == ["카페 오후"]
    assert not st.get_baseline("카페 오후")["hidden"]


def test_migration_adds_hidden_column(tmp_path):
    path = str(tmp_path / "old.db")
    st = Storage(path)
    st.conn.execute("ALTER TABLE baselines DROP COLUMN hidden")         # 칸이 없던 예전 DB 흉내
    st.conn.execute("""INSERT INTO baselines(name, place, time_slot, day_type, created_at, updated_at)
                       VALUES ('집-새벽-주말', '집', '새벽', '주말', 0, 0)""")
    st.conn.commit()
    st.conn.close()
    st = Storage(path)
    assert st.get_baseline("집-새벽-주말")["hidden"] == 0
    assert [b["name"] for b in st.list_baselines(visible_only=True)] == ["집-새벽-주말"]
    assert "hidden" in {r[1] for r in sqlite3.connect(path).execute("PRAGMA table_info(baselines)")}


def test_favorite_kept_and_not_used_for_auto_match():
    st = Storage(":memory:")
    _baseline(st, "집 오후")
    _baseline(st, "집 저녁")                                            # 같은 Wi-Fi, 더 최근
    eng = Engine(st, CFG, lambda: SimProbeSet("normal", seed=1))
    before = eng.match_baseline(NetworkInfo(ssid="Home"))["baseline"]["name"]
    eng.set_favorite("집 오후", True)
    ov = {b["name"]: b["favorite"] for b in eng.baseline_overview()}
    assert ov == {"집 오후": True, "집 저녁": False}
    assert eng.match_baseline(NetworkInfo(ssid="Home"))["baseline"]["name"] == before   # 자동 선택 그대로
    _baseline(st, "집 오후")                                            # 같은 이름 재측정(교체): 즐겨찾기 유지
    assert st.get_baseline("집 오후")["favorite"] == 1
    eng.set_favorite("집 오후", False)
    assert st.get_baseline("집 오후")["favorite"] == 0
    eng.hide_baseline("집 저녁")
    with pytest.raises(ValueError, match="기준점이 없습니다"):
        eng.set_favorite("집 저녁", True)                               # 숨긴 기준은 즐겨찾기 안 됨
    eng.start_diagnosis("집 오후")                                      # 측정 중에도 즐겨찾기는 됨
    try:
        eng.set_favorite("집 오후", True)
    finally:
        eng.stop()
        eng._thread.join(10)
    assert st.get_baseline("집 오후")["favorite"] == 1


def test_migration_adds_favorite_column(tmp_path):
    path = str(tmp_path / "old.db")
    st = Storage(path)
    st.conn.execute("ALTER TABLE baselines DROP COLUMN favorite")
    st.conn.commit()
    st.conn.close()
    st = Storage(path)
    assert "favorite" in {r[1] for r in sqlite3.connect(path).execute("PRAGMA table_info(baselines)")}
