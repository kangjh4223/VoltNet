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
    assert rows[-1]["ssid"] == "Cafe_Free" and not rows[-1]["usable"] and rows[-1]["status"] == "비밀번호 필요"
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


def test_live_rows_and_summary():
    # 빠른 측정 중: 잴 목록 안에서 지금 줄 '측정 중…', 앞은 '측정 완료', 뒤는 '대기' (2026-11-25)
    svc = SimWifiService(delay=0)
    rows = SV.table(svc.scan())
    live = {"plan": ["SIM_WiFi", "SIM_WiFi_5G", "SIM_Hotspot"], "cur": "SIM_WiFi_5G"}
    by = {r["ssid"]: r for r in SV.live_rows(rows, live)}
    assert (by["SIM_WiFi"]["status"], by["SIM_WiFi_5G"]["status"], by["SIM_Hotspot"]["status"]) == \
        ("측정 완료", "측정 중…", "대기")
    assert by["SIM_WiFi_5G"]["tone"] == "ok" and by["SIM_Hotspot"]["tone"] == "muted"
    assert by["Cafe_Free"]["status"] == "비밀번호 필요"            # 잴 목록 밖은 그대로
    assert SV.live_summary(live) == ("2 / 3 측정 중 · SIM_WiFi_5G", 1 / 3)
    assert SV.live_summary({"plan": ["a", "b"], "cur": None}) == ("후보 2개 측정 준비 중…", 0.0)
    assert SV.live_summary(None) == ("", None)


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
    eng.experiment_running = lambda: True                            # 다른 창에서 실험 중이면 아무것도 안 함 (11-23)
    win._maybe_auto_search(types.SimpleNamespace(verdict=CONGESTION))
    assert eng.wifi_busy is None and svc.current == "SIM_WiFi"
    eng.experiment_running = lambda: False
    win._maybe_auto_search(types.SimpleNamespace(verdict=CONGESTION))
    assert _pump(app, 10, lambda: svc.current == "SIM_WiFi_5G" and eng.wifi_busy is None)
    svc.current = "SIM_WiFi"
    win._maybe_auto_search(types.SimpleNamespace(verdict=CONGESTION))   # 5분 안이라 다시 안 함
    assert eng.wifi_busy is None and svc.current == "SIM_WiFi"
    win._closing = True
    win.close()

def test_auto_search_skips_when_all_same_line_internal_only():
    """12-02: 회선 문제 + 내장만 + 기억상 후보가 모두 같은 회선이면 자동 탐색이 재지 않고 알림 (재면 끊김만 생김).
    후보를 빼지는 않으므로(11-21 결정) 빠른 측정을 직접 누르면 잰다. 판정은 자동 탐색이 넘김."""
    import types
    from netdiag.analysis.rules import CONGESTION, ISP
    svc = SimWifiService(delay=0.01, external=None)
    svc.same_line_only = ["SIM_WiFi_5G"]
    app, eng, win = _scan_window(svc)
    notes = []
    win.notify = lambda title, text, **k: notes.append(title) or True
    win.prefs.set("switch/auto_search", True)
    win._maybe_auto_search(types.SimpleNamespace(verdict=ISP))
    assert _pump(app, 5, lambda: notes and eng.wifi_busy is None)
    assert "갈아탈 곳이 없을 가능성이 높습니다" in notes and svc.current == "SIM_WiFi"
    win._auto_last = 0                                               # 5분 기다림 없이 다시
    notes.clear()
    win._maybe_auto_search(types.SimpleNamespace(verdict=CONGESTION))  # 회선 문제가 아니면 그대로 잼
    assert _pump(app, 5, lambda: "갈아탈 곳이 없을 가능성이 높습니다" not in notes and notes and eng.wifi_busy is None)
    assert "갈아탈 곳이 없을 가능성이 높습니다" not in notes
    win._closing = True
    win.close()


def test_request_measure_passes_verdict_after_stop():
    """진단을 멈춘 뒤에도 자동 탐색이 넘긴 판정으로 잰다 (예전엔 멈추면 판정이 사라져 원인 규칙이 안 먹었음)."""
    from netdiag.analysis.rules import ISP
    seen = {}
    svc = SimWifiService(delay=0.01, external=None)
    real = svc.measure

    def spy(verdict=None, *a, **k):
        seen["verdict"], seen["skip"] = verdict, k.get("skip_if_same_line")
        return real(verdict, *a, **k)
    svc.measure = spy
    app, eng, win = _scan_window(svc)
    assert eng.request_wifi_measure(verdict=ISP, skip_if_same_line=True)
    assert _pump(app, 5, lambda: eng.wifi_busy is None)
    assert seen == {"verdict": ISP, "skip": True}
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


