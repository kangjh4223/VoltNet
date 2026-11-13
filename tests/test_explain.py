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
    res = _result(tcp_med=200, bg_mbps=17)               # TCP 만 나쁨, 트래픽은 근거에서 빠짐
    assert res.raw.label == UNCERTAIN
    r = _fallback(res)
    assert r["fallback"] and not r["ok"]
    assert "TCP 연결 (평소 46ms → 지금 200ms)만 평소와 달라졌어요" in r["text"]
    assert "여러" not in r["text"] and "배경 트래픽" not in r["text"]


def test_uncertain_multiple_metrics_lists_them():
    res = _result(tcp_med=200, rssi_med=-70)             # 신호 나쁨 + TCP 나쁨: 정해진 규칙에 안 맞는 조합
    assert res.raw.label == UNCERTAIN
    text = _fallback(res)["text"]
    assert text.startswith("여러 항목이 함께 나빠졌어요:")
    assert "신호 세기 (평소 -34dBm → 지금 -70dBm)" in text and "TCP 연결 (평소 46ms → 지금 200ms)" in text


def test_other_labels_and_missing_evidence_keep_fixed_text():
    assert fallback_text("DNS 문제", [{"항목": "DNS 응답", "평소": 9, "현재": 300, "단위": "ms"}]) == FALLBACK["DNS 문제"]
    assert fallback_text(UNCERTAIN) == FALLBACK[UNCERTAIN]
    assert fallback_text(UNCERTAIN, []) == FALLBACK[UNCERTAIN]


def test_payload_has_evidence_with_units():
    p = build_payload(_result(tcp_med=200))
    assert p["근거 지표"] == [{"항목": "TCP 연결", "평소": 46, "현재": 200, "단위": "ms", "상태": "매우 나쁨"}]
