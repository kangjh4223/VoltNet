"""끝까지 내린 뒤 휠을 더 굴리면 다음 칸 (2026-11-25): 넘김 판단(순수) + 화면에서 휠로 넘어가는지."""
import os
import time

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from netdiag.ui.scroll_nav import NOTCH, OverscrollGate  # noqa: E402


def test_gate_needs_three_notches_at_the_end():
    g = OverscrollGate()
    assert g.push(1, NOTCH, 10.0) == (pytest.approx(1 / 3), False)
    assert g.push(1, NOTCH, 10.1) == (pytest.approx(2 / 3), False)
    assert g.push(1, NOTCH, 10.2) == (1.0, True)


def test_gate_ignores_momentum_right_after_scrolling():
    g = OverscrollGate()
    g.moved(10.0)                                   # 목록을 내리다 끝에 닿음
    assert g.push(1, NOTCH * 5, 10.1) == (0.0, False)   # 0.25초 안의 휠(관성)은 안 셈
    assert g.push(1, NOTCH, 10.3)[1] is False       # 그 뒤부터 다시 셈
    assert g.push(1, NOTCH, 10.4)[1] is False
    assert g.push(1, NOTCH, 10.5)[1] is True


def test_gate_restarts_after_pause_or_direction_change_and_cools_down():
    g = OverscrollGate()
    g.push(1, NOTCH * 2, 10.0)
    assert g.push(1, NOTCH, 10.6)[1] is False       # 0.45초 넘게 멈춤 → 처음부터 (1칸)
    assert g.push(-1, NOTCH * 2, 10.7)[1] is False  # 방향 바꿈 → 처음부터
    assert g.push(-1, NOTCH, 10.8)[1] is True
    assert g.push(-1, NOTCH * 9, 11.0) == (0.0, False)  # 넘어간 뒤 0.8초는 안 넘어감
    assert g.push(-1, NOTCH * 3, 11.7)[1] is True


def _pump(app, sec, until):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        if until():
            return True
        time.sleep(0.02)
    return until()


def _wheel(app, win, dy):
    """화면 안에서 아무도 안 쓴 휠이 메인 창까지 올라온 것 (스크롤이 끝인 화면)."""
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    c = QPointF(win.stack.mapTo(win, win.stack.rect().center()))
    ev = QWheelEvent(c, QPointF(win.mapToGlobal(c.toPoint())), QPoint(0, 0), QPoint(0, dy),
                     Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
    app.sendEvent(win, ev)


def test_wheel_past_the_end_moves_to_next_and_previous_tab():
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
    assert win.stack.currentWidget() is win.idle
    _wheel(app, win, -NOTCH)
    _wheel(app, win, -NOTCH)
    assert win.stack.currentWidget() is win.idle and win._hint.isVisible()   # 두 칸: 안내만
    assert "탐색" in win._hint.text
    _wheel(app, win, -NOTCH)                   # 세 칸 → 다음 칸(탐색)
    assert win.stack.currentWidget() is win.scan and not win._hint.isVisible()
    win._gate.cool_until = 0                        # (테스트) 넘어간 뒤 대기 시간 건너뜀
    _pump(app, 3, lambda: eng.wifi_busy is None)
    _wheel(app, win, NOTCH * 3)                # 위로 세 칸 → 이전 칸(진단)
    assert win.stack.currentWidget() is win.idle
    win.scan.area.verticalScrollBar().valueChanged.emit(1)          # 스크롤이 움직이면 모은 것 버림·안내 숨김
    assert win._gate.acc == 0 and not win._hint.isVisible()
    win._closing = True
    win.close()
