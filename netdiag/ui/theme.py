"""색, 글꼴, 스타일시트. 빨강/초록 대신 파랑(현재 값)/주황(문제)."""
BG = "#F4F5F7"
CARD = "#FFFFFF"
BORDER = "#E3E6EB"
TEXT = "#15181D"
MUTED = "#5F6672"
FAINT = "#9AA1AC"
BLUE = "#1F5FD1"
BLUE_SOFT = "#EEF3FC"
BLUE_LINE = "#C9D8F5"
ORANGE = "#B4410F"
ORANGE_SOFT = "#FDF1EA"
ORANGE_LINE = "#F0C3A8"
GREY_SOFT = "#EEF0F3"
BAND = "#DDE1E8"
DARK = "#15181D"

FONT_CANDIDATES = ("Pretendard", "Pretendard Variable", "Malgun Gothic", "Apple SD Gothic Neo", "Noto Sans KR")
MONO_CANDIDATES = ("Cascadia Mono", "Consolas", "D2Coding", "Menlo", "monospace")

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


def stylesheet(font, mono):
    f = f"'{font}'" if font else "sans-serif"
    m = f"'{mono}'" if mono else "monospace"
    return f"""
    QWidget {{ font-family: {f}; color: {TEXT}; font-size: 14px; }}
    QMainWindow, QScrollArea, QScrollArea > QWidget > QWidget, #page {{ background: {BG}; }}
    #card {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 14px; }}
    #cardStrong {{ background: {CARD}; border: 2px solid {DARK}; border-radius: 14px; }}
    #muted {{ color: {MUTED}; }}
    #faint {{ color: {FAINT}; }}
    #mono {{ font-family: {m}; }}
    #h1 {{ font-size: 30px; font-weight: 800; }}
    #h2 {{ font-size: 22px; font-weight: 800; }}
    #h3 {{ font-size: 16px; font-weight: 700; }}
    #big {{ font-family: {m}; font-size: 34px; font-weight: 700; }}
    QPushButton#primary {{ background: {DARK}; color: white; border: none; border-radius: 10px;
                           padding: 12px 22px; font-size: 16px; font-weight: 700; }}
    QPushButton#primary:disabled {{ background: #8A9099; }}
    QPushButton#secondary {{ background: {CARD}; color: {TEXT}; border: 1px solid #C9CED6; border-radius: 10px;
                             padding: 11px 20px; font-size: 15px; font-weight: 600; }}
    QPushButton#secondary:disabled {{ color: {FAINT}; }}
    QPushButton#chip {{ background: {CARD}; border: 1px solid #C9CED6; border-radius: 17px; padding: 6px 18px;
                        min-height: 22px; min-width: 28px; }}
    QPushButton#chip:checked {{ border: 2px solid {DARK}; background: {GREY_SOFT}; font-weight: 700; }}
    QPushButton#remove {{ background: transparent; border: none; border-radius: 8px; color: {FAINT};
                          font-size: 22px; font-weight: 400; min-width: 32px; min-height: 32px; padding: 0 0 3px 0; }}
    QPushButton#remove:hover {{ background: {ORANGE_SOFT}; color: {ORANGE}; }}
    QPushButton#remove:disabled {{ color: {BAND}; }}
    QPushButton#link {{ background: transparent; border: none; color: {MUTED}; text-decoration: underline;
                        padding: 0; text-align: left; }}
    QLineEdit {{ background: {CARD}; border: 1px solid #C9CED6; border-radius: 10px; padding: 12px 14px; font-size: 16px; }}
    QComboBox {{ background: {CARD}; border: 1px solid #C9CED6; border-radius: 8px; padding: 6px 10px; min-height: 22px; }}
    QProgressBar {{ background: {GREY_SOFT}; border: none; border-radius: 6px; height: 12px; text-align: center; }}
    QProgressBar::chunk {{ background: {BLUE}; border-radius: 6px; }}
    #toast {{ background: {DARK}; color: white; border-radius: 10px; padding: 10px 18px; font-size: 14px; }}
    #toastWarn {{ background: {ORANGE}; color: white; border-radius: 10px; padding: 10px 18px; font-size: 14px; }}
    """
