"""화면 흐름 자동 확인 + 캡처 (python -m netdiag ui --sim --capture docs/screenshots).

첫 실행 → 기준 측정 → 홈 → 진단 대기 → 진단(판정 중 → 정상 → 혼잡 → 내 사용량 많음) →
닫기 확인까지 실제 Engine 으로 돌리면서 화면을 PNG 로 저장한다.
'정상 + 신호 경고'는 시뮬레이션 상황에 없어서, 실제 판정 함수로 만든 결과를 화면에 넣어 그린 미리보기다 (파일 이름에 preview).
"""
import os
import time

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from netdiag.analysis.analyzer import WindowResult
from netdiag.analysis.rules import NORMAL, WARMUP, diagnose
from netdiag.analysis.status import evaluate


class CaptureFlow(QObject):
    def __init__(self, app, win, ctl, out_dir):
        super().__init__()
        self.app, self.win, self.ctl, self.out = app, win, ctl, out_dir
        os.makedirs(out_dir, exist_ok=True)
        self.result = 1
        self.saved = []
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.pred, self.deadline, self.step = None, None, ""

    # ------------------------------------------------------------------ 진행
    def start(self):
        self.gen = self.script()
        self.timer.start(250)

    def _tick(self):
        if self.pred is not None:
            if self.pred():
                self.pred = None
            elif time.time() > self.deadline:
                return self._fail(f"시간 초과: {self.step}")
            else:
                return
        try:
            self.step, pred, timeout = next(self.gen)
        except StopIteration:
            self.timer.stop()
            return
        self.pred, self.deadline = pred, time.time() + timeout

    def _fail(self, msg):
        self.timer.stop()
        print("캡처 실패:", msg)
        self.win.grab().save(os.path.join(self.out, "fail.png"))
        self.result = 1
        self.win._closing = True
        self.ctl.stop(then=self.app.quit)

    @staticmethod
    def sleep(sec, step="잠시 기다림"):
        t = time.time() + sec
        return step, (lambda: time.time() >= t), sec + 5

    def shot(self, name, screen=None):
        path = os.path.join(self.out, f"{name}.png")
        if screen is None:
            self.win.grab().save(path)
        else:                                    # 머리글 띠·왼쪽 바는 스크롤 영역 밖이라 이어 붙임 (스크롤 내용 전체)
            from PySide6.QtGui import QColor, QPainter, QPixmap
            from netdiag.ui import theme
            area = getattr(screen, "area", None)
            head, rail = self.win.header.grab(), self.win.rail.grab()   # rail: 너비·높이만 씀
            body = area.widget().grab() if area is not None else screen.grab()
            h = max(body.height(), rail.height())
            pm = QPixmap(max(head.width(), rail.width() + body.width()), head.height() + h)
            pm.fill(QColor(theme.CARD))
            p = QPainter(pm)
            p.drawPixmap(0, 0, head)
            from PySide6.QtCore import QRect
            bh = 84                              # 바 아래쪽(구분선 + 설정)은 이어 붙인 그림의 맨 아래로 (실제 창처럼)
            rw, rh = self.win.rail.width(), self.win.rail.height()
            p.drawPixmap(0, head.height(), self.win.rail.grab(QRect(0, 0, rw, rh - bh)))
            p.drawPixmap(0, pm.height() - bh, self.win.rail.grab(QRect(0, rh - bh, rw, bh)))
            p.fillRect(rail.width() - 1, head.height(), 1, h, QColor(theme.BORDER))   # 바 오른쪽 선을 끝까지
            p.drawPixmap(rail.width(), head.height(), body)
            p.end()
            pm.save(path)
        self.saved.append(path)
        print("저장:", path)

    def narrow(self, on):
        """좁은 창 배치로 (11-22): 처음 열 때와 같은 폭(780) / 원래 캡처 크기로."""
        from netdiag.ui.main_window import COMPACT_OPEN_W
        self.win.resize(max(self.win.min_width, COMPACT_OPEN_W) if on else 1360, 750)
        return self.sleep(0.6, "창 크기 바꿈")

    def verdict(self):
        r = self.win.diag.result
        return r.verdict if r else None

    # ------------------------------------------------------------------ 흐름
    def script(self):
        w, ctl = self.win, self.ctl
        yield self.sleep(1.5)
        yield "네트워크 정보", (lambda: "확인하는 중" not in w.first.net_box.text()), 20
        self.shot("01_first_run", w.first)
        w.first.name_edit.setText("도서관 오후")
        w.first.start_btn.click()
        self.shot("02_first_run_preparing", w.first)
        yield "기준 측정 화면", (lambda: w.stack.currentWidget() is w.base_run), 30
        yield self.sleep(min(25, ctl.baseline_duration() * 0.4))
        self.shot("03_baseline_running", w.base_run)
        yield self.narrow(True)
        self.shot("03n_baseline_running_narrow", w.base_run)
        yield self.narrow(False)
        yield "기준 측정 끝", (lambda: w._baseline_done), ctl.baseline_duration() + 60
        yield self.sleep(1)
        self.shot("04_baseline_done", w.base_run)
        w.base_run.home_btn.click()
        yield self.sleep(1.5)
        self.shot("05_home", w.home)
        yield self.narrow(True)
        self.shot("05n_home_narrow", w.home)
        yield self.narrow(False)
        w.rail.btns["diag"].click()                  # 왼쪽 바 '진단': 진단 중이 아니면 대기 화면 (11-22)
        yield self.sleep(0.5)
        self.shot("05b_diagnosis_idle", w.idle)
        if w.scan is not None:                       # 탐색 (실험 기능, 시뮬레이션 목록): 스캔 → 빠른 측정 결과
            w.rail.btns["scan"].click()
            yield "탐색 목록", (lambda: w.scan.scan is not None and not self.ctl.engine.wifi_busy), 20
            yield self.narrow(True)
            self.shot("05c_scan_narrow", w.scan)
            if self.ctl.engine.request_wifi_measure():   # 확인 창 없이 (외장 없는 시뮬레이션이라 화면 버튼은 확인을 물음)
                w.scan.clear_measured()
                w.scan.set_busy("measure")
            yield "탐색 측정", (lambda: w.scan.measured is not None and not self.ctl.engine.wifi_busy), 30
            yield self.sleep(0.5)
            self.shot("05d_scan_measured_narrow", w.scan)
            w.rail.settings.click()                  # 설정 (11-22 밤)
            yield "설정 외장 확인", (lambda: not w.settings_scr.adapter_row.desc.text().startswith("확인하는 중")), 20
            self.shot("05e_settings_narrow", w.settings_scr)
            yield self.narrow(False)
        w.rail.btns["home"].click()
        yield self.sleep(0.5)
        w.home.diag_btn.click()
        yield "진단 화면", (lambda: w.stack.currentWidget() is w.diag), 30
        yield self.sleep(8)
        self.shot("06_diagnosis_warmup", w.diag)
        yield "첫 판정 정상", (lambda: self.verdict() == NORMAL), 150
        yield self.sleep(6)
        self.shot("07_diagnosis_normal", w.diag)
        ctl.set_sim_scenario("congestion")
        yield "혼잡 판정", (lambda: self.verdict() == "Wi-Fi 혼잡·간섭"), 150
        yield self.sleep(8)
        self.shot("08_diagnosis_congestion", w.diag)
        yield self.narrow(True)                      # 좁은 창: 세로 배치, 측정 지표는 접힘 + 요약 한 줄
        self.shot("08n_diagnosis_congestion_narrow", w.diag)
        w.diag.metrics.set_expanded(True)            # 펼친 모습
        yield self.sleep(0.6)
        self.shot("08n2_diagnosis_congestion_narrow_open", w.diag)
        w.diag.metrics.set_expanded(False)
        yield self.narrow(False)
        ctl.set_sim_scenario("own_traffic")
        yield "내 트래픽 포화 판정", (lambda: self.verdict() == "내 트래픽 포화"), 150
        yield self.sleep(5)
        self.shot("09_diagnosis_own_traffic", w.diag)
        ctl.set_sim_scenario("normal")               # 미리보기(정상 + 신호 경고)는 정상 상태에서 만듦 (11-27: 조치 후 다시 확인 단계가 하던 일)
        yield "정상 복귀", (lambda: self.verdict() == NORMAL), 200
        yield self.sleep(3)
        self.preview_weak_signal()
        # 경고 줄이 생긴 뒤 배치가 끝나기 전에 찍으면 그래프 카드가 눌려 찍힘 (11-27). 기다리면 진짜 판정이 미리보기를 덮어서
        # 배치 요청만 바로 처리
        from PySide6.QtCore import QCoreApplication, QEvent
        for _ in range(3):
            QCoreApplication.sendPostedEvents(None, QEvent.LayoutRequest)
        self.shot("12_preview_normal_weak_signal", w.diag)
        QTimer.singleShot(0, w.close)
        yield "닫기 확인", (lambda: isinstance(QApplication.activeModalWidget(), QMessageBox)), 10
        box = QApplication.activeModalWidget()
        box.grab().save(os.path.join(self.out, "13_close_confirm.png"))
        self.saved.append(os.path.join(self.out, "13_close_confirm.png"))
        self.result = 0
        for b in box.buttons():
            if b.text() == "종료":
                b.click()
        yield "측정 마무리", (lambda: not ctl.measuring), 30

    def preview_weak_signal(self):
        """정상 + 신호 약함 경고 상태를 실제 판정 함수로 만들어 화면에 넣는다 (시뮬레이션에 없는 상태)."""
        d = self.win.diag
        r = d.result
        base = (d.info or {}).get("baseline_stats") or {}
        stats = dict(r.stats)
        med = (base.get("rssi_med") or {}).get("median") or -55
        stats["rssi_med"] = min(med - 15, -66)
        cfg = self.ctl.cfg
        status = evaluate(stats, base, cfg)
        raw = diagnose(stats, status, cfg)
        raw.detail.update(rx_rate=360.0, rx_rate_base=(base.get("rx_rate_med") or {}).get("median") or 1201.0)
        res = WindowResult(time.time(), stats, status, raw, raw.label, raw.confidence)
        assert res.verdict == NORMAL and raw.detail.get("weak_signal"), res.verdict
        d.result = res
        d._render(res)
        assert WARMUP != res.verdict
