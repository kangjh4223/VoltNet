"""작업 표시줄 알림 영역(날짜 옆 ^ 안) 아이콘: 측정 중에 창을 닫아도 숨겨 두고 계속 측정.

- 더블클릭(또는 메뉴 '창 열기'): 창 다시 보이기
- 메뉴: 창 열기 / 측정 멈추기(측정 중일 때만) / VPN 감시 끄기(도는 중일 때만, 12-03) / 완전히 종료
- 마우스를 올리면 지금 상태 ('진단 중 · 정상', VPN 감시가 돌면 둘째 줄 'VPN 감시 · 예비 사용 중')
- 창이 숨어 있을 때 판정이 바뀌거나 기준 측정이 끝나면 Windows 알림 (누르면 창 열림).
  VPN 감시의 넘김·복귀·넘기지 못함·멈춤 알림은 메인 창(_on_vpn)이 같은 notify 로 보냄
판정·측정에는 관여하지 않는다 (Engine 이벤트를 읽기만).
"""
from PySide6.QtCore import QObject
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from netdiag.engine import BASELINE, DIAGNOSIS
from netdiag.ui import text as T

APP_NAME = "VoltNet"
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
        self.act_vpn = QAction("VPN 감시 끄기", menu)
        self.act_quit = QAction("완전히 종료", menu)
        self.act_open.triggered.connect(self.show_window)
        self.act_stop.triggered.connect(self.stop_measuring)
        self.act_vpn.triggered.connect(self.stop_vpn)
        self.act_quit.triggered.connect(self.quit)
        menu.addAction(self.act_open)
        menu.addAction(self.act_stop)
        menu.addAction(self.act_vpn)
        self.vpn_text = None                     # VPN 감시 상태 한 줄 (도는 동안만)
        self.vpn_kept = False                    # 감시는 멈췄지만 출구 서버를 켜 둠 (12-03)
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
        vpn_on = self.vpn_text is not None       # vpn_state 이벤트로 정함 (스레드가 끝나기 직전에도 꺼짐으로 보이게)
        extra = (f"\n{self.vpn_text}" if self.vpn_kept else f"\nVPN 감시 · {self.vpn_text}") if vpn_on else ""
        self.icon.setToolTip(f"{APP_NAME}\n{self.state_text()}{extra}")
        self.act_stop.setEnabled(bool(self.ctl.measuring))
        self.act_vpn.setVisible(vpn_on)
        self.act_vpn.setText("VPN 끄기" if self.vpn_kept else "VPN 감시 끄기")

    VPN_STATE_TEXT = {"base": "평소 상태 재는 중", "primary": "지켜보는 중", "backup": "예비 사용 중",
                      "try_switch": "예비로 넘겨서 확인 중", "try_return": "원래 Wi-Fi 로 돌아와 확인 중"}

    def on_event(self, ev):
        t, d = ev.type, ev.data
        if t == "vpn_state":
            self.vpn_kept = bool(not d.get("running") and d.get("kept"))
            self.vpn_text = "켜는 중" if d.get("running") else "VPN 켜짐 (감시 멈춤)" if self.vpn_kept else None
        elif t == "vpn_event" and d.get("kind") == "poll":
            self.vpn_text = self.VPN_STATE_TEXT.get((d.get("data") or {}).get("state"), self.vpn_text)
        elif t == "diagnosis_started":
            self.verdict = None
        elif t == "verdict_change":
            r = d["result"]
            before, self.verdict = self.verdict, r.verdict
            # 11-23: 쉬운 말로, 창이 숨었을 때뿐 아니라 최소화·다른 창을 볼 때도 (VM.verdict_notice, MainWindow.notify)
            from netdiag.ui import viewmodel as VM
            n = VM.verdict_notice(before, r.verdict)
            if n:
                self.win.notify(n[0], n[1], warn=n[2])
        elif t == "baseline_done":
            self.win.notify("기준점 측정이 완료되었습니다" if d.get("ok") else "기준점 측정이 완료되지 않았습니다",
                            d.get("message", ""), warn=not d.get("ok"))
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

    def stop_vpn(self):
        """메뉴 'VPN 감시 끄기': 설정 스위치를 끈 것과 같음 (예비에 있으면 되돌리고 출구 서버를 끔)."""
        if self.ctl.engine.vpn_running():
            self.win._vpn(False)
        elif self.ctl.engine.vpn_kept():           # 감시가 멈춘 뒤 켜 둔 VPN: 'VPN 끄기'
            self.win._vpn_off()

    def quit(self):
        """완전히 종료: 측정 중이면 창을 보이고 기존 확인('측정 중입니다. 종료하시겠습니까?')을 거친다."""
        self.show_window()
        self.win.quit_requested = True
        if not self.win.close():                 # 취소했거나 마무리 중
            if not self.win._closing:
                self.win.quit_requested = False

    def remove(self):
        self.icon.hide()
