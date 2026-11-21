"""회선 정보 (공인 IP·통신사, 표시용). 실제 네트워크 요청 X — 조회 함수는 가짜로 넣는다."""
import queue
import time

from netdiag import lineinfo
from netdiag.config import load_config
from netdiag.engine import Engine
from netdiag.explain.fallback import FALLBACK, fallback_text
from netdiag.models import NetworkInfo
from netdiag.probes.sim import SimProbeSet
from netdiag.storage.db import Storage
from netdiag.ui import text as T

CFG = {**load_config(), "llm": {"provider": "none"}}

# 2026-11-21 집 실제 응답 모양 (KRNIC RDAP). IP 는 문서용 주소로 바꿈
RDAP_SKB = {"name": "broadNnet-KR", "handle": "203.0.113.0 - 203.0.113.255", "country": "KR",
            "remarks": [{"description": ["SK Broadband Co Ltd"]}],
            "entities": [{"roles": ["abuse"], "vcardArray": ["vcard", [["fn", {}, "text", "IRT-KRNIC-KR"]]]}]}


def test_parse_trace():
    t = "fl=1\nh=speed.cloudflare.com\nip=203.0.113.7\nts=1\ncolo=ICN\nloc=KR\nwarp=off\n"
    assert lineinfo.parse_trace(t) == {"ip": "203.0.113.7", "colo": "ICN", "loc": "KR"}
    assert lineinfo.parse_trace("") == {}


def test_isp_label_from_rdap():
    assert lineinfo.rdap_names(RDAP_SKB) == ["broadNnet-KR", "SK Broadband Co Ltd"]
    assert lineinfo.isp_label(lineinfo.rdap_names(RDAP_SKB)) == "SK브로드밴드"
    assert lineinfo.isp_label(["KORNET", "Korea Telecom"]) == "KT"
    assert lineinfo.isp_label(["LGDACOM-KR", "LG DACOM Corporation"]) == "LG유플러스"
    assert lineinfo.isp_label(["SKTELECOM-NET-KR"]) == "SK텔레콤"
    assert lineinfo.isp_label(["EXAMPLE-NET", "Example Cable Co"]) == "Example Cable Co"   # 모르면 설명 그대로
    assert lineinfo.isp_label([]) is None


def test_same_line():
    assert lineinfo.same_line({"public_ip": "203.0.113.7"}, {"public_ip": "203.0.113.7"}) is True
    assert lineinfo.same_line({"public_ip": "203.0.113.7"}, {"public_ip": "198.51.100.2"}) is False
    assert lineinfo.same_line({}, {"public_ip": "203.0.113.7"}) is None


def test_engine_line_info_caches_and_is_off_without_lookup():
    calls = []

    def lookup():
        calls.append(1)
        return {"public_ip": "203.0.113.7", "isp": "SK브로드밴드"}

    net = NetworkInfo(ssid="home", gateway="192.168.0.1")
    eng = Engine(Storage(":memory:"), CFG, lambda: SimProbeSet("normal", seed=1), line_lookup=lookup)
    assert eng.line_info(net)["isp"] == "SK브로드밴드" and eng.line_info(net)["isp"] == "SK브로드밴드"
    assert len(calls) == 1                                   # 같은 Wi-Fi·공유기면 다시 안 물어봄
    eng.line_info(NetworkInfo(ssid="cafe", gateway="10.0.0.1"))
    assert len(calls) == 2
    assert Engine(Storage(":memory:"), CFG, lambda: SimProbeSet("normal", seed=1)).line_info(net) is None
    bad = Engine(Storage(":memory:"), CFG, lambda: SimProbeSet("normal", seed=1), line_lookup=lambda: 1 / 0)
    assert bad.line_info(net) is None                        # 조회 실패도 예외 없이


