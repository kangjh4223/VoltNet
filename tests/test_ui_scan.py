"""'탐색' 화면 (실험 기능): 표시 로직(순수) + 시뮬레이션 서비스로 스캔 → 빠른 측정 → 갈아타기 흐름 (화면 없이 offscreen)."""
import os
import time

import pytest

from netdiag.experimental.service import SimWifiService
from netdiag.ui import scanview as SV


def test_table_orders_and_marks():
    svc = SimWifiService(delay=0)
    scan = svc.scan()
    rows = SV.table(scan)
    assert rows[0]["ssid"] == "SIM_WiFi" and rows[0]["current"]
    assert [r["ssid"] for r in rows[1:3]] == ["SIM_WiFi_5G", "SIM_Hotspot"]      # 후보는 추정 점수 순
    assert rows[-1]["ssid"] == "Cafe_Free" and not rows[-1]["usable"] and rows[-1]["status"] == "저장된 비밀번호 없음"
    assert rows[1]["score"] == "추정 62" and rows[1]["signal"] == "강함"
    m = svc.measure()
    rows = SV.table(scan, m)
    assert rows[1]["ssid"] == "SIM_WiFi_5G" and rows[1]["score"] == "89점" and rows[1]["pick"]   # 측정 점수로 다시 정렬
    hot = next(r for r in rows if r["ssid"] == "SIM_Hotspot")
    assert hot["status"] == "다른 회선" and hot["tone"] == "ok"
    text, best = SV.decision_line(m)
    assert best["ssid"] == "SIM_WiFi_5G" and "높습니다" in text


def test_signal_and_method_lines():
    assert SV.signal_text(-40) == "강함" and SV.signal_text(-60) == "보통" and SV.signal_text(-80) == "약함"
    assert SV.signal_text(None) == "-"
    assert "끊기지 않음" in SV.method_line({"external": "Wi-Fi 2"}) and "끊김" in SV.method_line({"external": None})


pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _pump(app, sec, until):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        if until():
            return True
        time.sleep(0.02)
    return until()


def test_scan_measure_switch_flow():
    from netdiag.config import load_config
    from netdiag.engine import Engine
    from netdiag.probes.sim import SimProbeSet
    from netdiag.storage.db import Storage
    from netdiag.ui.app import build, make_app
    app = make_app()
    cfg = {**load_config(), "llm": {"provider": "none"}}
    svc = SimWifiService(delay=0.01, external="Wi-Fi 2")
    eng = Engine(Storage(":memory:"), cfg, lambda: SimProbeSet("normal", seed=1), wifi=svc)
    ctl, win = build(eng, cfg, sim=True, baseline_sec=30)
    win.show()
    assert "scan" in win.rail.btns
    win.rail.btns["scan"].click()                                   # 처음 들어가면 바로 스캔
    assert win.stack.currentWidget() is win.scan
    assert _pump(app, 5, lambda: win.scan.scan is not None and eng.wifi_busy is None)
    assert "SIM_WiFi" in win.scan.current.text() and not win.scan.switch_btn.isVisibleTo(win.scan)
    win.scan.measure_btn.click()                                    # 외장이 있어서 확인 없이 측정
    assert _pump(app, 5, lambda: win.scan.measured is not None and eng.wifi_busy is None)
    assert win.scan.switch_btn.isVisibleTo(win.scan) and "SIM_WiFi_5G" in win.scan.switch_btn.text()
    win._ask = lambda *a, **k: True
    win.scan.switch_btn.click()
    assert _pump(app, 5, lambda: svc.current == "SIM_WiFi_5G" and win.scan.measured is None
                 and eng.wifi_busy is None and (win.scan.scan or {}).get("current", {}).get("ssid") == "SIM_WiFi_5G")
    win._closing = True
    win.close()


def test_no_scan_tab_without_service():
    from netdiag.config import load_config
    from netdiag.engine import Engine
    from netdiag.probes.sim import SimProbeSet
    from netdiag.storage.db import Storage
    from netdiag.ui.app import build, make_app
    make_app()
    cfg = {**load_config(), "llm": {"provider": "none"}}
    eng = Engine(Storage(":memory:"), cfg, lambda: SimProbeSet("normal", seed=1))
    ctl, win = build(eng, cfg, sim=True, baseline_sec=30)
    assert "scan" not in win.rail.btns and win.scan is None
    win._closing = True
    win.close()


def test_current_row_uses_connected_bssid():
    scan = {"current": {"ssid": "home", "bssid": "AA:BB", "band": "5GHz"},
            "rows": [{"ssid": "home", "connected": True, "eligible": True, "prescore": 50,
                      "best": {"rssi_dbm": -21, "band": "2.4"},
                      "bssids": [{"bssid": "aa:cc", "rssi_dbm": -21, "band": "2.4"},
                                 {"bssid": "aa:bb", "rssi_dbm": -30, "band": "5"}]}]}
    r = SV.table(scan)[0]
    assert r["band"] == "5GHz" and r["dbm"] == -30
