"""'탐색' 화면 (왼쪽 바 돋보기, 실험 기능, 2026-11-22 사용자 설계).

위: 지금 연결 + 새로고침 아이콘(누르면 주변 Wi-Fi 목록을 다시 읽음) / 가운데: 주변 Wi-Fi 목록 /
아래: [빠른 측정] → 후보에 잠깐씩 붙어서 재고 점수를 목록에 반영 → 확실히 나은 곳이 있으면 [갈아타기].
목록 여러 개 선택(클릭·Shift·Ctrl·드래그) + 우클릭 메뉴 또는 [비밀번호 적용] 버튼으로 고른 Wi-Fi 에 비밀번호를 한 번에 (11-23 사용자).
화면은 Engine 만 부른다 (설계 결정 11): request_wifi_scan / request_wifi_measure / request_wifi_switch → 이벤트."""
from PySide6.QtCore import QEvent, QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (QCheckBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLineEdit, QMenu, QProgressBar,
                               QScrollArea, QToolButton, QVBoxLayout, QWidget)

from netdiag.ui import scanview as SV
from netdiag.ui import theme
from netdiag.ui.widgets.common import button, label, line_icon, spun_icon

COLS = ("이름", "신호", "대역", "점수", "상태")
def tone_color(tone):
    """상태 글자색 (테마를 바꾸면 그때 값을 읽게 함수로, 11-25)."""
    return {"ok": theme.BLUE, "warn": theme.ORANGE, "muted": theme.MUTED, "plain": theme.TEXT}[tone]


PAD = 28
SPIN_MS, SPIN_STEP = 30, 12                  # 새로고침 아이콘: 30ms 마다 12도 = 0.9초에 한 바퀴
SPIN_EASE, SPIN_MIN = 0.18, 1.5              # 멈출 때: 남은 각도의 18%씩(최소 1.5도) → 원래 모양에서 스르르 멈춤


def spin_next(angle, stopping):
    """다음 각도와 멈춤 여부 (순수 함수). 도는 중엔 SPIN_STEP 씩. 멈추는 중이면 360(= 원래 모양)까지 남은 만큼
    감속하며 가서 정확히 360 에서 멈춘다 (멈춤 직전에 지나치거나 어중간한 각도에서 서지 않게)."""
    if not stopping:
        return (angle + SPIN_STEP) % 360, False
    rest = 360 - angle
    step = min(SPIN_STEP, max(SPIN_MIN, rest * SPIN_EASE))
    if step >= rest - 0.01:
        return 0.0, True
    return angle + step, False


