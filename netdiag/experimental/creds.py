"""Wi-Fi 연결 정보 입력 (실험 기능, 2026-11-23 사용자 요청). 순수 함수만.

1. 비밀번호 입력: 탐색 목록에서 저장 안 된 Wi-Fi(개인용 WPA/WPA2/WPA3)에 비밀번호를 넣으면 Windows Wi-Fi 프로필로 등록한다.
   비밀번호는 Windows 가 암호화해 보관하고 이 프로그램(DB·파일·로그)에는 남기지 않는다.
2. 같은 공유기의 다른 대역 (설정에서 켬, 기본 꺼짐): 이름이 대역 표시만 다른 Wi-Fi('012345' ↔ '012345_5G')에
   저장된 프로필의 **암호화된 비밀번호를 그대로** 옮겨 새 프로필을 만든다 (평문을 보지 않음).
두 경우 모두 처음 만든 프로필은 '확인 전'으로 기억해 두고(added.py), 측정에서 붙으면 확인, 못 붙으면 지운다.

아이디·비밀번호가 필요한 Wi-Fi(Enterprise)는 아직 안 함 (학교 Wi-Fi 는 WPA3-Enterprise 라 외장 어댑터가 지원도 안 함).
"""
import re
from xml.sax.saxutils import escape

from netdiag.experimental.scan import router_key

# WlanGetAvailableNetworkList 의 기본 인증 방식 (wlanapi.AUTH_ALGOS) → 프로필 XML (authentication, encryption)
PSK_AUTH = {"rsna_psk": ("WPA2PSK", "AES"), "wpa3_sae": ("WPA3SAE", "AES"), "wpa_psk": ("WPAPSK", "TKIP")}
ENTERPRISE_AUTH = {"rsna", "wpa", "wpa3", "wpa3_ent"}
NO_PASSWORD_AUTH = {"open", "owe"}


def password_kind(auth):
    """'psk'(비밀번호 하나) / 'enterprise'(아이디·비밀번호) / 'open'(필요 없음) / None(모름)."""
    if auth in PSK_AUTH:
        return "psk"
    if auth in ENTERPRISE_AUTH:
        return "enterprise"
    if auth in NO_PASSWORD_AUTH:
        return "open"
    return None


def password_problem(password):
    """Wi-Fi 비밀번호 형식이 틀렸으면 이유, 괜찮으면 None (8~63자, 또는 16진수 64자리 키)."""
    if password is None or password == "":
        return "비밀번호를 입력하세요."
    if len(password) == 64 and re.fullmatch(r"[0-9a-fA-F]{64}", password):
        return None
    if len(password) < 8:
        return "Wi-Fi 비밀번호는 8자 이상입니다."
    if len(password) > 63:
        return "Wi-Fi 비밀번호는 63자 이하입니다."
    if any(ord(c) < 32 or ord(c) > 126 for c in password):
        return "Wi-Fi 비밀번호에는 영문·숫자·기호만 쓸 수 있습니다."
    return None


def psk_profile_xml(ssid, auth, password):
    """비밀번호 Wi-Fi 프로필 XML. 수동 연결(connectionMode=manual): 진단 중에 Windows 가 혼자 이 Wi-Fi 로 옮겨 가지 않게.
    WPA3 는 WPA2 와 섞어 쓰는 공유기(전환 모드)도 붙도록 transitionMode."""
    a, e = PSK_AUTH[auth]
    key_type = "networkKey" if len(password) == 64 else "passPhrase"
    s = escape(ssid)
    trans = ('<transitionMode xmlns="http://www.microsoft.com/networking/WLAN/profile/v4">true</transitionMode>'
             if a == "WPA3SAE" else "")
    return ('<?xml version="1.0"?>\n'
            '<WLANProfile xmlns="http://www.microsoft.com/networking/WLAN/profile/v1">'
            f'<name>{s}</name><SSIDConfig><SSID><name>{s}</name></SSID></SSIDConfig>'
            '<connectionType>ESS</connectionType><connectionMode>manual</connectionMode>'
            f'<MSM><security><authEncryption><authentication>{a}</authentication><encryption>{e}</encryption>'
            f'<useOneX>false</useOneX>{trans}</authEncryption>'
            f'<sharedKey><keyType>{key_type}</keyType><protected>false</protected>'
            f'<keyMaterial>{escape(password)}</keyMaterial></sharedKey></security></MSM>'
            '</WLANProfile>')


