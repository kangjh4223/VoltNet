"""예비 연결(wifi-dual)이 돌고 있다는 표시 (실험, 2026-11-23).

예비 연결은 화면(설정 '예비 연결')이나 콘솔 wifi-dual 에서 돌고, 메인 실험(python -m netdiag experiment)은 다른 창에서 돈다.
실험 쪽이 '지금 예비 연결이 켜져 있는가'를 알 수 있게 예비 연결 루프가 몇 초마다 파일에 시각을 적는다 (경고·세션 메모용).
예비 연결 자체도 실험 세션이 진행 중이면 전환하지 않고 기다린다 (cause.live_experiment).
파일: %LOCALAPPDATA%\\netdiag\\experimental_dual.json
"""
import json
import os
import tempfile
import time

MIN_GAP_SEC = 5
FRESH_SEC = 30
_last = {"t": 0.0}


def default_path():
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return os.path.join(base, "netdiag", "experimental_dual.json")


def beat(path=None, held=False, now=None):
    """예비 연결 루프가 부름 (MIN_GAP_SEC 에 한 번만 씀). 실패해도 조용히."""
    now = time.time() if now is None else now
    if now - _last["t"] < MIN_GAP_SEC:
        return
    _last["t"] = now
    path = path or default_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"ts": now, "pid": os.getpid(), "held": bool(held)}, f)
    except OSError:
        pass


def fresh(path=None, now=None, max_age=FRESH_SEC):
    """최근 max_age 초 안에 예비 연결이 돌았는지."""
    now = time.time() if now is None else now
    try:
        with open(path or default_path(), encoding="utf-8") as f:
            ts = float(json.load(f).get("ts", 0))
    except (OSError, ValueError, AttributeError, TypeError):
        return False
    return 0 <= now - ts <= max_age
