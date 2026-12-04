"""Wi-Fi 연결 정보 입력 (실험 기능, 2026-11-23 사용자 요청). 순수 함수만.

1. 비밀번호 입력: 탐색 목록에서 저장 안 된 Wi-Fi(개인용 WPA/WPA2/WPA3)에 비밀번호를 넣으면 Windows Wi-Fi 프로필로 등록한다.
   비밀번호는 Windows 가 암호화해 보관하고 이 프로그램(DB·파일·로그)에는 남기지 않는다.
2. 같은 공유기의 다른 대역 (설정에서 켬, 기본 꺼짐): 이름이 대역 표시만 다른 Wi-Fi('012345' ↔ '012345_5G')에
   저장된 프로필의 **암호화된 비밀번호를 그대로** 옮겨 새 프로필을 만든다 (평문을 보지 않음).
두 경우 모두 처음 만든 프로필은 '확인 전'으로 기억해 두고(added.py), 측정에서 붙으면 확인, 못 붙으면 지운다.

3. 아이디·비밀번호 (학교·회사 Enterprise, 11-23): PEAP(MSCHAPv2) 프로필 + 사용자 정보(WlanSetProfileEapXmlUserData).
   서버 인증서 확인은 켠 채 (끄면 가짜 Wi-Fi 가 아이디·비밀번호를 가로챌 수 있음) → 처음 연결 때 Windows 가 인증서를 물을 수 있다.
   학교 Wi-Fi 는 WPA3-Enterprise 이고 외장 어댑터(MediaTek USB)는 WPA3-Enterprise 를 지원하지 않지만, 학교 AP 가
   WPA2-Enterprise 도 받아 주는 겸용이라 Windows 설정에서 외장으로 한 번 로그인하면 WPA2 로 붙는다 (6GHz 는 WPA3 만이라
   외장은 5GHz 까지. 2026-12-02 실기). 이 입력 기능은 내장·외장 중 프로필이 없는 쪽마다 만들고, WPA3-Enterprise 를
   지원하지 않는 어댑터에는 WPA2-Enterprise 로 만든다 (`enterprise_auth_tries`).
"""
import re
from xml.sax.saxutils import escape

from netdiag.experimental.scan import router_key

# WlanGetAvailableNetworkList 의 기본 인증 방식 (wlanapi.AUTH_ALGOS) → 프로필 XML (authentication, encryption)
PSK_AUTH = {"rsna_psk": ("WPA2PSK", "AES"), "wpa3_sae": ("WPA3SAE", "AES"), "wpa_psk": ("WPAPSK", "TKIP")}
ENTERPRISE_AUTH = {"rsna", "wpa", "wpa3", "wpa3_ent"}
# 기본 인증 방식 → 프로필 (authentication, encryption). wpa3 = 192비트 모드, wpa3_ent = 보통 WPA3-Enterprise (학교)
ENT_AUTH = {"rsna": ("WPA2", "AES"), "wpa": ("WPA", "TKIP"), "wpa3_ent": ("WPA3ENT", "AES"),
            "wpa3": ("WPA3ENT192", "GCMP256")}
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


def login_problem(username, password):
    """아이디·비밀번호 형식 확인 (비어 있지만 않으면 됨. 맞는지는 연결해 봐야 앎)."""
    if not (username or "").strip():
        return "아이디를 입력하세요."
    if not password:
        return "비밀번호를 입력하세요."
    return None


def enterprise_auth_tries(auth):
    """아이디·비밀번호 Wi-Fi 프로필을 만들 때 시도할 인증 방식 순서. WPA3-Enterprise 면 어댑터가 지원하지 않을 때를 대비해
    WPA2-Enterprise 도 (학교 AP 는 둘 다 받는 겸용, 외장 MediaTek USB 는 WPA3 기업용 미지원. 12-02)."""
    if auth in ("wpa3_ent", "wpa3"):
        return [auth, "rsna"]
    return [auth if auth in ENT_AUTH else "rsna"]


