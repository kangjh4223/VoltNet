"""색, 글꼴, 스타일시트. 빨강/초록 대신 파랑(정상·현재 값)/주황(문제).
어두운 테마 (2026-11-18): 진한 보라빛 남색 배경 + 한 단계 밝은 카드, 강조는 청록, 문제는 밝은 주황.
11-21: 'AI 가 만든 화면' 느낌을 줄이려고 보라기를 뺀 짙은 회색으로, 모서리는 작게(카드 10px, 버튼·입력 6px),
강조 카드의 청록 테두리 없앰. 하늘색은 데이터 선·정상, 주황은 문제에만.
11-21: **밝은 테마로** (사용자 결정): 카드는 흰색, 바깥(페이지)은 카드보다 약간 어두운 밝은 회색.
흰 바탕에서 읽히게 파랑·주황은 한 단계 진하게. 어두운 테마 값은 git 기록(712160f)에.
11-21: 상징색(앱 아이콘·로고·기본 버튼·알림) = 남색 ACCENT (사용자 결정). 정상·데이터 파랑, 문제 주황과 역할을 나눔.
11-21: 노트북(125% 배율)에서 너무 커서 글자·여백·그래프 높이를 약 15% 줄임 (본문 13px, 큰 제목 24px).
색은 여기 상수로만 정한다 (화면 코드에 색 코드를 직접 쓰지 않는다)."""
import os

BG = "#F2F3F5"            # 페이지 배경
CARD = "#FFFFFF"          # 카드
BORDER = "#E3E5E9"        # 카드 테두리·표 구분선
LINE = "#CFD3D9"          # 입력칸·보조 버튼 테두리
TEXT = "#1B1D21"
MUTED = "#5E636C"
FAINT = "#8E939B"
BLUE = "#1E88C8"          # 정상·현재 값 (흰 바탕에서 읽히는 파랑)
BLUE_SOFT = "#EAF4FB"
BLUE_LINE = "#A8D2EC"
ORANGE = "#D9661A"        # 문제 (흰 바탕에서 읽히는 주황)
SPAN_ALPHA = 0.10         # 그래프의 '문제 판정 구간' = ORANGE 를 이만큼만 (옅게 깔아서 선이 잘 보이게)
ORANGE_SOFT = "#FDF1E8"
ORANGE_LINE = "#F0B48C"
GREY_SOFT = "#F1F2F4"     # 배지·안내 상자 배경
BAND = "#DCE8F2"          # 그래프 평소 범위 띠
ACCENT = "#1F3A68"        # 기본 버튼·앱 아이콘·강조 카드 테두리
ACCENT_HOVER = "#2B4C84"
ON_ACCENT = "#FFFFFF"     # 강조 색 위의 글자
DISABLED = "#E4E6EA"
# 11-21 (사용자 결정, 패널 시작 화면 목업): '현재 네트워크와 일치하는 기준점' 안내에만 초록. 판정·지표는 파랑/주황 원칙 그대로
GREEN = "#2E9E4F"
GREEN_SOFT = "#EEF8EF"
GREEN_LINE = "#7CC88C"
GREEN_STRONG = "#16843F"  # 11-27 (사용자 결정, 진단 화면 목업): 판정 원 '정상' 테두리·글자 (초록 예외의 세 번째)
TABLE_HEAD = "#F6F7F9"    # 표 머리 줄 바탕
RED = "#D0342C"           # 11-22 (사용자 결정): 지표 숫자 '매우 나쁨'·'매우 많음'만 빨강. 파랑/주황 원칙의 두 번째 예외
SELECT_SOFT = "#EEF1F7"   # 표에서 비교 기준으로 고른 줄 (옅은 남색. '현재 위치' 줄은 BLUE_SOFT 그대로)
DARK = ACCENT             # 예전 이름 (밝은 테마에서 '검정 버튼'이던 자리)

# 11-22 밤 (사용자 결정): 설정에서 밝게/어둡게. 색 이름·역할은 같고 값만 다름 (파랑 = 정상, 주황 = 문제, 남색 계열 = 프로그램).
# 어두운 값은 11-21 의 짙은 회색 테마를 바탕으로 지금 색 이름에 맞춤 (어두운 바탕에서 읽히게 파랑·주황·남색은 밝게).
# 시작할 때 한 번 정해짐 (QSettings 'ui/theme') -> 바꾸면 다시 시작해야 적용
DARK_PALETTE = {
    "BG": "#111214", "CARD": "#1A1B1F", "BORDER": "#2A2C31", "LINE": "#3A3D44", "TEXT": "#E6E7EA", "MUTED": "#A3A7AE",
    "FAINT": "#757A82", "BLUE": "#4FB3E8", "BLUE_SOFT": "#16303F", "BLUE_LINE": "#2C5E7A", "ORANGE": "#FF9B5E",
    "ORANGE_SOFT": "#3A2516", "ORANGE_LINE": "#8A5530", "GREY_SOFT": "#23252A", "BAND": "#283541",
    "ACCENT": "#4A78C2", "ACCENT_HOVER": "#5A88D2", "ON_ACCENT": "#FFFFFF", "DISABLED": "#2C2E33",
    "GREEN": "#4CC46E", "GREEN_SOFT": "#16301E", "GREEN_LINE": "#2F7A45", "GREEN_STRONG": "#4CC46E", "TABLE_HEAD": "#202227",
    "RED": "#FF5A50", "SELECT_SOFT": "#1F2638",
}
THEMES = ("light", "dark")