def test_driverless_adapter_notice():
    """드라이버 없는 어댑터 (11-23): 꽂아도 Wi-Fi 목록에 안 뜸 → 장치 알림으로 다시 확인 → 설정 줄에 안내 + 알림 한 번,
    뽑으면 없어지고 다시 꽂으면 다시 알림. 외장이 인식되면 안내 안 함."""
    from netdiag.experimental.devices import parse_devices, problem_text
    lines = ["Error||UB91|USB\\VID_0CF3&PID_9271\\12345", "Error||UB91|USB\\VID_0CF3&PID_9271\\12345",
             "Error|Camera|Cam|USB\\VID_30C9&PID_00C2\\1", "OK||Fine|USB\\VID_0BDA&PID_8179\\1",
             "Unknown|Net|WLAN|USB\\VID_1234&PID_0001\\1", "Error||ACPI thing|ACPI\\PNP0C14\\1"]
    devs = parse_devices(lines)
    assert devs == [{"name": "UB91", "vendor": "Qualcomm Atheros", "vid_pid": "0CF3:9271"},
                    {"name": "WLAN", "vendor": None, "vid_pid": "1234:0001"}]
    assert "UB91 (Qualcomm Atheros), WLAN" in problem_text(devs) and problem_text([]) == ""
    svc = SimWifiService(delay=0.01)
    app, eng, win = _scan_window(svc)
    ctl, s = win.ctl, win.settings_scr
    toasts = []
    win.toast.show_text = lambda text, kind=None: toasts.append(text)
    svc.problems = [devs[0]]                                         # 꽂음 (드라이버 없음)
    ctl._mark_adapter_dirty()
    assert _pump(app, 10, lambda: "드라이버" in s.adapter_row.desc.text())
    assert "UB91" in s.adapter_row.desc.text() and sum("드라이버" in t for t in toasts) == 1
    ctl._mark_adapter_dirty()                                        # 같은 장치는 다시 안 알림
    assert _pump(app, 3, lambda: eng.wifi_busy is None) and sum("드라이버" in t for t in toasts) == 1
    svc.problems = []                                                # 뽑음
    ctl._mark_adapter_dirty()
    assert _pump(app, 10, lambda: "드라이버" not in s.adapter_row.desc.text())
    svc.problems = [devs[0]]                                         # 다시 꽂음 -> 다시 알림
    ctl._mark_adapter_dirty()
    assert _pump(app, 10, lambda: sum("드라이버" in t for t in toasts) == 2)
    svc.external = "Wi-Fi 2"                                         # 드라이버 설치 -> 인식됨, 안내 없음
    ctl._mark_adapter_dirty()
    assert _pump(app, 10, lambda: "인식됨" in s.adapter_row.desc.text())
    win._closing = True
    win.close()


def test_device_change_message():
    import ctypes
    from ctypes import wintypes
    from netdiag.ui.winframe import is_device_change
    m = wintypes.MSG()
    m.message, m.wParam = 0x0219, 0x0007
    assert is_device_change(ctypes.addressof(m))
    m.wParam = 0x8000                                                # 다른 장치 알림 종류
    assert not is_device_change(ctypes.addressof(m))
    m.message = 0x0001
    assert not is_device_change(ctypes.addressof(m))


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


def test_leftover_exit_node_notice_on_start():
    """지난번에 프로그램이 강제로 끝나 켜진 채 남은 출구 서버: 앱을 켤 때 끄고 알림 (12-03 최종 점검)."""
    svc = SimWifiService(delay=0.02, external="Wi-Fi 2")
    svc.pending = {"vpn": "sim-exit"}
    app, eng, win = _scan_window(svc)
    notes = []
    win.notify = lambda title, text, **k: notes.append(title) or True
    assert _pump(app, 10, lambda: "켜진 채 남은 출구 서버(sim-exit)를 껐습니다" in win.toast.text())
    assert notes == ["VPN 출구 서버를 껐습니다"] and svc.pending is None
    win._closing = True
    win.close()


def _row(scan, ssid, measured=None, share=False):
    return next(r for r in SV.table(scan, measured, share) if r["ssid"] == ssid)


def test_password_entry_flow():
    """비밀번호 입력 (11-23): 줄을 골라 비밀번호 적용 → 저장 → 다시 스캔하면 후보 → 측정에서 못 붙으면 지우고 다시 '비밀번호 필요'."""
    svc = SimWifiService(delay=0.01, external="Wi-Fi 2")
    svc.passwords = {"Neighbor_WiFi": "correct-horse"}
    app, eng, win = _scan_window(svc)
    win.rail.btns["scan"].click()
    assert _pump(app, 5, lambda: win.scan.scan is not None and eng.wifi_busy is None)
    row = _row(win.scan.scan, "Neighbor_WiFi")
    assert row["enter"] and row["status"] == "비밀번호 필요" and not row["usable"]
    assert not _row(win.scan.scan, "SIM_WiFi_5G")["enter"]
    item = [("Neighbor_WiFi", "rsna_psk")]
    win._ask_password = lambda ssids: "wrong-password"
    win.scan.passwordRequested.emit(item)
    assert _pump(app, 5, lambda: eng.wifi_busy is None and _row(win.scan.scan, "Neighbor_WiFi")["usable"])
    win.scan.measure_btn.click()
    assert _pump(app, 8, lambda: win.scan.measured is not None and eng.wifi_busy is None
                 and not _row(win.scan.scan, "Neighbor_WiFi")["usable"])
    row = _row(win.scan.scan, "Neighbor_WiFi", win.scan.measured)
    assert row["status"] == "연결 안 됨 · 입력한 비밀번호를 지웠습니다" and row["tone"] == "warn" and row["enter"]
    win._ask_password = lambda ssids: "correct-horse"               # 다시 입력 -> 측정됨
    win.scan.passwordRequested.emit(item)
    assert _pump(app, 5, lambda: eng.wifi_busy is None and _row(win.scan.scan, "Neighbor_WiFi")["usable"])
    win.scan.measure_btn.click()
    assert _pump(app, 8, lambda: win.scan.measured is not None and eng.wifi_busy is None)
    assert _row(win.scan.scan, "Neighbor_WiFi", win.scan.measured)["score"] == "80점"
    win._ask_password = lambda ssids: "short"                       # 형식 오류는 서비스도 거절 -> 화면에 이유
    win.scan.passwordRequested.emit(item)
    assert _pump(app, 5, lambda: eng.wifi_busy is None and "8자" in win.scan.reason.text())
    win._closing = True
    win.close()


