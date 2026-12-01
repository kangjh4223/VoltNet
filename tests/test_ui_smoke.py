"""화면 생성·연결 확인 (화면 없이 offscreen). PySide6 가 없으면 건너뛴다."""
import os
import re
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
    assert win.first.name_edit.text() == ""                             # 이름은 미리 채우지 않음 (11-20)
    assert not win.first.start_btn.isEnabled()                          # 이름을 쓰기 전에는 측정 시작 안 됨
    win.first.name_edit.setText("도서관 저녁")
    assert win.first.start_btn.isEnabled()
    win.show_new_baseline()
    assert win.first.name_edit.text() == ""                             # 들어올 때마다 빈칸
    names = []
    win.first.startBaseline.connect(names.append)
    win.first.name_edit.setText("  도서관 저녁  ")
    win.first._start()
    assert names == ["도서관 저녁"]                                      # 앞뒤 공백만 정리
    win.close()


def test_home_combo_defaults_to_auto_and_can_change(app):
    from netdiag.models import NetworkInfo
    eng, ctl, win = _window(app)
    h = win.home
    ov = [{"name": "집 오후", "ssid": "Home", "measured_at": time.time(), "time_slot": "오후", "stats": {}},
          {"name": "집 저녁", "ssid": "Home", "measured_at": time.time() - 9000, "time_slot": "저녁", "stats": {}},
          {"name": "카페", "ssid": "Cafe", "measured_at": time.time(), "time_slot": "오전", "stats": {}}]
    match = {"baseline": {"name": "집 오후", "measured_at": time.time() * 1000, "time_slot": "오후"}, "exact": True}
    h.refresh(ov, match, NetworkInfo(ssid="Home"), None, None)
    assert h.combo.currentData() == "집 오후" and "자동" in h.combo.currentText()
    assert [h.combo.itemData(i) for i in range(h.combo.count())] == ["집 오후", "집 저녁", "카페"]
    assert "다른 Wi-Fi" in h.combo.itemText(2)
    got = []
    h.startDiagnosis.connect(got.append)
    h.combo.setCurrentIndex(1)
    h._picked(1)
    h.refresh(ov, match, NetworkInfo(ssid="Home"), None, None)          # 새로 그려도 고른 것 유지
    assert h.combo.currentData() == "집 저녁"
    h.diag_btn.click()
    assert got == ["집 저녁"]
    h.refresh(ov, {"baseline": None, "exact": False}, NetworkInfo(ssid="Other"), None, None)
    assert h.combo.itemData(0) is None and "일반 기준값" in h.combo.itemText(0)
    win.close()


def test_home_remove_button_hides_baseline_after_confirm(app, monkeypatch):
    from netdiag.baseline.service import compute_baseline
    from netdiag.config import time_slot
    from netdiag.probes.sim import generate
    st = Storage(":memory:")
    for name in ("카페 오후", "집 오후"):
        sid = st.create_session("baseline", CFG, place=name.split()[0])
        items, _ = generate([("normal", 600)], time.time() - 3000, seed=1)
        st.insert_items(sid, items)
        res = compute_baseline(st.load_items(sid), CFG)
        st.finish_session(sid, "completed", availability=res.availability)
        bid = st.save_baseline(name, name.split()[0], time_slot(time.time()), "주말", "SIM_WiFi", sid,
                               res.stats, res.availability)
    st.add_label(st.create_session("diagnosis", CFG, baseline_id=bid), 0, 1, "normal", "정상")   # 집 오후 = 실험
    eng, ctl, win = _window(app, st)
    assert win.stack.currentWidget() is win.home
    btns = {b.toolTip(): b for b, _ in win.home.remove_btns}
    assert set(btns) == {"목록에서 삭제", "실험에 사용된 기준점은 삭제할 수 없습니다"}
    assert not btns["실험에 사용된 기준점은 삭제할 수 없습니다"].isEnabled()

    asked = []
    monkeypatch.setattr(win, "_ask", lambda *a, **k: asked.append(a) or False)    # 취소
    btns["목록에서 삭제"].click()
    assert asked and "카페 오후" in asked[0][1] and not st.get_baseline("카페 오후")["hidden"]
    monkeypatch.setattr(win, "_ask", lambda *a, **k: True)                       # 지우기
    btns["목록에서 삭제"].click()
    assert st.get_baseline("카페 오후")["hidden"] == 1
    assert [b["name"] for b in eng.baseline_overview()] == ["집 오후"] and len(win.home.remove_btns) == 1
    win.home.set_busy(True)
    win.home.set_busy(False)
    assert not win.home.remove_btns[0][0].isEnabled()                            # 실험 기준은 계속 잠김
    win.close()


def test_graphs_always_visible_without_toggle(app, tmp_path):
    """11-22: 그래프 숨기기 버튼 삭제 -> 그래프는 늘 보임. 예전에 '숨김'으로 저장해 둔 값이 있어도 안 읽음."""
    from PySide6.QtCore import QSettings
    from netdiag.ui.screens.diagnosis import DiagnosisScreen
    settings = QSettings(str(tmp_path / "ui.ini"), QSettings.IniFormat)
    settings.setValue("diagnosis/graphs_hidden", True)
    d = DiagnosisScreen(CFG, None, settings)
    d.show()
    assert not hasattr(d, "graph_btn")
    assert not any(g.plot.isHidden() for g in d.graphs.values())
    assert not any(c.graph.isHidden() for c in d.cards.values()) and not d.legend.isHidden()
    d.close()


def test_every_metric_has_info_tooltip(app):
    """판정 지표마다 제목 옆 ⓘ + 쉬운 설명 (마우스를 올리거나 누르면)."""
    from netdiag.ui import text as T
    from netdiag.ui.screens.diagnosis import DiagnosisScreen
    from netdiag.ui.widgets.metrics_panel import CARDS, GRAPHS
    d = DiagnosisScreen(CFG, None, None)
    widgets = {**{m: d.graphs[m] for m, _ in GRAPHS}, **{m: d.cards[m] for m in CARDS}}
    assert set(widgets) == set(T.METRIC_HELP)
    for m, w in widgets.items():
        assert w.info is not None and T.METRIC_HELP[m] in w.info.toolTip()
        assert "재는 방법: " + T.metric_how(m) in w.info.toolTip()
        assert T.METRIC_HELP[m].endswith("다.")                       # 11-21: 간결한 '~합니다' 체 (한 문장)
    d.close()


