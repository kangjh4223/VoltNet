"""LLM 설명 생성.

원칙
  - 판정은 규칙이 이미 끝냈다. LLM 은 '왜 그런지, 무엇을 하면 되는지'만 설명한다.
  - 원본 데이터가 아니라 요약된 비교표만 보낸다. SSID, BSSID, IP 는 보내지 않는다.
  - 실패하면 기본 문구(fallback)를 쓴다. LLM 이 없어도 프로그램은 동작해야 한다.
  - **기본은 꺼짐** (설계 결정 1, 11-18: LLM API 는 쓰지 않음). API 키가 환경변수에 있어도, 환경변수
    NETDIAG_USE_LLM=1 을 따로 켜야만 부른다. (11-20: 개발 PC 사용자 환경변수에 키가 있어서 결정과 달리 LLM 설명이 나가고 있었음)
"""
import json
import os
import socket
import time
import urllib.error
import urllib.request

from netdiag.analysis.rules import METRIC_KO, METRIC_UNIT
from netdiag.analysis.status import LEVEL_KO
from netdiag.explain.fallback import fallback_text

ENABLE_ENV = "NETDIAG_USE_LLM"   # 이 환경변수가 '1' 일 때만 LLM 을 부름 (기본 꺼짐)
PROMPT_VERSION = "v1.4"     # v1.1: payload 에 "근거 지표" 추가 / v1.2: 정상 + 신호 약함(상세 weak_signal, 링크 속도) 안내
                            # v1.3: 회선(통신사) 문제일 때 다른 기기 가능성 먼저
                            # v1.4: 배경 트래픽 = 이 노트북 자신의 사용량 (내 트래픽 포화를 다른 기기·통신사 탓으로 설명하던 것),
                            #       목록 없이 5문장 (실제 호출 확인 2026-11-15)

SYSTEM_PROMPT = (
    "너는 네트워크 지식이 없는 일반 사용자에게 네트워크 상태를 설명하는 도우미야. "
    "입력의 '판정'은 규칙 기반 프로그램이 이미 내린 결론이니 절대 바꾸지 마. "
    "비교표를 근거로 ① 지금 무슨 일이 일어나고 있는지 ② 왜 그렇게 판단했는지 ③ 사용자가 지금 해 볼 수 있는 조치 2~3개를 "
    "쉬운 한국어로, 상태 설명은 '~합니다', 사용자가 할 일은 '~하세요'로 번호 목록 없이 한 문단, 5문장 이내로 설명해. 비교표에 없는 수치는 지어내지 마. "
    "확신도가 낮으면 '~일 가능성이 있습니다'처럼 말해. "
    "'배경 트래픽'은 이 노트북 자신이 주고받는 양이야 (다른 기기 것은 안 보여). "
    "판정이 '내 트래픽 포화'이면 원인은 이 노트북의 다운로드·업로드·동기화·업데이트야. 다른 기기나 통신사 탓으로 설명하지 말고, "
    "이 노트북에서 큰 전송을 잠시 멈추거나 끝난 뒤에 다시 써 보라고 안내해. "
    "판정이 '정상'이고 상세에 weak_signal 이 있으면, 지금은 응답 속도에 문제가 없지만 신호가 평소보다 약하다는 것과 "
    "상세의 수신 링크 속도(rx_rate_base -> rx_rate, Mbps)를 알려 주고 큰 파일 전송은 느릴 수 있다고 말해. "
    "판정이 '회선(통신사) 문제'이면 바로 통신사 탓을 하지 마. 이 프로그램은 노트북에서 재기 때문에 같은 Wi-Fi 의 다른 기기가 "
    "인터넷 회선을 채운 경우와 통신사 문제를 구분하지 못해. 그래서 먼저 같은 Wi-Fi 를 쓰는 다른 기기(TV, 휴대폰, 다른 컴퓨터)가 "
    "큰 파일을 주고받거나 영상을 보고 있는지 확인해 보라고 안내하고, 그런 기기가 없는데도 계속되면 통신사 회선 문제일 수 있다고 말해."
)


def build_payload(result, symptom=None, band=None, time_desc=None, isp=None):
    """WindowResult -> LLM 에 보낼 요약 (개인정보 없음). isp: 통신사 이름만 (공인 IP 는 넣지 않음)."""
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
        "상황": {k: v for k, v in {"대역": band, "시간대": time_desc, "증상": symptom, "인터넷 회선": isp}.items()
               if v},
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