def test_multi_select_and_menu():
    """여러 개 선택 (11-23 사용자): 클릭·Ctrl·Shift(·드래그는 같은 범위 선택) → 메뉴에 '비밀번호 입력 (N개)'·
    '저장된 Wi-Fi 와 같은 비밀번호' → 한꺼번에 적용. 로그인 Wi-Fi 만 고르면 이유만."""
    svc = SimWifiService(delay=0.01, external="Wi-Fi 2")
    svc.passwords = {"Neighbor_WiFi": "sim-phone-pw", "Shop_WiFi": "sim-phone-pw"}
    app, eng, win = _scan_window(svc)
    win.rail.btns["scan"].click()
    assert _pump(app, 5, lambda: win.scan.scan is not None and eng.wifi_busy is None)
    s = win.scan
    idx = {r["ssid"]: i for i, r in enumerate(s._rows)}
    assert s.apply_btn.isHidden()
    s.select_row(idx["Neighbor_WiFi"])
    assert s.selected == {"Neighbor_WiFi"} and not s.apply_btn.isHidden()
    s.select_row(idx["Neighbor_WiFi"])                               # 같은 줄 다시 = 해제
    assert not s.selected
    s.select_row(idx["Neighbor_WiFi"])
    s.select_row(idx["Shop_WiFi"], ctrl=True)
    assert s.selected == {"Neighbor_WiFi", "Shop_WiFi"} and s.apply_btn.text() == "비밀번호 적용 (2)"
    s.select_row(idx["SIM_WiFi_5G"])
    s.select_row(idx["Cafe_Free"], shift=True)                       # 범위: 저장된 것·로그인 Wi-Fi 도 섞임
    ok, _why = s.targets()
    assert {x for x, _ in ok} == {"Neighbor_WiFi", "Shop_WiFi"}      # 넣을 수 있는 것만
    items = s.menu_items()
    assert items[0][0] == "비밀번호 입력 (2개)…" and items[1][0] == "저장된 Wi-Fi 와 같은 비밀번호 (2개)"
    assert "SIM_Hotspot" in [t for t, _ in items[1][2]]
    dict(items[1][2])["SIM_Hotspot"]()                               # 메뉴: 핫스팟과 같은 비밀번호
    assert _pump(app, 5, lambda: eng.wifi_busy is None and _row(s.scan, "Shop_WiFi")["usable"]
                 and _row(s.scan, "Neighbor_WiFi")["usable"])
    assert not s.selected                                             # 적용 뒤 선택 해제
    s.measure_btn.click()
    assert _pump(app, 8, lambda: s.measured is not None and eng.wifi_busy is None)
    assert _row(s.scan, "Shop_WiFi", s.measured)["score"] == "60점"
    idx = {r["ssid"]: i for i, r in enumerate(s._rows)}
    s.select_row(idx["School"])
    items = s.menu_items()
    assert items[0][0] == "아이디·비밀번호 입력…" and items[0][1] is not None
    s.select_row(idx["SIM_WiFi_5G"])                                  # 이미 저장된 것만 고르면 이유만
    items = s.menu_items()
    assert "이미 저장" in items[0][0] and items[0][1] is None
    win._closing = True
    win.close()


def test_login_entry_flow():
    """아이디·비밀번호 Wi-Fi (11-23): '아이디·비밀번호 필요' → 입력 → 후보 → 틀리면 지움, 맞으면 측정됨."""
    svc = SimWifiService(delay=0.01, external="Wi-Fi 2")
    svc.logins = {"School": ("2024123", "school-pw")}
    app, eng, win = _scan_window(svc)
    win.rail.btns["scan"].click()
    assert _pump(app, 5, lambda: win.scan.scan is not None and eng.wifi_busy is None)
    s = win.scan
    row = _row(s.scan, "School")
    assert row["status"] == "아이디·비밀번호 필요" and row["login"] and not row["enter"]
    idx = {r["ssid"]: i for i, r in enumerate(s._rows)}
    s.select_row(idx["School"])
    s.select_row(idx["Neighbor_WiFi"], ctrl=True)                    # 섞어 고르면 두 항목 다
    texts = [t for t, _a, _s in s.menu_items()]
    assert texts[0] == "비밀번호 입력…" and "아이디·비밀번호 입력…" in texts and s.apply_btn.text() == "비밀번호 적용 (2)"
    toasts = []
    win.toast.show_text = lambda text, kind=None: toasts.append(text)
    win._ask_login = lambda ssids: ("2024123", "wrong")
    s.loginRequested.emit([("School", "wpa3_ent")])
    assert _pump(app, 5, lambda: eng.wifi_busy is None and _row(s.scan, "School")["usable"])
    assert any("아이디·비밀번호를 저장했습니다" in t for t in toasts)
    s.measure_btn.click()
    assert _pump(app, 8, lambda: s.measured is not None and eng.wifi_busy is None
                 and not _row(s.scan, "School")["usable"])
    assert _row(s.scan, "School", s.measured)["status"] == "연결 안 됨 · 입력한 아이디·비밀번호를 지웠습니다"
    win._ask_login = lambda ssids: ("2024123", "school-pw")
    s.loginRequested.emit([("School", "wpa3_ent")])
    assert _pump(app, 5, lambda: eng.wifi_busy is None and _row(s.scan, "School")["usable"])
    s.measure_btn.click()
    assert _pump(app, 8, lambda: s.measured is not None and eng.wifi_busy is None)
    assert _row(s.scan, "School", s.measured)["score"] == "55점"
    win._ask_login = lambda ssids: ("", "pw")                        # 아이디 없음 -> 서비스가 거절
    s.loginRequested.emit([("School", "wpa3_ent")])
    assert _pump(app, 5, lambda: eng.wifi_busy is None and "아이디" in s.reason.text())
    win._closing = True
    win.close()