def test_home_table_pagination(app):
    from netdiag.models import NetworkInfo
    eng, ctl, win = _window(app)
    h = win.home
    now = time.time()
    ov = [{"name": f"기준 {i}", "ssid": "Home" if i == 7 else "Other", "measured_at": now - i * 3600,
           "time_slot": "오후", "stats": {}} for i in range(12)]
    match = {"baseline": {"name": "기준 7", "measured_at": (now - 7 * 3600) * 1000, "time_slot": "오후"}, "exact": True}
    h.refresh(ov, match, NetworkInfo(ssid="Home"), None, None)
    names = lambda: [r["name"] for r in VM_rows(h)]
    assert names() == ["기준 7", "기준 0", "기준 1", "기준 2", "기준 3"]   # 현재 위치가 맨 앞 (즐겨찾기 없음)
    assert h.pager.isVisibleTo(h) and sorted(h.page_btns) == [1, 2, 3]
    assert h.page_btns[1].isChecked() and not h.prev_btn.isEnabled() and h.next_btn.isEnabled()
    assert h.combo.count() == 12                                         # 드롭다운은 전부
    full = h.grid_box.minimumHeight()
    h.next_btn.click()
    assert h.page == 2 and names() == ["기준 4", "기준 5", "기준 6", "기준 8", "기준 9"]
    h.page_btns[3].click()
    assert h.page == 3 and names() == ["기준 10", "기준 11"] and not h.next_btn.isEnabled()
    assert h.grid_box.minimumHeight() == full > 0                       # 마지막 페이지가 짧아도 표 높이 그대로
    h.refresh(ov, match, NetworkInfo(ssid="Home"), None, None)           # 새로 그려도 보던 페이지 그대로
    assert h.page == 3
    h.refresh(ov[:8], match, NetworkInfo(ssid="Home"), None, None)       # 줄이 줄면(숨기기) 마지막 페이지로 당김
    assert h.page == 2 and h.pages == 2
    h.refresh(ov[:3], match, NetworkInfo(ssid="Home"), None, None)       # 5개 이하면 페이지 버튼 없음
    assert h.page == 1 and not h.pager.isVisibleTo(h) and len(h.remove_btns) == 3
    win.close()


def test_home_star_moves_baseline_to_top(app):
    from netdiag.baseline.service import compute_baseline
    from netdiag.config import time_slot
    from netdiag.probes.sim import generate
    st = Storage(":memory:")
    for name in ("오래된 기준", "가운데 기준", "최근 기준"):
        sid = st.create_session("baseline", CFG, place=name.split()[0])
        items, _ = generate([("normal", 600)], time.time() - 3000, seed=1)
        st.insert_items(sid, items)
        res = compute_baseline(st.load_items(sid), CFG)
        st.finish_session(sid, "completed", availability=res.availability)
        st.save_baseline(name, name.split()[0], time_slot(time.time()), "주말", "Other", sid, res.stats, res.availability)
    eng, ctl, win = _window(app, st)
    h = win.home
    names = lambda: [r["name"] for r in VM_rows(h)]
    assert names() == ["최근 기준", "가운데 기준", "오래된 기준"]
    star = h.star_btns[2]
    assert not star.isChecked() and star.toolTip() == "즐겨찾기"
    star.click()                                                          # 오래된 기준 즐겨찾기
    assert st.get_baseline("오래된 기준")["favorite"] == 1
    assert names() == ["오래된 기준", "최근 기준", "가운데 기준"]
    assert h.star_btns[0].isChecked() and h.star_btns[0].toolTip() == "즐겨찾기 해제"
    h.star_btns[0].click()                                                # 해제하면 원래 순서
    assert names() == ["최근 기준", "가운데 기준", "오래된 기준"]
    win.close()


def VM_rows(h):
    from netdiag.ui import viewmodel as VM
    return VM.page_rows(h.rows, h.page)[0]


