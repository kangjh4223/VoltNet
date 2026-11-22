"""기준값 민감도 분석 (tools/sensitivity.py): 설정 변형은 사본에만, 동결 설정 행은 report 와 같은 숫자."""
import copy
import time

import pytest

from netdiag import cli
from netdiag.baseline.service import compute_baseline
from netdiag.config import load_config
from netdiag.probes.sim import generate
from netdiag.storage.db import Storage
from netdiag.tools import sensitivity as sv
from netdiag.tools.experiment import FREEZE_TAG
from netdiag.tools.replay import replay
from netdiag.tools.report import collect, summarize

CFG = load_config()


def test_set_rule_keeps_order_and_does_not_touch_original():
    before = copy.deepcopy(CFG)
    c = sv.set_rule(CFG, "ext_loss_pct", "bad", "abs", 12)            # 매우 나쁨(10)보다 엄격해짐 -> 같이 올림
    assert c["metrics"]["ext_loss_pct"]["bad"]["abs"] == 12
    assert c["metrics"]["ext_loss_pct"]["very_bad"]["abs"] == 12
    c = sv.set_rule(CFG, "gw_rtt_p90", "bad", "ratio", 1.5)
    assert c["metrics"]["gw_rtt_p90"]["very_bad"]["ratio"] == CFG["metrics"]["gw_rtt_p90"]["very_bad"]["ratio"]
    assert CFG == before


def test_scale_all():
    c = sv.scale_all(CFG, 0.5)
    m = c["metrics"]
    assert m["gw_rtt_p90"]["bad"] == {"ratio": 1.5, "abs": 5}             # 2.0 -> 1 + 1.0 x 0.5, 10 -> 5
    assert m["bg_mbps"]["bad"]["value"] == 1.5
    assert m["rssi_med"]["bad"]["limit"] == CFG["metrics"]["rssi_med"]["bad"]["limit"]   # dBm 선은 그대로
    assert m["rssi_med"]["very_bad"]["floor"] == CFG["metrics"]["rssi_med"]["very_bad"]["floor"]


def test_lost_pings():
    assert [sv.lost_pings(p) for p in (2, 3, 4, 5, 7)] == [2, 2, 3, 3, 5]


def test_variants_are_valid():
    vs = sv.variants(CFG)
    assert vs[0][2] == CFG and vs[0][0] == "동결 설정"
    names = [(g, n) for g, n, _ in vs]
    assert len(names) == len(set(names))
    for _, _, c in vs[1:]:
        assert c != CFG
        for rule in c["metrics"].values():
            for k in ("ratio", "abs", "value"):
                if k in rule["bad"] and k in rule["very_bad"]:
                    assert rule["bad"][k] <= rule["very_bad"][k]


def _session(st, note, plan, seed):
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
    for r in replay(items, CFG, b.stats, b.availability):
        st.insert_window_result(sid, r)
    for s, e, sc, ex in labels:
        st.add_label(sid, s, e, sc, ex)
    st.append_session_note(sid, note)
    return sid


@pytest.fixture
def db(tmp_path):
    st = Storage(str(tmp_path / "t.db"))
    s1 = _session(st, "실험: a / 1차(조정용)", [("normal", 180), ("congestion", 180)], seed=1)
    s2 = _session(st, "실험: a / 2차(config-v1) @ 96d1bfc", [("normal", 180), ("weak_signal", 180)], seed=2)
    return st, s1, s2


def test_frozen_row_matches_report(db, monkeypatch):
    st, s1, s2 = db
    monkeypatch.setattr(sv, "variants", lambda cfg: [("동결 설정", "config-v1 그대로", copy.deepcopy(cfg)),
                                                     ("모든 기준 함께", "엄격 x0.5", sv.scale_all(cfg, 0.5))])
    rows, used = sv.run(st, CFG, 75, watch=(s1,))
    assert used == [(s1, 1), (s2, 2)]
    summary = summarize(collect(st, CFG, settle_sec=75))
    for phase in (1, 2):
        assert rows[0]["acc"][phase]["personal"] == summary[phase]["total"]["personal"]
        assert rows[0]["acc"][phase]["fixed"] == summary[phase]["total"]["fixed"]
        fp_wrong, normal_w = summary[phase]["fp"]["personal"]
        assert rows[0]["acc"][phase]["normal_fp"] == [fp_wrong, normal_w]
    md = sv.to_markdown(rows, used, 75, watch=(s1,))
    assert f"동결 설정({FREEZE_TAG})은 바꾸지 않았다" in md and f"세션 {s1} 경고" in md and "엄격 x0.5" in md


def test_cli_writes_files(db, tmp_path, capsys):
    st, _, s2 = db
    path = st.conn.execute("PRAGMA database_list").fetchone()[2]
    out = tmp_path / "sens"
    cli.main(["--db", path, "sensitivity", "--out", str(out), "--session", str(s2)])
    assert sorted(p.name for p in out.iterdir()) == ["sensitivity.csv", "sensitivity.md"]
    assert "동결 설정은 바꾸지 않았습니다" in capsys.readouterr().out
    head = (out / "sensitivity.csv").read_text(encoding="utf-8-sig").splitlines()[0]
    assert head.startswith("group,variant,phase,personal_c")
