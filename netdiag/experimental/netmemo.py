"""네트워크 기억 (실험): 갈아타기에 쓰는 정보를 저장해 두고 다음 측정에 참고한다.

왜: 후보 하나에 연결 6~13초 + 측정 5초가 든다.
  - 외장으로 못 붙는 걸 아는 네트워크(학교 Enterprise, 어댑터가 지원 안 하는 보안 방식)는 다시 시도하지 않는다 (빼기)
  - 회선 문제일 때 지난번에 지금과 다른 회선이었던 후보부터 잰다 (**순서만, 빼지 않음**). 회선은 바뀔 수 있어서
    (핫스팟 Wi-Fi 공유를 켰다 끔, 예비 회선으로 넘어간 공유기, 2026-11-21 사용자 결정) 같은 회선 판단은 늘 실제 측정으로

저장하는 것 (네트워크 = SSID + 공유기(router_key)):
  - 회선: line_id (공인 IP 의 솔트 해시, **IP 그대로는 안 남김**), isp(통신사 이름), 확인 시각 → LINE_TTL 동안 참고.
    line_changes = 같은 네트워크에서 회선 해시가 바뀐 횟수 (회선이 바뀌는 네트워크인지 나중에 보려고. 유동 IP 도 셈)
  - 연결 안 됨: 측정 어댑터(설명)별 이유·시각 → UNCONNECTABLE_TTL 동안 다시 시도 안 함
  - 마지막 점수·시각: **판단에는 안 씀** (성능은 몇 분 만에 바뀜: 11/21 집 47 → 94점). 기록·참고용
저장하지 않는 것: 공인 IP 그대로, 측정 원시값.

실제로 갈아탈 1등 후보는 저장값과 상관없이 연결해서 다시 재고 회선도 다시 확인한다 (저장값이 틀려도 잘못 갈아타지 않게).
파일: %LOCALAPPDATA%\\netdiag\\experimental_networks.json (pending.py 와 같은 폴더). 메인 기능 DB 는 건드리지 않는다.
"""
import hashlib
import json
import os
import secrets
import tempfile
import time

LINE_TTL = 7 * 24 * 3600            # 집 공인 IP 는 거의 안 바뀜. 일주일 뒤엔 다시 확인
UNCONNECTABLE_TTL = 14 * 24 * 3600  # 어댑터·보안 방식 문제는 잘 안 바뀜


def default_path():
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return os.path.join(base, "netdiag", "experimental_networks.json")


def key(ssid, router):
    return f"{ssid}|{router or ''}"


def load(path=None):
    """{'salt', 'networks': {key: {...}}}. 없거나 깨졌으면 새로 (솔트도 새로)."""
    path = path or default_path()
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict) or not isinstance(data.get("networks"), dict):
        data = {"networks": {}}
    if not data.get("salt"):
        data["salt"] = secrets.token_hex(16)
    return data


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


def line_id(salt, ip):
    """공인 IP → 같은지만 비교할 수 있는 값 (순수 함수). IP 를 되돌릴 수 없게 솔트를 섞은 해시 앞 16자."""
    if not ip:
        return None
    return hashlib.sha256(f"{salt}|{ip}".encode()).hexdigest()[:16]


def _net(data, ssid, router):
    return data["networks"].setdefault(key(ssid, router), {"ssid": ssid, "router": router})


def remember_line(data, ssid, router, lid, isp, now=None):
    if not lid:
        return
    n = _net(data, ssid, router)
    if n.get("line_id") and n["line_id"] != lid:
        n["line_changes"] = n.get("line_changes", 0) + 1
    n.update(line_id=lid, isp=isp, line_at=now or time.time())


def remember_score(data, ssid, router, score, now=None):
    if score is None:
        return
    _net(data, ssid, router).update(last_score=score, score_at=now or time.time())


def remember_unconnectable(data, ssid, router, adapter, why, now=None):
    n = _net(data, ssid, router)
    n.setdefault("unconnectable", {})[adapter or ""] = {"why": why, "at": now or time.time()}


def forget_unconnectable(data, ssid, router, adapter):
    n = data["networks"].get(key(ssid, router))
    if n and adapter in (n.get("unconnectable") or {}):
        del n["unconnectable"][adapter]