def test_ping_pulses_follow_real_pings(app):
    """구간 그림의 막대 = 실제 ping 하나. 공유기 ping 은 Wi-Fi 선만, 외부 ping 은 두 선, 답 없음은 마지막 선 중간에서 흐려짐."""
    from netdiag.ui.widgets.segment_chain import (LEG_SEC, LOST_STOP, SegmentChain, ease, pulse_done,
                                                  pulse_states)
    assert LEG_SEC == 1.0 and ease(0) == 0 and abs(ease(0.5) - 0.5) < 1e-9 and abs(ease(1) - 1) < 1e-9
    assert ease(0.1) < 0.1 and ease(0.9) > 0.9                          # 양 끝에서 느림
    from netdiag.ui import theme
    from netdiag.ui.widgets.segment_chain import line_style, pulse_color
    assert pulse_color(True) == theme.BLUE and pulse_color(False) == theme.ORANGE
    for tone in ("ok", "busy", "affected", "warn"):                          # 문제 구간이 아니면 회색 실선
        assert line_style(tone) == (theme.FAINT, False)
    assert line_style("issue") == line_style("check") == (theme.ORANGE, False)  # 문제 구간만 주황
    assert line_style("pending") == line_style("unknown") == (theme.FAINT, True)
    assert theme.BLUE not in {line_style(t)[0] for t in ("ok", "busy", "affected", "warn", "issue", "check")}
    gw_ok, ext_ok, ext_lost, gw_lost = (0.0, "gw", True, True), (0.0, "ext", True, True), (0.0, "ext", False, True),         (0.0, "gw", False, False)
    ext_lost_early = (0.0, "ext", False, False)                          # 공유기 ping 도 실패 중일 때
    t = LEG_SEC * 0.5                                                    # 첫 선 중간
    assert pulse_states([gw_ok], "wifi", t) == [(0.5, True, 1.0)] and pulse_states([gw_ok], "ext", t) == []
    assert pulse_states([ext_ok], "wifi", t) == [(0.5, True, 1.0)] and pulse_states([ext_ok], "ext", t) == []
    t = LEG_SEC * 1.5                                                    # 둘째 선 중간
    assert pulse_states([ext_ok], "ext", t) == [(0.5, True, 1.0)] and pulse_states([ext_ok], "wifi", t) == []
    assert pulse_states([ext_lost], "wifi", LEG_SEC * 0.5)[0][1] is True      # 공유기까지는 갔음 (파랑)
    prog, ok, alpha = pulse_states([ext_lost], "ext", LEG_SEC * 1.7)[0]
    assert prog == LOST_STOP and ok is False and 0 < alpha < 1                 # 인터넷 회선 중간에서 멈춰 흐려짐 (주황)
    assert pulse_states([gw_lost], "wifi", LEG_SEC * 0.3)[0][1] is False       # 공유기 ping 손실은 처음부터 주황
    assert pulse_states([ext_lost_early], "wifi", LEG_SEC * 0.3)[0][1] is False  # 공유기도 끊겼으면 첫 선에서 주황으로 멈춤
    assert pulse_states([ext_lost_early], "ext", LEG_SEC * 1.5) == [] and pulse_done(*ext_lost_early, LEG_SEC * 0.9)
    assert pulse_done(*gw_ok, LEG_SEC * 1.01) and not pulse_done(*ext_ok, LEG_SEC * 1.5)
    assert pulse_done(*ext_lost, LEG_SEC * 2) and pulse_done(*gw_lost, LEG_SEC * 0.9)

    c = SegmentChain()
    assert not c.timer.isActive()
    c.add_ping("gw", True)
    c.add_ping("dns", True)                                              # ping 이 아닌 것은 무시
    assert len(c.pulses) == 1 and c.timer.isActive()
    c.add_ping("gw", False)
    c.add_ping("ext", False)
    assert c.pulses[-1][3] is False                                      # 직전 공유기 ping 실패 → 공유기까지 못 감
    for _ in range(30):
        c.add_ping("ext", False)
    assert len(c.pulses) == 12                                           # 쌓이지 않게 최근 12개만
    c.stop_pulses()
    assert c.pulses == [] and not c.timer.isActive()
    c.add_ping("gw", True)
    assert _pump(app, 3, lambda: not c.timer.isActive())                # 막대가 다 지나가면 타이머가 꺼짐
    assert c.pulses == []


def test_new_baseline_screen_hints_and_steps(app):
    from netdiag.ui.screens.first_run import FirstRunScreen
    f = FirstRunScreen(600)
    f.show()
    assert f.start_btn.text() == "측정 시작 · 10분"
    assert all(w.isVisibleTo(f) for w in f.steps) and not hasattr(f, "back_btn")      # 처음 실행: 단계 표시 (뒤로 = 왼쪽 바)
    f.set_mode(first=False, count=3)
    assert not any(w.isVisibleTo(f) for w in f.steps)                                  # 새 기준점 측정: 숨김
    f.set_known({"집 오후": False, "집-오후-주말": True})
    f.name_edit.setText("집 오후")
    assert f.hint.isVisibleTo(f) and "기존 기록이 교체됩니다" in f.hint.text() and f.start_btn.isEnabled()
    got = []
    f.startBaseline.connect(got.append)
    f.name_edit.setText("집-오후-주말")
    assert "실험에 사용된 기준점" in f.hint.text() and not f.start_btn.isEnabled()
    f._start()
    assert got == []                                                     # 실험에 쓰인 이름은 시작 안 함
    f.name_edit.setText("도서관 저녁")
    assert not f.hint.isVisibleTo(f) and f.start_btn.isEnabled()
    f.start_btn.click()
    assert got == ["도서관 저녁"]
    f.set_busy(True)
    assert f.start_btn.text() == "준비 중…" and not f.start_btn.isEnabled()
    f.close()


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
    assert "1.1.1.1" in d.graphs["ext_rtt_p90"].info.toolTip()             # 재는 방법도 바뀐 대상으로
    assert "1.1.1.1" in d.cards["ext_loss_pct"].info.toolTip()
    assert d.graphs["ext_rtt_p90"].subtitle is None                        # 회색 줄은 ⓘ 로 옮김
    assert d.cards["bg_mbps"].value.text() == "17 Mbps"
    assert d.combo.currentText().startswith("일반 기준값")
    d.on_event(Event("explanation", {"event_id": 1, "text": "설명이에요.", "ok": False}))
    assert d.explain.body.text() == "설명이에요."
    assert re.fullmatch(r"\d\d:\d\d:\d\d", d.explain.meta.text())            # 작은 글씨는 시각만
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


def test_recheck_button_only_on_problem_verdict(app):
    """[지금 불편해요] 는 화면에 없음. [조치 후 다시 확인] 은 확정 판정이 문제일 때만 (11-20)."""
    eng, ctl, win = _window(app)
    d = win.diag
    assert not hasattr(d.explain, "btn_mark")
    base = {"gw_rtt_p90": {"median": 3, "p10": 2, "p90": 6}, "ext_rtt_p90": {"median": 33, "p10": 30, "p90": 48},
            "gw_loss_pct": {"median": 0, "p90": 0}, "gw_jitter": {"median": 1, "p90": 2},
            "ext_loss_pct": {"median": 0, "p90": 0}, "rssi_med": {"median": -55, "p90": -53},
            "dns_med": {"median": 15, "p90": 22}, "tcp_med": {"median": 36, "p90": 45}}
    ok = {"gw_rtt_p90": 4, "gw_loss_pct": 0, "gw_jitter": 1, "ext_rtt_p90": 35, "ext_loss_pct": 0,
          "rssi_med": -55, "dns_med": 16, "dns_fail_pct": 0, "tcp_med": 38, "bg_mbps": 0.2, "gw_sent": 60}

    def res(**over):
        stats = {**ok, **over}
        status = evaluate(stats, base, CFG)
        raw = diagnose(stats, status, CFG)
        return WindowResult(time.time(), stats, status, raw, raw.label, raw.confidence, True, None)
    d.begin({"session_id": 1, "start": time.time() - 90, "net": None, "baseline_name": None, "baseline_stats": base,
             "ext_target": "8.8.8.8", "availability": {"gw": True, "ext": True}}, [])
    assert d.explain.btn_recheck.isHidden()                                  # 판정 중
    for r, shown in ((res(), False), (res(gw_rtt_p90=25, ext_rtt_p90=120, bg_mbps=17), True),
                     (res(ext_rtt_p90=200), True), (res(), False)):
        d.on_event(Event("window", {"result": r}))
        assert d.explain.btn_recheck.isHidden() is (not shown), r.verdict
    win.close()


