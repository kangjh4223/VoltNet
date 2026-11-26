"""① 첫 실행 / 새 기준점 측정: 기준점 이름 입력 → 측정 시작.
이름은 미리 채우지 않음 (11-20 사용자 결정: 추천 '장소 + 시간대'가 '집1115 새벽'처럼 엇나가거나 이미 있는 이름을 내놓아서.
측정 시각은 따로 기록되니 '집'처럼 장소만 써도 됨). 이름을 쓰기 전에는 측정 버튼이 눌리지 않음.
단계 표시(① 기준점 등록 — ② 불편할 때 진단)는 처음 실행에만. 11-22 왼쪽 바 '기준점' 칸의 화면 (머리글은 메인 창,
'← 처음 화면으로' 는 바가 대신해서 뺌). 진단 중에는 측정 시작을 막고 이유 한 줄 (set_lock). 이름이 이미 있으면 입력칸 바로 아래에 한 줄 안내.
(11-20: 장소 버튼 집·도서관·카페·강의실은 추천 이름과 겹치고 네 곳뿐이라 뺌)"""
import time

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLineEdit, QScrollArea, QVBoxLayout, QWidget

from netdiag.config import normalize_name, time_slot
from netdiag.ui import text as T
from netdiag.ui import theme
from netdiag.ui import viewmodel as VM
from netdiag.ui.widgets.common import WifiIcon, button, label
from netdiag.ui.widgets.nav_rail import GlyphArt


FIRST_TITLE = "이 장소의 ‘평소 상태’ 등록"     # 처음 실행 제목 (기준점을 아직 모르니 뜻으로)
COL_W = 560       # 가운데 한 줄 최대 너비 (진단 대기 화면과 같음)