def _pref_mode():
    """NETDIAG_THEME 환경 변수 > 저장된 설정 > 밝게. 테스트·캡처(NETDIAG_NO_PREFS)는 늘 밝게 (같은 화면)."""
    env = os.environ.get("NETDIAG_THEME")
    if env in THEMES:
        return env
    if os.environ.get("NETDIAG_NO_PREFS"):
        return "light"
    try:
        from PySide6.QtCore import QSettings
        v = QSettings("netdiag", "netdiag-ui").value("ui/theme", "light")
        return v if v in THEMES else "light"
    except Exception:
        return "light"


MODE = _pref_mode()
if MODE == "dark":
    globals().update(DARK_PALETTE)
    DARK = ACCENT

FONT_CANDIDATES = ("Pretendard", "Pretendard Variable", "Malgun Gothic", "Apple SD Gothic Neo", "Noto Sans KR")
MONO_CANDIDATES = ("Cascadia Mono", "Consolas", "D2Coding", "Menlo", "monospace")

def blend(fg, bg, alpha):
    """fg 를 bg 위에 alpha 만큼 겹친 색 (서식 글처럼 투명도를 못 쓰는 곳용)."""
    f = [int(fg[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(bg[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x * alpha + y * (1 - alpha)):02X}" for x, y in zip(f, b))


# 배지·구간 색 (tone -> (글자, 배경, 테두리))
TONES = {
    "ok": (TEXT, CARD, LINE),            # 11-22: 흰 칸 + 테두리 (구간 카드 안, 사용자 결정: 회색 바탕 대신 테두리로만 구분. 한 단계 진하게)
    # 11-22 주황 양 줄이기 (사용자 결정): 문제 칸도 흰 칸 + 보통 테두리, 상태 글자만 주황 (예전: 주황 바탕 + 굵은 주황 테두리)
    "issue": (ORANGE, CARD, LINE),
    "affected": (TEXT, CARD, LINE),
    "warn": (ORANGE, CARD, LINE),
    "check": (ORANGE, CARD, LINE),
    "unknown": (MUTED, CARD, LINE),
    "busy": (BLUE, BLUE_SOFT, BLUE_LINE),
    "pending": (MUTED, CARD, LINE),
}
BADGE = {   # 지표 상태 배지 (11-21: 정상·모름은 바탕 없이 흐린 글씨, 나쁨·많음만 색 배지)
    "ok": (FAINT, None),
    "bad": (ORANGE, ORANGE_SOFT),
    "very_bad": (ORANGE, ORANGE_SOFT),
    "usage": (ORANGE, GREY_SOFT),       # 내 기기 트래픽 '많음': 주황 글씨만 (나쁨처럼 주황 바탕은 아님)
    "unknown": (FAINT, None),
}
BANNER = {  # 배너 종류 -> (배경, 아래 경계선, 제목 색). 11-22: 바탕은 모두 흰색 (사용자 결정), 상태는 제목 색으로만
    "warmup": (CARD, BORDER, MUTED),
    "normal": (CARD, BORDER, BLUE),
    "normal_warn": (CARD, BORDER, BLUE),
    "problem": (CARD, BORDER, ORANGE),
    "uncertain": (CARD, BORDER, ORANGE),
    "busy": (CARD, BORDER, BLUE),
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
    QWidget {{ font-family: {f}; color: {TEXT}; font-size: 13px; }}
    QMainWindow, QScrollArea, QScrollArea > QWidget > QWidget, #page {{ background: {BG}; }}
    #card {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 10px; }}
    #chaincard {{ background: {CARD}; border: 1px solid {LINE}; border-radius: 8px; }}
    #netcard, #metricscard {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 12px; }}   /* 11-27 진단 화면 카드 (목업) */
    #section {{ background: transparent; border: none; border-radius: 0; }}   /* 11-27 진단 화면 섹션 (카드 테두리 없이, 구분선으로 나눔) */   /* 11-22 구간 그림 카드 (테두리 한 단계 진하게) */
    #plainpanel {{ background: {CARD}; border: none; border-radius: 0; }}   /* 11-22 진단 화면 패널 (카드 테두리 없음) */
    #appbar {{ background: {CARD}; border: none; border-bottom: 3px solid {ACCENT}; }}   /* 11-21: 남색 줄을 위 → 아래로 */
    #navrail {{ background: {CARD}; border: none; border-right: 1px solid {BORDER}; }}   /* 11-22 왼쪽 바 */
    #cardStrong {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 10px; }}   /* 11-21: 청록 테두리 없앰 (버튼 색으로만 강조) */
    #muted {{ color: {MUTED}; }}
    #faint {{ color: {FAINT}; }}
    #mono {{ font-family: {m}; }}
    #h1 {{ font-size: 24px; font-weight: 800; }}
    #h2 {{ font-size: 19px; font-weight: 800; }}
    #h3 {{ font-size: 15px; font-weight: 700; }}
    #big {{ font-family: {m}; font-size: 28px; font-weight: 700; }}
    QPushButton#primary {{ background: {ACCENT}; color: {ON_ACCENT}; border: none; border-radius: 6px;
                           padding: 9px 18px; font-size: 14px; font-weight: 700; }}
    QPushButton#primary:hover {{ background: {ACCENT_HOVER}; }}
    QPushButton#primary:disabled {{ background: {DISABLED}; color: {MUTED}; }}
    QPushButton#secondary {{ background: {CARD}; color: {TEXT}; border: 1px solid {LINE}; border-radius: 6px;
                             padding: 8px 16px; font-size: 14px; font-weight: 600; }}
    QPushButton#secondary:hover {{ border-color: {BLUE_LINE}; }}
    QPushButton#secondary:disabled {{ color: {FAINT}; }}
    QPushButton#chip {{ background: {CARD}; color: {TEXT}; border: 1px solid {LINE}; border-radius: 17px; padding: 6px 18px;
                        min-height: 22px; min-width: 28px; }}
    QPushButton#chip:checked {{ border: 2px solid {ACCENT}; background: {GREY_SOFT}; font-weight: 700; }}
    QPushButton#remove {{ background: transparent; border: none; border-radius: 8px; color: {FAINT};
                          font-size: 22px; font-weight: 400; min-width: 32px; min-height: 32px; padding: 0 0 3px 0; }}
    QPushButton#remove:hover {{ background: {ORANGE_SOFT}; color: {ORANGE}; }}
    QPushButton#remove:disabled {{ color: {DISABLED}; }}
    QPushButton#page {{ background: {CARD}; color: {MUTED}; border: 1px solid {LINE}; border-radius: 6px;
                        min-width: 34px; min-height: 32px; padding: 0 6px; font-size: 14px; }}
    QPushButton#page:hover {{ border-color: {BLUE_LINE}; color: {TEXT}; }}
    QPushButton#page:checked {{ background: {GREY_SOFT}; color: {TEXT}; border: 1px solid {ACCENT}; font-weight: 800; }}
    QPushButton#page:disabled {{ color: {DISABLED}; border-color: {BORDER}; }}
    QPushButton#link {{ background: transparent; border: none; color: {MUTED}; text-decoration: underline;
                        padding: 0; text-align: left; }}
    QLineEdit {{ background: {GREY_SOFT}; color: {TEXT}; border: 1px solid {LINE}; border-radius: 6px; padding: 9px 12px; font-size: 14px; }}
    QLineEdit:focus {{ border-color: {BLUE}; }}
    QComboBox {{ background: {GREY_SOFT}; color: {TEXT}; border: 1px solid {LINE}; border-radius: 6px; padding: 6px 10px;
                min-height: 22px; }}
    QComboBox:disabled {{ color: {FAINT}; }}
    QComboBox::drop-down {{ border: none; width: 26px; background: transparent; }}
    QComboBox::down-arrow {{ image: url({ARROW_DOWN}); width: 12px; height: 8px; margin-right: 8px; }}
    QComboBox QAbstractItemView {{ background: {CARD}; color: {TEXT}; border: 1px solid {LINE}; outline: none;
                                  selection-background-color: {BLUE_SOFT}; selection-color: {TEXT}; }}
    QMessageBox, QDialog {{ background: {CARD}; }}
    QMessageBox QLabel {{ color: {TEXT}; font-size: 14px; }}
    QMessageBox QPushButton {{ background: {GREY_SOFT}; color: {TEXT}; border: 1px solid {LINE}; border-radius: 6px;
                              padding: 8px 18px; min-width: 64px; }}
    QMessageBox QPushButton:default {{ background: {ACCENT}; color: {ON_ACCENT}; border: none; }}
    QToolTip {{ background: {GREY_SOFT}; color: {TEXT}; border: 1px solid {LINE}; padding: 6px 8px; }}
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
    QScrollBar::handle:vertical {{ background: {BAND}; border-radius: 4px; min-height: 30px; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
    QProgressBar {{ background: {GREY_SOFT}; border: none; border-radius: 6px; height: 12px; text-align: center; }}
    QProgressBar::chunk {{ background: {BLUE}; border-radius: 6px; }}
    #toast {{ background: {ACCENT}; color: {ON_ACCENT}; border-radius: 6px; padding: 10px 18px; font-size: 14px; }}
    #toastWarn {{ background: {ORANGE}; color: {BG}; border-radius: 6px; padding: 10px 18px; font-size: 14px; }}
    """
