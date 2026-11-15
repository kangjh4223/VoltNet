"""화면 생성·연결 확인 (화면 없이 offscreen). PySide6 가 없으면 건너뛴다."""
import os
import time

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from netdiag.analysis.analyzer import WindowResult  # noqa: E402
from netdiag.analysis.rules import OWN_TRAFFIC, diagnose  # noqa: E402
from netdiag.analysis.status import evaluate  # noqa: E402
from netdiag.config import load_config  # noqa: E402
from netdiag.engine import DIAGNOSIS, IDLE, Engine, Event  # noqa: E402
from netdiag.probes.sim import SimProbeSet  # noqa: E402
from netdiag.storage.db import Storage  # noqa: E402

CFG = {**load_config(), "llm": {"provider": "none"}}


@pytest.fixture(scope="module")
def app():
    from netdiag.ui.app import make_app
    return make_app()


def _pump(app, sec, until=None):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        if until and until():
            return True
        time.sleep(0.02)
    return until() if until else True


def _window(app, st=None):
    from netdiag.ui.app import build
    eng = Engine(st or Storage(":memory:"), CFG, lambda: SimProbeSet("normal", seed=1))
    ctl, win = build(eng, CFG, sim=True, baseline_sec=30)
    win.show()
    return eng, ctl, win


def test_first_run_then_network_info(app):
    eng, ctl, win = _window(app)
    assert win.stack.currentWidget() is win.first
    assert _pump(app, 3, lambda: "SIM_WiFi" in win.first.net_box.text())
    win.first.place.setText("도서관")
    assert "도서관-" in win.first.name_lb.text()
    win.close()


def test_diagnosis_screen_renders_own_traffic_as_my_usage(app):
    eng, ctl, win = _window(app)
    base = {"gw_rtt_p90": {"median": 3, "p10": 2, "p90": 6}, "ext_rtt_p90": {"median": 33, "p10": 30, "p90": 48},
            "gw_loss_pct": {"median": 0, "p90": 0}, "gw_jitter": {"median": 1, "p90": 2},
            "ext_loss_pct": {"median": 0, "p90": 0}, "rssi_med": {"median": -55, "p90": -53},
            "dns_med": {"median": 15, "p90": 22}, "tcp_med": {"median": 36, "p90": 45}}
    stats = {"gw_rtt_p90": 25, "gw_loss_pct": 0, "gw_jitter": 1, "ext_rtt_p90": 120, "ext_loss_pct": 0,
             "rssi_med": -55, "dns_med": 16, "dns_fail_pct": 0, "tcp_med": 38, "bg_mbps": 17, "gw_sent": 60}
    status = evaluate(stats, base, CFG)
    raw = diagnose(stats, status, CFG)
    res = WindowResult(time.time(), stats, status, raw, raw.label, raw.confidence, True, "정상")
    assert res.verdict == OWN_TRAFFIC
    info = {"session_id": 1, "start": time.time() - 90, "net": None, "baseline_name": None,
            "baseline_stats": base, "ext_target": "1.1.1.1", "availability": {"gw": True, "ext": True}}
    d = win.diag
    d.begin(info, [])
    d.on_event(Event("verdict_change", {"event_id": 1, "result": res}))
    d.on_event(Event("window", {"result": res}))
    assert d.banner.title.text() == OWN_TRAFFIC
    assert d.banner.chain.boxes["gw"].state.text() == "내 사용량 많음"
    assert d.banner.chain.boxes["ext"].state.text() == "앞 구간 영향"
    assert d.graphs["ext_rtt_p90"].subtitle.text().startswith("노트북 ↔ 1.1.1.1")
    assert d.cards["bg_mbps"].value.text() == "17 Mbps"
    assert d.combo.currentText().startswith("일반 기준값")
    d.on_event(Event("explanation", {"event_id": 1, "text": "설명이에요.", "ok": False}))
    assert d.explain.body.text() == "설명이에요." and "기본 안내" in d.explain.meta.text()
    win.close()


def test_close_while_measuring_stops_session_first(app, tmp_path):
    st = Storage(str(tmp_path / "t.db"))
    eng, ctl, win = _window(app, st)
    win._ask = lambda *a, **k: True                    # '측정 중이에요. 종료할까요?' -> 종료
    ctl.start_diagnosis(None)
    assert _pump(app, 5, lambda: eng.state == DIAGNOSIS and win.stack.currentWidget() is win.diag)
    win.close()
    assert win.isVisible()                             # 바로 닫지 않고 마무리를 기다림
    assert _pump(app, 8, lambda: not win.isVisible())
    assert eng.state == IDLE
    sessions = st.list_sessions("diagnosis")
    assert sessions and all(s["status"] == "completed" for s in sessions)   # running 으로 남지 않음


def test_mark_discomfort_shows_toast(app):
    eng, ctl, win = _window(app)
    ctl.start_diagnosis(None)
    assert _pump(app, 5, lambda: eng.state == DIAGNOSIS)
    win.diag.explain.btn_mark.click()
    assert _pump(app, 1, lambda: win.toast.isVisible())
    assert "기록했어요" in win.toast.text()
    win._ask = lambda *a, **k: True
    win.close()
    _pump(app, 8, lambda: not win.isVisible())