def test_password_dialog():
    from netdiag.ui.app import make_app
    from netdiag.ui.screens.scan import PasswordDialog
    make_app()
    d = PasswordDialog(["A", "B"])
    d.edit.setText("short")
    d._save()
    assert not d.result() and "8자" in d.err.text()
    d.edit.setText("long-enough")
    d._save()
    assert d.result() and d.password() == "long-enough"
    d = PasswordDialog(["School"], login=True)                       # 아이디·비밀번호
    assert not d.user.isHidden() or d.user.parent() is not None
    d.edit.setText("pw")
    d._save()
    assert not d.result() and "아이디" in d.err.text()                # 비밀번호는 짧아도 됨, 아이디가 필요
    d.user.setText(" 2024123 ")
    d._save()
    assert d.result() and d.login() == ("2024123", "pw")


def test_share_setting_shows_sibling_rows():
    scan = {"rows": [
        {"ssid": "012345", "profile": "012345", "connected": True, "eligible": True, "auth": "rsna_psk",
         "best": {"bssid": "04:09:a5:0b:be:85", "rssi_dbm": -50, "band": "2.4"}, "prescore": 50.0},
        {"ssid": "012345_5G", "profile": None, "connected": False, "eligible": False, "auth": "rsna_psk",
         "reason": "저장된 비밀번호 없음", "best": {"bssid": "42:09:a5:0b:be:86", "rssi_dbm": -55, "band": "5"},
         "prescore": 60.0}]}
    off, on = _row(scan, "012345_5G"), _row(scan, "012345_5G", share=True)
    assert off["status"] == "비밀번호 필요" and not off["usable"]
    assert on["status"] == "'012345' 비밀번호로 시도" and on["usable"]


def test_measure_failure_reasons_are_short():
    scan = SimWifiService(delay=0).scan()
    m = {"results": [{"ssid": "SIM_Hotspot", "connect_ok": False, "postscore": None,
                      "note": "측정 어댑터가 이 보안 방식(WPA3-Enterprise)을 지원하지 않아요"}], "decision": {}}
    row = _row(scan, "SIM_Hotspot", m)
    assert row["status"] == "외장 어댑터 미지원 (WPA3-Enterprise)" and row["tone"] == "warn"


def test_refresh_icon_spins_while_scanning():
    # 새로고침을 누르면 찾는 동안 ↻ 가 돌고, 목록이 오면 제자리로 (2026-11-25)
    from netdiag.config import load_config
    from netdiag.engine import Engine
    from netdiag.probes.sim import SimProbeSet
    from netdiag.storage.db import Storage
    from netdiag.ui.app import build, make_app
    app = make_app()
    cfg = {**load_config(), "llm": {"provider": "none"}}
    svc = SimWifiService(delay=0.4)
    eng = Engine(Storage(":memory:"), cfg, lambda: SimProbeSet("normal", seed=1), wifi=svc)
    ctl, win = build(eng, cfg, sim=True, baseline_sec=30)
    win.show()
    win.rail.btns["scan"].click()
    assert _pump(app, 5, lambda: win.scan.scan is not None and eng.wifi_busy is None)
    assert _pump(app, 3, lambda: not win.scan._spin.isActive())      # 처음 자동 스캔의 돌기가 제자리에서 멈춤
    win.scan.refresh.click()
    assert win.scan._spin.isActive() and win.scan.refresh.toolTip() == "새로고침 중"
    assert _pump(app, 1, lambda: win.scan._angle != 0)                 # 실제로 돌고 있음
    assert _pump(app, 5, lambda: eng.wifi_busy is None)
    assert _pump(app, 3, lambda: not win.scan._spin.isActive())      # 원래 모양까지 마저 돌고 멈춤
    assert win.scan._angle == 0 and win.scan.refresh.toolTip() == "새로고침"
    win._closing = True
    win.close()


def test_spin_stops_exactly_at_original_shape():
    from netdiag.ui.screens.scan import SPIN_STEP, spin_next
    assert spin_next(0, False) == (SPIN_STEP, False)
    assert spin_next(354, False)[0] == (354 + SPIN_STEP) % 360
    for start in (5.0, 100.0, 270.0, 359.5):          # 어디서 멈춰도
        a, done, steps, last = start, False, [], None
        while not done:
            a, done = spin_next(a, True)
            if not done:
                steps.append(a - (last if last is not None else start))
                last = a
            assert len(steps) < 200
        assert a == 0.0                                   # 원래 모양(0°)에서 멈춤, 되돌아가지 않음
        assert all(x > 0 for x in steps)                  # 늘 앞으로만
        if len(steps) >= 3:
            assert steps[-1] <= steps[0]                  # 끝으로 갈수록 느려짐


