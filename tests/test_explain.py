"""기본 문구(fallback): '복합·불확실'은 실제로 나빠진 지표를 넣어 만든다."""
from netdiag.analysis.analyzer import WindowResult
from netdiag.analysis.rules import UNCERTAIN, diagnose
from netdiag.analysis.status import evaluate
from netdiag.config import load_config
from netdiag.explain.fallback import FALLBACK, fallback_text
from netdiag.explain.llm import Explainer, build_payload

CFG = load_config()
BASE = {
    "gw_rtt_p90": {"median": 12, "p90": 15}, "gw_loss_pct": {"median": 0, "p90": 0},
    "gw_jitter": {"median": 5.6, "p90": 6.9}, "ext_rtt_p90": {"median": 47, "p90": 50},
    "ext_loss_pct": {"median": 0, "p90": 1.7}, "rssi_med": {"median": -34, "p90": -34},
    "dns_med": {"median": 9.6, "p90": 11.8}, "tcp_med": {"median": 46, "p90": 50},
}
STATS = {"gw_rtt_p90": 12, "gw_loss_pct": 0, "gw_jitter": 5, "ext_rtt_p90": 48, "ext_loss_pct": 0,
         "rssi_med": -39, "dns_med": 9, "dns_fail_pct": 0, "tcp_med": 47, "bg_mbps": 0.1, "connected": True}


def _result(**over):
    stats = {**STATS, **over}
    status = evaluate(stats, BASE, CFG)
    raw = diagnose(stats, status, CFG)
    return WindowResult(0, stats, status, raw, raw.label, raw.confidence, True, None, raw.reasons(status))


def _fallback(res):
    return Explainer({"llm": {"provider": "none"}}).explain(build_payload(res))


def test_uncertain_single_metric_names_it():
    res = _result(tcp_med=200, bg_mbps=0.5)              # TCP 만 나쁨 (v4 에서는 트래픽이 많으면 '내 트래픽 포화')
    assert res.raw.label == UNCERTAIN
    r = _fallback(res)
    assert r["fallback"] and not r["ok"]
    assert "TCP 연결 (평소 46ms → 지금 200ms)만 평소와 다릅니다" in r["text"]
    assert "여러" not in r["text"] and "배경 트래픽" not in r["text"]


def test_uncertain_multiple_metrics_lists_them():
    ev = [{"항목": "TCP 연결", "평소": 46, "현재": 200, "단위": "ms"},
          {"항목": "DNS 실패율", "평소": 0, "현재": 40, "단위": "%"}]
    text = fallback_text(UNCERTAIN, ev)
    assert text.startswith("여러 항목이 함께 나빠졌습니다:")
    assert "TCP 연결 (평소 46ms → 지금 200ms)" in text and "DNS 실패율 (평소 0.0% → 지금 40%)" in text


def test_uncertain_with_weak_signal_keeps_signal_out_of_evidence():
    res = _result(tcp_med=200, rssi_med=-70)             # 신호는 맥락 지표: 근거에서 빠지고 detail 로
    assert res.raw.label == UNCERTAIN and res.raw.evidence == ["tcp_med"]
    assert res.raw.detail.get("weak_signal") is True


def test_other_labels_and_missing_evidence_keep_fixed_text():
    assert fallback_text("DNS 문제", [{"항목": "DNS 응답", "평소": 9, "현재": 300, "단위": "ms"}]) == FALLBACK["DNS 문제"]
    assert fallback_text(UNCERTAIN) == FALLBACK[UNCERTAIN]
    assert fallback_text(UNCERTAIN, []) == FALLBACK[UNCERTAIN]


def test_payload_has_evidence_with_units():
    p = build_payload(_result(tcp_med=200))
    assert p["근거 지표"] == [{"항목": "TCP 연결", "평소": 46, "현재": 200, "단위": "ms", "상태": "매우 나쁨"}]


# ---------------------------------------------------------------- 정상 + 신호 약함 경고
def test_weak_signal_warning_text():
    t = fallback_text("정상", None, {"weak_signal": True, "rx_rate": 324, "rx_rate_base": 1201})
    assert t.startswith("신호가 평소보다 약합니다 (수신 링크 속도 평소 1201Mbps → 지금 324Mbps)")
    assert "응답 속도에는 영향이 없으나" in t and "대용량 파일" in t
    assert "링크" not in fallback_text("정상", None, {"weak_signal": True, "rx_rate": None})
    assert fallback_text("정상", None, {"busy": True}) == FALLBACK["정상"]


