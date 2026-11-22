"""화면 설정 (설정 탭, 2026-11-22). QSettings('netdiag', 'netdiag-ui') 에 저장 (실제 실행만), 테스트·캡처는 메모리에만.
판정·측정과 무관한 사용자 선택만 둔다 (판정 기준값은 thresholds.json, 동결)."""

DEFAULTS = {
    "ui/theme": "light",            # 밝게 / 어둡게 (다시 시작하면 적용, theme.py 가 시작할 때 읽음)
    "run/background": True,         # 창을 닫아도 알림 영역에서 측정 계속 (끄면 닫기 = 측정 끝)
    "switch/auto_after_measure": False,   # 탐색: 빠른 측정 뒤 확실히 나은 곳이 있으면 확인 없이 갈아타기
    "switch/one_click": False,      # 진단 화면: [더 나은 Wi-Fi 로 갈아타기] 한 번에 측정 → 갈아타기
    "switch/dual": False,           # 예비 자동 전환 (외장 어댑터가 인식될 때만)
}


def _bool(v):
    if isinstance(v, str):
        return v.lower() in ("true", "1", "yes")
    return bool(v)


class Prefs:
    def __init__(self, settings=None):
        self.settings = settings          # None = 메모리에만 (테스트·캡처)
        self.mem = {}

    def get(self, key):
        default = DEFAULTS[key]
        if self.settings is not None:
            v = self.settings.value(key, default)
        else:
            v = self.mem.get(key, default)
        return _bool(v) if isinstance(default, bool) else v

    def set(self, key, value):
        if self.settings is not None:
            self.settings.setValue(key, value)
            self.settings.sync()
        else:
            self.mem[key] = value
