"""작업 표시줄 알림 영역(날짜 옆 ^ 안) 아이콘: 측정 중에 창을 닫아도 숨겨 두고 계속 측정.

- 더블클릭(또는 메뉴 '창 열기'): 창 다시 보이기
- 메뉴: 창 열기 / 측정 멈추기(측정 중일 때만) / 완전히 종료
- 마우스를 올리면 지금 상태 ('진단 중 · 정상')
- 창이 숨어 있을 때 판정이 바뀌거나 기준 측정이 끝나면 Windows 알림 (누르면 창 열림)
판정·측정에는 관여하지 않는다 (Engine 이벤트를 읽기만).
"""
from PySide6.QtCore import QObject
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from netdiag.engine import BASELINE, DIAGNOSIS
from netdiag.ui import text as T

APP_NAME = "기준 비교 네트워크 진단"
WARMUP = "판정 중"


def available():
    return QSystemTrayIcon.isSystemTrayAvailable()


class Tray(QObject):
    def __init__(self, win, icon):
        super().__init__(win)
        self.win, self.ctl = win, win.ctl
        self.verdict = None
        self.hint_shown = False                  # '백그라운드에서 측정을 계속합니다' 는 처음 한 번만
        self.icon = QSystemTrayIcon(icon, self)

        menu = QMenu()
        self.act_open = QAction("창 열기", menu)
        self.act_stop = QAction("측정 멈추기", menu)
        self.act_quit = QAction("완전히 종료", menu)
        self.act_open.triggered.connect(self.show_window)
        self.act_stop.triggered.connect(self.stop_measuring)
        self.act_quit.triggered.connect(self.quit)
        menu.addAction(self.act_open)
        menu.addAction(self.act_stop)
        menu.addSeparator()
        menu.addAction(self.act_quit)
        self.menu = menu                         # QSystemTrayIcon 은 메뉴를 소유하지 않아서 참조를 잡아 둔다
        self.icon.setContextMenu(menu)
        self.icon.activated.connect(self._activated)
        self.icon.messageClicked.connect(self.show_window)
        self.ctl.event.connect(self.on_event)
        self.refresh()
        self.icon.show()

    # ------------------------------------------------------------------ 상태 표시
    def state_text(self):
        st = self.ctl.engine.state
        if st == DIAGNOSIS:
            v = T.verdict_name(self.verdict) if self.verdict else WARMUP
            return f"진단 중 · {v}"
        if st == BASELINE:
            return "기준점 측정 중"
        return "대기 중"

    def refresh(self):
        self.icon.setToolTip(f"{APP_NAME}\n{self.state_text()}")
        self.act_stop.setEnabled(bool(self.ctl.measuring))

    def on_event(self, ev):
        t, d = ev.type, ev.data
        if t == "diagnosis_started":
            self.verdict = None
        elif t == "verdict_change":
            r = d["result"]
            before, self.verdict = self.verdict, r.verdict
            if self.win.isHidden():
                if before is None:
                    msg = f"첫 판정: {T.verdict_name(r.verdict)}"
                else:
                    msg = f"{T.verdict_name(before)} → {T.verdict_name(r.verdict)}"
                kind = QSystemTrayIcon.Information if r.verdict == "정상" else QSystemTrayIcon.Warning
                self.notify("판정이 변경되었습니다", msg + "\n눌러서 자세히 보기", kind)
        elif t == "baseline_done" and self.win.isHidden():
            self.notify("기준점 측정이 완료되었습니다" if d.get("ok") else "기준점 측정이 완료되지 않았습니다",
                        d.get("message", ""), QSystemTrayIcon.Information if d.get("ok") else QSystemTrayIcon.Warning)
        elif t == "stopped":
            self.verdict = None
        self.refresh()

    def notify(self, title, msg, kind=QSystemTrayIcon.Information):
        self.icon.showMessage(title, msg, kind, 6000)

    # ------------------------------------------------------------------ 창 숨기기·보이기
    def hide_window(self):
        """측정 중 X: 창만 숨김 (측정은 Engine 스레드에서 계속)."""
        self.win.hide()
        if not self.hint_shown:
            self.hint_shown = True
            self.notify("백그라운드에서 측정을 계속합니다",
                        "날짜 옆 ^ 안의 아이콘을 더블클릭하면 창이 다시 열립니다. "
                        "종료하려면 아이콘을 오른쪽 클릭한 뒤 '완전히 종료'를 선택하세요.")
        self.refresh()

    def show_window(self):
        self.win.showNormal()
        self.win.raise_()
        self.win.activateWindow()

    def _activated(self, reason):
        if reason in (QSystemTrayIcon.DoubleClick, QSystemTrayIcon.Trigger):
            self.show_window()

    # ------------------------------------------------------------------ 메뉴 명령
    def stop_measuring(self):
        if not self.ctl.measuring:
            return
        self.show_window()
        if self.win._ask("측정 멈추기", "측정을 멈추시겠습니까?", "멈추기", "계속 측정"):
            if self.ctl.engine.state == DIAGNOSIS:
                self.win._stop_diagnosis()
            else:
                self.win.base_run.stopping()
                self.ctl.stop()

    def quit(self):
        """완전히 종료: 측정 중이면 창을 보이고 기존 확인('측정 중입니다. 종료하시겠습니까?')을 거친다."""
        self.show_window()
        self.win.quit_requested = True
        if not self.win.close():                 # 취소했거나 마무리 중
            if not self.win._closing:
                self.win.quit_requested = False

    def remove(self):
        self.icon.hide()