class LLMError(Exception):
    """LLM 호출 실패 이유 (events.llm_error 에 남김). API 키는 절대 넣지 않는다."""


class Explainer:
    MAX_TOKENS = 2000        # 생각(adaptive thinking)도 이 안에서 쓰므로 5문장 답보다 넉넉히
    EFFORT = "low"           # 짧은 설명이라 낮은 effort 로 빠르게 (timeout_sec 안에)

    def __init__(self, cfg):
        c = cfg.get("llm", {})
        self.provider = c.get("provider", "none")
        self.model = c.get("model")
        self.timeout = c.get("timeout_sec", 10)
        self.key_env = c.get("api_key_env", "ANTHROPIC_API_KEY")
        self.api_key = os.environ.get(self.key_env)
        self.enabled = os.environ.get(ENABLE_ENV) == "1"        # 설계 결정 1: 따로 켜지 않으면 안 부름

    def explain(self, payload):
        """-> dict(text, ok, fallback, latency_ms, model, prompt_version, error)

        error: 기본 문구를 쓴 이유 (예: 'API 키 없음', 'HTTP 400 invalid_request_error: ...', '시간 초과').
        """
        t0 = time.perf_counter()
        text, ok, error = None, False, None
        if not self.enabled:
            error = f"LLM 사용 안 함 (설계 결정 1, 켜려면 {ENABLE_ENV}=1)"
        elif self.provider != "anthropic":
            error = f"LLM 사용 안 함 (provider={self.provider})"
        elif not self.api_key:
            error = f"API 키 없음 (환경변수 {self.key_env})"
        else:
            try:
                text = self._anthropic(payload)
                ok = True
            except LLMError as e:
                error = str(e)
            except Exception as e:                       # 설명은 실패해도 프로그램은 계속
                error = f"{type(e).__name__}: {e}"[:300]
        latency = int((time.perf_counter() - t0) * 1000)
        if not ok:
            where = payload.get("상황") or {}
            text = fallback_text(payload.get("판정"), payload.get("근거 지표"), payload.get("상세"),
                                 isp=where.get("인터넷 회선"), band=where.get("대역"))
        return {"text": text, "ok": ok, "fallback": not ok, "latency_ms": latency,
                "model": self.model if ok else None, "prompt_version": PROMPT_VERSION, "error": error}

    def _anthropic(self, payload):
        # temperature 는 보내지 않는다: claude-haiku-5-5 는 기본값이 아닌 sampling 값을 400 으로 거부한다
        # (2026-11-14 확인: temperature 0 때문에 설명이 늘 기본 문구로 빠졌음)
        body = json.dumps({
            "model": self.model,
            "max_tokens": self.MAX_TOKENS,
            "output_config": {"effort": self.EFFORT},
            "system": SYSTEM_PROMPT,
            "messages": [{"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
        }).encode("utf-8")
        req = urllib.request.Request(
            "https://api.anthropic.com/v1/messages", data=body, method="POST",
            headers={"content-type": "application/json", "x-api-key": self.api_key,
                     "anthropic-version": "2023-06-01"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raise LLMError(_http_error(e)) from None
        except (TimeoutError, socket.timeout):
            raise LLMError(f"시간 초과 ({self.timeout}초)") from None
        except urllib.error.URLError as e:
            raise LLMError(f"연결 실패: {e.reason}"[:300]) from None
        return _text_of(data)


def _http_error(e):
    """HTTP 오류 응답 {"type":"error","error":{"type":..,"message":..}} -> 'HTTP 400 invalid_request_error: ...'"""
    detail = ""
    try:
        err = json.loads(e.read().decode("utf-8")).get("error", {})
        detail = f" {err.get('type', '')}: {err.get('message', '')}"
    except Exception:
        pass
    return f"HTTP {e.code}{detail}"[:300]


def _text_of(data):
    """응답에서 text 블록만 (thinking 블록은 버림). 잘리거나 거절되거나 비면 실패로 본다."""
    stop = data.get("stop_reason")
    if stop == "refusal":
        raise LLMError("모델이 응답을 거절함 (refusal)")
    if stop == "max_tokens":
        raise LLMError("응답이 max_tokens 에서 잘림")
    text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text").strip()
    if not text:
        raise LLMError(f"빈 응답 (stop_reason={stop})")
    return text
