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


def _scan_window(svc):
    from netdiag.config import load_config
    from netdiag.engine import Engine
    from netdiag.probes.sim import SimProbeSet
    from netdiag.storage.db import Storage
    from netdiag.ui.app import build, make_app
    app = make_app()
    cfg = {**load_config(), "llm": {"provider": "none"}}
    eng = Engine(Storage(":memory:"), cfg, lambda: SimProbeSet("normal", seed=1), wifi=svc)
    ctl, win = build(eng, cfg, sim=True, baseline_sec=30)
    win.show()
    return app, eng, win


def test_settings_adapter_and_toggles():
    svc = SimWifiService(delay=0.01, external="Wi-Fi 2")
    app, eng, win = _scan_window(svc)
    win.rail.settings.click()
    s = win.settings_scr
    assert win.stack.currentWidget() is s
    assert _pump(app, 3, lambda: s.adapter is not None)
    assert "인식됨 · Wi-Fi 2" in s.adapter_row.desc.text() and s.dual.isEnabled()
    assert s.helper_btn.text() == "설정" and "설정 안 됨" in s.helper_row.desc.text()
    s.helper_btn.click()                                             # UAC 없이 사용 설정 (시뮬레이션)
    assert _pump(app, 3, lambda: s.helper_btn.text() == "해제")
    svc.external = None                                              # 외장을 뽑고 다시 확인 -> 예비 자동 전환 못 켬
    s.refresh.click()
    assert _pump(app, 3, lambda: "인식되지 않음" in s.adapter_row.desc.text())
    assert not s.dual.isEnabled()
    s.bg.click()
    assert win.prefs.get("run/background") is False
    win._closing = True
    win.close()


def test_auto_switch_after_measure():
    svc = SimWifiService(delay=0.01, external="Wi-Fi 2")
    app, eng, win = _scan_window(svc)
    win.prefs.set("switch/auto_after_measure", True)
    win.rail.btns["scan"].click()
    assert _pump(app, 5, lambda: win.scan.scan is not None and eng.wifi_busy is None)
    win._ask = lambda *a, **k: pytest.fail("측정 후 바로 갈아타기는 묻지 않아야 함")
    win.scan.measure_btn.click()
    assert _pump(app, 8, lambda: svc.current == "SIM_WiFi_5G" and eng.wifi_busy is None)
    win._closing = True
    win.close()


def test_auto_search_then_auto_switch():
    """문제 발견 시 자동 탐색 + 측정 후 자동 전환 (11-23, 원클릭 버튼 대신): 문제 판정이 확정되면 확인 없이 측정 → 전환.
    정상·내 트래픽 포화는 안 함, 한 번 한 뒤 5분은 다시 안 함."""
    import types
    from netdiag.analysis.rules import CONGESTION, NORMAL, OWN_TRAFFIC
    svc = SimWifiService(delay=0.01, external="Wi-Fi 2")
    app, eng, win = _scan_window(svc)
    win._ask = lambda *a, **k: pytest.fail("자동 탐색·전환은 묻지 않아야 함")
    for v in (NORMAL, OWN_TRAFFIC):                                  # 설정이 꺼져 있거나 바꿀 이유 없는 판정
        win._maybe_auto_search(types.SimpleNamespace(verdict=CONGESTION))
        assert eng.wifi_busy is None
        win.prefs.set("switch/auto_search", True)
        win._maybe_auto_search(types.SimpleNamespace(verdict=v))
        assert eng.wifi_busy is None
        win.prefs.set("switch/auto_search", False)
    win.prefs.set("switch/auto_search", True)
    win.prefs.set("switch/auto_after_measure", True)
    win._maybe_auto_search(types.SimpleNamespace(verdict=CONGESTION))
    assert _pump(app, 10, lambda: svc.current == "SIM_WiFi_5G" and eng.wifi_busy is None)
    svc.current = "SIM_WiFi"
    win._maybe_auto_search(types.SimpleNamespace(verdict=CONGESTION))   # 5분 안이라 다시 안 함
    assert eng.wifi_busy is None and svc.current == "SIM_WiFi"
    win._closing = True
    win.close()

def test_dual_toggle_runs_and_reports():
    """예비 자동 전환 (설정 스위치): 켜면 백그라운드에서 돌고, 전환·복귀를 알림 + 판정 기록, 도는 동안 탐색 측정은 막음, 끄면 멈춤."""
    svc = SimWifiService(delay=0.05, external="Wi-Fi 2")
    svc.dual_script = [("search", {}), ("switch", {"backup_ssid": "SIM_Hotspot"}), ("return", {})]
    app, eng, win = _scan_window(svc)
    win.rail.settings.click()
    s = win.settings_scr
    assert _pump(app, 3, lambda: s.dual.isEnabled())
    s.dual.click()
    assert win.prefs.get("switch/dual") and _pump(app, 3, eng.dual_running)
    titles = lambda: [e[1] for e in win.diag.timeline.entries]
    assert _pump(app, 5, lambda: "예비 Wi-Fi 로 전환" in titles() and "원래 Wi-Fi 로 복귀" in titles())
    assert "지켜보는 중" in s.dual_row.desc.text()
    assert not eng.request_wifi_measure()                            # 외장을 쓰는 중이라 측정 막음
    s.dual.click()                                                   # 끄기
    assert _pump(app, 3, lambda: not eng.dual_running())
    win._closing = True
    win.close()


