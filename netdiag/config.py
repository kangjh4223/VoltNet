"""설정 파일 로드와 공용 유틸."""
import copy
import datetime as dt
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_CONFIG_PATH = os.path.join(ROOT, "config", "thresholds.json")
DEFAULT_DB_PATH = os.path.join(ROOT, "data", "netdiag.db")


def load_config(path=None):
    with open(path or DEFAULT_CONFIG_PATH, encoding="utf-8") as f:
        cfg = json.load(f)
    return cfg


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
