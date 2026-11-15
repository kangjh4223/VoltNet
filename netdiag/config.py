"""설정 파일 로드와 공용 유틸."""
import copy
import datetime as dt
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_CONFIG_PATH = os.path.join(ROOT, "config", "thresholds.json")
DEFAULT_DB_PATH = os.path.join(ROOT, "data", "netdiag.db")


def load_config(path=None):
    """설정 파일을 읽는다. "_base" 가 있으면 그 파일(같은 폴더 기준 상대 경로)을 먼저 읽고 이 파일의 값으로 덮어쓴다
    (dict 는 안쪽까지 합침). 예: config/demo_fast.json 은 thresholds.json 에서 시간 관련 값만 줄인다.
    세션에는 합쳐진 결과가 sessions.config_json 으로 저장되므로 재현에는 영향 없음."""
    path = path or DEFAULT_CONFIG_PATH
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    base = cfg.pop("_base", None)
    if base:
        cfg = _merge(load_config(os.path.join(os.path.dirname(os.path.abspath(path)), base)), cfg)
    return cfg


def _merge(base, over):
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def clone(cfg):
    return copy.deepcopy(cfg)


def time_slot(ts):
    """시간대: 새벽(0-6) 오전(6-12) 오후(12-18) 저녁(18-24)."""
    h = dt.datetime.fromtimestamp(ts).hour
    return "새벽" if h < 6 else "오전" if h < 12 else "오후" if h < 18 else "저녁"


def day_type(ts):
    return "평일" if dt.datetime.fromtimestamp(ts).weekday() < 5 else "주말"


def normalize_place(place):
    return " ".join((place or "").split())


def baseline_name(place, ts):
    return f"{normalize_place(place)}-{time_slot(ts)}-{day_type(ts)}"