def test_dual_refuses_without_external():
    svc = SimWifiService(delay=0.01, external=None)
    app, eng, win = _scan_window(svc)
    win._dual(True)
    assert not eng.dual_running() and "인식되지 않아" in win.settings_scr.dual_row.desc.text()
    win._closing = True
    win.close()


def test_adapter_notifications():
    from netdiag import netwatch
    assert netwatch.is_adapter_change(netwatch.SOURCE_ACM, 13) and netwatch.is_adapter_change(netwatch.SOURCE_ACM, 14)
    assert not netwatch.is_adapter_change(netwatch.SOURCE_ACM, 10) and not netwatch.is_adapter_change(netwatch.SOURCE_MSM, 13)


def test_adapter_auto_refresh_and_dual_follows_plug():
    """외장 자동 인식 (11-23): 꽂기·뽑기 알림 → 설정 화면 상태가 저절로 바뀌고, 예비 자동 전환은 뽑으면 멈췄다가 다시 꽂으면 켜짐."""
    svc = SimWifiService(delay=0.02, external="Wi-Fi 2")
    app, eng, win = _scan_window(svc)
    ctl, s = win.ctl, win.settings_scr
    win.rail.settings.click()
    assert _pump(app, 10, lambda: s.dual.isEnabled())
    s.dual.click()
    assert _pump(app, 10, eng.dual_running)
    svc.external = None                                              # 뽑음 -> WLAN 알림 (서비스 스레드에서 오는 것처럼)
    ctl._mark_adapter_dirty()
    assert _pump(app, 10, lambda: "인식되지 않음" in s.adapter_row.desc.text() and not eng.dual_running())
    assert "빠져 멈췄습니다" in s.dual_row.desc.text() and not s.dual.isEnabled()
    svc.external = "Wi-Fi 2"                                         # 다시 꽂음
    ctl._mark_adapter_dirty()
    assert _pump(app, 10, lambda: "인식됨" in s.adapter_row.desc.text() and eng.dual_running())
    eng.stop_dual(wait=2)
    win._closing = True
    win.close()


def test_dual_locks_scan_features_and_restores_on_unplug():
    """예비 연결이 도는 동안 갈아타기 설정·탐색 측정은 자동으로 꺼짐, 저장값은 그대로라 외장을 뽑으면(예비 연결 멈춤) 원래대로 (11-23)."""
    svc = SimWifiService(delay=0.02, external="Wi-Fi 2")
    app, eng, win = _scan_window(svc)
    s = win.settings_scr
    win.prefs.set("switch/auto_search", True)
    s.search.setChecked(True)
    win.rail.settings.click()
    assert _pump(app, 10, lambda: s.dual.isEnabled())
    s.dual.click()
    assert _pump(app, 10, lambda: eng.dual_running() and win.scan.locked)
    assert not s.search.isChecked() and not s.search.isEnabled() and not s.auto.isEnabled()
    assert win.prefs.get("switch/auto_search")                       # 저장값은 그대로
    assert not win.scan.measure_btn.isEnabled() and win.scan.lock_note.isVisibleTo(win.scan)
    svc.external = None                                              # 외장을 뽑음 -> 예비 연결 멈춤 -> 원래대로
    win.ctl._mark_adapter_dirty()
    assert _pump(app, 10, lambda: not eng.dual_running() and not win.scan.locked)
    assert s.search.isChecked() and s.search.isEnabled() and s.auto.isEnabled()
    win._closing = True
    win.close()


def test_leftover_cleanup_on_start_and_replug():
    """지난번에 외장이 뽑혀 못 되돌린 설정: 앱을 켤 때 정리, 외장이 없으면 설정에 안내, 다시 꽂으면 정리 + 알림 (11-23)."""
    svc = SimWifiService(delay=0.02, external=None)
    svc.pending = {"metrics": 1, "profiles": 1}
    app, eng, win = _scan_window(svc)
    s = win.settings_scr
    assert _pump(app, 10, lambda: s.pending_left == 2 and win._adapter_seen is False)
    win.rail.settings.click()
    assert _pump(app, 10, lambda: "다시 꽂으면 원래대로" in s.adapter_row.desc.text())
    svc.external = "Wi-Fi 2"                                         # 다시 꽂음
    win.ctl._mark_adapter_dirty()
    assert _pump(app, 10, lambda: s.pending_left == 0 and svc.pending is None)
    assert "원래대로 돌렸습니다" in win.toast.text() and "인식됨" in s.adapter_row.desc.text()
    win._closing = True
    win.close()
