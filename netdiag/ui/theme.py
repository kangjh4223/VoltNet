"""색, 글꼴, 스타일시트. 빨강/초록 대신 파랑(정상·현재 값)/주황(문제).
어두운 테마 (2026-11-18): 진한 보라빛 남색 배경 + 한 단계 밝은 카드, 강조는 청록, 문제는 밝은 주황.
색은 여기 상수로만 정한다 (화면 코드에 색 코드를 직접 쓰지 않는다)."""
import os

BG = "#0E0A1C"            # 페이지 배경
CARD = "#1A1330"          # 카드
BORDER = "#2D2450"        # 카드 테두리·표 구분선
LINE = "#3A3060"          # 입력칸·보조 버튼 테두리
TEXT = "#F1EEF9"
MUTED = "#A99FC9"
FAINT = "#6F6694"
BLUE = "#38C6F4"          # 정상·현재 값 (어두운 배경에서 보이게 밝은 하늘색)
BLUE_SOFT = "#13284A"
BLUE_LINE = "#1F5E86"
ORANGE = "#FF9B5E"        # 문제
SPAN_ALPHA = 0.14         # 그래프의 '문제 판정 구간' = ORANGE 를 이만큼만 (옅게 깔아서 선이 잘 보이게)
ORANGE_SOFT = "#3B1F2E"
ORANGE_LINE = "#8A4A3C"
GREY_SOFT = "#241B40"     # 배지·안내 상자 배경
BAND = "#352A63"          # 그래프 평소 범위 띠
ACCENT = "#1595C2"        # 기본 버튼·앱 아이콘·강조 카드 테두리
ON_ACCENT = "#FFFFFF"     # 강조 색 위의 글자
DISABLED = "#3A3360"
DARK = ACCENT             # 예전 이름 (밝은 테마에서 '검정 버튼'이던 자리)

FONT_CANDIDATES = ("Pretendard", "Pretendard Variable", "Malgun Gothic", "Apple SD Gothic Neo", "Noto Sans KR")
MONO_CANDIDATES = ("Cascadia Mono", "Consolas", "D2Coding", "Menlo", "monospace")

