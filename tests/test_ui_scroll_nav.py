"""끝까지 내린 뒤 휠로 다음 칸을 끌어올림 (2026-11-25): 끌기 판단(순수) + 화면에서 따라옴·되돌아옴·넘어감."""
import os
import time

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from netdiag.ui.scroll_nav import NOTCH, OverscrollDrag  # noqa: E402


def test_drag_follows_wheel_and_reverses():
    d = OverscrollDrag()
    assert d.push(1, NOTCH, 10.0) == (pytest.approx(d.STEP), True)        # 끌기 시작
    assert d.push(1, NOTCH, 10.05) == (pytest.approx(2 * d.STEP), False)  # 굴린 만큼 따라옴
    assert d.push(-1, NOTCH, 10.1)[0] == pytest.approx(d.STEP)            # 반대로 굴리면 도로 내려감
    assert not d.commit()                                                  # 기준 안 됨 → 놓으면 제자리
    d.push(1, NOTCH, 10.15)
    assert d.commit()                                                      # 두 칸이면 넘음 → 놓으면 넘어감
    assert d.push(1, NOTCH * 20, 10.2)[0] == 1.0                           # 끝까지(1)에서 멈춤


def test_drag_release_timing_settle_and_cooldown():
    d = OverscrollDrag()
    d.moved(10.0)                                    # 목록을 내리다 끝에 닿음
    assert d.push(1, NOTCH, 10.1) is None            # 0.25초 안의 휠(관성)으로는 안 끌림
    assert d.push(1, NOTCH, 10.3)[1] is True
    assert not d.released(10.4) and d.released(10.3 + d.RELEASE + 0.01)   # 휠이 멈추면 '놓음'
    d.push(1, NOTCH, 10.4)                           # 넘어갈 만큼 끎 → 놓기 판단이 짧아짐
    assert d.commit() and d.release_after() == d.RELEASE_GO and not d.auto()
    d.push(1, NOTCH, 10.45)                          # 45% 넘음 → 기다리지 않고 바로
    assert d.auto()
    d.moved(10.5)                                    # 끄는 중엔 스크롤 신호가 와도 그대로
    assert d.active
    d.finish(11.0, committed=True)
    assert not d.active and d.push(1, NOTCH, 11.3) is None           # 넘어간 뒤 잠깐은 안 끌림
    assert d.push(1, NOTCH, 11.0 + d.COOLDOWN + 0.01) is not None


def test_momentum_after_flip_or_scroll_does_not_drag():
    # 터치패드·빠르게 돌린 휠의 관성: 한 번의 굴림(신호 사이 0.15초 미만) 안에서는 넘긴 뒤나 스크롤을 움직인 뒤 끌리지 않음 (11-25)
    d = OverscrollDrag()
    t = 10.0
    d.moved(t)                                       # 목록을 휙 내리다 끝에 닿음
    for _ in range(20):                              # 관성 신호가 0.05초마다 1초 동안 계속
        t += 0.05
        assert d.push(1, NOTCH, t) is None
    t += 0.3                                         # 잠깐 멈췄다 다시 굴림 → 끌림
    assert d.push(1, NOTCH * 3, t)[1] is True
    d.finish(t, committed=True)                      # 넘어감
    for _ in range(30):                              # 같은 굴림의 관성은 쿨다운(0.6초)이 지나도 다음 칸으로 안 감
        t += 0.05
        assert d.push(1, NOTCH, t) is None
    t += 0.3
    assert d.push(1, NOTCH, t) is not None           # 멈췄다 다시 굴리면 다음 칸


def _pump(app, sec, until):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        if until():
            return True
        time.sleep(0.01)
    return until()