# 대역 표시: _5G, -5G, 5GHz, _2.4G, 2G, _5G-1, (5G) 등 (이름 끝)
_BAND_TAIL = re.compile(r"[\s_\-.(]*(2\.4|2|5|6)(\.0)?\s*g(hz)?\)?([\s_\-]*\d)?$", re.I)


# 가운데 대역 표시 (KT 공유기 'KT_GiGA_2G_Wave2' ↔ 'KT_GiGA_5G_Wave2')
_BAND_MID = re.compile(r"[\s_\-](2\.4|2|5|6)g(hz)?(?=[\s_\-])", re.I)


def band_base(ssid):
    """이름에서 대역 표시를 뺀 것 ('012345_5G' → '012345', 'KT_GiGA_5G_Wave2' → 'KT_GiGA_Wave2'). 없으면 그대로."""
    s = (ssid or "").strip()
    base = _BAND_MID.sub("", _BAND_TAIL.sub("", s))
    return base if base else s


def siblings(rows):
    """저장 안 된 비밀번호 Wi-Fi 마다, 이름이 대역 표시만 다르고 비밀번호가 저장된 Wi-Fi 를 찾는다.
    rows: scan.build_candidates 결과. 반환 {저장 안 된 SSID: 저장된 쪽 프로필 이름}.
    같은 공유기로 보이는(router_key 같은) 쪽을 먼저, 없으면 이름만 맞는 쪽. 이름이 완전히 같으면(같은 SSID) 제외."""
    saved = [r for r in rows if r.get("profile") and r.get("ssid")]
    out = {}
    for r in rows:
        if r.get("profile") or r.get("connected") or password_kind(r.get("auth")) != "psk":
            continue
        base = band_base(r["ssid"])
        if not base:
            continue
        rk = router_key(((r.get("best") or {}).get("bssid")))
        same = [s for s in saved if s["ssid"] != r["ssid"] and band_base(s["ssid"]) == base
                and password_kind(s.get("auth")) in ("psk", None)]
        if not same:
            continue
        same.sort(key=lambda s: (router_key((s.get("best") or {}).get("bssid")) != rk, not s.get("connected")))
        out[r["ssid"]] = same[0]["profile"]
    return out


def retarget_profile_xml(xml, ssid):
    """저장된 프로필 XML(내보낸 것, 비밀번호는 암호화된 채)을 다른 SSID 용으로. 이름·SSID 를 바꾸고 수동 연결로.
    Enterprise(useOneX)면 None (로그인 정보는 프로필 밖에 있어서 못 옮김)."""
    if re.search(r"<useOneX>\s*true\s*</useOneX>", xml, re.I) or "<sharedKey>" not in xml:
        return None
    s = escape(ssid)
    out = re.sub(r"<name>.*?</name>", f"<name>{s}</name>", xml, count=1, flags=re.S)
    out = re.sub(r"<SSID>.*?</SSID>", f"<SSID><name>{s}</name></SSID>", out, count=1, flags=re.S)
    if "<connectionMode>" in out:
        out = re.sub(r"<connectionMode>\s*\w+\s*</connectionMode>", "<connectionMode>manual</connectionMode>", out)
    else:
        out = out.replace("</SSIDConfig>", "</SSIDConfig><connectionMode>manual</connectionMode>", 1)
    return out


def short_fail(note):
    """측정에서 못 붙은 이유를 목록 상태 칸에 맞게 짧게 (실험 기능 문구는 '~해요' 체라 화면 문체로)."""
    n = str(note or "")
    if n.startswith("저장된 정보: "):
        n = n[len("저장된 정보: "):]
    m = re.search(r"보안 방식\(([^)]*)\)", n)
    if "지원하지 않" in n:
        return f"외장 어댑터 미지원 ({m.group(1)})" if m else "외장 어댑터 미지원"
    if "Enterprise" in n or "로그인하는 Wi-Fi" in n:
        return "로그인 Wi-Fi · 외장으로 측정 불가"
    if "비밀번호" in n:
        return n
    return "연결 실패" + (f" ({n})" if n and len(n) <= 30 else "")