def test_measure_progress_shows_on_top_and_in_rows():
    # 빠른 측정 버튼은 머리줄(↻ 옆), 진행은 위쪽 요약 + 진행 바 + 줄 상태, 끝나면 사라짐 (2026-11-25)
    from netdiag.config import load_config
    from netdiag.engine import Engine
    from netdiag.probes.sim import SimProbeSet
    from netdiag.storage.db import Storage
    from netdiag.ui.app import build, make_app
    app = make_app()
    cfg = {**load_config(), "llm": {"provider": "none"}}
    svc = SimWifiService(delay=0.3, external="Wi-Fi 2")
    eng = Engine(Storage(":memory:"), cfg, lambda: SimProbeSet("normal", seed=1), wifi=svc)
    ctl, win = build(eng, cfg, sim=True, baseline_sec=30)
    win.show()
    win.rail.btns["scan"].click()
    sc = win.scan
    assert _pump(app, 5, lambda: sc.scan is not None and eng.wifi_busy is None)
    head_y = sc.measure_btn.mapTo(sc, sc.measure_btn.rect().topLeft()).y()
    grid_y = sc.grid_box.mapTo(sc, sc.grid_box.rect().topLeft()).y()
    assert head_y < grid_y                                           # 버튼이 목록 위
    sc.measure_btn.click()
    assert _pump(app, 5, lambda: any(r["status"] == "측정 중…" for r in sc._rows))
    assert sc.bar.isVisibleTo(sc) and "측정 중 ·" in sc.progress.text()
    app.processEvents()
    assert sc.progress.mapTo(sc, sc.progress.rect().topLeft()).y() <         sc.grid_box.mapTo(sc, sc.grid_box.rect().topLeft()).y()      # 진행도 목록 위
    assert _pump(app, 8, lambda: sc.measured is not None and eng.wifi_busy is None)
    assert sc.live is None and not sc.bar.isVisibleTo(sc)
    assert not any(r["status"] in ("측정 중…", "대기") for r in sc._rows)
    assert sc.switch_btn.isVisibleTo(sc)
    assert sc.switch_btn.mapTo(sc, sc.switch_btn.rect().topLeft()).y() < \
        sc.grid_box.mapTo(sc, sc.grid_box.rect().topLeft()).y()      # 갈아타기도 목록 위
    win._closing = True
    win.close()


def test_rail_click_animates_screen_and_pill():
    # 왼쪽 바를 누르면 0.2초 동안 화면이 겹쳐 바뀌고(덮는 그림) 고른 칸 바탕이 미끄러짐 → 끝나면 진짜 화면·새 칸 (2026-11-25)
    from netdiag.config import load_config
    from netdiag.engine import Engine
    from netdiag.probes.sim import SimProbeSet
    from netdiag.storage.db import Storage
    from netdiag.ui.app import build, make_app
    from netdiag.ui.main_window import ScreenFade
    app = make_app()
    cfg = {**load_config(), "llm": {"provider": "none"}}
    eng = Engine(Storage(":memory:"), cfg, lambda: SimProbeSet("normal", seed=1), wifi=SimWifiService(delay=0))
    ctl, win = build(eng, cfg, sim=True, baseline_sec=30)
    assert win.anim_ms == 0                                          # 테스트·캡처는 끔
    win.show()
    _pump(app, 0.3, lambda: False)
    win.rail.btns["scan"].click()                                    # 꺼져 있으면 바로 바뀜
    assert win._fade is None and win.stack.currentWidget() is win.scan and not win.rail.sliding()
    _pump(app, 3, lambda: eng.wifi_busy is None)
    win.anim_ms = 200
    win.rail.btns["home"].click()                                    # 위 칸으로
    assert isinstance(win._fade, ScreenFade) and win._fade.dir == -1 and win.rail.sliding()
    start = win.rail.pill_rect()
    win._fade._step(0.5)                                             # 하이라이트는 화면 전환과 같은 진행값으로 움직임
    mid = win.rail.pill_rect()
    end = type(mid)(win.rail.btns["home"].geometry())
    assert abs(mid.y() - (start.y() + end.y()) / 2) < 0.01
    win._fade._step(0.0)
    assert win.rail.presence(win.rail.btns["scan"]) == 1.0 and win.rail.presence(win.rail.btns["home"]) == 0.0
    win._fade._step(1.0)                                             # 아이콘·글자색도 바탕을 따라 (끝나면 새 칸이 남색)
    assert win.rail.presence(win.rail.btns["home"]) == 1.0 and win.rail.presence(win.rail.btns["scan"]) == 0.0
    assert win.stack.currentWidget() is win.home                     # 진짜 화면은 바로 바뀌어 있음 (위에 그림만 덮음)
    win.rail.btns["base"].click()                                    # 빠르게 연달아: 하던 전환은 끝내고 새로
    assert win._fade is not None and win._fade.dir == 1
    assert _pump(app, 2, lambda: win._fade is None and not win.rail.sliding())
    assert win.stack.currentWidget() is win.first
    b = win.rail.btns["base"]
    assert win.rail.pill_rect() == type(win.rail.pill_rect())(b.geometry())   # 고른 칸 바탕이 새 칸에 딱 멈춤
    win._closing = True
    win.close()


def test_rail_highlight_moves_on_real_mouse_click():
    # 마우스로 누르면 Qt 가 클릭 신호 전에 버튼을 바로 다시 그림 → 예전엔 그때 출발 칸을 잃어 하이라이트가 그냥 넘어갔음 (11-25)
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from netdiag.config import load_config
    from netdiag.engine import Engine
    from netdiag.probes.sim import SimProbeSet
    from netdiag.storage.db import Storage
    from netdiag.ui.app import build, make_app
    app = make_app()
    cfg = {**load_config(), "llm": {"provider": "none"}}
    eng = Engine(Storage(":memory:"), cfg, lambda: SimProbeSet("normal", seed=1), wifi=SimWifiService(delay=0))
    ctl, win = build(eng, cfg, sim=True, baseline_sec=30)
    win.show()
    _pump(app, 0.3, lambda: False)
    r = win.rail
    home = r.btns["home"]
    QTest.mouseClick(home, Qt.LeftButton, Qt.NoModifier, home.rect().center())
    _pump(app, 3, lambda: eng.wifi_busy is None)
    win.anim_ms = 200
    base = r.btns["base"]
    QTest.mousePress(base, Qt.LeftButton, Qt.NoModifier, base.rect().center())
    QTest.mouseRelease(base, Qt.LeftButton, Qt.NoModifier, base.rect().center())
    assert r.sliding() and r.presence(home) == 1.0 and r.presence(base) == 0.0   # 출발 = 홈, 새 칸은 아직 안 칠함
    assert _pump(app, 2, lambda: not r.sliding() and win._fade is None)
    assert r.presence(base) == 1.0 and r.presence(home) == 0.0
    win._closing = True
    win.close()