def test_engine_notifies_once_when_normal_with_weak_signal():
    """정상인데 신호만 약함이 3번 연속이면 알림(설명) 한 번. events 표에는 안 남김."""
    import queue

    from netdiag.engine import Engine
    from netdiag.models import NetworkInfo
    from netdiag.storage.db import Storage

    st = Storage(":memory:")
    cfg = {**CFG, "llm": {**CFG["llm"], "provider": "none"}}
    eng = Engine(st, cfg, probe_factory=None)
    weak = _result(rssi_med=-70)
    weak.raw.detail.update(rx_rate=324, rx_rate_base=1201)
    weak.changed = False
    normal = _result()
    normal.changed = False
    seq = iter([weak, weak, weak, weak, normal, weak])

    class StubAnalyzer:
        def step(self, window, now):
            return next(seq)

    class StubBuilder:
        def snapshot(self, now):
            return None

    sid = st.create_session("diagnosis", cfg)
    ctx = {"session_id": sid, "analyzer": StubAnalyzer(), "net": NetworkInfo(band="5 GHz"), "slot": "오후"}
    for k in range(6):
        eng._step(ctx, StubBuilder(), 1_700_000_000 + 5 * k)
    texts = []
    while True:
        try:
            ev = eng.events.get(timeout=1)
        except queue.Empty:
            break
        if ev.type == "explanation":
            texts.append(ev.data)
    assert len(texts) == 1 and texts[0]["event_id"] is None
    assert "1201Mbps → 지금 324Mbps" in texts[0]["text"]
    assert st.list_events(sid) == []


# ---------------------------------------------------------------- 회선(통신사) 문제: 다른 기기 먼저
def test_isp_text_checks_other_devices_first():
    from netdiag.explain.llm import PROMPT_VERSION, SYSTEM_PROMPT
    t = fallback_text("회선(통신사) 문제")
    assert "같은 Wi-Fi 를 쓰는 다른 기기(TV, 휴대폰, 다른 컴퓨터)" in t
    assert t.index("다른 기기") < t.index("통신사 회선 문제일 수 있으므로")
    assert "해당 기기가 없는데도 계속되면" in t
    assert "회선(통신사) 문제" in SYSTEM_PROMPT and "다른 기기" in SYSTEM_PROMPT and PROMPT_VERSION == "v1.4"
    assert "이 노트북 자신이 주고받는 양" in SYSTEM_PROMPT and "내 트래픽 포화" in SYSTEM_PROMPT
    res = _result(ext_rtt_p90=200)                       # 공유기 정상 + 외부 나쁨
    assert res.raw.label == "회선(통신사) 문제" and _fallback(res)["text"] == t


# ---------------- LLM 호출 (네트워크 없이 urlopen 을 바꿔서) ----------------
import io  # noqa: E402
import json  # noqa: E402
import urllib.error  # noqa: E402

import netdiag.explain.llm as L  # noqa: E402

LLM_CFG = {"llm": {"provider": "anthropic", "model": "claude-haiku-5-5", "api_key_env": "ND_TEST_KEY"}}


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _explainer(monkeypatch, handler):
    monkeypatch.setenv("ND_TEST_KEY", "test-key")
    monkeypatch.setenv(L.ENABLE_ENV, "1")                              # LLM 은 따로 켜야 부름
    sent = {}

    def fake(req, timeout):
        sent["body"] = json.loads(req.data.decode("utf-8"))
        return handler()
    monkeypatch.setattr(L.urllib.request, "urlopen", fake)
    return Explainer(LLM_CFG), sent


def test_llm_request_has_no_temperature_and_skips_thinking_blocks(monkeypatch):
    body = {"stop_reason": "end_turn", "content": [{"type": "thinking", "thinking": ""},
                                                   {"type": "text", "text": "공유기 쪽이 느려요."}]}
    ex, sent = _explainer(monkeypatch, lambda: _Resp(json.dumps(body).encode()))
    r = ex.explain(build_payload(_result(gw_rtt_p90=80)))
    assert r["ok"] and r["text"] == "공유기 쪽이 느려요." and r["error"] is None
    assert "temperature" not in sent["body"] and sent["body"]["output_config"] == {"effort": "low"}


def test_llm_http_error_reason_recorded(monkeypatch):
    def fail():
        err = json.dumps({"type": "error", "error": {"type": "invalid_request_error",
                                                     "message": "temperature is not supported"}}).encode()
        raise urllib.error.HTTPError("u", 400, "Bad Request", {}, io.BytesIO(err))
    ex, _ = _explainer(monkeypatch, fail)
    r = ex.explain(build_payload(_result(gw_rtt_p90=80)))
    assert r["fallback"] and r["error"] == "HTTP 400 invalid_request_error: temperature is not supported"
    assert "test-key" not in r["error"]


def test_llm_truncated_timeout_and_missing_key(monkeypatch):
    trunc = {"stop_reason": "max_tokens", "content": [{"type": "text", "text": "공유기"}]}
    ex, _ = _explainer(monkeypatch, lambda: _Resp(json.dumps(trunc).encode()))
    assert ex.explain(build_payload(_result()))["error"] == "응답이 max_tokens 에서 잘림"

    def slow():
        raise TimeoutError()
    ex, _ = _explainer(monkeypatch, slow)
    assert ex.explain(build_payload(_result()))["error"].startswith("시간 초과")
    monkeypatch.delenv("ND_TEST_KEY")
    r = Explainer(LLM_CFG).explain(build_payload(_result()))
    assert r["fallback"] and r["error"] == "API 키 없음 (환경변수 ND_TEST_KEY)"