class ScanScreen(QWidget):
    refreshRequested = Signal()
    measureRequested = Signal()
    switchRequested = Signal(object)         # 갈아탈 측정 결과 행
    passwordRequested = Signal(list)         # [(SSID, 인증 방식)]: 고른 Wi-Fi 에 같은 비밀번호 입력 (11-23)
    copyRequested = Signal(list, str)        # [(SSID, 인증 방식)], 저장된 Wi-Fi 이름: 그 Wi-Fi 와 같은 비밀번호
    loginRequested = Signal(list)            # [(SSID, 인증 방식)]: 아이디·비밀번호 Wi-Fi (학교·회사)

    def __init__(self):
        super().__init__()
        self.scan, self.measured, self.busy = None, None, None
        self.locked = False                      # 예비 연결이 도는 중 (외장을 그쪽이 씀): 측정·갈아타기 막음 (11-23)
        self.share = False                       # 설정 '다른 대역에 같은 비밀번호 시도' (11-23)
        self.selected = set()                    # 고른 줄의 SSID
        self._rows, self._cells = [], []         # 지금 보이는 줄, 줄마다 [(칸 위젯, 바탕을 뺀 스타일, 기본 바탕)]
        self._anchor, self._drag = None, False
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
        self._spin = QTimer(self)                # 찾는 동안 ↻ 가 돎 → 끝나면 제자리 (2026-11-25 사용자: 새로고침이 되는지 몰라서)
        self._spin.setInterval(SPIN_MS)
        self._spin.timeout.connect(self._spin_step)
        self._angle = 0.0
        self._stopping = False
        self.measure_btn = button("빠른 측정", "primary")   # 11-22 사용자: '후보 재 보기' 는 길어서. 11-25: 목록 아래 → 머리줄 ↻ 옆
        self.measure_btn.setToolTip("후보 Wi-Fi 에 잠깐씩 연결해 실제 속도·응답을 잽니다 (약 1분)")
        self.measure_btn.clicked.connect(self.measureRequested)
        head.addWidget(self.measure_btn)
        head.addSpacing(4)
        head.addWidget(self.refresh)
        col.addLayout(head)
        self.current = label("", wrap=True)
        self.current.setStyleSheet("font-size: 14px; font-weight: 700;")
        col.addWidget(self.current)

        # 진행·판단·갈아타기는 목록 위에 (11-25 사용자: Wi-Fi 가 많으면 아래로 밀려 안 보였음)
        self.live = None                         # 빠른 측정 진행 {"plan", "cur"} (측정 중에만)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(4)
        self.bar.setStyleSheet(f"QProgressBar {{ background: {theme.GREY_SOFT}; border: none; border-radius: 2px; }}"
                               f"QProgressBar::chunk {{ background: {theme.BLUE}; border-radius: 2px; }}")
        self.bar.hide()
        col.addWidget(self.bar)
        self.progress = label("", "muted", wrap=True)     # 측정 중: 'N / 전체 측정 중 · 이름', 그 밖: 진행 문구
        col.addWidget(self.progress)
        self.reason = label("", wrap=True)                # 측정 뒤 판단
        col.addWidget(self.reason)
        self.lock_note = label("예비 연결이 켜져 있는 동안은 측정·전환을 하지 않습니다.", "muted", wrap=True)
        self.lock_note.hide()
        col.addWidget(self.lock_note)
        brow = QHBoxLayout()
        self.switch_btn = button("갈아타기", "primary")
        self.switch_btn.clicked.connect(lambda: self.switchRequested.emit(self._target))
        self.switch_btn.hide()
        brow.addWidget(self.switch_btn)
        brow.addStretch(1)
        col.addLayout(brow)
        col.addSpacing(6)

        self.grid_box = QWidget()
        self.grid = QGridLayout(self.grid_box)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(0)
        self.grid.setVerticalSpacing(0)
        col.addWidget(self.grid_box)
        self.empty = label("주변 Wi-Fi 를 찾는 중…", "muted")
        col.addWidget(self.empty)
        srow = QHBoxLayout()                     # 고른 줄이 있을 때만: N개 선택 · [비밀번호 적용]
        self.sel_note = label("", "muted")
        srow.addWidget(self.sel_note)
        srow.addStretch(1)
        self.apply_btn = button("비밀번호 적용", "secondary")
        self.apply_btn.clicked.connect(
            lambda: self._menu(self.apply_btn.mapToGlobal(QPoint(0, self.apply_btn.height()))))
        srow.addWidget(self.apply_btn)
        col.addLayout(srow)
        col.addStretch(1)
        self._target = None
        self._error = ""                         # 마지막 오류 (다음 작업을 시작할 때까지 남김. 끝나고 다시 그려도 안 사라지게)
        self.render()

    # ------------------------------------------------------------------ 상태
    def set_scan(self, scan):
        self.scan = scan
        if scan and self.measured and self.measured.get("_scan_time", 0) < scan.get("time", 0) - 600:
            self.measured = None                 # 10분 넘은 측정은 목록에서 지움 (주변 상태가 바뀜)
        self.render()

    def set_measured(self, measured):
        self.measured = dict(measured, _scan_time=(self.scan or {}).get("time", 0)) if measured else None
        self.live = None
        self.render()

    def set_step(self, step):
        """빠른 측정 진행 (Engine wifi_progress 의 step): plan = 잴 목록, start = 이 Wi-Fi 를 재기 시작."""
        if step.get("phase") == "plan":
            self.live = {"plan": list(step.get("ssids") or []), "cur": None}
        elif step.get("phase") == "start":
            self.live = {"plan": (self.live or {}).get("plan") or [step["ssid"]], "cur": step.get("ssid")}
        self.render()

    def clear_measured(self):
        self.measured = None
        self.render()

    def set_busy(self, kind):
        """kind: 'scan' / 'measure' / 'switch' / 'password' / None."""
        self.busy = kind
        if kind is not None:
            self._error = ""
        self.refresh.setEnabled(kind is None)
        self._set_spinning(kind == "scan")
        self.measure_btn.setEnabled(kind is None and bool(self.scan) and not self.locked)
        self.measure_btn.setText("측정 중…" if kind == "measure" else "빠른 측정")
        self.switch_btn.setEnabled(kind is None and not self.locked)
        self.apply_btn.setEnabled(kind is None)
        if kind == "switch":
            self.switch_btn.setText("갈아타는 중…")
        if kind == "scan" and not self.scan:
            self.empty.setText("주변 Wi-Fi 를 찾는 중…")
        if kind is None:
            self.live = None
            self.render()

    def _set_spinning(self, on):
        """on: 돌기 시작(이미 돌면 그대로, 멈추는 중이면 다시 돎). off: 바로 서지 않고 원래 모양(0°)까지 마저 돌며 감속해 멈춤."""
        if on:
            self._stopping = False
            if not self._spin.isActive():
                self._angle = 0.0
                self.refresh.setToolTip("새로고침 중")
                self._spin.start()
        elif self._spin.isActive():
            self._stopping = True

    def _spin_step(self):
        self._angle, done = spin_next(self._angle, self._stopping)
        if done:
            self._spin.stop()
            self._stopping = False
            self._angle = 0.0
            self.refresh.setIcon(line_icon("refresh", theme.MUTED, 20))
            self.refresh.setToolTip("새로고침")
            return
        self.refresh.setIcon(spun_icon("refresh", theme.BLUE, 20, self._angle))

    def retheme(self, old, new):
        """테마를 바꿨을 때 (retheme.py): 그림으로 만든 새로고침 아이콘만 다시 (도는 중이면 다음 장면에서 새 색)."""
        if not self._spin.isActive():
            self.refresh.setIcon(line_icon("refresh", theme.MUTED, 20))

    def set_share(self, on):
        self.share = bool(on)
        self.render()

    def set_locked(self, locked):
        self.locked = bool(locked)
        self.render()

    def set_progress(self, text):
        """진행 문구 (스캔·비밀번호·갈아타기). 빠른 측정 중에는 요약 한 줄(_show_live)이 이 자리를 쓴다."""
        if self.live is not None:
            return
        self.progress.setText(text)
        self.progress.setVisible(bool(text))

    def _show_live(self):
        text, frac = SV.live_summary(self.live)
        self.bar.setVisible(frac is not None)
        if frac is not None:
            self.bar.setValue(int(frac * 1000))
        if self.live is not None:
            self.progress.setText(text)
            self.progress.setStyleSheet(f"color: {theme.BLUE}; font-weight: 700;")
            self.progress.setVisible(bool(text))
        else:
            self.progress.setStyleSheet("")

    def show_error(self, text):
        self._error = text
        self.reason.setText(text)
        self.reason.setStyleSheet(f"color: {theme.ORANGE}; font-weight: 700;")
        self.reason.show()

    # ------------------------------------------------------------------ 여러 개 선택 (11-23)
    def select_row(self, idx, ctrl=False, shift=False):
        """클릭 하나: 그냥 = 그 줄만(이미 그 줄만 골라져 있으면 해제), Ctrl = 더하기/빼기, Shift = 기준 줄부터 여기까지."""
        if not 0 <= idx < len(self._rows):
            return
        ssid = self._rows[idx]["ssid"]
        if shift and self._anchor is not None:
            self._select_range(self._anchor, idx, keep=ctrl)
            return
        if ctrl:
            self.selected ^= {ssid}
        else:
            self.selected = set() if self.selected == {ssid} else {ssid}
        self._anchor = idx
        self._paint_selection()

    def _select_range(self, a, b, keep=False):
        lo, hi = sorted((a, b))
        rng = {r["ssid"] for r in self._rows[lo:hi + 1]}
        self.selected = (self.selected | rng) if keep else rng
        self._paint_selection()

    def clear_selection(self):
        self.selected = set()
        self._paint_selection()

    def targets(self):
        """고른 줄 중 비밀번호를 넣을 수 있는 것 [(SSID, 인증)] + 못 넣는 이유 (없으면 '')."""
        sel = [r for r in self._rows if r["ssid"] in self.selected]
        ok = [(r["ssid"], r.get("auth") or "") for r in sel if r.get("enter")]
        why = "" if ok or self.login_targets() else "고른 Wi-Fi 는 이미 저장되어 있거나 비밀번호가 필요 없습니다"
        return ok, why

    def login_targets(self):
        """고른 줄 중 아이디·비밀번호를 넣을 Wi-Fi (학교·회사)."""
        return [(r["ssid"], r.get("auth") or "") for r in self._rows if r["ssid"] in self.selected and r.get("login")]

    def menu_items(self):
        """우클릭 메뉴·버튼 메뉴 내용 (테스트용으로도): [(글, 동작 또는 None, [하위 (글, 동작)])]."""
        ok, why = self.targets()
        login = self.login_targets()
        if not ok and not login:
            return [(why or "고른 Wi-Fi 가 없습니다", None, []), ("선택 해제", self.clear_selection, [])]
        items = []
        if ok:
            items += self._psk_items(ok)
        if login:
            nl = f" ({len(login)}개)" if len(login) > 1 else ""
            items.append((f"아이디·비밀번호 입력{nl}…", lambda: self.loginRequested.emit(login), []))
        items.append(("선택 해제", self.clear_selection, []))
        return items

    def _psk_items(self, ok):
        n = f" ({len(ok)}개)" if len(ok) > 1 else ""
        names = {s for s, _ in ok}
        from netdiag.experimental.creds import siblings
        sib = siblings((self.scan or {}).get("rows") or [])
        first = [sib[s] for s, _ in ok if s in sib]
        saved = [x for x in (self.scan or {}).get("saved_psk") or [] if x not in names]
        saved = sorted(saved, key=lambda x: (x not in first, saved.index(x)))
        sub = [(x, lambda _=False, x=x: self.copyRequested.emit(ok, x)) for x in saved]
        items = [(f"비밀번호 입력{n}…", lambda: self.passwordRequested.emit(ok), [])]
        if sub:
            items.append((f"저장된 Wi-Fi 와 같은 비밀번호{n}", None, sub))
        return items

    def _menu(self, pos):
        m = QMenu(self)
        for text, act, sub in self.menu_items():
            if sub:
                sm = m.addMenu(text)
                for st, sa in sub:
                    sm.addAction(st).triggered.connect(sa)
            else:
                a = m.addAction(text)
                if act:
                    a.triggered.connect(act)
                else:
                    a.setEnabled(False)
        m.exec(pos)

    def _row_at(self, global_pos):
        w = self.grid_box.childAt(self.grid_box.mapFromGlobal(global_pos))
        while w is not None and w is not self.grid_box:
            r = w.property("row")
            if r is not None:
                return r
            w = w.parentWidget()
        return None

    def eventFilter(self, obj, ev):
        idx = obj.property("row")
        if idx is None or self.busy is not None:
            return super().eventFilter(obj, ev)
        t = ev.type()
        if t == QEvent.MouseButtonPress:
            mods = ev.modifiers()
            if ev.button() == Qt.LeftButton:
                self.select_row(idx, bool(mods & Qt.ControlModifier), bool(mods & Qt.ShiftModifier))
                self._drag = not (mods & (Qt.ControlModifier | Qt.ShiftModifier))
                return True
            if ev.button() == Qt.RightButton:
                if self._rows[idx]["ssid"] not in self.selected:
                    self.selected, self._anchor = {self._rows[idx]["ssid"]}, idx
                    self._paint_selection()
                self._menu(ev.globalPosition().toPoint())
                return True
        elif t == QEvent.MouseMove and self._drag and ev.buttons() & Qt.LeftButton and self._anchor is not None:
            r = self._row_at(ev.globalPosition().toPoint())
            if r is not None:
                self._select_range(self._anchor, r)
            return True
        elif t == QEvent.MouseButtonRelease:
            self._drag = False
        return super().eventFilter(obj, ev)

    def _paint_selection(self):
        for r, cells in zip(self._rows, self._cells):
            picked = r["ssid"] in self.selected
            for w, style, bg in cells:
                w.setStyleSheet(f"{style} background: {theme.PICK_ROW if picked else bg};")
        ok, _why = self.targets()
        k = len(ok) + len(self.login_targets())
        n = len(self.selected)
        self.sel_note.setText(f"{n}개 선택 · 우클릭으로도 적용할 수 있습니다" if n else "")
        self.sel_note.setVisible(bool(n))
        self.apply_btn.setVisible(bool(n))
        self.apply_btn.setText(f"비밀번호 적용 ({k})" if k > 1 else "비밀번호 적용")

    # ------------------------------------------------------------------ 그리기
    def render(self):
        self.current.setText(f"지금 연결: {SV.current_line(self.scan)}" if self.scan else "")
        rows = SV.live_rows(SV.table(self.scan, self.measured, self.share), self.live) if self.scan else []
        self._fill(rows)
        self._show_live()
        self.empty.setVisible(not rows)
        if self.scan and not rows:
            self.empty.setText("주변에 보이는 Wi-Fi 가 없습니다.")
        text, best = SV.decision_line(self.measured)
        self.reason.setText(text)
        self.reason.setStyleSheet(f"color: {theme.TEXT}; font-weight: {700 if best else 400};")
        self.reason.setVisible(bool(text))
        if self._error:
            self.show_error(self._error)
        self._target = best
        self.switch_btn.setVisible(best is not None)
        if best is not None:
            self.switch_btn.setText(f"갈아타기: {best['ssid']}")
        self.measure_btn.setEnabled(self.busy is None and bool(self.scan) and not self.locked)
        self.switch_btn.setEnabled(self.busy is None and not self.locked)
        self.lock_note.setVisible(self.locked)
        if self.busy is None and self.live is None:
            self.set_progress("")

    def _fill(self, rows):
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w:
                w.hide()
                w.deleteLater()
        self._rows, self._cells = rows, []
        self.selected &= {r["ssid"] for r in rows}       # 목록에서 사라진 줄은 선택에서도 뺌
        if self._anchor is not None and self._anchor >= len(rows):
            self._anchor = None
        if rows:
            for c, h in enumerate(COLS):
                hl = label(h, "muted")
                hl.setStyleSheet(f"color: {theme.MUTED}; background: {theme.TABLE_HEAD}; padding: 8px 12px; "
                                 f"border-top: 1px solid {theme.BORDER}; border-bottom: 1px solid {theme.BORDER};")
                self.grid.addWidget(hl, 0, c)
        for i, r in enumerate(rows):
            bg = theme.BLUE_SOFT if r["current"] else theme.SELECT_SOFT if r["pick"] else theme.CARD
            name = r["ssid"] + (f"&nbsp;&nbsp;<span style='color:{theme.BLUE}; font-size:12px; font-weight:700'>"
                                f"지금 연결</span>" if r["current"] else "") + \
                (f"&nbsp;&nbsp;<span style='color:{theme.ACCENT}; font-size:12px; font-weight:700'>추천</span>"
                 if r["pick"] else "")
            sig = r["signal"] + (f" <span style='color:{theme.FAINT}; font-size:12px'>{r['dbm']}dBm</span>"
                                 if r["dbm"] is not None else "")
            score_style = "font-weight: 800;" if r["score_kind"] == "measured" else f"color: {theme.MUTED};"
            cells = [(name, "font-weight: 800;"), (sig, ""), (r["band"], ""), (r["score"], score_style),
                     (r["status"], f"color: {tone_color(r['tone'])};")]
            row_cells = []
            for c, (txt, style) in enumerate(cells):
                w = label(txt, rich=True, wrap=c == 4)
                st = (f"{style} padding: 10px 12px; border-bottom: 1px solid {theme.BORDER};"
                      + ("" if r["usable"] else f"color: {theme.FAINT};"))
                w.setProperty("row", i)
                w.installEventFilter(self)
                row_cells.append((w, st, bg))
                self.grid.addWidget(w, i + 1, c)
            self._cells.append(row_cells)
        for c, st in enumerate((4, 2, 1, 1, 3)):
            self.grid.setColumnStretch(c, st)
        self._paint_selection()