def test_new_baseline_title_matches_home_card(app):
    """왼쪽 바 '기준점'으로 들어오면 제목 '새 기준점 측정', 처음 실행은 풀어 쓴 제목 (11-20). 머리글은 메인 창에 하나 (11-22)."""
    eng, ctl, win = _window(app)
    f = win.first
    f.set_mode(False, 2)
    assert f.title.text() == "새 기준점 측정" and not hasattr(f, "header")
    f.set_mode(True, 0)
    assert f.title.text().startswith("이 장소의")
    win.close()


def test_winframe_colorref_and_safe_call():
    """제목 표시줄 색 (Windows 11 DWM): '#RRGGBB' -> 0x00BBGGRR, 창 핸들이 없으면 아무것도 안 함 (11-21)."""
    from netdiag.ui.winframe import colorref, style_window
    assert colorref("#1F3A68") == 0x683A1F and colorref("#FFFFFF") == 0xFFFFFF
    assert style_window(0, "#FFFFFF", "#000000", "#CCCCCC") == 0
    from netdiag.ui.winframe import hide_caption
    assert hide_caption(0) is False


def test_home_total_count_on_table_title(app):
    """저장된 기준점 표 제목 줄 오른쪽 'N개' + 이름 검색 ('M / N개'), 0개면 숨김 (11-21 패널 시작 화면)."""
    eng, ctl, win = _window(app)
    h = win.home
    h.refresh([], None, None, None, None)
    assert h.total.isHidden()
    rows = [{"name": f"기준{i}", "measured_at": 1_700_000_000, "time_slot": "오후", "ssid": "X", "favorite": False,
             "experiment_sessions": [], "stats": {}} for i in range(7)]
    h.refresh(rows, None, None, None, None)
    assert not h.total.isHidden() and h.total.text() == "7개"
    h.search.setText("기준1")                                           # 이름 검색: 보이는 줄만 거름
    assert h.total.text() == "1 / 7개" and len(h.star_btns) == 1
    h.search.setText("없는이름")
    assert len(h.star_btns) == 0
    h.search.clear()
    assert h.total.text() == "7개" and len(h.star_btns) == 5 and h.pages == 2
    win.close()


def test_home_row_click_picks_comparison_baseline(app):
    """저장된 기준점 표에서 줄을 누르면 진단 시작 패널의 비교 기준이 그 기준점으로 (별·× 는 각자 동작, 11-21)."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    eng, ctl, win = _window(app)
    h = win.home
    rows = [{"name": n, "measured_at": 1_700_000_000, "time_slot": "오후", "ssid": "X", "favorite": False,
             "experiment_sessions": [], "stats": {}} for n in ("집", "카페", "도서관")]
    h.refresh(rows, None, None, None, None)
    cell = next(h.grid.itemAtPosition(r, 2).widget() for r in range(1, 4)
                if h.grid.itemAtPosition(r, 2).widget().property("baseline") == "카페")
    QTest.mouseClick(cell, Qt.LeftButton, pos=QPoint(5, 5))
    assert h.combo.currentData() == "카페" and h.picked == "카페"
    assert h.pick_baseline("도서관") and h.combo.currentData() == "도서관"
    assert not h.pick_baseline("없는이름")
    win.close()


def test_header_caption_buttons(app):
    """머리글 오른쪽 위 창 버튼 3개 (Windows 에서는 제목 표시줄 대신, offscreen 캡처에도 보임, 11-21).
    11-22: 머리글은 창 전체에 하나 (왼쪽 바 위, 화면마다 있던 것을 합침)."""
    eng, ctl, win = _window(app)
    assert [b.kind for b in win.header.caption_btns] == ["min", "max", "close"]
    assert not win.header.caption.isHidden()
    assert not any(hasattr(scr, "header") for scr in (win.first, win.home, win.base_run, win.diag, win.idle))
    assert win.custom_frame is False                     # offscreen: 실제 창 테두리는 안 바꿈
    win.close()



def test_home_arrow_keys_move_selection(app):
    """저장된 기준점 표: 줄을 누른 뒤 ↑/↓ 로 고른 줄 이동, 페이지를 넘어가면 그 페이지로 (11-22)."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    eng, ctl, win = _window(app)
    h = win.home
    rows = [{"name": f"기준{i}", "measured_at": 1_700_000_000, "time_slot": "오후", "ssid": "X", "favorite": False,
             "experiment_sessions": [], "stats": {}} for i in range(7)]
    h.refresh(rows, None, None, None, None)
    order = [r["name"] for r in h.rows]
    h.pick_baseline(order[3])
    QTest.keyClick(h.grid_box, Qt.Key_Down)
    assert h.combo.currentData() == order[4] and h.page == 1
    QTest.keyClick(h.grid_box, Qt.Key_Down)
    assert h.combo.currentData() == order[5] and h.page == 2      # 6번째 줄 = 2페이지
    QTest.keyClick(h.grid_box, Qt.Key_Up)
    QTest.keyClick(h.grid_box, Qt.Key_Up)
    assert h.combo.currentData() == order[3] and h.page == 1
    h.search.setText("기준6")
    QTest.keyClick(h.search, Qt.Key_Down)                        # 검색창에서도 바로
    assert h.combo.currentData() == "기준6"
    win.close()