def test_event_llm_error_saved():
    from netdiag.storage.db import Storage
    st = Storage(":memory:")
    sid = st.create_session("diagnosis", CFG)
    eid = st.insert_event(sid, 0, "verdict_change")
    st.update_event_llm(eid, None, "v1.3", {}, "기본 문구", 5, False, True, error="HTTP 400 x")
    assert st.list_events(sid)[0]["llm_error"] == "HTTP 400 x"


def test_llm_off_by_default_even_with_key(monkeypatch):
    """설계 결정 1: API 키가 있어도 NETDIAG_USE_LLM=1 이 아니면 부르지 않고 기본 문구."""
    monkeypatch.setenv("ND_TEST_KEY", "test-key")
    monkeypatch.delenv(L.ENABLE_ENV, raising=False)
    called = []
    monkeypatch.setattr(L.urllib.request, "urlopen", lambda *a, **k: called.append(1))
    out = Explainer(LLM_CFG).explain({"판정": "회선(통신사) 문제", "근거 지표": [], "상세": {}})
    assert called == [] and out["fallback"] and not out["ok"] and "NETDIAG_USE_LLM" in out["error"]
    assert out["text"] == fallback_text("회선(통신사) 문제", [], {})


def test_fallback_texts_are_short():
    """안내 문구는 2~3문장 (11-20: 길어서 줄임), 11-21 부터 '~합니다' 체. 복합·불확실의 지표 목록 문구도."""
    import re
    for label, text in FALLBACK.items():
        n = len([x for x in re.split(r"(?<=다)\.\s*", text) if x.strip()])
        assert 2 <= n <= 3, (label, n)
    assert len(fallback_text(UNCERTAIN, [{"항목": "TCP 연결", "평소": 46, "현재": 200, "단위": "ms"}]).split(". ")) == 2


def test_isp_name_fills_contact_line():
    """통신사를 알면 회선 문제 안내의 문의처를 이름으로 (PR #2). 문구를 바꿔도 치환이 계속 맞는지 확인."""
    t = fallback_text("회선(통신사) 문제", isp="SK브로드밴드")
    assert "SK브로드밴드 회선 문제일 수 있으므로 SK브로드밴드 고객센터에 문의하세요" in t
    assert fallback_text("회선(통신사) 문제") == FALLBACK["회선(통신사) 문제"]


def test_polish_frozen_module_messages():
    """동결 모듈(baseline/, probes/, reproduction) 문구를 화면·콘솔 문체로 (11-22). 모르는 문구는 그대로."""
    from netdiag.messages import polish
    assert polish("기준을 저장했어요.") == "기준점을 저장했습니다."
    assert polish("유효한 윈도우가 부족해요 (12개). 측정 중 인터넷 사용을 줄이고 다시 측정해 주세요.") == \
        "유효한 측정 구간이 부족합니다 (12개). 측정 중 인터넷 사용을 줄이고 다시 측정하세요."
    assert polish("외부 ping 8.8.8.8 이 처음 15개 연속 실패했지만 TCP 연결은 돼서 외부 ping 대상을 1.1.1.1 로 바꿨어요.") == \
        "외부 ping 8.8.8.8 이 처음 15개 연속 실패했지만 TCP 연결은 되어 외부 ping 대상을 1.1.1.1 (으)로 변경했습니다."
    assert polish("신호 측정값이 없어요.") == "신호 측정값이 없습니다."
    assert polish("그대로인 문장") == "그대로인 문장" and polish(None) is None


def test_congestion_text_names_both_causes_and_5ghz_only_on_24ghz():
    """혼잡 안내 (12-03): 무선 간섭·공유기 과부하를 구분할 수 없으니 둘 다, 5GHz 전환은 2.4GHz 를 쓸 때만."""
    from netdiag.analysis.rules import CONGESTION
    for band in ("2.4 GHz", "2.4GHz", "5 GHz", "6 GHz", None):
        t = fallback_text(CONGESTION, band=band)
        assert "간섭" in t and "연결된 기기" in t and t.count(".") - t.count("2.4") == 3
        assert ("5GHz 로 전환" in t) == bool(band and band.startswith("2.4"))
    res = _result(gw_rtt_p90=120)
    assert res.raw.label == CONGESTION
    ex = Explainer({"llm": {"provider": "none"}})                        # 세션의 대역이 실제 안내까지 전달되는지
    assert "5GHz 로 전환" in ex.explain(build_payload(res, band="2.4 GHz"))["text"]
    assert "가까운 곳" in ex.explain(build_payload(res, band="5 GHz"))["text"]
