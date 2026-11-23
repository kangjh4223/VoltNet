"""'탐색' 화면 (왼쪽 바 돋보기, 실험 기능, 2026-11-22 사용자 설계).

위: 지금 연결 + 새로고침 아이콘(누르면 주변 Wi-Fi 목록을 다시 읽음) / 가운데: 주변 Wi-Fi 목록 /
아래: [빠른 측정] → 후보에 잠깐씩 붙어서 재고 점수를 목록에 반영 → 확실히 나은 곳이 있으면 [갈아타기].
측정 후 바로 갈아타기·원클릭 옵션은 설정 화면에 (나중).
화면은 Engine 만 부른다 (설계 결정 11): request_wifi_scan / request_wifi_measure / request_wifi_switch → 이벤트."""
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QScrollArea, QToolButton, QVBoxLayout, QWidget

from netdiag.ui import scanview as SV
from netdiag.ui import theme
from netdiag.ui.widgets.common import button, hline, label, line_icon

COLS = ("이름", "신호", "대역", "점수", "상태")
TONE = {"ok": theme.BLUE, "warn": theme.ORANGE, "muted": theme.MUTED, "plain": theme.TEXT}
PAD = 28


class ScanScreen(QWidget):
    refreshRequested = Signal()
    measureRequested = Signal()
    switchRequested = Signal(object)         # 갈아탈 측정 결과 행

    def __init__(self):
        super().__init__()
        self.scan, self.measured, self.busy = None, None, None
        self.locked = False                      # 예비 연결이 도는 중 (외장을 그쪽이 씀): 측정·갈아타기 막음 (11-23)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.area = area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        page = QWidget()
        page.setObjectName("scanpage")
        page.setStyleSheet(f"#scanpage {{ background: {theme.CARD}; }}")
        area.setWidget(page)
        lay.addWidget(area)
        col = QVBoxLayout(page)
        col.setContentsMargins(PAD, 22, PAD, 22)
        col.setSpacing(10)

        head = QHBoxLayout()
        head.addWidget(label("Wi-Fi 탐색", "h2"))
        head.addStretch(1)
        self.refresh = QToolButton()             # 새로고침 아이콘 (글자 없이, 11-22 사용자)
        self.refresh.setIcon(line_icon("refresh", theme.MUTED, 20))
        self.refresh.setIconSize(QSize(20, 20))
        self.refresh.setAutoRaise(True)
        self.refresh.setCursor(Qt.PointingHandCursor)
        self.refresh.setToolTip("새로고침")
        self.refresh.setStyleSheet("QToolButton { border: none; background: transparent; padding: 4px; }"
                                   f"QToolButton:hover {{ background: {theme.GREY_SOFT}; border-radius: 6px; }}")
        self.refresh.clicked.connect(self.refreshRequested)
        head.addWidget(self.refresh)
        col.addLayout(head)
        self.current = label("", wrap=True)
        self.current.setStyleSheet("font-size: 14px; font-weight: 700;")
        col.addWidget(self.current)
        col.addSpacing(6)

        self.grid_box = QWidget()
        self.grid = QGridLayout(self.grid_box)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(0)
        self.grid.setVerticalSpacing(0)
        col.addWidget(self.grid_box)
        self.empty = label("주변 Wi-Fi 를 찾는 중…", "muted")
        col.addWidget(self.empty)

        col.addSpacing(6)
        col.addWidget(hline())
        self.progress = label("", "muted", wrap=True)     # 측정 진행 (마지막 한 줄)
        col.addWidget(self.progress)
        self.reason = label("", wrap=True)                # 측정 뒤 판단
        col.addWidget(self.reason)
        self.lock_note = label("예비 연결이 켜져 있는 동안은 측정·전환을 하지 않습니다.", "muted", wrap=True)
        self.lock_note.hide()
        col.addWidget(self.lock_note)
        brow = QHBoxLayout()
        self.measure_btn = button("빠른 측정", "primary")   # 11-22 사용자: '후보 재 보기' 는 길어서
        self.measure_btn.setToolTip("후보 Wi-Fi 에 잠깐씩 연결해 실제 속도·응답을 잽니다 (약 1분)")
        self.measure_btn.clicked.connect(self.measureRequested)
        brow.addWidget(self.measure_btn)
        self.switch_btn = button("갈아타기", "primary")
        self.switch_btn.clicked.connect(lambda: self.switchRequested.emit(self._target))
        self.switch_btn.hide()
        brow.addWidget(self.switch_btn)
        brow.addStretch(1)
        col.addLayout(brow)
        col.addStretch(1)
        self._target = None
        self.render()

    # ------------------------------------------------------------------ 상태
    def set_scan(self, scan):
        self.scan = scan
        if scan and self.measured and self.measured.get("_scan_time", 0) < scan.get("time", 0) - 600:
            self.measured = None                 # 10분 넘은 측정은 목록에서 지움 (주변 상태가 바뀜)
        self.render()

    def set_measured(self, measured):
        self.measured = dict(measured, _scan_time=(self.scan or {}).get("time", 0)) if measured else None
        self.render()

    def clear_measured(self):
        self.measured = None
        self.render()

    def set_busy(self, kind):
        """kind: 'scan' / 'measure' / 'switch' / None."""
        self.busy = kind
        self.refresh.setEnabled(kind is None)
        self.measure_btn.setEnabled(kind is None and bool(self.scan) and not self.locked)
        self.measure_btn.setText("측정 중…" if kind == "measure" else "빠른 측정")
        self.switch_btn.setEnabled(kind is None and not self.locked)
        if kind == "switch":
            self.switch_btn.setText("갈아타는 중…")
        if kind == "scan" and not self.scan:
            self.empty.setText("주변 Wi-Fi 를 찾는 중…")
        if kind is None:
            self.render()

    def set_locked(self, locked):
        self.locked = bool(locked)
        self.render()

    def set_progress(self, text):
        self.progress.setText(text)
        self.progress.setVisible(bool(text))

    def show_error(self, text):
        self.reason.setText(text)
        self.reason.setStyleSheet(f"color: {theme.ORANGE}; font-weight: 700;")
        self.reason.show()

    # ------------------------------------------------------------------ 그리기
    def render(self):
        self.current.setText(f"지금 연결: {SV.current_line(self.scan)}" if self.scan else "")
        rows = SV.table(self.scan, self.measured) if self.scan else []
        self._fill(rows)
        self.empty.setVisible(not rows)
        if self.scan and not rows:
            self.empty.setText("주변에 보이는 Wi-Fi 가 없습니다.")
        text, best = SV.decision_line(self.measured)
        self.reason.setText(text)
        self.reason.setStyleSheet(f"color: {theme.TEXT}; font-weight: {700 if best else 400};")
        self.reason.setVisible(bool(text))
        self._target = best
        self.switch_btn.setVisible(best is not None)
        if best is not None:
            self.switch_btn.setText(f"갈아타기: {best['ssid']}")
        self.measure_btn.setEnabled(self.busy is None and bool(self.scan) and not self.locked)
        self.switch_btn.setEnabled(self.busy is None and not self.locked)
        self.lock_note.setVisible(self.locked)
        if self.busy is None:
            self.set_progress("")

    def _fill(self, rows):
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w:
                w.hide()
                w.deleteLater()
        if not rows:
            return
        for c, h in enumerate(COLS):
            hl = label(h, "muted")
            hl.setStyleSheet(f"color: {theme.MUTED}; background: {theme.TABLE_HEAD}; padding: 8px 12px; "
                             f"border-top: 1px solid {theme.BORDER}; border-bottom: 1px solid {theme.BORDER};")
            self.grid.addWidget(hl, 0, c)
        for i, r in enumerate(rows, start=1):
            bg = theme.BLUE_SOFT if r["current"] else theme.SELECT_SOFT if r["pick"] else theme.CARD
            name = r["ssid"] + (f"&nbsp;&nbsp;<span style='color:{theme.BLUE}; font-size:12px; font-weight:700'>"
                                f"지금 연결</span>" if r["current"] else "") + \
                (f"&nbsp;&nbsp;<span style='color:{theme.ACCENT}; font-size:12px; font-weight:700'>추천</span>"
                 if r["pick"] else "")
            sig = r["signal"] + (f" <span style='color:{theme.FAINT}; font-size:12px'>{r['dbm']}dBm</span>"
                                 if r["dbm"] is not None else "")
            score_style = "font-weight: 800;" if r["score_kind"] == "measured" else f"color: {theme.MUTED};"
            cells = [(name, "font-weight: 800;"), (sig, ""), (r["band"], ""), (r["score"], score_style),
                     (r["status"], f"color: {TONE[r['tone']]};")]
            for c, (txt, style) in enumerate(cells):
                w = label(txt, rich=True, wrap=c == 4)
                w.setStyleSheet(f"{style} background: {bg}; padding: 10px 12px; "
                                f"border-bottom: 1px solid {theme.BORDER};"
                                + ("" if r["usable"] else f"color: {theme.FAINT};"))
                self.grid.addWidget(w, i, c)
        for c, st in enumerate((4, 2, 1, 1, 3)):
            self.grid.setColumnStretch(c, st)