def test_home_warns_when_other_wifi_baseline_picked(app):
    """다른 Wi-Fi 에서 잰 기준점을 비교 기준으로 고르면 드롭다운 아래 주의 한 줄 (11-22)."""
    from netdiag.models import NetworkInfo
    eng, ctl, win = _window(app)
    h = win.home
    rows = [{"name": n, "measured_at": 1_700_000_000, "time_slot": "오후", "ssid": w, "favorite": False,
             "experiment_sessions": [], "stats": {}} for n, w in (("집", "HOME"), ("핫스팟", "PHONE"))]
    h.refresh(rows, {"baseline": rows[0], "exact": True}, NetworkInfo(ssid="HOME"), None, None)
    assert h.combo.currentData() == "집" and h.warn.isHidden()
    h.pick_baseline("핫스팟")
    assert not h.warn.isHidden() and "주의" in h.warn_text.text()
    h.pick_baseline("집")
    assert h.warn.isHidden()
    win.close()



def test_network_recheck_on_notice_and_period(app):
    """Wi-Fi 다시 읽기: 알림 깃발이면 바로, 아니면 주기마다, 측정 중이면 미룸. 같은 내용이면 다시 안 그림 (11-22)."""
    from netdiag.netwatch import is_trigger
    eng, ctl, win = _window(app)
    calls = []
    eng.request_network_info = lambda: calls.append(1)
    assert not ctl._check_network()                      # 켜지 않으면 아무것도 안 함 (테스트·캡처)
    ctl.net_poll_sec = 30
    ctl._net_last = 1000.0
    assert not ctl._check_network(now=1010.0)            # 주기 전
    ctl._mark_net_dirty()
    assert ctl._check_network(now=1011.0) and calls == [1] and not ctl._net_dirty   # 알림 -> 바로
    assert ctl._check_network(now=1041.5) and calls == [1, 1]                       # 30초 지나면
    assert is_trigger(0x08, 10) and is_trigger(0x10, 6) and not is_trigger(0x10, 8)  # 신호 변화(8)는 무시
    ctl._mark_net_dirty()                                # 알림 뒤 12초는 2초마다 (새 연결이 자리 잡을 때까지)
    assert ctl._check_network(now=2000.0) and ctl._settle_until == 2012.0
    assert not ctl._check_network(now=2001.0) and ctl._check_network(now=2002.1)
    assert ctl._check_network(now=2004.2) and not ctl._check_network(now=2013.0)    # 12초 뒤엔 다시 30초 주기
    win.close()



def _with_baselines(names):
    from netdiag.baseline.service import compute_baseline
    from netdiag.config import time_slot
    from netdiag.probes.sim import generate
    st = Storage(":memory:")
    for name in names:
        sid = st.create_session("baseline", CFG, place=name)
        items, _ = generate([("normal", 600)], time.time() - 3000, seed=1)
        st.insert_items(sid, items)
        res = compute_baseline(st.load_items(sid), CFG)
        st.finish_session(sid, "completed", availability=res.availability)
        st.save_baseline(name, name, time_slot(time.time()), "주말", "SIM_WiFi", sid, res.stats, res.availability)
    return st


def test_nav_rail_tabs_and_settings_icon(app):
    """왼쪽 바 (11-22): 홈 / 진단(대기 화면) / 기준점(이름 입력) + 맨 아래 설정 (11-22 밤: 설정 화면)."""
    eng, ctl, win = _window(app, _with_baselines(["집", "카페"]))
    assert win.stack.currentWidget() is win.home and win.rail.current() == "home"
    win.rail.btns["diag"].click()
    assert win.stack.currentWidget() is win.idle and win.rail.current() == "diag"
    assert win.idle.combo.count() == win.home.combo.count() > 0          # 홈과 같은 비교 기준 목록
    win.rail.btns["base"].click()
    assert win.stack.currentWidget() is win.first and win.rail.current() == "base"
    assert win.first.title.text() == "새 기준점 측정"
    win.rail.btns["home"].click()
    assert win.stack.currentWidget() is win.home
    win.rail.settings.click()
    assert win.stack.currentWidget() is win.settings_scr and win.rail.settings.isChecked()
    assert win.rail.current() is None                                     # 위 칸들은 모두 꺼짐
    assert not hasattr(win.settings_scr, "dual")                          # 실험 창구가 없으면 외장·갈아타기 범주 없음
    win.close()


def test_idle_and_home_share_comparison_choice(app):
    """진단 대기 화면 드롭다운과 홈 드롭다운은 같은 목록·같은 선택 (어느 쪽에서 골라도)."""
    eng, ctl, win = _window(app, _with_baselines(["집", "카페", "도서관"]))
    h, idle = win.home, win.idle
    assert h.pick_baseline("카페")
    assert idle.combo.currentData() == "카페"
    i = next(i for i in range(idle.combo.count()) if idle.combo.itemData(i) == "도서관")
    idle.combo.setCurrentIndex(i)
    idle.combo.activated.emit(i)
    assert h.combo.currentData() == "도서관" and h.picked == "도서관"
    win._refresh_home()                                                   # 다시 그려도 고른 것 유지 (대기 화면도)
    assert idle.combo.currentData() == "도서관"
    win.close()


def test_rail_locks_and_ticks_while_diagnosing(app):
    """진단 중: 바 '진단' 칸에 점, 기준점 측정은 막힘(이유 한 줄), 홈 버튼 = '진단 화면 보기',
    다른 탭을 봐도 측정값은 진단 화면으로 계속 (11-22). 진단 중지 -> 진단 탭 대기 화면."""
    from netdiag.ui.main_window import LOCK_BASELINE
    eng, ctl, win = _window(app, _with_baselines(["집"]))
    ctl.start_diagnosis(None)
    assert _pump(app, 5, lambda: eng.state == DIAGNOSIS and win.stack.currentWidget() is win.diag)
    assert win.rail.btns["diag"].running and not win.rail.btns["base"].running
    win.rail.btns["base"].click()
    win.first.name_edit.setText("새 이름")
    assert not win.first.start_btn.isEnabled() and win.first.lock_lb.text() == LOCK_BASELINE
    win.rail.btns["home"].click()
    assert win.home.diag_btn.text().strip() == "진단 화면 보기" and win.home.diag_btn.isEnabled()
    n0 = len(win.diag.series.s["gw_rtt_p90"].points)
    assert _pump(app, 4, lambda: len(win.diag.series.s["gw_rtt_p90"].points) > n0)   # 홈을 보는 동안에도 쌓임
    win.home.diag_btn.click()
    assert win.stack.currentWidget() is win.diag and eng.state == DIAGNOSIS     # 새 진단 없이 화면만
    win._stop_diagnosis()
    assert _pump(app, 8, lambda: eng.state == IDLE and win.stack.currentWidget() is win.idle)
    assert not win.rail.btns["diag"].running and win.first.lock is None
    win.close()


