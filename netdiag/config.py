"""설정 파일 로드와 공용 유틸."""
import copy
import datetime as dt
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_CONFIG_PATH = os.path.join(ROOT, "config", "thresholds.json")


def is_frozen():
    """설치판(PyInstaller 로 묶은 실행 파일, packaging/)으로 도는 중인지."""
    return bool(getattr(sys, "frozen", False))


def user_data_dir():
    """설치판이 기록을 두는 폴더: %LOCALAPPDATA%\\netdiag (실험 기능의 기억 파일과 같은 곳).
    설치 폴더(Program Files)에는 쓸 수 없어서 따로 둔다."""
    return os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "netdiag")


def default_db_path(frozen=None):
    """기록(SQLite) 기본 경로. 소스에서 실행하면 저장소의 data/netdiag.db, 설치판이면 user_data_dir() 아래."""
    frozen = is_frozen() if frozen is None else frozen
    return os.path.join(user_data_dir() if frozen else os.path.join(ROOT, "data"), "netdiag.db")


def experimental_save_dir(frozen=None):
    """화면에서 돌린 실험 기능이 측정 기록(JSON)을 남기는 폴더. 소스에서 실행하면 예전대로 작업 폴더 기준
    reports/experimental (깃에 안 올림), 설치판이면 user_data_dir() 아래."""
    frozen = is_frozen() if frozen is None else frozen
    return os.path.join(user_data_dir(), "reports") if frozen else "reports/experimental"


DEFAULT_DB_PATH = default_db_path()


def load_config(path=None):
    """설정 파일을 읽는다. "_base" 가 있으면 그 파일(같은 폴더 기준 상대 경로)을 먼저 읽고 이 파일의 값으로 덮어쓴다
    (dict 는 안쪽까지 합침). 예: config/demo_fast.json 은 thresholds.json 에서 시간 관련 값만 줄인다.
    세션에는 합쳐진 결과가 sessions.config_json 으로 저장되므로 재현에는 영향 없음."""
    path = path or DEFAULT_CONFIG_PATH
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    base = cfg.pop("_base", None)
    if base:
        cfg = _merge(_load_raw(os.path.join(os.path.dirname(os.path.abspath(path)), base)), cfg)
    from netdiag import knn_model                # kNN 판정이면 모델 파일을 붙임 (config/ 기준 상대 경로)
    return knn_model.attach(cfg, os.path.join(ROOT, "config"))


def _load_raw(path):
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    base = cfg.pop("_base", None)
    if base:
        cfg = _merge(_load_raw(os.path.join(os.path.dirname(os.path.abspath(path)), base)), cfg)
    return cfg


def _merge(base, over):
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def clone(cfg):
    """설정 사본. kNN 모델(크고 읽기만 함)은 복사하지 않고 같이 씀."""
    model = cfg.get("_knn_model")
    out = copy.deepcopy({k: v for k, v in cfg.items() if k != "_knn_model"})
    if model is not None:
        out["_knn_model"] = model
    return out


def time_slot(ts):
    """시간대: 새벽(0-6) 오전(6-12) 오후(12-18) 저녁(18-24)."""
    h = dt.datetime.fromtimestamp(ts).hour
    return "새벽" if h < 6 else "오전" if h < 12 else "오후" if h < 18 else "저녁"


def day_type(ts):
    return "평일" if dt.datetime.fromtimestamp(ts).weekday() < 5 else "주말"


def normalize_place(place):
    return " ".join((place or "").split())


def baseline_name(place, ts):
    """예전 방식 이름 '도서관-오후-평일' (CLI baseline --place 호환용). 새 기준은 사용자가 이름을 자유롭게 정한다."""
    return f"{normalize_place(place)}-{time_slot(ts)}-{day_type(ts)}"


SLOTS = ("새벽", "오전", "오후", "저녁")
DAYS = ("평일", "주말")
_OLD_NAME = re.compile(r"^(.+)-(새벽|오전|오후|저녁)-(평일|주말)$")


def normalize_name(name):
    """기준 이름: 앞뒤 공백만 정리 (설계 결정 2). 가운데 공백·글자는 사용자가 쓴 그대로."""
    return (name or "").strip()


def place_from_name(name):
    """기준 이름에서 장소 부분: '도서관 저녁' → '도서관', '집-오후-주말'(예전 이름) → '집', '집' → '집'.
    추천 이름을 만들 때와 baselines.place 에 쓴다 (판정에는 안 씀)."""
    name = normalize_name(name)
    m = _OLD_NAME.match(name)
    if m:
        return m.group(1)
    parts = name.split()
    while len(parts) > 1 and parts[-1] in SLOTS + DAYS:
        parts.pop()
    return " ".join(parts) or name


def measured_label(ts, slot=None):
    """기준 목록 표시: '11/15 오후 측정' (측정 시각의 날짜 + 기록된 측정 시간대)."""
    if not ts:
        return "측정 시각 모름"
    return f"{dt.datetime.fromtimestamp(ts):%m/%d} {slot or time_slot(ts)} 측정"


def slot_distance(a, b):
    """시간대 사이 거리 (새벽-오전-오후-저녁-새벽 으로 도는 원): 같으면 0, 옆이면 1, 반대면 2. 모르면 3."""
    if a not in SLOTS or b not in SLOTS:
        return 3
    d = abs(SLOTS.index(a) - SLOTS.index(b))
    return min(d, len(SLOTS) - d)
