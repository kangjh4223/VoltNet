"""이 프로그램이 새로 만든 Wi-Fi 프로필 중 아직 연결을 확인하지 못한 것 (실험, 2026-11-23).

비밀번호 입력·같은 공유기 다른 대역으로 만든 프로필은 처음엔 '확인 전'. 측정·갈아타기에서 붙으면 기록에서 빼고(이후는
보통 저장된 Wi-Fi), 못 붙으면 프로필을 지운다 (틀린 비밀번호가 Windows 에 남지 않게).
비밀번호는 여기 적지 않는다 (SSID·프로필 이름·어댑터 GUID·출처만).
파일: %LOCALAPPDATA%\\netdiag\\experimental_added.json
"""
import json
import os
import tempfile

from netdiag.experimental.pending import norm_guid


def default_path():
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return os.path.join(base, "netdiag", "experimental_added.json")


def load(path=None):
    try:
        with open(path or default_path(), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    items = data.get("profiles") if isinstance(data, dict) else None
    return [p for p in items or [] if isinstance(p, dict) and p.get("ssid") and p.get("profile")]


def _save(items, path=None):
    path = path or default_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"profiles": items}, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
        return True
    except OSError:
        return False


def add(ssid, profile, guid, source, path=None):
    """source: 'password'(입력) / 'sibling:<원래 프로필>'(같은 공유기 다른 대역) / 'login'(아이디·비밀번호).
    같은 SSID 라도 어댑터(GUID)가 다르면 따로 기록 (아이디·비밀번호는 내장·외장에 같이 만들 수 있음, 12-02)."""
    g = norm_guid(guid)
    items = [p for p in load(path) if not (p["ssid"] == ssid and p.get("guid") == g)]
    items.append({"ssid": ssid, "profile": profile, "guid": g, "source": source})
    return _save(items, path)


def get(ssid, path=None):
    return next((p for p in load(path) if p["ssid"] == ssid), None)


def entries(ssid, path=None):
    """그 SSID 로 만든 프로필 기록 전부 (어댑터마다 하나)."""
    return [p for p in load(path) if p["ssid"] == ssid]


def drop(ssid, path=None):
    items = load(path)
    keep = [p for p in items if p["ssid"] != ssid]
    if len(keep) != len(items):
        _save(keep, path)
