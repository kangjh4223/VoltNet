"""① 첫 실행 / 새 기준 측정: 장소 입력 → 기준 측정 시작."""
import time

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from netdiag.config import DAYS, SLOTS, baseline_name, day_type, normalize_place, time_slot
from netdiag.ui import text as T
from netdiag.ui import theme
from netdiag.ui.widgets.common import Card, Header, WifiIcon, button, label, scroll_page

QUICK = ("집", "도서관", "카페", "강의실")


class FirstRunScreen(QWidget):
    startBaseline = Signal(str, str, str)      # 장소, 시간대, 요일 ('' = 지금 시각으로 자동)
    diagnoseWithoutBaseline = Signal()
    back = Signal()

    def __init__(self, duration_sec):
        super().__init__()
        self.duration_sec = duration_sec
        area, col = scroll_page()
        self.area = area
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(area)

        self.header = Header("처음 오셨네요")
        self.count = self.header.add_right(label("저장된 기준 0개", "muted"))
        col.addWidget(self.header)

        center = QHBoxLayout()
        center.addStretch(1)
        body = QVBoxLayout()
        body.setSpacing(18)
        self.stepper = QWidget()
        st = QHBoxLayout(self.stepper)
        st.setContentsMargins(0, 8, 0, 0)
        st.setSpacing(10)
        for i, (n, t) in enumerate((("1", "기준 등록"), ("2", "불편할 때 진단"))):
            if i:
                st.addWidget(label("—", "faint"))
            dot = label(n)
            dot.setAlignment(Qt.AlignCenter)
            dot.setFixedSize(30, 30)
            on = i == 0
            dot.setStyleSheet(f"border-radius: 15px; font-weight: 700; "
                              f"background: {theme.DARK if on else theme.CARD}; color: {'white' if on else theme.MUTED};"
                              f"border: 1px solid {theme.DARK if on else '#C9CED6'};")
            st.addWidget(dot)
            tl = label(t)
            tl.setStyleSheet(f"font-weight: {'700' if on else '400'}; color: {theme.TEXT if on else theme.MUTED};")
            st.addWidget(tl)
        st.addStretch(1)
        self.back_btn = button("← 처음 화면으로", "link")
        self.back_btn.clicked.connect(self.back)
        st.addWidget(self.back_btn)
        body.addWidget(self.stepper)

        card = Card(margins=(48, 44, 48, 44), spacing=16)
        card.setMinimumWidth(780)
        card.setMaximumWidth(1000)
        self.title = label("먼저 이 장소의 ‘평소 상태’를\n등록해 주세요", "h1")
        card.lay.addWidget(self.title)
        card.lay.addWidget(label("10분 동안 네트워크를 측정해서 평소 상태를 저장해요. 나중에 인터넷이 느리다고 느낄 때 "
                                 "이 기준과 비교해서 <b>어느 구간이 문제인지</b> 알려드려요.", "muted", wrap=True, rich=True))
        net = QWidget()
        net.setObjectName("netbox")
        net.setStyleSheet(f"#netbox {{ background: {theme.GREY_SOFT}; border-radius: 12px; }}")
        nrow = QHBoxLayout(net)
        nrow.setContentsMargins(20, 14, 20, 14)
        nrow.setSpacing(12)
        nrow.addWidget(WifiIcon(22))
        self.net_box = label("<b>지금 연결된 네트워크</b>&nbsp;&nbsp; 확인하는 중…", rich=True)
        self.net_box.setStyleSheet("font-size: 15px; background: transparent;")
        nrow.addWidget(self.net_box, 1)
        card.lay.addSpacing(8)
        card.lay.addWidget(net)
        card.lay.addSpacing(8)
        card.lay.addWidget(label("이곳은 어디인가요?", "h3"))
        self.place = QLineEdit()
        self.place.setPlaceholderText("예: 도서관, 집, 카페")
        self.place.textChanged.connect(self._update_name)
        self.place.returnPressed.connect(self._start)
        card.lay.addWidget(self.place)
        chips = QHBoxLayout()
        chips.setSpacing(10)
        self.chip_group = QButtonGroup(self)
        self.chip_group.setExclusive(True)
        for q in QUICK:
            b = button(q, "chip")
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, q=q: self.place.setText(q))
            self.chip_group.addButton(b)
            chips.addWidget(b)
        chips.addStretch(1)
        card.lay.addLayout(chips)
        # 시간대·요일: 기본은 지금 시각(자동). 바꾸면 시작 전에 한 번 확인 (설계 결정 2)
        card.lay.addSpacing(6)
        self.slot_group, self.day_group = QButtonGroup(self), QButtonGroup(self)
        self._picked = {"slot": False, "day": False}           # 사용자가 직접 골랐는지 (아니면 자동을 따라감)
        for title, group, values, key in (("시간대", self.slot_group, SLOTS, "slot"),
                                          ("요일", self.day_group, DAYS, "day")):
            row_w = QHBoxLayout()
            row_w.setSpacing(10)
            t = label(title, "muted")
            t.setMinimumWidth(56)
            row_w.addWidget(t)
            group.setExclusive(True)
            for v in values:
                b = button(v, "chip")
                b.setCheckable(True)
                b.clicked.connect(lambda _=False, key=key: self._pick(key))
                group.addButton(b)
                row_w.addWidget(b)
            row_w.addStretch(1)
            card.lay.addLayout(row_w)
        self.name_lb = label("", "muted", rich=True)
        card.lay.addWidget(self.name_lb)
        card.lay.addSpacing(10)
        card.lay.addWidget(label("측정하는 동안", "h3"))
        for t in ("다운로드나 영상 시청은 잠시 멈춰 주세요. 평소 상태가 정확하게 저장돼요.",
                  "노트북을 평소 쓰는 자리에 두고 측정해 주세요.",
                  "창을 닫지 않으면 다른 일은 해도 괜찮아요. 측정은 뒤에서 조용히 진행돼요."):
            card.lay.addWidget(label(f"•  {t}", "muted", wrap=True))
        card.lay.addSpacing(14)
        row = QHBoxLayout()
        self.start_btn = button("", "primary")
        self.start_btn.setMinimumHeight(56)
        self.start_btn.clicked.connect(self._start)
        row.addWidget(self.start_btn)
        row.addStretch(1)
        card.lay.addLayout(row)
        self.skip = button("기준 없이 바로 진단하기 (일반 기준값을 써서 정확도가 낮아요)", "link")
        self.skip.clicked.connect(self.diagnoseWithoutBaseline)
        card.lay.addWidget(self.skip)
        body.addWidget(card)
        body.addStretch(1)
        center.addLayout(body, 0)
        center.addStretch(1)
        col.addLayout(center)
        self.set_mode(first=True)
        self.set_busy(False)
        self._update_name()

    def set_mode(self, first, count=0):
        """first: 기준이 하나도 없을 때(처음), 아니면 시작 화면에서 [새 기준 측정]으로 들어옴.
        들어올 때마다 시간대·요일은 지금 시각(자동)으로 되돌린다."""
        self._picked = {"slot": False, "day": False}
        self._update_name()
        self.back_btn.setVisible(not first)
        self.skip.setVisible(first)
        self.header.subtitle.setText("처음 오셨네요" if first else "새 기준 측정")
        self.title.setText("먼저 이 장소의 ‘평소 상태’를\n등록해 주세요" if first else "이 장소의 ‘평소 상태’를\n새로 등록해요")
        self.count.setText(f"저장된 기준 {count}개")

    def set_network(self, line):
        self.net_box.setText(f"<b>지금 연결된 네트워크</b>&nbsp;&nbsp; <span style='color:{theme.MUTED}'>{line}</span>")

    def set_busy(self, busy):
        self.start_btn.setEnabled(not busy)
        self.skip.setEnabled(not busy)
        self.start_btn.setText("준비 중…" if busy else f"기준 측정 시작   {T.clock(self.duration_sec)}")

    def _pick(self, key):
        self._picked[key] = True
        self._update_name()

    def selection(self, now=None):
        """-> (시간대, 요일, 직접 고른 시간대 또는 '', 직접 고른 요일 또는 '')."""
        now = time.time() if now is None else now
        out = []
        for key, group, auto in (("slot", self.slot_group, time_slot(now)), ("day", self.day_group, day_type(now))):
            if not self._picked[key]:                          # 자동: 지금 시각을 따라감 (시간대가 넘어가도)
                for b in group.buttons():
                    b.setChecked(b.text() == auto)
            out.append(group.checkedButton().text() if group.checkedButton() else auto)
        slot, day = out
        return slot, day, slot if self._picked["slot"] else "", day if self._picked["day"] else ""

    def _update_name(self):
        if not hasattr(self, "slot_group"):
            return
        place = normalize_place(self.place.text())
        now = time.time()
        slot, day, _, _ = self.selection(now)
        auto = (slot, day) == (time_slot(now), day_type(now))
        how = "지금 시각으로 골라져 있어요" if auto else \
            f"<span style='color:{theme.ORANGE}'>지금({time_slot(now)}·{day_type(now)})과 달라요</span>"
        if place:
            self.name_lb.setText(f"시간대·요일은 {how} → 저장될 이름: <b style='color:{theme.TEXT}'>"
                                 f"{baseline_name(place, now, slot, day)}</b>")
        else:
            self.name_lb.setText(f"시간대·요일은 {how} (예: 도서관-{slot}-{day})")
        for b in self.chip_group.buttons():
            b.setChecked(b.text() == place)

    def _start(self):
        place = normalize_place(self.place.text())
        if not place:
            self.place.setFocus()
            self.name_lb.setText(f"<span style='color:{theme.ORANGE}'>장소 이름을 입력해 주세요.</span>")
            return
        _, _, slot, day = self.selection()
        self.startBaseline.emit(place, slot, day)