class PasswordDialog(QDialog):
    """Wi-Fi 비밀번호 입력 (11-23). 고른 Wi-Fi 여러 개에 같은 비밀번호. 형식만 여기서 확인하고(8~63자), 맞는지는 다음 빠른
    측정에서 연결해 봐야 안다. 비밀번호는 Engine → Windows 프로필로만 가고 이 프로그램에는 남지 않는다.
    login=True 면 아이디 칸도 (학교·회사 Wi-Fi). 결과 password() / login() = (아이디, 비밀번호)."""

    def __init__(self, ssids, parent=None, login=False, extra=()):
        super().__init__(parent)
        from netdiag.experimental.creds import login_problem, password_problem
        self.is_login = login
        self._problem = ((lambda pw: login_problem(self.user.text(), pw)) if login else password_problem)
        ssids = [ssids] if isinstance(ssids, str) else list(ssids)
        self.setWindowTitle("Wi-Fi 비밀번호")
        self.setMinimumWidth(380)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(10)
        name = label(ssids[0] if len(ssids) == 1 else f"Wi-Fi {len(ssids)}개", wrap=True)
        name.setStyleSheet("font-size: 16px; font-weight: 800;")
        lay.addWidget(name)
        if len(ssids) > 1:
            lay.addWidget(label(", ".join(ssids), "muted", wrap=True))
        what = "아이디·비밀번호" if login else "비밀번호"
        lay.addWidget(label(f"{what}는 Windows 에 저장되며 이 프로그램에는 남지 않습니다. "
                            "다음 빠른 측정에서 연결되지 않으면 지웁니다."
                            + (" 처음 연결할 때 Windows 가 서버 인증서 확인을 요청할 수 있습니다." if login else ""),
                            "muted", wrap=True))
        self.user = QLineEdit()
        self.user.setPlaceholderText("아이디 (학번·사번 등)")
        if login:
            lay.addWidget(self.user)
        self.edit = QLineEdit()
        self.edit.setEchoMode(QLineEdit.Password)
        self.edit.setPlaceholderText("비밀번호")
        self.edit.returnPressed.connect(self._save)
        lay.addWidget(self.edit)
        self.show_pw = QCheckBox("비밀번호 표시")
        self.show_pw.toggled.connect(lambda on: self.edit.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password))
        lay.addWidget(self.show_pw)
        self.also = None                             # 같은 이름의 다른 대역에도 (아이디·비밀번호, 12-02)
        if login and extra:
            self.also = QCheckBox(f"같은 이름의 다른 대역에도 넣기 ({', '.join(extra)})")
            self.also.setChecked(True)
            lay.addWidget(self.also)
        self.err = label("", wrap=True)
        self.err.setStyleSheet(f"color: {theme.ORANGE}; font-weight: 700;")
        self.err.hide()
        lay.addWidget(self.err)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = button("취소", "secondary")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        ok = button("저장", "primary")
        ok.clicked.connect(self._save)
        row.addWidget(ok)
        lay.addLayout(row)

    def _save(self):
        why = self._problem(self.edit.text())
        if why:
            self.err.setText(why)
            self.err.show()
            return
        self.accept()

    def password(self):
        return self.edit.text()

    def login(self):
        return self.user.text().strip(), self.edit.text()

    def include_extra(self):
        return bool(self.also and self.also.isChecked())