def test_login_fills_band_siblings():
    """아이디·비밀번호를 한 번 넣으면 같은 이름의 다른 대역에도 (12-02). 이미 넣은 곳은 건드리지 않음."""
    svc = SimWifiService(delay=0.01, external="Wi-Fi 2")
    school = next(r for r in SimWifiService.ROWS if r["ssid"] == "School")
    svc.ROWS = SimWifiService.ROWS + [dict(school, ssid="School_5G", best={"rssi_dbm": -58, "band": "5", "channel": 40})]
    app, eng, win = _scan_window(svc)
    win.rail.btns["scan"].click()
    assert _pump(app, 5, lambda: win.scan.scan is not None and eng.wifi_busy is None)
    asked = []
    win._ask_login = lambda ssids, extra=(): (asked.append(list(extra)), ("2024123", "pw", True))[1]
    win.scan.loginRequested.emit([("School", "wpa3_ent")])
    assert _pump(app, 5, lambda: eng.wifi_busy is None and "School_5G" in getattr(svc, "entered", {}))
    assert asked == [["School_5G"]] and svc.entered["School_5G"] == ("2024123", "pw")
    svc.entered["School_5G"] = ("old", "kept")                       # 이미 있는 다른 대역은 그대로
    win._ask_login = lambda ssids, extra=(): ("2024123", "pw2", True)
    win.scan.loginRequested.emit([("School", "wpa3_ent")])
    assert _pump(app, 5, lambda: eng.wifi_busy is None and svc.entered["School"] == ("2024123", "pw2"))
    assert svc.entered["School_5G"] == ("old", "kept")
    win._closing = True
    win.close()


def test_login_dialog_sibling_checkbox():
    from netdiag.ui.app import make_app
    from netdiag.ui.screens.scan import PasswordDialog
    make_app()
    d = PasswordDialog(["School"], login=True, extra=["School_5G"])
    assert d.also is not None and d.include_extra() and "School_5G" in d.also.text()
    d.also.setChecked(False)
    assert not d.include_extra()
    assert PasswordDialog(["School"], login=True).also is None


def test_vpn_watch_toggle_runs_and_reports():
    """VPN 감시 (설정 'VPN', 12-03): 서버 목록 → 켜면 돌고 상태를 보여 줌, 넘김·복귀를 알림 + 판정 기록,
    도는 동안 예비 연결·탐색 측정은 막음, 끄면 멈춤. 켜기는 저장하지 않음 (서버만 기억)."""
    svc = SimWifiService(delay=0.05, external="Wi-Fi 2")
    svc.vpn_script = [("base", {"gw": 3, "srv": 40, "ext": 45}),
                      ("poll", {"state": "primary"}),
                      ("switch", {"done": True, "state": "try_switch"}),
                      ("poll", {"state": "backup"}),
                      ("return", {"done": True, "state": "try_return"})]
    app, eng, win = _scan_window(svc)
    win.rail.settings.click()
    s = win.settings_scr
    assert _pump(app, 3, lambda: s.vpn.isEnabled() and s.selected_vpn_server() == "sim-exit")
    assert win.prefs.get("vpn/server") == "sim-exit"
    assert "(꺼짐)" in s.vpn_combo.itemText(1)                       # 꺼진 서버는 보이지만 못 고름
    s.vpn.click()
    assert _pump(app, 3, eng.vpn_running) and s.vpn.isChecked()
    assert _pump(app, 3, lambda: not s.dual.isEnabled() and win.scan.locked)    # 같은 외장을 쓰는 기능은 막음
    titles = lambda: [e[1] for e in win.diag.timeline.entries]
    assert _pump(app, 5, lambda: "VPN: 예비 Wi-Fi 로 넘김" in titles() and "VPN: 원래 Wi-Fi 로 복귀" in titles())
    assert "sim-exit" in s.vpn_row.desc.text()
    assert not eng.request_wifi_measure() and not eng.start_dual()
    s.vpn.click()                                                    # 끄기
    assert _pump(app, 3, lambda: not eng.vpn_running() and not s.vpn.isChecked() and s.dual.isEnabled())
    assert _pump(app, 3, lambda: not win.scan.locked)
    win._closing = True
    win.close()


def test_vpn_while_dual_runs_asks_then_turns_dual_off():
    """예비 연결이 켜져 있어도 VPN 감시를 누를 수 있고, 묻고 나서 예비 연결을 끈 뒤 켬 (12-03 사용자: 툴팁에만 이유가 있어
    왜 안 켜지는지 몰랐음, VPN 감시는 예비 연결 없이 외장을 바로 씀). 취소면 그대로. Engine 은 둘을 동시에 안 돌림."""
    svc = SimWifiService(delay=0.05, external="Wi-Fi 2")
    app, eng, win = _scan_window(svc)
    win.rail.settings.click()
    s = win.settings_scr
    assert _pump(app, 3, lambda: s.dual.isEnabled() and s.selected_vpn_server())
    s.dual.click()
    assert _pump(app, 3, lambda: eng.dual_running() and s.vpn.isEnabled()
                 and "VPN 감시를 켜면 예비 연결은 꺼집니다" in s.vpn_row.desc.text())   # 이유를 보이는 글씨로
    assert not eng.start_vpn("sim-exit")                             # Engine 은 동시에 안 돌림
    asked = []
    win._ask = lambda *a, **k: asked.append(a) or False              # 취소
    s.vpn.click()
    assert asked and eng.dual_running() and not eng.vpn_running() and not s.vpn.isChecked()
    win._ask = lambda *a, **k: True                                  # 예비 연결 끄고 켜기
    s.vpn.click()
    assert _pump(app, 5, lambda: not eng.dual_running() and eng.vpn_running())
    assert not win.prefs.get("switch/dual") and not s.dual.isChecked() and s.vpn.isChecked()
    eng.stop_vpn(wait=2)
    win._closing = True
    win.close()


