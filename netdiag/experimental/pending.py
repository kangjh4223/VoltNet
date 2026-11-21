"""외장 어댑터에 남은 변경 기록 (실험). 못 되돌린 우선순위(메트릭)·못 지운 임시 프로필을 파일에 적어 두고
다음 실행 때 정리한다.

왜 필요한가: 재는 도중에 외장 어댑터가 빠지면 되돌리는 명령이 '없는 어댑터'를 대상으로 실패한다.
Windows 는 인터페이스 메트릭을 어댑터(GUID)별로 저장해 두므로, 다시 꽂으면 바꾼 우선순위가 그대로 살아난다.
특히 끊김 없이 갈아타기 중(외장 메트릭을 내장보다 낮게 = 외장이 기본 경로)에 빠지면, 다시 꽂았을 때 사용자
트래픽이 말없이 외장으로 간다. 그래서 바꾸기 '전에' 원래 값을 여기 적고, 원래대로 돌린 게 확인될 때만 지운다.

어댑터는 이름(InterfaceAlias) 대신 GUID 로 찾는다 (다른 USB 포트에 꽂으면 이름이 'Wi-Fi 3' 처럼 바뀔 수 있음).
파일: %LOCALAPPDATA%\\netdiag\\experimental_pending.json (임시 폴더는 정리될 수 있어서 쓰지 않음).
"""
import json
import os
import tempfile


def default_path():
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return os.path.join(base, "netdiag", "experimental_pending.json")


def norm_guid(guid):
    """'{71B5...}' / '71b5...' → '71b5...' (비교용). 없으면 ''."""
    return str(guid or "").strip().strip("{}").lower()


def load(path=None):
    """{'metrics': [...], 'profiles': [...]}. 파일이 없거나 깨졌으면 빈 기록."""
    path = path or default_path()
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    return {"metrics": [m for m in data.get("metrics") or [] if isinstance(m, dict) and m.get("guid")],
            "profiles": [p for p in data.get("profiles") or [] if isinstance(p, dict) and p.get("guid")]}


def save(data, path=None):
    path = path or default_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
        return True
    except OSError:
        return False


def add_metric(guid, alias, description, original, path=None):
    """우선순위를 바꾸기 전에 원래 값을 적는다. 같은 어댑터 기록이 이미 있으면 그대로 둔다
    (이미 한 번 못 되돌린 상태에서 다시 바꾸면, 지금 값은 '원래 값'이 아니라 남은 값이라서)."""
    g = norm_guid(guid)
    if not g:
        return False
    data = load(path)
    if any(m["guid"] == g for m in data["metrics"]):
        return True
    data["metrics"].append({"guid": g, "alias": alias, "description": description,
                            "original": [dict(o) for o in original or []]})
    return save(data, path)


def get_metric(guid, path=None):
    g = norm_guid(guid)
    return next((m for m in load(path)["metrics"] if m["guid"] == g), None)


def drop_metric(guid, path=None):
    g = norm_guid(guid)
    data = load(path)
    keep = [m for m in data["metrics"] if m["guid"] != g]
    if len(keep) != len(data["metrics"]):
        data["metrics"] = keep
        save(data, path)


def add_profile(guid, alias, name, path=None):
    g = norm_guid(guid)
    if not g or not name:
        return False
    data = load(path)
    if not any(p["guid"] == g and p["name"] == name for p in data["profiles"]):
        data["profiles"].append({"guid": g, "alias": alias, "name": name})
    return save(data, path)


def drop_profile(guid, name, path=None):
    g = norm_guid(guid)
    data = load(path)
    keep = [p for p in data["profiles"] if not (p["guid"] == g and p["name"] == name)]
    if len(keep) != len(data["profiles"]):
        data["profiles"] = keep
        save(data, path)


def metrics_match(current, original):
    """지금 메트릭이 원래 값과 같은지 (순수 함수). current/original: [{af, metric, auto}].
    원래 '자동'이면 자동인지만, 아니면 값이 같은지 본다. 지금 값을 못 읽었으면(빈 목록) False."""
    if not current or not original:
        return False
    by_af = {c.get("af"): c for c in current}
    for o in original:
        c = by_af.get(o.get("af"))
        if c is None:
            return False
        if str(o.get("auto")) == "Enabled":
            if str(c.get("auto")) != "Enabled":
                return False
        elif c.get("metric") != o.get("metric"):
            return False
    return True
