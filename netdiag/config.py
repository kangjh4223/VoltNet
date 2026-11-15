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


SLOTS = ("새벽", "오전", "오후", "저녁")
DAYS = ("평일", "주말")


def baseline_name(place, ts, slot=None, day=None):
    """'도서관-오후-평일'. slot/day 를 안 주면 ts 시각으로 자동 (설계 결정 2)."""
    return f"{normalize_place(place)}-{slot or time_slot(ts)}-{day or day_type(ts)}"


def check_slot_day(slot, day):
    """사용자가 고른 시간대·요일 확인. 잘못된 값이면 ValueError."""
    if slot is not None and slot not in SLOTS:
        raise ValueError(f"시간대는 {', '.join(SLOTS)} 중에서 골라 주세요.")
    if day is not None and day not in DAYS:
        raise ValueError(f"요일은 {', '.join(DAYS)} 중에서 골라 주세요.")


def custom_slot_day_message(slot, day, ts):
    """고른 시간대·요일이 지금 시각(ts)의 자동 값과 다르면 시작 전에 물어볼 문구, 같으면 None."""
    auto_s, auto_d = time_slot(ts), day_type(ts)
    slot, day = slot or auto_s, day or auto_d
    if (slot, day) == (auto_s, auto_d):
        return None
    if day == auto_d:
        q = f"지금은 {auto_s}인데 {slot}으로 저장할까요?"
    elif slot == auto_s:
        q = f"오늘은 {auto_d}인데 {day}로 저장할까요?"
    else:
        q = f"지금은 {auto_d} {auto_s}인데 {day} {slot}으로 저장할까요?"
    msg = q + " 기준은 측정하는 시간의 네트워크 상태로 저장돼요."
    if day == "주말" and auto_d == "평일":
        msg += " 공휴일이면 주말로 저장해도 돼요."
    return msg


def measured_slot_day(slot, day, started_ts):
    """기준의 시간대·요일이 실제 측정 시각의 자동 값과 다르면 (자동 시간대, 자동 요일), 같거나 모르면 None.
    '자동 값과 다르게 저장된 기준'을 찾을 때 쓴다 (측정 시각 = 기준 측정 세션의 started_at)."""
    if not started_ts:
        return None
    auto = (time_slot(started_ts), day_type(started_ts))
    return None if (slot, day) == auto else auto