def test_vpn_needs_external_and_stops_when_unplugged():
    """VPN 감시는 외장으로 넘기는 기능이라 외장이 있어야 켤 수 있고, 도중에 뽑으면 멈춤 (12-03 사용자). 다시 꽂아도 자동으로 안 켬."""
    svc = SimWifiService(delay=0.02, external=None)
    app, eng, win = _scan_window(svc)
    ctl, s = win.ctl, win.settings_scr
    win.rail.settings.click()
    assert _pump(app, 5, lambda: s.selected_vpn_server() == "sim-exit" and "인식되지 않음" in s.adapter_row.desc.text())
    assert not s.vpn.isEnabled() and "외장 어댑터가 인식될 때만" in s.vpn_row.desc.text()
    win._vpn(True)                                                   # 화면을 거치지 않고 눌러도 켜지 않음
    assert not eng.vpn_running() and "인식되지 않아" in s.vpn_row.desc.text()
    svc.external = "Wi-Fi 2"                                         # 꽂음
    ctl._mark_adapter_dirty()
    assert _pump(app, 10, lambda: s.vpn.isEnabled())
    s.vpn.click()
    assert _pump(app, 5, eng.vpn_running)
    svc.external = None                                              # 도는 중에 뽑음
    ctl._mark_adapter_dirty()
    assert _pump(app, 10, lambda: not eng.vpn_running() and "빠져 자동 넘기기를 멈췄습니다" in s.vpn_row.desc.text())
    assert not s.vpn.isEnabled() and not s.vpn.isChecked()
    # 서버는 살아 있으니 VPN 은 켜 둠 (12-03 사용자 결정): 'VPN 켜짐 (감시 멈춤)' + [VPN 끄기], 메인 측정은 계속 막음
    assert "계속 켜져 있습니다" in s.vpn_row.desc.text() and eng.vpn_kept() == "sim-exit" and svc.vpn_on == "sim-exit"
    assert s.vpn_kept_row.isVisibleTo(s) and "sim-exit" in s.vpn_kept_row.desc.text()
    import pytest
    with pytest.raises(RuntimeError, match="VPN 이 켜져 있어"):
        eng._require_no_vpn("진단")
    svc.external = "Wi-Fi 2"                                         # 다시 꽂아도 자동으로 켜지 않음
    ctl._mark_adapter_dirty()
    assert _pump(app, 10, lambda: s.vpn.isEnabled()) and not eng.vpn_running() and eng.vpn_kept() == "sim-exit"
    s.vpn_off_btn.click()                                            # [VPN 끄기]
    assert _pump(app, 5, lambda: eng.vpn_kept() is None and not s.vpn_kept_row.isVisibleTo(s))
    assert svc.vpn_on is None
    eng._require_no_vpn("진단")                                       # 이제 막지 않음
    win._closing = True
    win.close()


def test_vpn_tray_and_windows_notices():
    """VPN 감시와 알림 영역 (12-03 사용자): 마우스를 올리면 둘째 줄에 VPN 감시 상태, 메뉴 'VPN 감시 끄기'(도는 중만),
    창을 안 볼 때 넘김·복귀·넘기지 못함·멈춤을 Windows 알림으로."""
    from netdiag.ui.tray import Tray
    svc = SimWifiService(delay=0.05, external="Wi-Fi 2")
    svc.vpn_script = [("poll", {"state": "primary"}),
                      ("switch", {"done": False, "can_switch": True}),       # 넘기지 못함
                      ("switch", {"done": True, "can_switch": True}),
                      ("poll", {"state": "backup"}),
                      ("return", {"done": True})]
    app, eng, win = _scan_window(svc)
    tray = Tray(win, app.windowIcon())
    win.attach_tray(tray)
    notes = []
    tray.notify = lambda title, msg, kind=None: notes.append(title)
    win.should_notify = lambda: True                                 # 창을 안 보고 있는 것처럼
    assert not tray.act_vpn.isVisible() and "VPN" not in tray.icon.toolTip()
    win.rail.settings.click()
    s = win.settings_scr
    assert _pump(app, 3, lambda: s.vpn.isEnabled())
    s.vpn.click()
    assert _pump(app, 3, lambda: tray.act_vpn.isVisible() and "VPN 감시 · " in tray.icon.toolTip())
    assert _pump(app, 5, lambda: "VPN: 원래 Wi-Fi 로 복귀" in notes)
    assert notes[:3] == ["VPN: 예비로 넘기지 못했습니다", "VPN: 예비 Wi-Fi 로 넘김", "VPN: 원래 Wi-Fi 로 복귀"]
    assert "예비 사용 중" in tray.icon.toolTip() or "지켜보는 중" in tray.icon.toolTip()
    tray.stop_vpn()                                                  # 메뉴 'VPN 감시 끄기'
    assert _pump(app, 3, lambda: not eng.vpn_running() and not tray.act_vpn.isVisible()
                 and "VPN" not in tray.icon.toolTip() and not s.vpn.isChecked())
    win._closing = True
    win.close()
    tray.remove()