class FirstRunScreen(QWidget):
    startBaseline = Signal(str)
    diagnoseWithoutBaseline = Signal()

    def __init__(self, duration_sec):
        super().__init__()
        self.duration_sec = duration_sec
        # 11-22 (사용자 결정): 진단 대기 화면처럼 흰 바탕 가운데 한 줄 — 그림 / 제목 / 설명 / 지금 네트워크 /
        # 이름 입력 / [측정 시작] / 주의 사항(흐린 글씨). 오른쪽 '주의 사항' 칸과 구분선은 없앰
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
        outer = QVBoxLayout(page)
        outer.setContentsMargins(32, 28, 32, 32)
        outer.addStretch(2)
        box = QWidget()
        box.setMaximumWidth(COL_W)
        col = QVBoxLayout(box)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(10)

        self.stepper = QWidget()                 # 단계 표시 (처음 실행에만 보임)
        st = QHBoxLayout(self.stepper)
        st.setContentsMargins(0, 0, 0, 8)
        st.setSpacing(10)
        st.addStretch(1)
        self.steps = []
        for i, (n, t) in enumerate((("1", "기준점 등록"), ("2", "불편할 때 진단"))):
            if i:
                dash = label("—", "faint")
                st.addWidget(dash)
                self.steps.append(dash)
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
            self.steps += [dot, tl]
        st.addStretch(1)
        col.addWidget(self.stepper)
        col.addWidget(GlyphArt("base"), 0, Qt.AlignHCenter)
        col.addSpacing(6)
        self.title = label(FIRST_TITLE, "h2")
        self.title.setAlignment(Qt.AlignHCenter)
        col.addWidget(self.title)
        desc = label(f"{T.span(duration_sec)}간 네트워크를 측정하여 평소 상태를 기준점으로 저장합니다.<br>"
                     "진단 시 이 기준점과 비교하여 <b>문제 구간</b>을 판정합니다.<br>"
                     "시간대(새벽·오전·오후·저녁)마다 따로 재 두면 더 정확합니다.", "muted", wrap=True, rich=True)
        desc.setAlignment(Qt.AlignHCenter)
        col.addWidget(desc)
        nrow = QHBoxLayout()                     # 지금 네트워크: 회색 상자 대신 흐린 글씨 한 줄
        nrow.setSpacing(8)
        nrow.addStretch(1)
        nrow.addWidget(WifiIcon(18))
        self.net_box = label("확인하는 중…", "muted")
        nrow.addWidget(self.net_box)
        nrow.addStretch(1)
        col.addLayout(nrow)
        col.addSpacing(14)

        col.addWidget(label("기준점 이름", "h3"))
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("예: 집, 도서관, 카페 2층")
        self.name_edit.textChanged.connect(self._update_name)
        self.name_edit.returnPressed.connect(self._start)
        col.addWidget(self.name_edit)
        self.known = {}                          # {이미 있는 기준점 이름: 실험에 쓰였는지} (메인 창이 Engine 조회로 넘겨 줌)
        self.blocked = False                     # 실험에 쓰인 이름이면 측정 시작 막음 (Engine 도 거절함)
        self.busy = False
        self.hint = label("", wrap=True)         # 같은 이름 안내 한 줄
        self.hint.hide()
        col.addWidget(self.hint)
        self.name_lb = label("", "muted", wrap=True, rich=True)
        col.addWidget(self.name_lb)
        col.addSpacing(12)
        self.start_btn = button("", "primary")
        self.start_btn.setMinimumHeight(44)
        self.start_btn.setMinimumWidth(200)
        self.start_btn.clicked.connect(self._start)
        col.addWidget(self.start_btn, 0, Qt.AlignHCenter)
        self.lock = None                         # 진단 중이면 측정을 막는 이유 (11-22)
        self.lock_lb = label("", "muted", wrap=True)
        self.lock_lb.setAlignment(Qt.AlignHCenter)
        self.lock_lb.hide()
        col.addWidget(self.lock_lb)
        caution = label("측정 중에는 다운로드와 영상 시청을 중지하고,\n노트북을 평소 사용하는 위치에 두세요.", "faint", wrap=True)
        caution.setAlignment(Qt.AlignHCenter)
        col.addWidget(caution)
        self.skip = button("기준점 없이 진단 (일반 기준값 사용, 정확도 낮음)", "link")
        self.skip.clicked.connect(self.diagnoseWithoutBaseline)
        col.addWidget(self.skip, 0, Qt.AlignHCenter)

        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(box, 4)                    # 최대 COL_W 까지 넓게 (양옆 빈칸보다 먼저 늘어남)
        row.addStretch(1)
        outer.addLayout(row)
        outer.addStretch(3)
        self.set_mode(first=True)
        self.set_busy(False)
        self._update_name()

    def set_mode(self, first, count=0):
        """first: 기준점이 하나도 없을 때(처음), 아니면 왼쪽 바 '기준점'으로 들어옴.
        들어올 때마다 이름 칸을 비우고 커서를 둔다 (바로 타이핑)."""
        self.name_edit.clear()
        self.name_edit.setFocus()
        for w in self.steps:                     # 단계 안내는 처음 쓰는 사람에게만
            w.setVisible(first)
        self.skip.setVisible(first)
        # 왼쪽 바에서 들어오면 제목 '새 기준점 측정' (11-20). 처음 실행은 '기준점'을 아직 모르니 뜻으로 풀어 쓴 제목
        self.title.setText(FIRST_TITLE if first else "새 기준점 측정")

    def set_network(self, line):
        self.net_box.setText(line)

    def set_known(self, known):
        """이미 있는 기준점 이름 {이름: 실험에 쓰였는지} (같은 이름 안내용)."""
        self.known = dict(known or {})
        self._update_name()

    def set_lock(self, text):
        """진단 중이면 측정 시작·'기준점 없이 진단'을 막고 이유 한 줄 (None = 풂, 11-22 왼쪽 바)."""
        self.lock = text
        self.lock_lb.setText(text or "")
        self.lock_lb.setVisible(bool(text))
        self.set_busy(self.busy)

    def set_busy(self, busy):
        self.busy = busy
        self.start_btn.setEnabled(self._can_start())
        self.skip.setEnabled(not busy and not self.lock)
        self.start_btn.setText("준비 중…" if busy else f"측정 시작 · {T.span(self.duration_sec)}")

    def _update_name(self):
        name = normalize_name(self.name_edit.text())
        self.name_lb.setText(f"측정 날짜와 시간대는 자동으로 기록됩니다 "
                             f"(목록 표시 예: ‘{time.strftime('%m/%d')} {time_slot(time.time())} 측정’).")
        hint = VM.name_hint(name, self.known)
        self.blocked = bool(hint and hint[0] == "blocked")
        if hint:
            color = theme.ORANGE if hint[0] == "blocked" else theme.MUTED
            self.hint.setText(hint[1])
            self.hint.setStyleSheet(f"color: {color}; font-size: 14px; font-weight: 700; background: transparent;")
        self.hint.setVisible(bool(hint))
        self.start_btn.setEnabled(self._can_start())

    def _can_start(self):
        """이름이 있고, 실험에 쓰인 이름이 아니고, 준비 중이 아닐 때만 측정 시작."""
        return bool(normalize_name(self.name_edit.text())) and not self.blocked and not self.busy and not self.lock

    def _start(self):
        name = normalize_name(self.name_edit.text())
        if not name:
            self.name_edit.setFocus()
            self.name_lb.setText(f"<span style='color:{theme.ORANGE}'>기준점 이름을 입력하세요.</span>")
            return
        if self.blocked or self.lock:
            return
        self.startBaseline.emit(name)