def _wheel(app, win, dy):
    """화면 안에서 아무도 안 쓴 휠이 메인 창까지 올라온 것 (스크롤이 끝인 화면)."""
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    c = QPointF(win.stack.mapTo(win, win.stack.rect().center()))
    ev = QWheelEvent(c, QPointF(win.mapToGlobal(c.toPoint())), QPoint(0, 0), QPoint(0, dy),
                     Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
    app.sendEvent(win, ev)


def _window():
    from netdiag.config import load_config
    from netdiag.engine import Engine
    from netdiag.experimental.service import SimWifiService
    from netdiag.probes.sim import SimProbeSet
    from netdiag.storage.db import Storage
    from netdiag.ui.app import build, make_app
    app = make_app()
    cfg = {**load_config(), "llm": {"provider": "none"}}
    eng = Engine(Storage(":memory:"), cfg, lambda: SimProbeSet("normal", seed=1), wifi=SimWifiService(delay=0))
    ctl, win = build(eng, cfg, sim=True, baseline_sec=30)
    win.resize(1100, 900)
    win.show()
    win.rail.btns["diag"].click()                   # 진단 대기 화면 (스크롤 없음 = 늘 끝)
    _pump(app, 0.3, lambda: False)
    win.anim_ms = 200                               # 테스트는 기본 꺼짐 → 켬
    return app, eng, win


def test_small_drag_springs_back():
    app, eng, win = _window()
    _wheel(app, win, -NOTCH)                        # 한 칸: 탐색이 조금 올라옴
    pk = win._peek
    assert pk and pk["tab"] == "scan" and win._drag.t == pytest.approx(win._drag.STEP)
    assert _pump(app, 0.3, lambda: pk["fade"].t == pytest.approx(win._drag.STEP, abs=0.01))   # 화면은 부드럽게 따라감
    assert win.rail.sliding() and win.stack.currentWidget() is win.idle
    assert _pump(app, 2, lambda: win._peek is None)                       # 놓으면 제자리로
    assert win.stack.currentWidget() is win.idle and not win.rail.sliding()
    assert win.rail.presence(win.rail.btns["diag"]) == 1.0               # 하이라이트도 돌아옴
    win._closing = True
    win.close()


def test_far_drag_moves_to_next_tab_and_back_up():
    app, eng, win = _window()
    for _ in range(2):                              # 두 칸 끌고 놓음 → 끝까지 넘어감
        _wheel(app, win, -NOTCH)
    assert win._drag.t > win._drag.COMMIT
    assert _pump(app, 2, lambda: win._peek is None)
    assert win.stack.currentWidget() is win.scan
    assert win.rail.presence(win.rail.btns["scan"]) == 1.0
    _pump(app, 3, lambda: eng.wifi_busy is None)
    win._drag.cool_until = 0                        # (테스트) 넘어간 뒤 대기 건너뜀
    _pump(app, 0.25, lambda: False)                 # 잠깐 멈췄다 다시 굴림 (같은 굴림의 연장은 안 끌림)
    for _ in range(10):                             # 위로 끝까지 끌면 바로 이전 칸
        _wheel(app, win, NOTCH)
    assert _pump(app, 2, lambda: win._peek is None)
    assert win.stack.currentWidget() is win.idle
    win._closing = True
    win.close()


def test_start_diagnosis_button_animates_to_diagnosis_screen():
    # 홈의 [진단 시작] → 진단이 시작되면 진단 화면으로 넘어갈 때도 바 클릭과 같은 전환 (11-25 사용자: 적용 안 됐음)
    app, eng, win = _window()
    win.rail.btns["home"].click()
    _pump(app, 0.5, lambda: False)
    seen = []
    orig = win._show
    win._show = lambda w: (seen.append((w, win._user_nav)), orig(w))[1]
    win.home.startDiagnosis.emit(None)
    assert _pump(app, 5, lambda: any(w is win.diag for w, _ in seen))
    assert any(w is win.diag and by_user for w, by_user in seen)        # 사용자가 시작한 전환으로 (애니메이션)
    eng.stop_diagnosis() if hasattr(eng, "stop_diagnosis") else None
    win._closing = True
    win.close()


def test_wheel_to_baseline_tab_moves_rail_highlight():
    # 탐색 → 기준점으로 휠 넘김 뒤 왼쪽 바가 탐색에 머물렀음 (11-25: 기준점 칸은 '이미 그 화면'이면 아무것도 안 해서)
    app, eng, win = _window()
    win.rail.btns["scan"].click()
    _pump(app, 3, lambda: eng.wifi_busy is None and win._fade is None)
    win._drag.cool_until = 0
    for _ in range(4):
        _wheel(app, win, -NOTCH)
    assert _pump(app, 2, lambda: win._peek is None)
    assert win.stack.currentWidget() is win.first
    assert win.rail.presence(win.rail.btns["base"]) == 1.0 and win.rail.btns["base"].isChecked()
    win._closing = True
    win.close()


def test_graph_axes_do_not_swallow_wheel():
    # 그래프 시간 눈금(-3분 … 지금) 위에서 휠이 먹혀 화면 스크롤이 멈췄음 (11-25 사용자): 축도 가운데처럼 휠을 넘겨야 함
    import pyqtgraph as pg
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    app, eng, win = _window()
    win.rail.btns["home"].click()
    _pump(app, 0.3, lambda: False)
    win.home.startDiagnosis.emit(None)
    assert _pump(app, 5, lambda: win.stack.currentWidget() is win.diag)
    _pump(app, 1.0, lambda: False)
    plot = win.diag.findChildren(pg.PlotWidget)[0]
    pi, vp = plot.getPlotItem(), plot.viewport()
    for where in (pi.vb, pi.getAxis("bottom"), pi.getAxis("left")):
        pt = plot.mapFromScene(where.sceneBoundingRect().center())
        for ph in (Qt.NoScrollPhase, Qt.ScrollUpdate):
            ev = QWheelEvent(QPointF(pt), QPointF(vp.mapToGlobal(pt)), QPoint(0, -8), QPoint(0, -24),
                             Qt.NoButton, Qt.NoModifier, ph, False)
            ev.setAccepted(False)
            app.sendEvent(vp, ev)
            assert not ev.isAccepted(), (type(where).__name__, ph)
    win._closing = True
    win.close()


def test_wheel_over_combo_scrolls_page_not_selection():
    # 드롭다운 위 휠이 선택을 바꿔서 화면 넘기기 휠과 겹쳤음 (11-25 사용자) → 선택은 그대로, 휠은 화면 스크롤로
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QComboBox, QScrollArea
    app, eng, win = _window()
    combos = win.findChildren(QComboBox)
    assert len(combos) >= 4                                        # 홈·진단·대기 비교 기준, 시뮬레이션, 설정 테마
    win.rail.btns["home"].click()
    _pump(app, 0.3, lambda: False)
    win.home.startDiagnosis.emit(None)
    assert _pump(app, 5, lambda: win.stack.currentWidget() is win.diag)
    win.resize(900, 500)                                           # 진단 화면을 스크롤이 생기게
    _pump(app, 0.5, lambda: False)
    sa = win.diag.findChild(QScrollArea)
    vb = sa.verticalScrollBar()
    assert vb.maximum() > 0 and vb.value() == 0
    combo = win.diag.sim                                           # 상황이 여러 개인 드롭다운
    assert combo.count() > 1
    before = combo.currentIndex()
    c = QPointF(combo.rect().center())
    ev = QWheelEvent(c, QPointF(combo.mapToGlobal(c.toPoint())), QPoint(0, 0), QPoint(0, -120),
                     Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
    app.sendEvent(combo, ev)
    assert combo.currentIndex() == before                          # 선택 그대로
    assert vb.value() > 0                                          # 화면이 내려감
    win._closing = True
    win.close()


def test_wheel_nav_setting_off_blocks_drag_and_settings_row_toggles():
    """설정 '휠로 화면 넘기기' 를 끄면 끝에서 굴려도 다음 칸으로 안 끌림 (12-01 사용자)."""
    app, eng, win = _window()
    assert win.prefs.get("ui/wheel_nav") is True and win.settings_scr.wheel.isChecked()
    win.settings_scr.wheel.setChecked(False)          # 설정 화면 스위치 → prefs
    assert win.prefs.get("ui/wheel_nav") is False
    for _ in range(4):
        _wheel(app, win, -NOTCH)
    assert win._peek is None and win.stack.currentWidget() is win.idle
    win.prefs.set("ui/wheel_nav", True)
    _wheel(app, win, -NOTCH)
    assert win._peek is not None
    assert _pump(app, 2, lambda: win._peek is None)
    win._closing = True
    win.close()
