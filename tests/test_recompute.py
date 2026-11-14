"""recompute-baselines: 저장된 기준 측정값으로 기준 통계를 다시 계산 (rssi_source 를 바꾼 뒤)."""
import dataclasses
import time

from netdiag import cli
from netdiag.baseline.service import compute_baseline
from netdiag.config import load_config
from netdiag.models import SlowSample
from netdiag.probes.sim import generate
from netdiag.storage.db import Storage
from netdiag.tools.recompute import recompute_baselines

CFG = load_config()


def _stale_rssi_items(seed=1):
    """netsh Rssi 는 -34 에 멈춰 있고 신호 % 는 95 (환산 -52.5) 인 측정값."""
    items, _ = generate([("normal", 600)], time.time() - 2000, seed=seed)
    return [dataclasses.replace(x, rssi_dbm=-34.0, signal_pct=95, rx_rate_mbps=1201.0)
            if isinstance(x, SlowSample) else x for x in items]


def _old_baseline(st, name="집-오전-주말"):
    sid = st.create_session("baseline", CFG, place="집")
    st.insert_items(sid, _stale_rssi_items())
    old_cfg = {**CFG, "rssi_source": "netsh_rssi"}              # 고치기 전 방식으로 만든 기준
    res = compute_baseline(st.load_items(sid), old_cfg)
    st.finish_session(sid, "completed", availability=res.availability)
    return st.save_baseline(name, "집", "오전", "주말", "SIM_WiFi", sid, res.stats, res.availability), sid


def test_recompute_uses_signal_pct_and_keeps_session():
    st = Storage(":memory:")
    bid, sid = _old_baseline(st)
    assert st.get_baseline_stats(bid)["rssi_med"]["median"] == -34
    [r] = recompute_baselines(st, CFG)
    assert r.ok and r.before["rssi_med"] == -34 and r.after["rssi_med"] == -52.5
    stats = st.get_baseline_stats(bid)
    assert stats["rssi_med"]["median"] == -52.5 and stats["rx_rate_med"]["median"] == 1201
    assert st.baseline_session(bid)["id"] == sid                      # 측정 세션은 그대로
    assert st.get_baseline_by_id(bid)["ext_target"] == "8.8.8.8"


def test_recompute_without_session_keeps_stats(tmp_path, capsys):
    db = str(tmp_path / "t.db")
    st = Storage(db)
    bid, sid = _old_baseline(st)
    st.conn.execute("UPDATE sessions SET baseline_id=NULL WHERE id=?", (sid,))
    st.conn.commit()
    cli.main(["--db", db, "recompute-baselines"])
    out = capsys.readouterr().out
    assert "기준 측정 세션이 없어서 그대로" in out
    assert st.get_baseline_stats(bid)["rssi_med"]["median"] == -34


def test_recompute_cli_prints_changes(tmp_path, capsys):
    db = str(tmp_path / "t.db")
    _old_baseline(Storage(db))
    cli.main(["--db", db, "recompute-baselines", "--name", "집-오전-주말"])
    out = capsys.readouterr().out
    assert "✔ 집-오전-주말" in out and "rssi_med" in out and "-34" in out and "-52" in out
