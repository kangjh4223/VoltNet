"""① 첫 실행 / 새 기준 측정: 기준 이름 입력(추천 이름이 미리 채워짐) → 기준 측정 시작."""
import time

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from netdiag.config import normalize_name, time_slot
from netdiag.ui import text as T
from netdiag.ui import theme
from netdiag.ui.widgets.common import Card, Header, WifiIcon, button, label, scroll_page

QUICK = ("집", "도서관", "카페", "강의실")


class FirstRunScreen(QWidget):
    startBaseline = Signal(str)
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
        self.count = self.header.add_right(label("기준 데이터 0개", "muted"))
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
                              f"background: {theme.ACCENT if on else theme.CARD}; color: {theme.ON_ACCENT if on else theme.MUTED};"
                              f"border: 1px solid {theme.ACCENT if on else theme.LINE};")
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
        card.lay.addWidget(label("기준 이름", "h3"))
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("예: 도서관 저녁, 집")
        self.name_edit.textEdited.connect(self._edited)      # 사용자가 직접 고친 뒤에는 추천 이름으로 덮어쓰지 않음
        self.name_edit.textChanged.connect(self._update_name)
        self.name_edit.returnPressed.connect(self._start)
        card.lay.addWidget(self.name_edit)
        self.user_edited = False
        chips = QHBoxLayout()
        chips.setSpacing(10)
        self.chip_group = QButtonGroup(self)
        self.chip_group.setExclusive(True)
        for q in QUICK:
            b = button(q, "chip")
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, q=q: self._chip(q))
            self.chip_group.addButton(b)
            chips.addWidget(b)
        chips.addStretch(1)
        card.lay.addLayout(chips)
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
        들어올 때마다 추천 이름을 다시 채울 수 있게 '직접 고침' 표시를 지운다."""
        self.user_edited = False
        self.back_btn.setVisible(not first)
        self.skip.setVisible(first)
        self.header.subtitle.setText("처음 오셨네요" if first else "새 기준 데이터 측정")
        self.title.setText("먼저 이 장소의 ‘평소 상태’를\n등록해 주세요" if first else "이 장소의 ‘평소 상태’를\n새로 등록해요")
        self.count.setText(f"기준 데이터 {count}개")

    def set_network(self, line):
        self.net_box.setText(f"<b>지금 연결된 네트워크</b>&nbsp;&nbsp; <span style='color:{theme.MUTED}'>{line}</span>")

    def set_busy(self, busy):
        self.start_btn.setEnabled(not busy)
        self.skip.setEnabled(not busy)
        self.start_btn.setText("준비 중…" if busy else f"기준 측정 시작   {T.clock(self.duration_sec)}")

    def set_suggestion(self, name):
        """추천 이름('집 오후')을 입력칸에 미리 채운다. 사용자가 이미 고쳤으면 그대로 둔다.
        전체 선택해 두어서 그대로 쓰거나, 바로 타이핑해서 바꿀 수 있다."""
        if self.user_edited or not name:
            return
        self.name_edit.setText(name)
        self.name_edit.selectAll()

    def _edited(self, _text):
        self.user_edited = True

    def _chip(self, place):
        self.user_edited = True
        self.name_edit.setText(f"{place} {time_slot(time.time())}")

    def _update_name(self):
        name = normalize_name(self.name_edit.text())
        self.name_lb.setText(f"이름은 자유롭게 정해도 돼요. 측정한 날짜와 시간대는 따로 기록돼요 "
                             f"(목록에 ‘{time.strftime('%m/%d')} {time_slot(time.time())} 측정’처럼 보여요).")
        for b in self.chip_group.buttons():
            b.setChecked(name.startswith(b.text() + " ") or name == b.text())

    def _start(self):
        name = normalize_name(self.name_edit.text())
        if not name:
            self.name_edit.setFocus()
            self.name_lb.setText(f"<span style='color:{theme.ORANGE}'>기준 이름을 입력해 주세요.</span>")
            return
        self.startBaseline.emit(name)