def test_baseline_run_metrics_like_diagnosis_without_usual(app):
    """기준점 측정 화면 (11-22): 제목 '기준점 측정 중', 진단 화면과 같은 지표 영역(그래프 4 + 카드 5),
    '평소 …'·'보통 …' 줄과 평소 범위 범례는 없음. 숫자는 Engine 의 baseline_window(최근 1분 통계)로, 검정."""
    from netdiag.ui import theme
    from netdiag.ui.screens.baseline_run import BaselineRunScreen
    b = BaselineRunScreen(CFG)
    b.show()
    b.start("집", 600, "SIM_WiFi")
    assert b.title.text() == "기준점 측정 중"
    assert set(b.metrics.graphs) == {"gw_rtt_p90", "ext_rtt_p90", "rssi_med", "dns_med"} and len(b.metrics.cards) == 5
    assert "평소" not in b.metrics.legend.text() and "판정" not in b.metrics.legend.text()
    assert b.metrics.graphs["gw_rtt_p90"].value.text() == "-"
    b.on_window({"ts": time.time(), "stats": {"gw_rtt_p90": 12.0, "ext_rtt_p90": 45.0, "rssi_med": -55.0, "dns_med": 9.0,
                                              "gw_jitter": 1.2, "gw_loss_pct": 0.0, "gw_sent": 60, "ext_loss_pct": 0.0,
                                              "bg_mbps": 0.3, "tcp_med": 40.0}})
    g = b.metrics.graphs["gw_rtt_p90"]
    assert g.value.text() == "12" and g.sub.text() == "" and theme.TEXT in g.value.styleSheet()
    assert all(c.sub.text() == "" for c in b.metrics.cards.values())
    assert b.metrics.cards["tcp_med"].value.text() == "40 ms"
    b.close()


def test_engine_emits_baseline_window_during_baseline(app):
    """기준 측정 중에도 5초마다 최근 1분 통계 (표시용 baseline_window, 저장 안 함)."""
    eng, ctl, win = _window(app)
    eng.start_baseline("집", duration_sec=30)
    assert _pump(app, 9, lambda: win.base_run.metrics.graphs["gw_rtt_p90"].value.text() not in ("", "-"))
    eng.stop()
    _pump(app, 5, lambda: eng.state == IDLE)
    win.close()


def test_nav_rail_base_icon_is_clipboard(app):
    """'기준점' 칸 아이콘 = 클립보드 (11-22 사용자 그림). 고른 칸 바탕색으로 집게를 채워도 그려짐."""
    from netdiag.ui.widgets.nav_rail import NavButton
    b = NavButton("base", "기준점")
    b.setChecked(True)
    assert not b.grab().isNull()


def test_every_window_gets_square_corners_filter(app):
    """확인 대화상자 등 앱이 띄우는 모든 창: 처음 보일 때 모서리 각지게 (11-22, Windows 11 DWM). 창 핸들이 없으면 아무것도 안 함."""
    from PySide6.QtWidgets import QMessageBox
    from netdiag.ui.winframe import SquareWindows, square_corners
    assert square_corners(0) is False
    f = SquareWindows.make(app)
    app.installEventFilter(f)
    try:
        box = QMessageBox()
        box.setText("측정 중입니다. 종료하시겠습니까?")
        box.show()
        _pump(app, 0.3)
        assert box.property("_square") is True
        box.close()
    finally:
        app.removeEventFilter(f)


def test_verdict_title_icon_without_box(app):
    """판정 이름 (11-22): 상자 없이 아이콘 + 큰 글씨. 판정 중 = 도는 원호, 정상 = 초록 체크 + 파랑, 문제 = 주황 삼각형.
    '현재 판정' 글씨 색은 판정과 상관없이 같음."""
    from netdiag.ui import theme
    from netdiag.ui.viewmodel import Banner
    from netdiag.ui.widgets.verdict_banner import VerdictBanner
    b = VerdictBanner()
    b.show()
    seen = set()
    for kind, title, icon, color in (("warmup", "판정 중", "spin", theme.TEXT), ("normal", "정상", "ok", theme.BLUE),
                                     ("problem", "Wi-Fi 혼잡·간섭", "warn", theme.ORANGE)):
        b.set_banner(Banner(kind, title, "근거"), [])
        st = b.title.styleSheet()
        assert b.icon.kind == icon and color in st and "border:" not in st
        assert b.icon.timer.isActive() is (icon == "spin")                  # 판정 중일 때만 돎
        seen.add(b.caption.styleSheet())
    assert len(seen) == 1 and theme.MUTED in seen.pop()
    b.close()


def test_window_min_width_keeps_graphs_uncut(app):
    """창 최소 가로 = 화면 내용이 잘리지 않는 폭 (11-22). 최소 폭으로 줄여도 진단 화면에 가로 스크롤이 없음."""
    eng, ctl, win = _window(app)
    d = win.diag
    need = win.rail.width() + d.area.widget().minimumSizeHint().width() + d.area.verticalScrollBar().sizeHint().width()
    assert win.minimumWidth() == win.min_width >= need
    d.status.setText("● 진단 중 59:59")                          # 시간이 흘러도 최소 폭이 안 늘어남
    d.combo.addItem("아주아주 긴 기준점 이름 (11/22 저녁 측정 · 자동)")
    assert win.rail.width() + d.area.widget().minimumSizeHint().width() + d.area.verticalScrollBar().sizeHint().width() <= win.min_width
    win.close()


