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
from netdiag.ui.widgets.common import WifiIcon, button, hline, label, vline


FIRST_TITLE = "이 장소의 ‘평소 상태’ 등록"     # 처음 실행 제목 (기준점을 아직 모르니 뜻으로)
PAD = 32          # 패널 안쪽 여백 (홈과 같음)
SPLIT = (7, 3)    # 이름 입력 : 주의 사항
FIELD_W = 640     # 이름 칸·네트워크 상자 최대 너비 (창 가로 전체로 늘어나지 않게)

class FirstRunScreen(QWidget):
    startBaseline = Signal(str)
    diagnoseWithoutBaseline = Signal()

    def __init__(self, duration_sec):
        super().__init__()
        self.duration_sec = duration_sec
        # 11-22 패널 기반 (사용자 결정, 홈과 같은 모양): 카드 대신 흰 면 + 얇은 회색 구분선.
        # 위 = 제목·설명·지금 네트워크 / 아래 = 이름 입력·측정 시작(70%) | 주의 사항(30%)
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
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)

        # ---------------- 위: 단계 표시(처음 실행만) + 제목 + 설명 + 지금 네트워크
        top = QVBoxLayout()
        top.setContentsMargins(PAD, 26, PAD, 24)
        top.setSpacing(12)
        self.stepper = QWidget()
        st = QHBoxLayout(self.stepper)
        st.setContentsMargins(0, 0, 0, 4)
        st.setSpacing(10)
        self.steps = []                          # 단계 표시 (처음 실행에만 보임)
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
        top.addWidget(self.stepper)
        self.title = label(FIRST_TITLE, "h1")
        top.addWidget(self.title)
        top.addWidget(label("10분간 네트워크를 측정하여 평소 상태를 기준점으로 저장하고, 진단 시 이 기준점과 비교하여 "
                            "<b>문제 구간</b>을 판정합니다.", "muted", wrap=True, rich=True))
        net = QWidget()
        net.setObjectName("netbox")
        net.setMaximumWidth(FIELD_W)
        net.setStyleSheet(f"#netbox {{ background: {theme.GREY_SOFT}; border-radius: 8px; }}")
        nrow = QHBoxLayout(net)
        nrow.setContentsMargins(16, 10, 16, 10)
        nrow.setSpacing(12)
        nrow.addWidget(WifiIcon(22))
        self.net_box = label("<b>지금 연결된 네트워크</b>&nbsp;&nbsp; 확인하는 중…", rich=True)
        self.net_box.setStyleSheet("font-size: 14px; background: transparent;")
        nrow.addWidget(self.net_box, 1)
        top.addSpacing(4)
        top.addWidget(net)
        col.addLayout(top)
        col.addWidget(hline())

        # ---------------- 아래: 이름 입력·측정 시작 | 주의 사항
        bottom = QHBoxLayout()
        bottom.setContentsMargins(0, 0, 0, 0)
        bottom.setSpacing(0)
        left = QVBoxLayout()
        left.setContentsMargins(PAD, 24, PAD, 26)
        left.setSpacing(10)
        left.addWidget(label("기준점 이름", "h3"))
        self.name_edit = QLineEdit()
        self.name_edit.setMaximumWidth(FIELD_W)
        self.name_edit.setPlaceholderText("예: 집, 도서관, 카페 2층")
        self.name_edit.textChanged.connect(self._update_name)
        self.name_edit.returnPressed.connect(self._start)
        left.addWidget(self.name_edit)
        self.known = {}                          # {이미 있는 기준점 이름: 실험에 쓰였는지} (메인 창이 Engine 조회로 넘겨 줌)
        self.blocked = False                     # 실험에 쓰인 이름이면 측정 시작 막음 (Engine 도 거절함)
        self.busy = False
        self.hint = label("", wrap=True)         # 같은 이름 안내 한 줄
        self.hint.hide()
        left.addWidget(self.hint)
        self.name_lb = label("", "muted", rich=True)
        left.addWidget(self.name_lb)
        left.addSpacing(12)
        row = QHBoxLayout()
        self.start_btn = button("", "primary")
        self.start_btn.setMinimumHeight(44)
        self.start_btn.clicked.connect(self._start)
        row.addWidget(self.start_btn)
        self.lock = None                         # 진단 중이면 측정을 막는 이유 (11-22)
        self.lock_lb = label("", "muted")
        self.lock_lb.hide()
        row.addSpacing(10)
        row.addWidget(self.lock_lb)
        row.addStretch(1)
        left.addLayout(row)
        self.skip = button("기준점 없이 진단 (일반 기준값 사용, 정확도 낮음)", "link")
        self.skip.clicked.connect(self.diagnoseWithoutBaseline)
        left.addWidget(self.skip, 0, Qt.AlignLeft)
        left.addStretch(1)

        right = QVBoxLayout()
        right.setContentsMargins(PAD, 24, PAD, 26)
        right.setSpacing(10)
        right.addWidget(label("주의 사항", "h3"))
        for t in ("측정 중에는 다운로드와 영상 시청을 중지하십시오.",
                  "노트북을 평소 사용하는 위치에 두십시오."):
            right.addWidget(label(f"•  {t}", "muted", wrap=True))
        right.addStretch(1)

        bottom.addLayout(left, SPLIT[0])
        sep = QVBoxLayout()                      # 세로 구분선 (위아래 조금 띄움)
        sep.setContentsMargins(0, 20, 0, 20)
        sep.addWidget(vline())
        bottom.addLayout(sep)
        bottom.addLayout(right, SPLIT[1])
        col.addLayout(bottom)
        col.addStretch(1)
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
        self.net_box.setText(f"<b>지금 연결된 네트워크</b>&nbsp;&nbsp; <span style='color:{theme.MUTED}'>{line}</span>")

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
            self.name_lb.setText(f"<span style='color:{theme.ORANGE}'>기준점 이름을 입력하십시오.</span>")
            return
        if self.blocked or self.lock:
            return
        self.startBaseline.emit(name)
