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
    assert set(btns) == {"목록에서 지우기", "실험에 쓰인 기준이라 지울 수 없어요"}
    assert not btns["실험에 쓰인 기준이라 지울 수 없어요"].isEnabled()

    asked = []
    monkeypatch.setattr(win, "_ask", lambda *a, **k: asked.append(a) or False)    # 취소
    btns["목록에서 지우기"].click()
    assert asked and "카페 오후" in asked[0][1] and not st.get_baseline("카페 오후")["hidden"]
    monkeypatch.setattr(win, "_ask", lambda *a, **k: True)                       # 지우기
    btns["목록에서 지우기"].click()
    assert st.get_baseline("카페 오후")["hidden"] == 1
    assert [b["name"] for b in eng.baseline_overview()] == ["집 오후"] and len(win.home.remove_btns) == 1
    win.home.set_busy(True)
    win.home.set_busy(False)
    assert not win.home.remove_btns[0][0].isEnabled()                            # 실험 기준은 계속 잠김
    win.close()


def test_graph_fold_each_and_all_and_remembered(app, tmp_path):
    from PySide6.QtCore import QSettings
    from netdiag.ui.screens.diagnosis import FOLD_KEY, SMALL, DiagnosisScreen
    settings = QSettings(str(tmp_path / "ui.ini"), QSettings.IniFormat)
    d = DiagnosisScreen(CFG, None, settings)
    d.show()
    g = d.graphs["gw_rtt_p90"]
    assert not g.collapsed and d.fold_all.text() == "그래프 모두 접기"
    g.fold.click()                                                    # 하나만 접기
    assert g.collapsed and g.plot.isHidden() and d.folded == {"gw_rtt_p90"}
    assert settings.value(FOLD_KEY) == "gw_rtt_p90"
    card = d.cards["bg_mbps"]
    card.fold.click()                                                 # 숫자 카드 하나만 접기
    assert card.collapsed and card.graph.isHidden() and d.folded == {"gw_rtt_p90", "bg_mbps"}
    assert not d.cards["tcp_med"].graph.isHidden() and card.fold.toolTip() == "그래프 펴기"
    card.fold.click()
    assert not card.collapsed and d.folded == {"gw_rtt_p90"}
    d.fold_all.click()                                                # 모두 접기 (작은 그래프 포함)
    assert all(x.collapsed for x in d.graphs.values()) and all(c.collapsed for c in d.cards.values())
    assert all(c.graph.isHidden() for c in d.cards.values()) and d.fold_all.text() == "그래프 모두 펴기"
    d2 = DiagnosisScreen(CFG, None, settings)                         # 다음 실행: 접힌 상태 기억
    assert all(x.collapsed for x in d2.graphs.values()) and d2.fold_all.text() == "그래프 모두 펴기"
    d.fold_all.click()                                                # 모두 펴기
    assert not d.folded and not any(x.collapsed for x in d.graphs.values())
    assert not any(c.graph.isHidden() for c in d.cards.values())
    d3 = DiagnosisScreen(CFG, None, None)                             # 기억 안 함 (테스트·캡처): 늘 펼침
    assert not d3.folded
    settings.setValue(FOLD_KEY, SMALL)                                # 예전 저장값 '작은 그래프 전체'
    d4 = DiagnosisScreen(CFG, None, settings)
    assert d4.folded == set(d4.cards) and all(c.collapsed for c in d4.cards.values())
    for w in (d, d2, d3, d4):
        w.close()


def test_every_metric_has_info_tooltip(app):
    """판정 지표마다 제목 옆 ⓘ + 쉬운 설명 (마우스를 올리거나 누르면)."""
    from netdiag.ui import text as T
    from netdiag.ui.screens.diagnosis import CARDS, GRAPHS, DiagnosisScreen
    d = DiagnosisScreen(CFG, None, None)
    widgets = {**{m: d.graphs[m] for m, _ in GRAPHS}, **{m: d.cards[m] for m in CARDS}}
    assert set(widgets) == set(T.METRIC_HELP)
    for m, w in widgets.items():
        assert w.info is not None and T.METRIC_HELP[m] in w.info.toolTip()
        assert "재는 방법: " + T.metric_how(m) in w.info.toolTip()
        assert T.METRIC_HELP[m].endswith("요.")                       # '~해요' 체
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
    assert all(w.isVisibleTo(f) for w in f.steps) and not f.back_btn.isVisibleTo(f)      # 처음 실행: 단계 표시
    f.set_mode(first=False, count=3)
    assert not any(w.isVisibleTo(f) for w in f.steps) and f.back_btn.isVisibleTo(f)    # 새 기준점 측정: 숨김
    f.set_known({"집 오후": False, "집-오후-주말": True})
    f.name_edit.setText("집 오후")
    assert f.hint.isVisibleTo(f) and "예전 기록이 바뀌어요" in f.hint.text() and f.start_btn.isEnabled()
    got = []
    f.startBaseline.connect(got.append)
    f.name_edit.setText("집-오후-주말")
    assert "실험에 쓰인 기준점" in f.hint.text() and not f.start_btn.isEnabled()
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
    """시작 화면에서 들어오면 제목 '새 기준점 측정' (머리글 작은 글씨 숨김), 처음 실행은 풀어 쓴 제목 (11-20)."""
    eng, ctl, win = _window(app)
    f = win.first
    f.set_mode(False, 2)
    assert f.title.text() == "새 기준점 측정" and f.header.subtitle.isHidden()
    f.set_mode(True, 0)
    assert f.title.text().startswith("먼저 이 장소의") and not f.header.subtitle.isHidden()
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
    assert notes and notes[0][0] == "백그라운드에서 계속 측정해요"
    win.close()
    assert sum(t == "백그라운드에서 계속 측정해요" for t, _ in notes) == 1   # 안내는 처음 한 번만

    ctl.set_sim_scenario("dns")                        # 숨은 동안 판정이 바뀌면 알림
    assert _pump(app, 120, lambda: any(t == "판정이 바뀌었어요" and "DNS" in m for t, m in notes))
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