def blend(fg, bg, alpha):
    """fg 를 bg 위에 alpha 만큼 겹친 색 (서식 글처럼 투명도를 못 쓰는 곳용)."""
    f = [int(fg[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(bg[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x * alpha + y * (1 - alpha)):02X}" for x, y in zip(f, b))


# 배지·구간 색 (tone -> (글자, 배경, 테두리))
TONES = {
    "ok": (TEXT, CARD, BORDER),
    "issue": (ORANGE, ORANGE_SOFT, ORANGE),
    "affected": (TEXT, CARD, BORDER),
    "warn": (ORANGE, ORANGE_SOFT, ORANGE_LINE),
    "check": (ORANGE, CARD, ORANGE_LINE),
    "unknown": (MUTED, GREY_SOFT, BORDER),
    "busy": (BLUE, BLUE_SOFT, BLUE_LINE),
    "pending": (MUTED, CARD, BORDER),
}
BADGE = {   # 지표 상태 배지
    "ok": (MUTED, GREY_SOFT),
    "bad": (ORANGE, ORANGE_SOFT),
    "very_bad": (ORANGE, ORANGE_SOFT),
    "usage": (ORANGE, GREY_SOFT),       # 내 기기 트래픽 '많음': 주황 글씨만 (나쁨처럼 주황 바탕은 아님)
    "unknown": (MUTED, GREY_SOFT),
}
BANNER = {  # 배너 종류 -> (배경, 테두리, 제목 색)
    "warmup": (CARD, BORDER, MUTED),
    "normal": (BLUE_SOFT, BLUE_LINE, BLUE),
    "normal_warn": (BLUE_SOFT, BLUE_LINE, BLUE),
    "problem": (ORANGE_SOFT, ORANGE_LINE, ORANGE),
    "uncertain": (ORANGE_SOFT, ORANGE_LINE, ORANGE),
    "busy": (BLUE_SOFT, BLUE_LINE, BLUE),
}


# 글꼴 목록을 못 읽는 환경(화면 없이 캡처·테스트하는 offscreen 모드)에서 직접 등록할 파일
FONT_FILES = ("malgun.ttf", "malgunbd.ttf", "consola.ttf", "consolab.ttf")


def _register_font_files():
    import os

    from PySide6.QtGui import QFontDatabase
    windir = os.environ.get("WINDIR", r"C:\Windows")
    for name in FONT_FILES:
        path = os.path.join(windir, "Fonts", name)
        if os.path.exists(path):
            QFontDatabase.addApplicationFont(path)


def pick_font(candidates=FONT_CANDIDATES):
    from PySide6.QtGui import QFontDatabase
    for attempt in range(2):
        have = set(QFontDatabase.families())
        for f in candidates:
            if f in have:
                return f
        if attempt == 0:
            _register_font_files()
    return None


# 드롭다운 화살표 (스타일시트로는 삼각형을 그릴 수 없어서 그림 파일. 색은 MUTED)
ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
ARROW_DOWN = os.path.join(ASSETS, "chevron_down.svg").replace("\\", "/")
ARROW_UP = os.path.join(ASSETS, "chevron_up.svg").replace("\\", "/")


def stylesheet(font, mono):
    f = f"'{font}'" if font else "sans-serif"
    m = f"'{mono}'" if mono else "monospace"
    return f"""
    QWidget {{ font-family: {f}; color: {TEXT}; font-size: 14px; }}
    QMainWindow, QScrollArea, QScrollArea > QWidget > QWidget, #page {{ background: {BG}; }}
    #card {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 18px; }}
    #cardStrong {{ background: {CARD}; border: 2px solid {ACCENT}; border-radius: 18px; }}
    #muted {{ color: {MUTED}; }}
    #faint {{ color: {FAINT}; }}
    #mono {{ font-family: {m}; }}
    #h1 {{ font-size: 30px; font-weight: 800; }}
    #h2 {{ font-size: 22px; font-weight: 800; }}
    #h3 {{ font-size: 16px; font-weight: 700; }}
    #big {{ font-family: {m}; font-size: 34px; font-weight: 700; }}
    QPushButton#primary {{ background: {ACCENT}; color: {ON_ACCENT}; border: none; border-radius: 10px;
                           padding: 12px 22px; font-size: 16px; font-weight: 700; }}
    QPushButton#primary:hover {{ background: #1AA6D6; }}
    QPushButton#primary:disabled {{ background: {DISABLED}; color: {MUTED}; }}
    QPushButton#secondary {{ background: {CARD}; color: {TEXT}; border: 1px solid {LINE}; border-radius: 10px;
                             padding: 11px 20px; font-size: 15px; font-weight: 600; }}
    QPushButton#secondary:hover {{ border-color: {BLUE_LINE}; }}
    QPushButton#secondary:disabled {{ color: {FAINT}; }}
    QPushButton#chip {{ background: {CARD}; color: {TEXT}; border: 1px solid {LINE}; border-radius: 17px; padding: 6px 18px;
                        min-height: 22px; min-width: 28px; }}
    QPushButton#chip:checked {{ border: 2px solid {ACCENT}; background: {GREY_SOFT}; font-weight: 700; }}
    QPushButton#remove {{ background: transparent; border: none; border-radius: 8px; color: {FAINT};
                          font-size: 22px; font-weight: 400; min-width: 32px; min-height: 32px; padding: 0 0 3px 0; }}
    QPushButton#remove:hover {{ background: {ORANGE_SOFT}; color: {ORANGE}; }}
    QPushButton#remove:disabled {{ color: {DISABLED}; }}
    QPushButton#fold {{ background: transparent; border: none; border-radius: 8px; min-width: 30px; min-height: 26px; }}
    QPushButton#fold:hover {{ background: {GREY_SOFT}; }}
    QPushButton#foldSmall {{ background: transparent; border: none; border-radius: 6px; min-width: 22px; min-height: 22px;
                             max-width: 22px; max-height: 22px; padding: 0; }}
    QPushButton#foldSmall:hover {{ background: {GREY_SOFT}; }}
    QPushButton#page {{ background: {CARD}; color: {MUTED}; border: 1px solid {LINE}; border-radius: 8px;
                        min-width: 34px; min-height: 32px; padding: 0 6px; font-size: 14px; }}
    QPushButton#page:hover {{ border-color: {BLUE_LINE}; color: {TEXT}; }}
    QPushButton#page:checked {{ background: {GREY_SOFT}; color: {TEXT}; border: 1px solid {ACCENT}; font-weight: 800; }}
    QPushButton#page:disabled {{ color: {DISABLED}; border-color: {BORDER}; }}
    QPushButton#link {{ background: transparent; border: none; color: {MUTED}; text-decoration: underline;
                        padding: 0; text-align: left; }}
    QLineEdit {{ background: {GREY_SOFT}; color: {TEXT}; border: 1px solid {LINE}; border-radius: 10px; padding: 12px 14px; font-size: 16px; }}
    QLineEdit:focus {{ border-color: {BLUE}; }}
    QComboBox {{ background: {GREY_SOFT}; color: {TEXT}; border: 1px solid {LINE}; border-radius: 8px; padding: 6px 10px;
                min-height: 22px; }}
    QComboBox:disabled {{ color: {FAINT}; }}
    QComboBox::drop-down {{ border: none; width: 26px; background: transparent; }}
    QComboBox::down-arrow {{ image: url({ARROW_DOWN}); width: 12px; height: 8px; margin-right: 8px; }}
    QComboBox QAbstractItemView {{ background: {CARD}; color: {TEXT}; border: 1px solid {LINE}; outline: none;
                                  selection-background-color: {BLUE_SOFT}; selection-color: {TEXT}; }}
    QMessageBox, QDialog {{ background: {CARD}; }}
    QMessageBox QLabel {{ color: {TEXT}; font-size: 15px; }}
    QMessageBox QPushButton {{ background: {GREY_SOFT}; color: {TEXT}; border: 1px solid {LINE}; border-radius: 8px;
                              padding: 8px 18px; min-width: 64px; }}
    QMessageBox QPushButton:default {{ background: {ACCENT}; color: {ON_ACCENT}; border: none; }}
    QToolTip {{ background: {GREY_SOFT}; color: {TEXT}; border: 1px solid {LINE}; padding: 6px 8px; }}
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
    QScrollBar::handle:vertical {{ background: {BAND}; border-radius: 4px; min-height: 30px; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
    QProgressBar {{ background: {GREY_SOFT}; border: none; border-radius: 6px; height: 12px; text-align: center; }}
    QProgressBar::chunk {{ background: {BLUE}; border-radius: 6px; }}
    #toast {{ background: {ACCENT}; color: {ON_ACCENT}; border-radius: 10px; padding: 10px 18px; font-size: 14px; }}
    #toastWarn {{ background: {ORANGE}; color: {BG}; border-radius: 10px; padding: 10px 18px; font-size: 14px; }}
    """