def server_trust(xml):
    """저장된 아이디·비밀번호 Wi-Fi 프로필에서 서버 인증서 확인 정보: {"roots": [믿는 루트 인증서 지문], "names": 서버 이름}.
    사용자가 처음 연결 때 받아들인 학교 루트 인증서가 여기 남는다. 없으면 None (12-02)."""
    if not xml or not re.search(r"<useOneX>\s*true\s*</useOneX>", xml, re.I):
        return None
    m = re.search(r"<ServerValidation>(.*?)</ServerValidation>", xml, re.S)
    if not m:
        return None
    roots = [r.strip() for r in re.findall(r"<TrustedRootCA>([^<]*)</TrustedRootCA>", m.group(1)) if r.strip()]
    n = re.search(r"<ServerNames>([^<]*)</ServerNames>", m.group(1))
    if not roots:
        return None
    return {"roots": roots, "names": (n.group(1).strip() if n else "")}


def retarget_enterprise_xml(xml, ssid, auth):
    """저장된 아이디·비밀번호 Wi-Fi 프로필(내보낸 것, 아이디·비밀번호는 안 들어 있음)을 다른 이름·어댑터용으로: 이름·SSID 를
    바꾸고 인증·암호화를 auth 로, 수동 연결로. 인증서 확인 설정은 **그대로** (사용자가 이미 받아들인 학교 루트 인증서와 Windows 가
    기록한 확인 방식. 12-02 학교: 프로그램이 새로 짠 설정은 인증서를 넣어도 뒤에서 연결하면 인증 중에 멈췄음).
    Enterprise 가 아니면 None."""
    if not xml or not re.search(r"<useOneX>\s*true\s*</useOneX>", xml, re.I):
        return None
    a, e = ENT_AUTH.get(auth, ENT_AUTH["rsna"])
    s = escape(ssid)
    out = re.sub(r"<name>.*?</name>", f"<name>{s}</name>", xml, count=1, flags=re.S)
    out = re.sub(r"<SSIDConfig>.*?</SSIDConfig>", f"<SSIDConfig><SSID><name>{s}</name></SSID></SSIDConfig>", out,
                 count=1, flags=re.S)
    if "<connectionMode>" in out:
        out = re.sub(r"<connectionMode>\s*\w+\s*</connectionMode>", "<connectionMode>manual</connectionMode>", out)
    else:
        out = out.replace("</SSIDConfig>", "</SSIDConfig><connectionMode>manual</connectionMode>", 1)
    out = re.sub(r"<autoSwitch>.*?</autoSwitch>", "", out, flags=re.S)
    out = re.sub(r"<authentication>\s*\w+\s*</authentication>", f"<authentication>{a}</authentication>", out, count=1)
    out = re.sub(r"<encryption>\s*\w+\s*</encryption>", f"<encryption>{e}</encryption>", out, count=1)
    out = re.sub(r"<transitionMode[^>]*>.*?</transitionMode>", "", out, flags=re.S)
    return out