def known_line(data, ssid, router, now=None):
    """저장된 회선 (line_id, isp, 몇 초 전) 또는 None (없거나 오래됨) (순수 함수)."""
    n = data["networks"].get(key(ssid, router))
    if not n or not n.get("line_id"):
        return None
    age = (now or time.time()) - n.get("line_at", 0)
    if age > LINE_TTL:
        return None
    return n["line_id"], n.get("isp"), age


def known_unconnectable(data, ssid, router, adapter, now=None):
    """이 어댑터로 못 붙는다고 기억하는 이유 또는 None (순수 함수)."""
    n = data["networks"].get(key(ssid, router)) or {}
    u = (n.get("unconnectable") or {}).get(adapter or "")
    if not u or (now or time.time()) - u.get("at", 0) > UNCONNECTABLE_TTL:
        return None
    return u.get("why")


def age_text(sec):
    if sec < 3600:
        return f"{max(1, round(sec / 60))}분 전"
    if sec < 86400:
        return f"{round(sec / 3600)}시간 전"
    return f"{round(sec / 86400)}일 전"


# ---------- 연결 없이 바로 기억 (스캔), 진단할 때 기억 ----------
SEEN_KEEP = 60 * 24 * 3600          # 60일 동안 안 보이고 다른 기록도 없으면 지움 (파일이 끝없이 커지지 않게)


def remember_seen(data, ssid, router, bands, auth, has_profile, is_open, now=None):
    """스캔에서 본 네트워크 (연결 없이). 대역·보안 방식·프로필 있음·열린 Wi-Fi·본 시각."""
    _net(data, ssid, router)["seen"] = {"at": now or time.time(), "bands": sorted(b for b in bands if b),
                                        "auth": auth, "profile": bool(has_profile), "open": bool(is_open)}


def remember_scan_rows(data, rows, now=None):
    """스캔 후보 목록(scan.build_candidates)을 바로 기억한다. 갈아탈 수 있는 것(저장된 프로필이 있거나 열린 Wi-Fi)만:
    이웃 공유기까지 다 남기면 학교·카페에서 파일이 커지고 쓸 데도 없다. 반환: 기억한 개수."""
    from netdiag.experimental.scan import router_key
    n = 0
    for r in rows or []:
        best = r.get("best") or {}
        if not best.get("bssid") or not (r.get("profile") or r.get("open") or r.get("connected")):
            continue
        rk = router_key(best["bssid"])
        bands = {str(b.get("band")) for b in r.get("bssids") or [] if router_key(b.get("bssid")) == rk and b.get("band")}
        remember_seen(data, r["ssid"], rk, bands, r.get("auth"), r.get("profile"), r.get("open"), now)
        n += 1
    return n


def last_touched(n):
    ts = [(n.get("seen") or {}).get("at", 0), n.get("line_at", 0), n.get("score_at", 0)]
    ts += [u.get("at", 0) for u in (n.get("unconnectable") or {}).values()]
    return max(ts)


def prune(data, now=None):
    """오래 안 본 네트워크를 지운다 (순수 함수). 반환: 지운 개수."""
    now = now or time.time()
    old = [k for k, n in data["networks"].items() if now - last_touched(n) > SEEN_KEEP]
    for k in old:
        del data["networks"][k]
    return len(old)


def current_network():
    """지금 인터넷이 나가는 무선 연결 (ssid, router_key) 또는 None (유선·연결 없음·Windows 아님). 읽기만."""
    try:
        from netdiag.probes import winapi
        from netdiag.experimental.scan import router_key
        route = winapi.default_route()
        if not route.get("wireless"):
            return None
        w = winapi.wifi_status(route.get("guid"))
        if not w.get("connected") or not w.get("ssid"):
            return None
        return w["ssid"], router_key(w.get("bssid"))
    except Exception:
        return None


def wrap_line_lookup(lookup, path=None, current=current_network):
    """메인 기능의 회선 조회(lineinfo.line_info)를 감싸서, 조회할 때마다 지금 네트워크의 회선을 기억에 남긴다.
    진단 화면·진단 시작·콘솔 진단이 회선을 물을 때 같이 쌓인다 (메인 판정·DB 는 그대로, 실패해도 조회 결과는 그대로 돌려줌)."""
    def wrapped(*a, **kw):
        info = lookup(*a, **kw)
        try:
            cur = current() if info and info.get("public_ip") else None
            if cur:
                data = load(path)
                remember_line(data, cur[0], cur[1], line_id(data["salt"], info["public_ip"]), info.get("isp"))
                save(data, path)
        except Exception:
            pass
        return info
    return wrapped
