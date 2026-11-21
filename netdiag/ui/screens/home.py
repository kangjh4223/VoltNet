"""② 시작 화면 (기준이 있을 때): 진단 시작 / 새 기준 측정 / 저장된 기준 표 (오른쪽 X = 목록에서 지우기)."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QComboBox, QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from netdiag.ui import text as T
from netdiag.ui import theme
from netdiag.ui import viewmodel as VM
from netdiag.ui.widgets.common import Card, Header, StarButton, StatusIcon, button, label, scroll_page

COLS = ("기준 이름", "측정 시각", "평소 공유기 / 외부 RTT", "Wi-Fi", "")     # 마지막 칸: 지우기(X)


class HomeScreen(QWidget):
    startDiagnosis = Signal(object)      # 기준 이름 또는 None(자동)
    newBaseline = Signal()
    hideBaseline = Signal(str)           # 목록에서 지울 기준 이름 (확인은 메인 창에서)
    favoriteToggled = Signal(str, bool)  # 즐겨찾기 켜기/끄기 (기준 이름, 켬)

    def __init__(self, duration_sec):
        super().__init__()
        self.duration_sec = duration_sec
        self.match_name = None
        area, col = scroll_page()
        self.area = area
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(area)

        self.header = Header("Wi-Fi 확인하는 중…")
        self.count = self.header.add_right(label("기준점 0개", "muted"))
        col.addWidget(self.header)

        self.match_box = QWidget()
        self.match_box.setObjectName("matchbox")
        mrow = QHBoxLayout(self.match_box)
        mrow.setContentsMargins(22, 16, 22, 16)
        mrow.setSpacing(14)
        self.match_icon = StatusIcon("info", 24)
        mrow.addWidget(self.match_icon)
        self.match = label("", wrap=True)
        mrow.addWidget(self.match, 1)
        col.addWidget(self.match_box)

        cards = QHBoxLayout()
        cards.setSpacing(18)
        c1 = Card(strong=True, margins=(36, 32, 36, 32), spacing=14)
        c1.lay.addWidget(label("진단 시작", "h2"))
        self.diag_desc = label("", "muted", wrap=True, rich=True)
        c1.lay.addWidget(self.diag_desc)
        c1.lay.addStretch(1)
        crow = QHBoxLayout()
        crow.addWidget(label("비교 기준", "muted"))
        self.combo = QComboBox()                 # 자동으로 고른 기준이 기본, 바꿀 수 있음
        self.combo.setMinimumWidth(300)
        self.combo.activated.connect(self._picked)
        crow.addWidget(self.combo, 1)
        c1.lay.addLayout(crow)
        self.picked = None                       # 사용자가 드롭다운에서 직접 고른 기준 이름
        r1 = QHBoxLayout()
        self.diag_btn = button("진단 시작", "primary")
        self.diag_btn.setMinimumHeight(56)
        self.diag_btn.clicked.connect(lambda: self.startDiagnosis.emit(self.combo.currentData()))
        r1.addWidget(self.diag_btn)
        r1.addStretch(1)
        c1.lay.addLayout(r1)
        c2 = Card(margins=(36, 32, 36, 32), spacing=14)
        c2.lay.addWidget(label("새 기준점 측정", "h2"))
        c2.lay.addWidget(label("새로운 장소에 왔거나, 같은 장소의 기준을 새로 만들고 싶을 때 써요. 이름은 자유롭게 정할 수 "
                               "있어요. 같은 이름으로 측정하면 측정이 끝난 뒤 이전 기록은 삭제되고 새 기준으로 바뀌어요.",
                               "muted", wrap=True))
        # 11-20: '(실험에 쓰인 기준은 바뀌지 않아요)' 삭제 — 일반 사용자에겐 개발용 말. 막는 기능은 그대로이고
        # 그런 이름을 쓰면 측정 화면의 이름 칸 아래 안내가 알려 줌 (VM.name_hint)
        c2.lay.addStretch(1)
        r2 = QHBoxLayout()
        self.base_btn = button("새로 측정하기", "secondary")      # 측정은 다음 화면에서 시작 (시간 표시는 거기 버튼에)
        self.base_btn.setMinimumHeight(52)
        self.base_btn.clicked.connect(self.newBaseline)
        r2.addWidget(self.base_btn)
        r2.addStretch(1)
        c2.lay.addLayout(r2)
        cards.addWidget(c1, 1)
        cards.addWidget(c2, 1)
        col.addLayout(cards)

        table = Card(margins=(32, 26, 32, 26), spacing=10)
        table.lay.addWidget(label("저장된 기준점", "h2"))
        self.grid_box = QWidget()
        self.grid = QGridLayout(self.grid_box)
        self.grid.setContentsMargins(0, 6, 0, 0)
        self.grid.setHorizontalSpacing(0)
        self.grid.setVerticalSpacing(0)
        table.lay.addWidget(self.grid_box)
        self.rows, self.page, self.pages = [], 1, 1   # 한 페이지 5개 (< 1 2 3 >)
        self._full_h = 0                          # 꽉 찬 페이지의 표 높이 (마지막 페이지가 짧아도 버튼이 안 움직이게)
        self.pager = QWidget()
        self.pager_row = QHBoxLayout(self.pager)
        self.pager_row.setContentsMargins(0, 8, 0, 0)
        self.pager_row.setSpacing(6)
        self.pager.hide()
        table.lay.addWidget(self.pager)
        col.addWidget(table)
        self.recent = label("", "muted")
        col.addWidget(self.recent)
        col.addStretch(1)
        self.remove_btns = []
        self.busy = False
        self.set_busy(False)

    def set_busy(self, busy):
        self.busy = busy
        self.diag_btn.setEnabled(not busy)
        self.base_btn.setEnabled(not busy)
        for b, locked in self.remove_btns:
            b.setEnabled(not busy and not locked)
        self.diag_btn.setText("준비 중…" if busy else "진단 시작")

    def refresh(self, overview, match, info, wifi, recent, line=None):
        self.count.setText(f"기준점 {len(overview)}개")
        self.header.subtitle.setText(f"Wi-Fi · {T.network_line(info, wifi, line)}" if info else "Wi-Fi 확인하는 중…")
        tone, text = VM.match_text(match, info) if info else ("none", "지금 연결된 Wi-Fi 를 확인하고 있어요…")
        bg, line, fg = {"ok": (theme.BLUE_SOFT, theme.BLUE_LINE, theme.TEXT),
                        "warn": (theme.ORANGE_SOFT, theme.ORANGE_LINE, theme.TEXT),
                        "none": (theme.CARD, theme.BORDER, theme.MUTED)}[tone]
        self.match_icon.set_kind({"ok": "ok", "warn": "warn"}.get(tone, "info"))
        self.match.setText(text)
        self.match_box.setStyleSheet(f"#matchbox {{ background: {bg}; border: 1px solid {line}; border-radius: 12px; }}")
        self.match.setStyleSheet(f"font-size: 16px; color: {fg}; background: transparent;")
        b = (match or {}).get("baseline")
        self.match_name = b["name"] if b else None
        if b:
            self.diag_desc.setText(f"인터넷이 느리거나 끊긴다고 느껴질 때 눌러 주세요. <b>{b['name']}</b> 기준과 실시간으로 "
                                   f"비교해서 어느 구간이 문제인지 알려드려요.")
        else:
            self.diag_desc.setText("인터넷이 느리거나 끊긴다고 느껴질 때 눌러 주세요. 이 네트워크의 기준이 없어서 "
                                   "<b>일반 기준값</b>과 비교해요 (정확도가 낮아요).")
        self._fill_combo(VM.baseline_choices(overview, self.match_name, info.ssid if info else None))
        self.rows = VM.baseline_rows(overview, self.match_name)
        self._fill_table()
        if recent:
            self.recent.setText(f"최근 진단: {T.stamp(recent['started_at'])} · {recent['place'] or '-'} · "
                                f"{T.verdict_name(recent['verdict']) or '판정 없음'}")
        else:
            self.recent.setText("")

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

    def _picked(self, i):
        name = self.combo.itemData(i)
        self.picked = name if name != self.match_name else None
        self.diag_desc.setText(f"인터넷이 느리거나 끊긴다고 느껴질 때 눌러 주세요. <b>{name}</b> 기준과 실시간으로 비교해서 "
                               f"어느 구간이 문제인지 알려드려요." if name else
                               "인터넷이 느리거나 끊긴다고 느껴질 때 눌러 주세요. <b>일반 기준값</b>과 비교해요 (정확도가 낮아요).")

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
        rows, self.page, self.pages = VM.page_rows(self.rows, self.page)
        self._fill_pager()
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w:
                w.hide()                         # 실제 삭제는 다음 이벤트 때라, 그 전에 화면에 남지 않게
                w.deleteLater()
        for c, h in enumerate(COLS):
            hl = label(h, "muted")
            hl.setStyleSheet(f"color: {theme.MUTED}; padding: 10px 16px; border-bottom: 1px solid {theme.BORDER};")
            self.grid.addWidget(hl, 0, c)
        self.remove_btns = []
        self.star_btns = []
        for r, row in enumerate(rows, start=1):
            bg = theme.BLUE_SOFT if row["current"] else theme.CARD
            name = row["name"] + (f"   <span style='color:{theme.BLUE}; font-size:12px; font-weight:700'>현재 위치</span>"
                                  if row["current"] else "") + \
                (f"   <span style='color:{theme.MUTED}; font-size:12px'>실험에 쓰임</span>" if row.get("locked") else "")
            cells = [self._name_cell(row, name, bg), label(row["measured"], "mono"), label(row["usual"], "mono"),
                     label(row["wifi"], "muted"), self._remove_cell(row, bg)]
            for c, w in enumerate(cells):
                if 0 < c < 4:                    # 이름(별)·X 칸은 따로 (규칙이 버튼에 번지지 않게 선택자로)
                    w.setStyleSheet(w.styleSheet() + f"background: {bg}; padding: 16px; "
                                    f"border-bottom: 1px solid {theme.BORDER};")
                self.grid.addWidget(w, r, c)
        for c in range(len(COLS)):
            self.grid.setColumnStretch(c, (3, 3, 3, 2, 0)[c])
        if not rows:
            self.grid.addWidget(label("저장된 기준점이 없어요.", "muted"), 1, 0)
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
        nm.setStyleSheet("font-weight: 800; padding: 16px 8px 16px 2px; background: transparent;")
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
            b.setToolTip("실험에 쓰인 기준이라 지울 수 없어요")
        else:
            b.setToolTip("목록에서 지우기")
            b.clicked.connect(lambda _=False, n=row["name"]: self.hideBaseline.emit(n))
        b.setEnabled(not self.busy and not row.get("locked"))
        self.remove_btns.append((b, bool(row.get("locked"))))
        lay.addWidget(b)
        return cell
