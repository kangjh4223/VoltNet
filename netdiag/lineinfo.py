"""인터넷 회선 정보: 공인 IP 와 통신사 이름 (표시용, 판정에는 안 씀).

- 공인 IP: Cloudflare `https://speed.cloudflare.com/cdn-cgi/trace` 의 `ip=` 줄 (요청 한 번, 몇백 바이트).
  `src_ip` 를 주면 그 주소로 묶어서 물어본다 (어댑터가 여럿일 때 그 어댑터의 회선).
- 통신사: 공식 IP 등록 정보 RDAP (`https://rdap.org/ip/<IP>` → 한국 IP 는 KRNIC). 키 없이 쓰는 표준 조회.
  2026-11-21 집: name 'broadNnet-KR', remarks 'SK Broadband Co Ltd' → 'SK브로드밴드'.

쓰는 곳: 화면 네트워크 줄('인터넷 회선 SK브로드밴드'), '회선(통신사) 문제' 안내의 통신사 이름. 실험 브랜치의 갈아타기는
후보끼리 공인 IP 가 같으면 같은 회선으로 본다 (`same_line`).

개인정보: 공인 IP 는 메모리에만 두고 DB·보고서·LLM 요청에는 통신사 이름만 넣는다. 판정 규칙(analysis/)·측정(probes/)은
건드리지 않는다 (동결 규칙). 실패해도 예외 없이 빈 dict.
"""
import http.client
import json
import ssl
import urllib.request

TRACE_HOST, TRACE_PATH = "speed.cloudflare.com", "/cdn-cgi/trace"
RDAP_URL = "https://rdap.org/ip/{ip}"
UA = "netdiag (capstone network diagnosis)"

# 등록 정보의 이름·설명에 들어 있는 말 → 화면 이름 (위에서부터 처음 맞는 것. 'SK Telecom' 이 'SK' 보다 먼저)
ISP_NAMES = [
    (("sk broadband", "skbroadband", "broadnnet", "hanaro"), "SK브로드밴드"),
    (("sk telecom", "sktelecom", "skt"), "SK텔레콤"),
    (("korea telecom", "kornet", "kt corp", "ktcorp"), "KT"),
    (("lg dacom", "lgdacom", "lg uplus", "lguplus", "lg u+", "lgtelecom", "lg telecom", "boranet"), "LG유플러스"),
    (("lg hellovision", "hellovision", "cj hello"), "LG헬로비전"),
    (("skylife", "hcn", "kctv"), "케이블·위성 통신사"),
]


def parse_trace(text):
    """Cloudflare trace 본문 → {ip, colo, loc} (순수 함수). 없는 값은 빠짐."""
    kv = {}
    for line in (text or "").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            kv[k.strip()] = v.strip()
    return {k: kv[k] for k in ("ip", "colo", "loc") if kv.get(k)}


def rdap_names(doc):
    """RDAP 응답 → 통신사를 알아볼 만한 글자들 [name, remarks 설명, 등록 기관 이름] (순수 함수)."""
    out = []
    if not isinstance(doc, dict):
        return out
    if doc.get("name"):
        out.append(str(doc["name"]))
    for r in doc.get("remarks") or []:
        for d in r.get("description") or []:
            out.append(str(d))
    for e in doc.get("entities") or []:
        if "registrant" in (e.get("roles") or []):
            for item in (e.get("vcardArray") or [None, []])[1]:
                if item and item[0] == "fn":
                    out.append(str(item[3]))
    return out


def isp_label(names):
    """등록 정보 글자들 → 화면 이름 (순수 함수). 모르는 통신사면 remarks 등 첫 글자 그대로, 없으면 None."""
    text = " ".join(names or []).lower()
    for keys, label in ISP_NAMES:
        if any(k in text for k in keys):
            return label
    for n in names or []:
        if n and not n.isupper() and " " in n:          # 'SK Broadband Co Ltd' 같은 설명을 우선
            return n.strip()
    return (names or [None])[0]


def public_ip(src_ip=None, timeout=3.0):
    """공인 IP (+ Cloudflare 데이터센터·나라). src_ip 로 출발 주소를 묶을 수 있다. 실패면 {}."""
    try:
        c = http.client.HTTPSConnection(TRACE_HOST, 443, timeout=timeout,
                                        source_address=(src_ip, 0) if src_ip else None,
                                        context=ssl.create_default_context())
        c.request("GET", TRACE_PATH, headers={"User-Agent": UA})
        r = c.getresponse()
        body = r.read(4096).decode("utf-8", "replace") if r.status == 200 else ""
        c.close()
        return parse_trace(body)
    except Exception:
        return {}


def isp_of(ip, timeout=5.0):
    """공인 IP → (화면 이름, 등록 정보 글자들). 실패면 (None, [])."""
    if not ip:
        return None, []
    try:
        req = urllib.request.Request(RDAP_URL.format(ip=ip),
                                     headers={"Accept": "application/rdap+json", "User-Agent": UA})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            doc = json.loads(r.read(200_000).decode("utf-8", "replace"))
    except Exception:
        return None, []
    names = rdap_names(doc)
    return isp_label(names), names


def line_info(src_ip=None, timeout=3.0):
    """{public_ip, isp, colo, loc} 또는 {} (조회 실패). 화면·안내에는 isp 만 쓴다."""
    t = public_ip(src_ip, timeout)
    if not t.get("ip"):
        return {}
    isp, _ = isp_of(t["ip"], timeout + 2)
    return {"public_ip": t["ip"], "isp": isp, "colo": t.get("colo"), "loc": t.get("loc")}


def same_line(a, b):
    """두 line_info 가 같은 회선인지: 공인 IP 가 같으면 True, 둘 다 알고 다르면 False, 모르면 None (순수 함수)."""
    ia, ib = (a or {}).get("public_ip"), (b or {}).get("public_ip")
    if not ia or not ib:
        return None
    return ia == ib