def _until(eng, type_, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        try:
            ev = eng.events.get(timeout=0.2)
        except queue.Empty:
            continue
        if ev.type == type_:
            return ev
    raise AssertionError(type_)


def test_network_info_event_carries_line_and_diagnosis_gets_it():
    eng = Engine(Storage(":memory:"), CFG, lambda: SimProbeSet("normal", seed=1),
                 line_lookup=lambda: {"public_ip": "203.0.113.7", "isp": "KT"})
    eng.request_network_info()
    assert _until(eng, "network_info").data["line"] is None      # Wi-Fi 정보 먼저
    assert _until(eng, "network_info").data["line"]["isp"] == "KT"   # 통신사는 조회 끝나고
    eng.start_diagnosis()
    try:
        end = time.time() + 3
        while time.time() < end and not (eng.session_info() or {}).get("line"):
            time.sleep(0.05)
        assert eng.session_info()["line"]["isp"] == "KT"
    finally:
        eng.stop()
        eng.wait(5)


def test_isp_name_in_line_problem_text_only():
    base = FALLBACK["회선(통신사) 문제"]
    assert fallback_text("회선(통신사) 문제") == base
    t = fallback_text("회선(통신사) 문제", isp="SK브로드밴드")
    assert "SK브로드밴드 고객센터에 문의" in t and "다른 기기" in t
    assert fallback_text("DNS 문제", isp="KT") == FALLBACK["DNS 문제"]


def test_payload_has_isp_name_but_no_ip():
    from netdiag.explain.llm import Explainer, build_payload
    from netdiag.analysis.rules import Verdict

    class R:  # build_payload 가 읽는 것만
        status, reasons = {}, []
        raw = Verdict(label="회선(통신사) 문제", confidence="낮음", evidence=[], detail={})

    p = build_payload(R(), isp="SK브로드밴드")
    assert p["상황"]["인터넷 회선"] == "SK브로드밴드" and "203." not in str(p)
    r = Explainer(CFG).explain(p)                             # LLM 꺼짐 → 기본 문구에 통신사 이름
    assert "SK브로드밴드 고객센터" in r["text"]


def test_network_line_shows_isp():
    info = NetworkInfo(ssid="home", band="5 GHz", channel=149)
    assert T.network_line(info, {"signal_pct": 90}, {"isp": "SK브로드밴드"}).endswith("· SK브로드밴드")
    assert "브로드밴드" not in T.network_line(info, {"signal_pct": 90})


def test_network_info_is_not_held_up_by_slow_line_lookup():
    """인터넷이 끊긴 곳에서는 조회가 시간 초과까지 걸린다 → Wi-Fi 정보는 먼저, 통신사는 끝나면 한 번 더."""
    def slow():
        time.sleep(1.0)
        return {"public_ip": "203.0.113.7", "isp": "KT"}

    eng = Engine(Storage(":memory:"), CFG, lambda: SimProbeSet("normal", seed=1), line_lookup=slow)
    t0 = time.time()
    eng.request_network_info()
    first = _until(eng, "network_info")
    assert time.time() - t0 < 0.9 and first.data["line"] is None and first.data["info"] is not None
    second = _until(eng, "network_info")
    assert second.data["line"]["isp"] == "KT"
    eng.request_network_info()                                # 캐시가 있으면 한 번에
    assert _until(eng, "network_info").data["line"]["isp"] == "KT"


def test_failed_lookup_is_remembered_briefly():
    calls = []

    def fail():
        calls.append(1)
        return {}

    net = NetworkInfo(ssid="offline", gateway="192.168.0.1")
    eng = Engine(Storage(":memory:"), CFG, lambda: SimProbeSet("normal", seed=1), line_lookup=fail)
    assert eng.line_info(net) is None and eng.line_info(net) is None and len(calls) == 1
    assert eng.line_info(net, cached_only=True) is None
    k = ("offline", "192.168.0.1")
    eng._line_cache[k] = (time.time() - Engine.LINE_FAIL_TTL_SEC - 1, None)   # 1분 지나면 다시 물어봄
    eng.line_info(net)
    assert len(calls) == 2
