"""화면 설정 (설정 탭, 2026-11-22). QSettings('netdiag', 'netdiag-ui') 에 저장 (실제 실행만), 테스트·캡처는 메모리에만.
판정·측정과 무관한 사용자 선택만 둔다 (판정 기준값은 thresholds.json, 동결)."""

DEFAULTS = {
    "ui/theme": "light",            # 밝게 / 어둡게 (theme.py 가 시작할 때 읽음, 11-25 부터 바꾸면 바로 적용: retheme.py)
    "ui/wheel_nav": True,           # 화면 끝에서 휠을 더 굴리면 다음 칸으로 넘어감 (끄면 바·방향키로만 이동, 12-01)
    "run/background": True,         # 창을 닫아도 알림 영역에서 측정 계속 (끄면 닫기 = 측정 끝)
    "run/notify": True,             # 창을 안 보고 있을 때 Windows 알림 (판정 변화·자동 전환 결과, 11-23)
    "switch/auto_search": False,    # 문제 발견 시 자동 탐색: 진단이 문제를 확정하면 바로 빠른 측정 (11-23, 원클릭 버튼 대신)
    "switch/auto_after_measure": False,   # 측정 후 자동 전환: 빠른 측정 뒤 확실히 나은 곳이 있으면 확인 없이 갈아타기
    "switch/share_band_password": False,  # 같은 공유기 다른 대역('_5G' 등)에 저장된 비밀번호로 시도 (11-23)
    "switch/dual": False,           # 예비 연결 (예전 이름 '예비 자동 전환', 외장 어댑터가 인식될 때만)
    "vpn/server": "",               # VPN 감시에 쓸 출구 서버 이름 (12-03. 켜기는 저장 안 함: 다시 켤 때 자동으로 VPN 을 켜지 않음)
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
