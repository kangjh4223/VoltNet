"""② 홈 (왼쪽 바 '홈'): 진단 시작 / 저장된 기준점 표 (오른쪽 X = 목록에서 지우기).
11-21 (사용자 목업): 카드 대신 패널 — 흰 바탕을 얇은 회색 선으로 나눔. 아래는 창 가로 전체의 저장된 기준점 표
(제목 줄 오른쪽에 개수 + 이름 검색). 일치 안내는 진단 시작 패널 안 (초록).
11-22 왼쪽 바: '새 기준점 측정' 패널은 바의 '기준점' 칸으로 옮겨서 뺌. 머리글은 메인 창에 하나."""
from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtWidgets import QComboBox, QFrame, QGridLayout, QHBoxLayout, QLineEdit, QScrollArea, QVBoxLayout, QWidget

from netdiag.ui import theme
from netdiag.ui import viewmodel as VM
from netdiag.ui.widgets.common import StarButton, StatusIcon, button, hline, label, line_icon

COLS = ("기준 이름", "측정 시각", "평소 공유기 / 외부 RTT", "Wi-Fi", "")     # 마지막 칸: 지우기(X)
PAD = 32          # 패널 안쪽 여백
MATCH_W = 620     # 진단 시작: 일치 안내 상자 너비 = '비교 기준' 줄 너비 (11-22: 둘 길이를 맞춤, 사용자 결정)
CHOICE_W = MATCH_W
COMPACT_HIDE = (2, 3)   # 좁은 창에서 빼는 표 칸 (평소 RTT, Wi-Fi)
COL_MAX_W = 1200  # 홈 내용(진단 시작 + 저장된 기준점 표) 가운데 열 최대 너비 (11-22: 넓은 창에서도 가운데에 모이게)
DIAG_TEXT = "  진단 시작"    # 아이콘과 글자 사이 띄움
def tone_colors(tone):
    """일치 안내 (바탕, 테두리, 글자). 테마를 바꾸면 그때 값을 읽게 함수로 (11-25)."""
    return {"ok": (theme.GREEN_SOFT, theme.GREEN_LINE, theme.TEXT),        # 일치 안내 (바탕, 테두리, 글자)
            "warn": (theme.ORANGE_SOFT, theme.ORANGE_LINE, theme.TEXT),
            "none": (theme.GREY_SOFT, theme.BORDER, theme.MUTED)}[tone]


def _centered(w):
    """최대 너비가 있는 위젯을 가운데에 (최대 너비까지는 위젯이 먼저 늘어남)."""
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.addStretch(1)
    row.addWidget(w, 100)
    row.addStretch(1)
    return row


class _RowClick(QObject):
    """표 줄의 칸을 누르면 그 기준점을 비교 기준으로 (별·× 버튼은 자기 클릭을 먹어서 여기까지 안 옴).
    누른 뒤에는 표에 키보드 초점 -> ↑/↓ 로 줄 이동 (11-22)."""

    def __init__(self, parent, pick, focus):
        super().__init__(parent)
        self.pick, self.focus = pick, focus

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.MouseButtonRelease and ev.button() == Qt.LeftButton:
            self.pick(obj.property("baseline"))
            self.focus.setFocus(Qt.MouseFocusReason)
            return True
        return False


class _ArrowKeys(QObject):
    """표(또는 검색창)에 초점이 있을 때 ↑/↓ = 고른 줄을 위/아래로 (페이지를 넘어가면 그 페이지로)."""

    def __init__(self, parent, move):
        super().__init__(parent)
        self.move = move

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.KeyPress and ev.key() in (Qt.Key_Up, Qt.Key_Down):
            self.move(-1 if ev.key() == Qt.Key_Up else 1)
            return True
        return False