def test_window_opens_narrow_but_not_at_min_width(app):
    """처음 켤 때 창 가로 = 780px (11-22 저녁: 최소 폭은 너무 길쭉해 보임), 좁은 배치."""
    from netdiag.ui.main_window import COMPACT_OPEN_W
    eng, ctl, win = _window(app)
    assert win.width() == max(win.min_width, min(COMPACT_OPEN_W, win.wide_width - 1)) and win.compact
    win.close()


def test_tray_hides_window_while_measuring_and_quits_from_menu(app, tmp_path):
    """알림 영역 아이콘: 측정 중 X 는 창만 숨기고 측정은 계속, 숨은 동안 판정이 바뀌면 알림, '완전히 종료'는 마무리 후 끝."""
    from netdiag.ui.tray import Tray
    st = Storage(str(tmp_path / "t.db"))
    eng, ctl, win = _window(app, st)
    tray = Tray(win, app.windowIcon())
    win.attach_tray(tray)
    notes, quits = [], []
    tray.notify = lambda title, msg, kind=None: notes.append((title, msg))
    win._quit_app = lambda: quits.append(1)
    assert "대기 중" in tray.icon.toolTip() and not tray.act_stop.isEnabled()

    ctl.start_diagnosis(None)
    assert _pump(app, 5, lambda: eng.state == DIAGNOSIS and win.stack.currentWidget() is win.diag)
    assert "진단 중" in tray.icon.toolTip() and tray.act_stop.isEnabled()
    win.close()                                        # X: 묻지 않고 숨김
    assert win.isHidden() and eng.state == DIAGNOSIS
    assert notes and notes[0][0] == "백그라운드에서 측정을 계속합니다"
    win.close()
    assert sum(t == "백그라운드에서 측정을 계속합니다" for t, _ in notes) == 1   # 안내는 처음 한 번만

    ctl.set_sim_scenario("dns")                        # 숨은 동안 판정이 바뀌면 알림
    assert _pump(app, 120, lambda: any(t == "인터넷이 느립니다" and "DNS" in m for t, m in notes))
    assert "DNS" in tray.icon.toolTip()

    tray.show_window()                                 # 더블클릭·'창 열기'
    assert win.isVisible()
    win._ask = lambda *a, **k: True                    # '측정 중이에요. 종료할까요?' -> 종료
    tray.quit()
    assert _pump(app, 8, lambda: quits)
    assert eng.state == IDLE and not win.isVisible()
    sessions = st.list_sessions("diagnosis")
    assert sessions and all(s["status"] == "completed" for s in sessions)


def test_tray_quit_cancel_keeps_measuring(app, tmp_path):
    from netdiag.ui.tray import Tray
    eng, ctl, win = _window(app, Storage(str(tmp_path / "t.db")))
    tray = Tray(win, app.windowIcon())
    win.attach_tray(tray)
    tray.notify = lambda *a, **k: None
    win._quit_app = lambda: None
    ctl.start_diagnosis(None)
    assert _pump(app, 5, lambda: eng.state == DIAGNOSIS)
    win._ask = lambda *a, **k: False                   # '계속 측정'
    tray.quit()
    assert eng.state == DIAGNOSIS and win.isVisible() and not win.quit_requested
    win.close()                                        # 취소 뒤에도 X 는 다시 숨기기
    assert win.isHidden() and eng.state == DIAGNOSIS
    ctl.stop()
    assert _pump(app, 8, lambda: eng.state == IDLE)
    tray.remove()


def test_narrow_window_stacks_and_folds_metrics(app):
    """좁은 창 (11-22 사용자 결정): 처음엔 좁은 배치(세로, 측정 지표 접힘 + 요약), 넓히면 예전 배치(지표 늘 펼침)."""
    eng, ctl, win = _window(app)
    d = win.diag
    assert win.compact and win.min_width <= win.width() < win.wide_width
    assert not d.metrics.body.isVisibleTo(d) and d.metrics.toggle.isVisibleTo(d) and d.metrics.summary.isVisibleTo(d)
    d.metrics.toggle.click()                                       # 펼치기
    assert d.metrics.body.isVisibleTo(d) and d.metrics.toggle.toolTip() == "접기"
    d.metrics.toggle.click()
    win.resize(win.wide_width + 10, 800)
    _pump(app, 0.3)
    assert not win.compact
    assert d.metrics.body.isVisibleTo(d) and not d.metrics.toggle.isVisibleTo(d)   # 넓으면 늘 펼침
    assert len([c for c in range(win.home.grid.columnCount()) if win.home.grid.itemAtPosition(0, c)]) == 5
    win.resize(win.min_width, 800)
    _pump(app, 0.3)
    assert win.compact and not d.metrics.body.isVisibleTo(d)
    assert len([c for c in range(win.home.grid.columnCount()) if win.home.grid.itemAtPosition(0, c)]) == 3   # 표 칸 줄임
    win.close()


def test_verdict_notice_text():
    """Windows 알림 문구 (11-23): 쉬운 말, 처음 정상·정상 유지·판정 중은 안 알림, 문제 뒤 정상은 '다시 정상'."""
    from netdiag.analysis.rules import DISCONNECTED, DNS, ISP, NORMAL, WARMUP
    from netdiag.ui import viewmodel as VM
    assert VM.verdict_notice(None, NORMAL) is None and VM.verdict_notice(WARMUP, NORMAL) is None
    assert VM.verdict_notice(NORMAL, NORMAL) is None and VM.verdict_notice(NORMAL, WARMUP) is None
    t, body, warn = VM.verdict_notice(NORMAL, ISP)
    assert t == "인터넷이 느립니다" and "인터넷 회선" in body and warn
    assert VM.verdict_notice(None, DNS)[0] == "인터넷이 느립니다"
    assert VM.verdict_notice(ISP, NORMAL) == ("인터넷이 다시 정상입니다", "모든 구간이 평소 범위로 돌아왔습니다.", False)
    assert VM.verdict_notice(NORMAL, DISCONNECTED)[0] == "인터넷 연결이 끊겼습니다"
    for v in (NORMAL, ISP, DNS, DISCONNECTED):
        n = VM.verdict_notice(ISP if v == NORMAL else NORMAL, v)
        assert "요" not in n[0] + n[1]                      # 문체: ~합니다