def test_vpn_stop_error_sends_windows_notice():
    svc = SimWifiService(delay=0.05, external="Wi-Fi 2")
    svc.SIM_VPN_SERVERS = [{"name": "sim-exit", "online": True, "os": "linux"}]
    app, eng, win = _scan_window(svc)
    notes = []
    win.notify = lambda title, text, **k: notes.append((title, k.get("warn"))) or True
    win.rail.settings.click()
    s = win.settings_scr
    assert _pump(app, 3, lambda: s.vpn.isEnabled())
    svc.SIM_VPN_SERVERS = [{"name": "sim-exit", "online": False, "os": "linux"}]   # 켜는 사이 서버가 꺼짐
    s.vpn.click()
    assert _pump(app, 3, lambda: ("VPN 감시를 멈췄습니다", True) in notes and "멈춤" in s.vpn_row.desc.text())
    win._closing = True
    win.close()


def test_vpn_and_main_measurement_block_each_other():
    """VPN 감시와 기준점 측정·진단은 함께 못 씀 (12-03 사용자 결정): 출구 서버를 켜면 메인 측정의 외부·통신사 ping 이 막혀
    틀린 기준점이 저장되고 진단이 오판함. 감시 중에는 시작 버튼을 막고 이유를 보이고 Engine 도 거절, 측정 중에는 감시를 못 켬."""
    from netdiag.engine import DIAGNOSIS, IDLE
    svc = SimWifiService(delay=0.05, external="Wi-Fi 2")
    app, eng, win = _scan_window(svc)
    ctl, s = win.ctl, win.settings_scr
    win.rail.settings.click()
    assert _pump(app, 3, lambda: s.vpn.isEnabled())
    s.vpn.click()
    assert _pump(app, 3, lambda: eng.vpn_running() and not win.home.diag_btn.isEnabled())
    assert "VPN 감시 중에는 진단할 수 없습니다" in win.home.lock_lb.text()
    assert not win.idle.btn.isEnabled() and "VPN 감시 중" in win.idle.lock_lb.text()
    win.first.name_edit.setText("집")
    assert not win.first.start_btn.isEnabled() and "VPN 감시 중에는 기준점" in win.first.lock_lb.text()
    for start in (lambda: eng.start_diagnosis(), lambda: eng.start_baseline("집")):   # 화면을 거치지 않아도 거절
        with pytest.raises(RuntimeError, match="VPN 감시 중"):
            start()
    assert eng.state == IDLE and not eng.storage.list_sessions()
    s.vpn.click()                                                    # 끄면 풀림
    assert _pump(app, 3, lambda: not eng.vpn_running() and win.home.diag_btn.isEnabled() and win.idle.btn.isEnabled())
    assert win.first.start_btn.isEnabled() and not win.home.lock_lb.text()
    ctl.start_diagnosis(None)                                        # 진단 중에는 감시를 못 켬
    assert _pump(app, 5, lambda: eng.state == DIAGNOSIS)
    assert not eng.start_vpn("sim-exit")
    s.vpn.click()
    assert not eng.vpn_running() and not s.vpn.isChecked() and "진단 중에는 VPN 감시를 켤 수 없습니다" in s.vpn_row.desc.text()
    ctl.stop()
    assert _pump(app, 8, lambda: eng.state == IDLE)
    win._closing = True
    win.close()

def test_vpn_watch_only_and_alert_notices():
    """넘길 수 없는 상태와 넘기지 않은 문제를 알림 (12-03 최종 점검): 시작할 때 '예비로 넘길 수 없습니다' + 상태 줄 '예비 없음',
    문제로 판단했지만 넘길 곳이 없으면 '넘기지 않았습니다', 예비가 죽어 바로 돌아온 복귀는 이유를 붙임."""
    svc = SimWifiService(delay=0.05, external="Wi-Fi 2")
    svc.vpn_start = {"backup": None, "backup_ssid": None, "no_backup": "외장 어댑터(Wi-Fi 2)가 Wi-Fi 에 연결되어 있지 않습니다"}
    svc.vpn_script = [("poll", {"state": "primary"}),
                      ("alert", {"kind": "line", "kind_ko": "지금 Wi-Fi 의 회선 문제", "why": svc.vpn_start["no_backup"]}),
                      ("return", {"done": True, "forced": True})]
    app, eng, win = _scan_window(svc)
    notes = []
    win.notify = lambda title, text, **k: notes.append((title, text, k.get("warn"))) or True
    win.rail.settings.click()
    s = win.settings_scr
    assert _pump(app, 3, lambda: s.vpn.isEnabled())
    s.vpn.click()
    assert _pump(app, 5, lambda: len(notes) >= 3)
    assert notes[0][0] == "VPN 감시: 예비로 넘길 수 없습니다" and "연결되어 있지 않습니다" in notes[0][1] and notes[0][2]
    assert notes[1][0] == "VPN: 회선이 나쁘지만 넘기지 않았습니다" and "지금 Wi-Fi 의 회선 문제로 보입니다" in notes[1][1]
    assert notes[2][1] == "예비 Wi-Fi 가 응답하지 않아 원래 Wi-Fi 로 되돌렸습니다."
    assert "예비 없음 (넘기지 않음)" in s.vpn_row.desc.text()
    assert "VPN: 회선이 나쁘지만 넘기지 않았습니다" in [e[1] for e in win.diag.timeline.entries]
    eng.stop_vpn(wait=2)
    win._closing = True
    win.close()
