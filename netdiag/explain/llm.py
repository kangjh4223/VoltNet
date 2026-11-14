"""LLM 설명 생성.

원칙
  - 판정은 규칙이 이미 끝냈다. LLM 은 '왜 그런지, 무엇을 하면 되는지'만 설명한다.
  - 원본 데이터가 아니라 요약된 비교표만 보낸다. SSID, BSSID, IP 는 보내지 않는다.
  - 실패하면 기본 문구(fallback)를 쓴다. LLM 이 없어도 프로그램은 동작해야 한다.
"""
import json
import os
import time
import urllib.request

from netdiag.analysis.rules import METRIC_KO, METRIC_UNIT
from netdiag.analysis.status import LEVEL_KO
from netdiag.explain.fallback import fallback_text

PROMPT_VERSION = "v1.3"     # v1.1: payload 에 "근거 지표" 추가 / v1.2: 정상 + 신호 약함(상세 weak_signal, 링크 속도) 안내
                            # v1.3: 회선(통신사) 문제일 때 다른 기기 가능성 먼저

SYSTEM_PROMPT = (
    "너는 네트워크 지식이 없는 일반 사용자에게 네트워크 상태를 설명하는 도우미야. "
    "입력의 '판정'은 규칙 기반 프로그램이 이미 내린 결론이니 절대 바꾸지 마. "
    "비교표를 근거로 ① 지금 무슨 일이 일어나고 있는지 ② 왜 그렇게 판단했는지 ③ 사용자가 지금 해 볼 수 있는 조치 2~3개를 "
    "쉬운 한국어로 5문장 이내로 설명해. 비교표에 없는 수치는 지어내지 마. 확신도가 낮으면 '~일 가능성이 있어요'처럼 말해. "
    "판정이 '정상'이고 상세에 weak_signal 이 있으면, 지금은 응답 속도에 문제가 없지만 신호가 평소보다 약하다는 것과 "
    "상세의 수신 링크 속도(rx_rate_base -> rx_rate, Mbps)를 알려 주고 큰 파일 전송은 느릴 수 있다고 말해. "
    "판정이 '회선(통신사) 문제'이면 바로 통신사 탓을 하지 마. 이 프로그램은 노트북에서 재기 때문에 같은 Wi-Fi 의 다른 기기가 "
    "인터넷 회선을 채운 경우와 통신사 문제를 구분하지 못해. 그래서 먼저 같은 Wi-Fi 를 쓰는 다른 기기(TV, 휴대폰, 다른 컴퓨터)가 "
    "큰 파일을 주고받거나 영상을 보고 있는지 확인해 보라고 안내하고, 그런 기기가 없는데도 계속되면 통신사 회선 문제일 수 있다고 말해."
)


def build_payload(result, symptom=None, band=None, time_desc=None):
    """WindowResult -> LLM 에 보낼 요약 (개인정보 없음)."""
    table = []
    for m, s in result.status.items():
        if s.get("value") is None:
            continue
        table.append({
            "항목": METRIC_KO.get(m, m),
            "평소": _r(s.get("base_median")),
            "평소_p90": _r(s.get("base_p90")),
            "현재": _r(s.get("value")),
            "상태": LEVEL_KO.get(s.get("level"), s.get("level")),
        })
    return {
        "상황": {k: v for k, v in {"대역": band, "시간대": time_desc, "증상": symptom}.items() if v},
        "비교표": table,
        "판정": result.raw.label,
        "확신도": result.raw.confidence,
        "판정 근거": result.reasons,
        "근거 지표": [{
            "항목": METRIC_KO.get(m, m),
            "평소": _r(result.status.get(m, {}).get("base_median")),
            "현재": _r(result.status.get(m, {}).get("value")),
            "단위": METRIC_UNIT.get(m, ""),
            "상태": LEVEL_KO.get(result.status.get(m, {}).get("level")),
        } for m in result.raw.evidence],
        "상세": result.raw.detail,
    }


def _r(v):
    return None if v is None else round(v, 1)


class Explainer:
    def __init__(self, cfg):
        c = cfg.get("llm", {})
        self.provider = c.get("provider", "none")
        self.model = c.get("model")
        self.timeout = c.get("timeout_sec", 10)
        self.api_key = os.environ.get(c.get("api_key_env", "ANTHROPIC_API_KEY"))

    def explain(self, payload):
        """-> dict(text, ok, fallback, latency_ms, model, prompt_version)"""
        t0 = time.perf_counter()
        text, ok = None, False
        if self.provider == "anthropic" and self.api_key:
            try:
                text = self._anthropic(payload)
                ok = bool(text)
            except Exception:
                text, ok = None, False
        latency = int((time.perf_counter() - t0) * 1000)
        if not ok:
            text = fallback_text(payload.get("판정"), payload.get("근거 지표"), payload.get("상세"))
        return {"text": text, "ok": ok, "fallback": not ok, "latency_ms": latency,
                "model": self.model if ok else None, "prompt_version": PROMPT_VERSION}

    def _anthropic(self, payload):
        body = json.dumps({
            "model": self.model,
            "max_tokens": 600,
            "temperature": 0,
            "system": SYSTEM_PROMPT,
            "messages": [{"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
        }).encode("utf-8")
        req = urllib.request.Request(
            "https://api.anthropic.com/v1/messages", data=body, method="POST",
            headers={"content-type": "application/json", "x-api-key": self.api_key,
                     "anthropic-version": "2023-06-01"})
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text").strip()