def peap_profile_xml(ssid, auth, trust=None):
    """아이디·비밀번호 Wi-Fi(PEAP-MSCHAPv2) 프로필. 아이디·비밀번호는 여기 안 들어가고 따로(eap_user_xml) 넣는다.
    서버 인증서 확인은 켜 둔다. trust(server_trust 결과)가 없으면 믿을 루트 인증서를 비워 둠 → 처음 연결 때 Windows 가
    사용자에게 묻는다. 뒤에서 연결하는 빠른 측정은 그 질문에 답할 수 없어 인증 중에 멈추고 시간 초과 (12-02 학교 실기).
    그래서 같은 Wi-Fi(또는 같은 이름의 다른 대역)의 저장된 프로필에 사용자가 이미 받아들인 루트 인증서가 있으면 그것을 넣는다
    (확인은 그대로 켬, Windows 가 그 인증서로 직접 확인). 수동 연결."""
    a, e = ENT_AUTH.get(auth, ENT_AUTH["rsna"])
    s = escape(ssid)
    names = escape((trust or {}).get("names") or "")
    roots = "".join(f"<TrustedRootCA>{escape(r)}</TrustedRootCA>" for r in (trust or {}).get("roots") or [])
    return ('<?xml version="1.0"?>\n'
            '<WLANProfile xmlns="http://www.microsoft.com/networking/WLAN/profile/v1">'
            f'<name>{s}</name><SSIDConfig><SSID><name>{s}</name></SSID></SSIDConfig>'
            '<connectionType>ESS</connectionType><connectionMode>manual</connectionMode>'
            f'<MSM><security><authEncryption><authentication>{a}</authentication><encryption>{e}</encryption>'
            '<useOneX>true</useOneX></authEncryption>'
            '<OneX xmlns="http://www.microsoft.com/networking/OneX/v1"><authMode>user</authMode><EAPConfig>'
            '<EapHostConfig xmlns="http://www.microsoft.com/provisioning/EapHostConfig"><EapMethod>'
            '<Type xmlns="http://www.microsoft.com/provisioning/EapCommon">25</Type>'
            '<VendorId xmlns="http://www.microsoft.com/provisioning/EapCommon">0</VendorId>'
            '<VendorType xmlns="http://www.microsoft.com/provisioning/EapCommon">0</VendorType>'
            '<AuthorId xmlns="http://www.microsoft.com/provisioning/EapCommon">0</AuthorId></EapMethod>'
            '<Config xmlns="http://www.microsoft.com/provisioning/EapHostConfig">'
            '<Eap xmlns="http://www.microsoft.com/provisioning/BaseEapConnectionPropertiesV1"><Type>25</Type>'
            '<EapType xmlns="http://www.microsoft.com/provisioning/MsPeapConnectionPropertiesV1">'
            '<ServerValidation><DisableUserPromptForServerValidation>false</DisableUserPromptForServerValidation>'
            f'<ServerNames>{names}</ServerNames>{roots}</ServerValidation><FastReconnect>true</FastReconnect>'
            '<InnerEapOptional>false</InnerEapOptional>'
            '<Eap xmlns="http://www.microsoft.com/provisioning/BaseEapConnectionPropertiesV1"><Type>26</Type>'
            '<EapType xmlns="http://www.microsoft.com/provisioning/MsChapV2ConnectionPropertiesV1">'
            '<UseWinLogonCredentials>false</UseWinLogonCredentials></EapType></Eap>'
            '<EnableQuarantineChecks>false</EnableQuarantineChecks><RequireCryptoBinding>false</RequireCryptoBinding>'
            '<PeapExtensions><PerformServerValidation xmlns="http://www.microsoft.com/provisioning/'
            'MsPeapConnectionPropertiesV2">true</PerformServerValidation><AcceptServerName xmlns="http://'
            'www.microsoft.com/provisioning/MsPeapConnectionPropertiesV2">false</AcceptServerName></PeapExtensions>'
            '</EapType></Eap></Config></EapHostConfig></EAPConfig></OneX></security></MSM></WLANProfile>')