def test_window_notify_only_when_not_looking(app, tmp_path):
    """창을 보고 있으면 Windows 알림 안 함, 숨었거나 최소화면 알림, 설정 'Windows 알림'을 끄면 안 함."""
    from netdiag.ui.tray import Tray
    st = Storage(str(tmp_path / "t.db"))
    eng, ctl, win = _window(app, st)
    tray = Tray(win, app.windowIcon())
    win.attach_tray(tray)
    notes = []
    tray.notify = lambda title, msg, kind=None: notes.append(title)
    win.should_notify = lambda: False
    assert not win.notify("a", "b") and not notes
    win.should_notify = lambda: True
    assert win.notify("a", "b") and notes == ["a"]
    win.prefs.set("run/notify", False)
    assert not win.notify("c", "d") and notes == ["a"]
    tray.remove()
    win.close()


def test_theme_switch_applies_immediately_and_back(app):
    """설정에서 테마를 바꾸면 다시 시작하지 않고 바로 적용 (11-25). 화면은 그대로 (판정 기록 유지), 색만 바뀜."""
    from netdiag.ui import theme
    eng, ctl, win = _window(app)
    base = {"gw_rtt_p90": {"median": 3, "p10": 2, "p90": 6}, "ext_rtt_p90": {"median": 33, "p10": 30, "p90": 48}}
    stats = {"gw_rtt_p90": 25, "gw_loss_pct": 0, "gw_jitter": 1, "ext_rtt_p90": 120, "ext_loss_pct": 0,
             "rssi_med": -55, "dns_med": 16, "dns_fail_pct": 0, "tcp_med": 38, "bg_mbps": 17, "gw_sent": 60}
    status = evaluate(stats, base, CFG)
    raw = diagnose(stats, status, CFG)
    res = WindowResult(time.time(), stats, status, raw, raw.label, raw.confidence, True, "정상")
    info = {"session_id": 1, "start": time.time() - 90, "net": None, "baseline_name": None,
            "baseline_stats": base, "ext_target": "1.1.1.1", "availability": {"gw": True, "ext": True}}
    d = win.diag
    d.begin(info, [])
    d.on_event(Event("verdict_change", {"event_id": 1, "result": res}))
    d.on_event(Event("window", {"result": res}))
    light = dict(theme.LIGHT_PALETTE)
    dark = dict(theme.DARK_PALETTE)
    assert theme.MODE == "light"
    title_before = d.banner.title.text()

    def all_styles():
        from PySide6.QtWidgets import QApplication, QLabel
        out = [app.styleSheet()]
        for w in QApplication.allWidgets():
            out.append(w.styleSheet())
            if isinstance(w, QLabel):
                out.append(w.text())
        return "\n".join(out).upper()

    try:
        win.settings_scr._set("ui/theme", "dark")
        assert theme.MODE == "dark" and theme.CARD == dark["CARD"] and theme.TONES["ok"][1] == dark["CARD"]
        s = all_styles()
        assert dark["BG"] in s and dark["CARD"] in s
        for key in ("BG", "BORDER", "LINE", "MUTED", "BLUE", "ORANGE", "GREY_SOFT"):   # 밝은 값이 남지 않음
            assert light[key].upper() not in s, key
        assert d.banner.title.text() == title_before                          # 화면은 그대로
        assert d.banner.title.styleSheet().upper().count(dark["ORANGE"]) == 1  # 문제 판정 제목은 어두운 주황
        g = d.graphs["ext_rtt_p90"]
        assert g.plot.backgroundBrush().color().name().upper() == dark["CARD"]
        win.settings_scr._set("ui/theme", "light")
        assert theme.MODE == "light"
        s = all_styles()
        for key in ("BG", "CARD", "BORDER", "MUTED", "BLUE", "ORANGE"):
            assert dark[key].upper() not in s, key
        assert light["BG"] in s
        # 밝은 테마의 흰색은 CARD 와 ON_ACCENT 둘 다: 바탕은 CARD, 글자는 ON_ACCENT 로 되돌아감
        old, new = theme.palette(), dict(dark)
        assert theme.recolor("background: #FFFFFF; color: #FFFFFF;", old, new) == \
            f"background: {dark['CARD']}; color: {dark['ON_ACCENT']};"
    finally:
        theme.apply_mode("light")
        win.close()


def test_app_icon_follows_theme(app):
    """앱 아이콘은 테마마다 다른 그림 (12-01): 바탕 없이(투명) 주황 너트·Wi-Fi + 번개. 번개 색이 밝게 = 남색, 어둡게 = 밝은 노랑.
    테마를 바꾸면 창·왼쪽 위 아이콘도 바뀜."""
    from netdiag.ui import theme
    from netdiag.ui.widgets.common import AppIcon, app_icon_pixmap

    def bolt_light(pm):                       # 번개 가운데의 밝기 (그림 아래쪽 가운데)
        img = pm.toImage()
        return img.pixelColor(round(img.width() * 0.5), round(img.height() * 0.70)).lightness()

    for mode in ("light", "dark"):
        img = app_icon_pixmap(64, mode).toImage()
        assert not img.isNull() and img.pixelColor(1, 1).alpha() == 0          # 모서리는 투명 (바탕색과 겹침)
    assert bolt_light(app_icon_pixmap(64, "light")) < 90 and bolt_light(app_icon_pixmap(64, "dark")) > 170
    eng, ctl, win = _window(app)
    icons = win.findChildren(AppIcon)
    assert icons
    try:
        before = app.windowIcon().pixmap(64).toImage()
        win.settings_scr._set("ui/theme", "dark")
        assert app.windowIcon().pixmap(64).toImage() != before
        assert bolt_light(icons[0].pm) > 170
        win.settings_scr._set("ui/theme", "light")
        assert bolt_light(icons[0].pm) < 90
    finally:
        theme.apply_mode("light")
        win.close()