class HomeScreen(QWidget):
    startDiagnosis = Signal(object)      # 기준 이름 또는 None(자동)
    choiceChanged = Signal()             # 비교 기준 목록·고른 줄이 바뀜 (진단 탭 대기 화면과 맞추기, 11-22)
    hideBaseline = Signal(str)           # 목록에서 지울 기준 이름 (확인은 메인 창에서)
    favoriteToggled = Signal(str, bool)  # 즐겨찾기 켜기/끄기 (기준 이름, 켬)

    def __init__(self, duration_sec):
        super().__init__()
        self.duration_sec = duration_sec
        self.match_name = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.area = area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        page = QWidget()
        page.setObjectName("panelpage")
        page.setStyleSheet(f"#panelpage {{ background: {theme.CARD}; }}")
        area.setWidget(page)
        lay.addWidget(area)
        outer = QHBoxLayout(page)                # 가운데 열: 진단 시작과 표의 왼쪽·오른쪽 끝이 같은 줄
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        column = QWidget()
        column.setMaximumWidth(COL_MAX_W + 2 * PAD)
        outer.addStretch(1)
        outer.addWidget(column, 100)             # 최대 너비까지는 열이 먼저 늘어남
        outer.addStretch(1)
        col = QVBoxLayout(column)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)

        # ---------------- 위쪽: 진단 시작
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(0)
        left_w = QWidget()
        left = QVBoxLayout(left_w)
        left.setContentsMargins(PAD, 26, PAD, 26)
        left.setSpacing(12)
        # 11-22 (사용자 결정): 진단 시작 내용은 가운데 정렬, 상자·드롭다운은 너무 넓지 않게
        title = label("진단 시작", "h2")
        title.setAlignment(Qt.AlignHCenter)
        left.addWidget(title)
        self.diag_desc = label("", "muted", wrap=True, rich=True)
        self.diag_desc.setAlignment(Qt.AlignHCenter)
        left.addWidget(self.diag_desc)
        self.match_box = QWidget()               # 일치 안내 (초록 / 주황 / 회색)
        self.match_box.setObjectName("matchbox")
        self.match_box.setAttribute(Qt.WA_StyledBackground, True)
        mrow = QHBoxLayout(self.match_box)
        mrow.setContentsMargins(18, 12, 18, 12)
        mrow.setSpacing(14)
        self.match_icon = StatusIcon("info", 24)
        mrow.addWidget(self.match_icon)
        self.match_sep = QFrame()                # 아이콘과 글 사이 짧은 세로선
        self.match_sep.setFixedSize(1, 22)
        mrow.addWidget(self.match_sep)
        self.match = label("", wrap=True, rich=True)   # 상자 안은 왼쪽 정렬 (11-22), 길면 줄바꿈
        mrow.addWidget(self.match, 1)
        self.match_box.setMaximumWidth(MATCH_W)   # 11-22 좁은 창: 고정 폭 대신 최대 폭 (좁으면 같이 줄어듦)
        left.addSpacing(4)
        self.match_row = _centered(self.match_box)
        left.addLayout(self.match_row)
        choice = QWidget()
        choice.setMaximumWidth(CHOICE_W)
        crow = QHBoxLayout(choice)
        crow.setContentsMargins(0, 0, 0, 0)
        crow.setSpacing(14)
        crow.addWidget(label("비교 기준", "muted"))
        self.combo = QComboBox()                 # 자동으로 고른 기준이 기본, 바꿀 수 있음
        self.combo.setMinimumWidth(200)
        self.combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)   # 긴 이름이 최소 폭을 늘리지 않게
        self.combo.setMinimumContentsLength(14)
        self.combo.activated.connect(self._picked)
        crow.addWidget(self.combo, 1)
        left.addSpacing(4)
        left.addLayout(_centered(choice))
        self.warn = QWidget()                    # 다른 Wi-Fi 에서 잰 기준점을 고르면 주의 한 줄 (11-22)
        wrow = QHBoxLayout(self.warn)
        wrow.setContentsMargins(0, 0, 0, 0)
        wrow.setSpacing(8)
        wrow.addWidget(StatusIcon("warn", 16), 0, Qt.AlignTop)
        self.warn_text = label(VM.OTHER_WIFI_WARN, "muted", wrap=True)
        wrow.addWidget(self.warn_text, 1)
        self.warn.setMaximumWidth(MATCH_W)
        self.warn.hide()
        left.addLayout(_centered(self.warn))
        self.ssid_of, self.cur_ssid = {}, None   # 기준점 이름 -> 잰 Wi-Fi, 지금 Wi-Fi
        self.picked = None                       # 사용자가 드롭다운에서 직접 고른 기준 이름
        self.diag_btn = button(DIAG_TEXT, "primary")
        self.diag_btn.setIcon(line_icon("play", theme.ON_ACCENT))
        self.diag_btn.setMinimumHeight(44)
        self.diag_btn.setMinimumWidth(240)
        self.diag_btn.clicked.connect(lambda: self.startDiagnosis.emit(self.combo.currentData()))
        left.addSpacing(4)
        left.addWidget(self.diag_btn, 0, Qt.AlignHCenter)
        self.lock_lb = label("", "muted")        # 측정 중이면 진단을 막는 이유 (11-22), 버튼 아래 가운데
        self.lock_lb.setAlignment(Qt.AlignHCenter)
        self.lock_lb.hide()
        left.addWidget(self.lock_lb)
        left.addStretch(1)

        top.addWidget(left_w, 1)
        col.addLayout(top)
        col.addWidget(hline())

        # ---------------- 아래: 저장된 기준점 (창 가로 전체)
        bottom = QVBoxLayout()
        bottom.setContentsMargins(PAD, 22, PAD, 22)
        bottom.setSpacing(10)
        trow = QHBoxLayout()
        trow.setSpacing(16)
        trow.addWidget(label("저장된 기준점", "h2"))
        trow.addStretch(1)
        self.total = label("", "muted")          # 'N개' (검색 중이면 'M / N개'), 0개면 숨김
        trow.addWidget(self.total)
        self.search = QLineEdit()                # 기준점 이름 검색 (보이는 줄만 거름, 데이터는 그대로)
        self.search.setPlaceholderText("이름 검색")
        self._search_icon = self.search.addAction(line_icon("search", theme.MUTED), QLineEdit.LeadingPosition)
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(140)
        self.search.setMaximumWidth(320)
        self.search.setStyleSheet(f"QLineEdit {{ background: {theme.CARD}; padding: 7px 10px; font-size: 13px; }}")
        self.search.textChanged.connect(self._searched)
        trow.addWidget(self.search)
        bottom.addLayout(trow)
        self.query = ""
        self.overview_count = 0
        self.grid_box = QWidget()
        self.grid_box.setFocusPolicy(Qt.ClickFocus)   # 줄을 누르면 초점 -> ↑/↓ 로 이동
        self.grid = QGridLayout(self.grid_box)
        self.grid.setContentsMargins(0, 6, 0, 0)
        self.grid.setHorizontalSpacing(0)
        self.grid.setVerticalSpacing(0)
        bottom.addWidget(self.grid_box)
        self.rows, self.page, self.pages = [], 1, 1   # 한 페이지 5개 (< 1 2 3 >)
        self._full_h = 0                          # 꽉 찬 페이지의 표 높이 (마지막 페이지가 짧아도 버튼이 안 움직이게)
        self.pager = QWidget()
        self.pager_row = QHBoxLayout(self.pager)
        self.pager_row.setContentsMargins(0, 8, 0, 0)
        self.pager_row.setSpacing(6)
        self.pager.hide()
        bottom.addWidget(self.pager)
        col.addLayout(bottom)
        col.addStretch(1)
        self.remove_btns = []
        self.row_click = _RowClick(self, self.pick_baseline, self.grid_box)
        self.arrows = _ArrowKeys(self, self.move_selection)
        self.grid_box.installEventFilter(self.arrows)
        self.search.installEventFilter(self.arrows)  # 검색하다가 바로 ↑/↓ 로 골라도 됨
        self.busy, self.lock, self.lock_text = False, None, None
        self.compact = False
        self.set_busy(False)

    def set_compact(self, compact):
        """좁은 창 (11-22): 표에서 '평소 RTT'·'Wi-Fi' 칸을 빼고 이름·측정 시각만 (자세한 값은 넓히면 보임)."""
        if bool(compact) != self.compact:
            self.compact = bool(compact)
            self._fill_table()

    def set_busy(self, busy):
        self.busy = busy
        for b, locked in self.remove_btns:
            b.setEnabled(not busy and not locked)
        self._update_btn()

    def set_lock(self, kind, text=None):
        """측정 중 (11-22 왼쪽 바): 'diagnosis' = 진단 중 -> 버튼이 진단 화면으로 (메인 창이 처리),
        'baseline' = 기준점 측정 중 -> 진단 막음 + 이유. 'vpn' = VPN 감시 중 -> 진단 막음 + 이유(text, 12-03). None = 풂."""
        self.lock, self.lock_text = kind, text
        self._update_btn()

    def _update_btn(self):
        diagnosing = self.lock == "diagnosis"
        blocked = self.lock in ("baseline", "vpn")
        self.diag_btn.setEnabled(not self.busy and not blocked)
        self.diag_btn.setText("준비 중…" if self.busy else "  진단 화면 보기" if diagnosing else DIAG_TEXT)
        self.lock_lb.setText("기준점 측정 중에는 진단할 수 없습니다." if self.lock == "baseline"
                             else (self.lock_text or "") if blocked else "")
        self.lock_lb.setVisible(blocked)

    def retheme(self, old, new):
        """테마를 바꿨을 때 (retheme.py): 그림으로 만든 아이콘만 다시. 스타일시트 색은 retheme 이 바꿈."""
        self._search_icon.setIcon(line_icon("search", theme.MUTED))

    def refresh(self, overview, match, info, wifi, recent, line=None):
        """recent(최근 진단)는 받기만 함 (11-22: 표 아래 '최근 진단' 줄 삭제). 머리글 Wi-Fi 줄은 메인 창이."""
        tone, text = VM.match_text(match, info) if info else ("none", "연결된 Wi-Fi 확인 중…")
        self.overview_count = len(overview)
        bg, border, fg = tone_colors(tone)
        self.match_icon.set_kind({"ok": "ok", "warn": "warn"}.get(tone, "info"),
                                 theme.GREEN if tone == "ok" else None, filled=tone == "ok")
        self.match_sep.setStyleSheet(f"background: {border}; border: none;")
        self.match.setText(text)
        self.match_box.setStyleSheet(f"#matchbox {{ background: {bg}; border: 1px solid {border}; border-radius: 6px; }}")
        self.match.setStyleSheet(f"font-size: 14px; font-weight: {700 if tone == 'ok' else 400}; color: {fg}; "
                                 f"background: transparent;")
        b = (match or {}).get("baseline")
        self.match_name = b["name"] if b else None
        if b:
            self.diag_desc.setText(VM.diag_desc(b["name"]))
        else:
            self.diag_desc.setText(VM.diag_desc(None, no_match=True))
        self.ssid_of = {b["name"]: b.get("ssid") for b in overview}
        self.cur_ssid = info.ssid if info else None
        self._fill_combo(VM.baseline_choices(overview, self.match_name, info.ssid if info else None))
        self._update_warn()
        self.rows = VM.baseline_rows(overview, self.match_name)
        self._fill_table()
        self.choiceChanged.emit()

    def _fill_combo(self, choices):
        """(표시 문구, 기준 이름 또는 None) 목록. 직접 고른 기준이 아직 있으면 그대로, 아니면 자동 선택."""
        keep = self.picked if any(n == self.picked for _, n in choices) else None
        self.combo.blockSignals(True)
        self.combo.clear()
        for text, name in choices:
            self.combo.addItem(text, name)
        target = keep if keep is not None else self.match_name
        for i in range(self.combo.count()):
            if self.combo.itemData(i) == target:
                self.combo.setCurrentIndex(i)
        self.combo.blockSignals(False)

    def other_wifi(self):
        """고른 비교 기준이 지금 Wi-Fi 와 다른 곳에서 잰 기준점인지 (주의 줄, 진단 탭 대기 화면도 같이)."""
        return VM.other_wifi(self.combo.currentData(), self.ssid_of, self.cur_ssid)

    def _update_warn(self):
        self.warn.setVisible(self.other_wifi())

    def _picked(self, i):
        name = self.combo.itemData(i)
        self.picked = name if name != self.match_name else None
        self.diag_desc.setText(VM.diag_desc(name))
        self._update_warn()
        self._fill_table()                       # 고른 줄 표시를 다시 그림
        self.choiceChanged.emit()

    def move_selection(self, step):
        """↑/↓: 지금 보이는(검색으로 거른) 줄 안에서 고른 기준점을 한 칸 위/아래로. 고른 줄이 없으면 첫 줄."""
        names = [r["name"] for r in VM.filter_rows(self.rows, self.query)]
        if not names:
            return None
        cur = self.combo.currentData()
        i = names.index(cur) + step if cur in names else 0
        i = max(0, min(len(names) - 1, i))
        self.page = i // VM.HOME_ROWS + 1        # 다른 페이지로 넘어가면 그 페이지를 보여 줌
        self.pick_baseline(names[i])
        return names[i]

    def pick_baseline(self, name):
        """저장된 기준점 표에서 줄을 누르면 진단 시작 패널의 비교 기준을 그 기준점으로 (11-21)."""
        for i in range(self.combo.count()):
            if self.combo.itemData(i) == name:
                self.combo.setCurrentIndex(i)
                self._picked(i)
                return True
        return False

    def _searched(self, text):
        self.query = text
        self.page = 1                            # 검색이 바뀌면 첫 페이지부터
        self._fill_table()

    def go_page(self, page):
        self.page = page
        self._fill_table()

    def _fill_pager(self):
        """< 1 2 3 > (페이지가 하나면 숨김). 지금 페이지는 눌린 모양, 양 끝의 < > 는 비활성화."""
        while self.pager_row.count():
            it = self.pager_row.takeAt(0)
            if it.widget():
                it.widget().hide()
                it.widget().deleteLater()
        self.pager.setVisible(self.pages > 1)
        if self.pages <= 1:
            return
        self.pager_row.addStretch(1)
        self.page_btns = {}

        def add(text, target, enabled=True, checked=False, tip=None):
            b = button(text, "page")
            b.setCheckable(True)
            b.setChecked(checked)
            b.setEnabled(enabled)
            if tip:
                b.setToolTip(tip)
            b.clicked.connect(lambda _=False, t=target: self.go_page(t))
            self.pager_row.addWidget(b)
            return b

        self.prev_btn = add("<", self.page - 1, self.page > 1, tip="이전 페이지")
        for n in VM.page_buttons(self.page, self.pages):
            self.page_btns[n] = add(str(n), n, checked=n == self.page)
        self.next_btn = add(">", self.page + 1, self.page < self.pages, tip="다음 페이지")
        self.pager_row.addStretch(1)

    def _fill_table(self):
        shown = VM.filter_rows(self.rows, self.query)
        n, total = len(shown), self.overview_count or len(self.rows)
        self.total.setText(f"{n} / {total}개" if self.query.strip() else f"{total}개")
        self.total.setVisible(bool(total))
        rows, self.page, self.pages = VM.page_rows(shown, self.page)
        self._fill_pager()
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w:
                w.hide()                         # 실제 삭제는 다음 이벤트 때라, 그 전에 화면에 남지 않게
                w.deleteLater()
        cols = [c for c in range(len(COLS)) if not (self.compact and c in COMPACT_HIDE)]
        for c, h in enumerate(COLS):
            if c not in cols:
                continue
            hl = label(h, "muted")
            hl.setStyleSheet(f"color: {theme.MUTED}; background: {theme.TABLE_HEAD}; padding: 9px 16px; "
                             f"border-top: 1px solid {theme.BORDER}; border-bottom: 1px solid {theme.BORDER};")
            self.grid.addWidget(hl, 0, cols.index(c))
        self.remove_btns = []
        self.star_btns = []
        chosen = self.combo.currentData()        # 지금 비교 기준 (줄을 누르거나 드롭다운에서 고른 것)
        for r, row in enumerate(rows, start=1):
            bg = theme.BLUE_SOFT if row["current"] else theme.SELECT_SOFT if row["name"] == chosen else theme.CARD
            name = row["name"] + (f"&nbsp;&nbsp;<span style='color:{theme.BLUE}; background:{theme.BLUE_SOFT}; "
                                  f"font-size:12px; font-weight:700'>&nbsp;현재 위치&nbsp;</span>"
                                  if row["current"] else "") + \
                (f"&nbsp;&nbsp;<span style='color:{theme.MUTED}; font-size:12px'>실험에 쓰임</span>" if row.get("locked") else "")
            cells = [self._name_cell(row, name, bg), label(row["measured"]), label(row["usual"]),
                     label(row["wifi"]), self._remove_cell(row, bg)]
            for c, w in enumerate(cells):
                if c not in cols:
                    w.deleteLater()
                    continue
                if 0 < c < 4:                    # 이름(별)·X 칸은 따로 (규칙이 버튼에 번지지 않게 선택자로)
                    w.setStyleSheet(w.styleSheet() + f"background: {bg}; padding: 11px 16px; "
                                    f"border-bottom: 1px solid {theme.BORDER};")
                w.setProperty("baseline", row["name"])          # 줄을 누르면 비교 기준으로
                w.setCursor(Qt.PointingHandCursor)
                w.setToolTip("" if c == 4 else "클릭하면 비교 기준으로 선택")
                w.installEventFilter(self.row_click)
                self.grid.addWidget(w, r, cols.index(c))
        for i in range(len(COLS)):
            self.grid.setColumnStretch(i, (3, 3, 3, 2, 0)[cols[i]] if i < len(cols) else 0)
        if not rows:
            self.grid.addWidget(label("검색 결과가 없습니다." if self.rows else "저장된 기준점이 없습니다.", "muted"), 1, 0)
        for r in range(self.grid.rowCount() + 1):
            self.grid.setRowStretch(r, 0)
        self.grid.setRowStretch(len(rows) + 1, 1)    # 줄이 적은 페이지는 위로 붙고 아래가 빔
        if self.pages > 1:                            # 페이지가 여럿이면 표 높이를 꽉 찬 페이지에 맞춰 고정
            if len(rows) == VM.HOME_ROWS:
                self.grid_box.setMinimumHeight(0)
                self._full_h = max(self._full_h, self.grid_box.sizeHint().height())
            self.grid_box.setMinimumHeight(self._full_h)
        else:
            self.grid_box.setMinimumHeight(0)

    def _name_cell(self, row, name_html, bg):
        """표 맨 왼쪽: 즐겨찾기 별 + 기준 이름."""
        cell = QWidget()
        cell.setObjectName("namecell")
        cell.setAttribute(Qt.WA_StyledBackground, True)
        cell.setStyleSheet(f"#namecell {{ background: {bg}; border-bottom: 1px solid {theme.BORDER}; }}")
        lay = QHBoxLayout(cell)
        lay.setContentsMargins(6, 0, 8, 0)
        lay.setSpacing(2)
        star = StarButton()
        star.setChecked(bool(row.get("favorite")))
        star.clicked.connect(lambda on, n=row["name"]: self.favoriteToggled.emit(n, on))
        self.star_btns.append(star)
        lay.addWidget(star)
        nm = label(name_html, rich=True)
        nm.setStyleSheet("font-weight: 800; padding: 11px 8px 11px 2px; background: transparent;")
        lay.addWidget(nm, 1)
        return cell

    def _remove_cell(self, row, bg):
        """표 맨 오른쪽 X: 목록에서 지우기. 실험에 쓰인 기준은 눌리지 않고 이유를 툴팁으로."""
        cell = QWidget()
        cell.setObjectName("removecell")
        cell.setAttribute(Qt.WA_StyledBackground, True)
        cell.setStyleSheet(f"#removecell {{ background: {bg}; border-bottom: 1px solid {theme.BORDER}; }}")
        lay = QHBoxLayout(cell)
        lay.setContentsMargins(8, 0, 12, 0)
        b = button("×", "remove")
        b.setFixedSize(32, 32)
        if row.get("locked"):
            b.setToolTip("실험에 사용된 기준점은 삭제할 수 없습니다")
        else:
            b.setToolTip("목록에서 삭제")
            b.clicked.connect(lambda _=False, n=row["name"]: self.hideBaseline.emit(n))
        b.setEnabled(not self.busy and not row.get("locked"))
        self.remove_btns.append((b, bool(row.get("locked"))))
        lay.addWidget(b)
        return cell