def eap_user_xml(username, password):
    """PEAP-MSCHAPv2 사용자 정보 (WlanSetProfileEapXmlUserData 로 넘김, Windows 가 암호화해 보관). 'DOMAIN\\id' 면 도메인을 나눔."""
    user = username.strip()
    domain = ""
    if "\\" in user:
        domain, user = user.split("\\", 1)
    u, p, d = escape(user), escape(password), escape(domain)
    return ('<?xml version="1.0"?>'
            '<EapHostUserCredentials xmlns="http://www.microsoft.com/provisioning/EapHostUserCredentials" '
            'xmlns:eapCommon="http://www.microsoft.com/provisioning/EapCommon" '
            'xmlns:baseEap="http://www.microsoft.com/provisioning/BaseEapMethodUserCredentials">'
            '<EapMethod><eapCommon:Type>25</eapCommon:Type><eapCommon:AuthorId>0</eapCommon:AuthorId></EapMethod>'
            '<Credentials xmlns:eapUser="http://www.microsoft.com/provisioning/EapUserPropertiesV1" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
            'xmlns:baseEap="http://www.microsoft.com/provisioning/BaseEapUserPropertiesV1" '
            'xmlns:MsPeap="http://www.microsoft.com/provisioning/MsPeapUserPropertiesV1" '
            'xmlns:MsChapV2="http://www.microsoft.com/provisioning/MsChapV2UserPropertiesV1">'
            '<baseEap:Eap><baseEap:Type>25</baseEap:Type><MsPeap:EapType>'
            f'<MsPeap:RoutingIdentity>{u}</MsPeap:RoutingIdentity>'
            '<baseEap:Eap><baseEap:Type>26</baseEap:Type><MsChapV2:EapType>'
            f'<MsChapV2:Username>{u}</MsChapV2:Username><MsChapV2:Password>{p}</MsChapV2:Password>'
            f'<MsChapV2:LogonDomain>{d}</MsChapV2:LogonDomain>'
            '</MsChapV2:EapType></baseEap:Eap></MsPeap:EapType></baseEap:Eap></Credentials>'
            '</EapHostUserCredentials>')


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


def login_siblings(rows, chosen):
    """아이디·비밀번호 Wi-Fi 중 고른 것(chosen: SSID 들)과 이름이 대역 표시만 다른 것 ('Smart-CAU_2.4G' → 'Smart-CAU',
    'Smart-CAU_5G'). 같은 학교·회사의 다른 대역이라 같은 아이디·비밀번호일 가능성이 높다 (12-02 사용자 요청).
    이름이 아예 다른 것(eduroam 등)은 계정 형식이 달라 넣지 않는다. 반환 [(SSID, 인증 방식)] (스캔 순서)."""
    names = {s for s in chosen if s}
    bases = {band_base(s) for s in names}
    out, seen = [], set()
    for r in rows or []:
        s = r.get("ssid")
        if not s or s in names or s in seen or password_kind(r.get("auth")) != "enterprise":
            continue
        if band_base(s) in bases:
            seen.add(s)
            out.append((s, r.get("auth") or ""))
    return out


def has_shared_key(xml):
    """비밀번호 하나로 붙는(개인용) 프로필인지 (Enterprise·열린 Wi-Fi 는 False)."""
    return bool(xml) and "<sharedKey>" in xml and not re.search(r"<useOneX>\s*true\s*</useOneX>", xml, re.I)


def retarget_profile_xml(xml, ssid, auth=None):
    """저장된 프로필 XML(내보낸 것, 비밀번호는 암호화된 채)을 다른 SSID 용으로. 이름·SSID 를 바꾸고 수동 연결로.
    auth(대상 Wi-Fi 의 인증 방식, 'wpa3_sae' 등)를 주면 인증·암호화 방식도 대상에 맞춤 (다른 Wi-Fi 의 비밀번호를 쓸 때).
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
    if auth in PSK_AUTH:
        a, e = PSK_AUTH[auth]
        out = re.sub(r"<authentication>\s*\w+\s*</authentication>", f"<authentication>{a}</authentication>", out)
        out = re.sub(r"<encryption>\s*\w+\s*</encryption>", f"<encryption>{e}</encryption>", out)
        out = re.sub(r"<transitionMode[^>]*>.*?</transitionMode>", "", out, flags=re.S)
        if a == "WPA3SAE":
            out = out.replace("</authEncryption>", '<transitionMode xmlns="http://www.microsoft.com/networking/WLAN/'
                                                   'profile/v4">true</transitionMode></authEncryption>', 1)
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
        return "로그인 Wi-Fi · 외장으로 한 번 로그인 필요"
    if "비밀번호" in n:
        return n
    return "연결 실패" + (f" ({n})" if n and len(n) <= 30 else "")
