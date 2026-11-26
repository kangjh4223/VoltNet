"""화면 '안내' 카드의 판정별 문구 (LLM 은 기본 꺼짐이라 늘 이 문구, 설계 결정 1).
11-20: 2~3문장으로 줄임 — 무슨 일인지 한 문장 + 해 볼 일 한두 문장. 판정 이름은 화면 이름과 따로 (키는 판정 규칙의 이름).
11-21: 대화체('~해요', '~해 보세요') -> 간결한 데스크톱 유틸리티 문체. 11-22: 상태 설명은 '~합니다', 할 일은 '~하세요'."""

FALLBACK = {
    "정상": "측정 기간 동안 모든 지표가 평소 범위 내에 있습니다. 특정 앱이나 사이트만 느리다면 해당 서비스의 문제일 수 있습니다.",
    "공유기 연결 끊김": "노트북과 공유기 사이의 연결이 거의 끊긴 상태입니다. Wi-Fi 를 다시 연결하고, 계속되면 공유기를 재시작하세요.",
    "신호 약함": "Wi-Fi 신호가 평소보다 크게 약해졌습니다. 공유기와의 거리를 줄이거나 벽 등 장애물을 피하면 개선됩니다.",
    "내 트래픽 포화": "이 노트북의 데이터 사용량이 많아 응답이 느려졌습니다. "
                 "다운로드, 업로드, 클라우드 동기화, 업데이트를 일시 중지하면 개선됩니다.",
    "Wi-Fi 혼잡·간섭": "신호는 평소와 같지만 공유기까지의 응답이 느려졌습니다. 주변 Wi-Fi 와의 간섭이 원인일 수 있으며, "
                    "5GHz 로 전환하거나 위치를 옮기면 개선될 수 있습니다.",
    # 노트북에서는 다른 기기가 회선을 채운 것과 통신사 문제를 구분할 수 없어서, 다른 기기부터 확인하게 한다
    "회선(통신사) 문제": "공유기까지는 정상이지만 인터넷 구간의 응답이 나빠졌습니다. 같은 Wi-Fi 를 쓰는 다른 기기(TV, 휴대폰, "
                    "다른 컴퓨터)의 대용량 다운로드나 영상 시청 여부를 먼저 확인하세요. 해당 기기가 없는데도 계속되면 "
                    "통신사 회선 문제일 수 있으므로 통신사에 문의하세요.",
    "DNS 문제": "연결은 정상이지만 사이트 주소를 찾는 응답(DNS)만 느려졌습니다. DNS 서버를 8.8.8.8 또는 1.1.1.1 로 변경하면 개선될 수 있습니다.",
    "복합·불확실": "여러 지표가 함께 나빠져 원인을 하나로 특정하기 어렵습니다. 잠시 후 다시 진단하세요.",
}


def weak_signal_text(detail):
    """정상이지만 신호만 약할 때 (detail.weak_signal). 수신 링크 속도가 있으면 같이 보여 준다."""
    cur, base = (detail or {}).get("rx_rate"), (detail or {}).get("rx_rate_base")
    if cur is not None and base is not None:
        link = f" (수신 링크 속도 평소 {base:.0f}Mbps → 지금 {cur:.0f}Mbps)"
    elif cur is not None:
        link = f" (수신 링크 속도 지금 {cur:.0f}Mbps)"
    else:
        link = ""
    return (f"신호가 평소보다 약합니다{link}. 현재 응답 속도에는 영향이 없으나 대용량 파일 전송은 느릴 수 있으며, "
            f"공유기에 가까이 가면 개선됩니다.")


ISP_FIRST = "공유기까지는 정상이지만 인터넷 구간의 응답이 나빠졌습니다."


def isp_text(detail=None, isp=None):
    """'회선(통신사) 문제' 문구. config-v5 구간 비교로 나온 판정(detail.segment)은 공유기 응답도 조금 느려진 상태라
    첫 문장을 '늘어난 시간 대부분이 바깥'으로, 신호도 나빴으면(detail.weak_signal) 신호 안내를 덧붙인다."""
    d = detail or {}
    text = FALLBACK["회선(통신사) 문제"]
    seg = d.get("segment")
    if seg and (seg.get("wifi_ms") or 0) >= 1:
        text = text.replace(ISP_FIRST, f"공유기까지의 응답도 조금 느려졌지만, 늘어난 시간 대부분(약 {seg['outside_ms']:.0f}ms)이 "
                                       f"공유기 바깥 인터넷 구간에서 생겼습니다.")
    if isp:                                       # 통신사를 알면 어디에 문의할지 이름으로 (PR #2)
        text = text.replace("통신사 회선 문제일 수 있으므로 통신사에 문의하세요",
                            f"{isp} 회선 문제일 수 있으므로 {isp} 고객센터에 문의하세요")
    if d.get("weak_signal"):
        text += " Wi-Fi 신호도 평소보다 약하므로 공유기에 가까이 가면 함께 나아질 수 있습니다."
    return text


def fallback_text(label, evidence=None, detail=None, isp=None):
    """기본 문구. evidence: build_payload 의 '근거 지표' 목록 [{항목, 평소, 현재, 단위, 상태}]. detail: 판정 상세.
    isp: 통신사 이름 (lineinfo, 알면). '회선(통신사) 문제' 안내에서 어디에 문의할지 이름으로 알려 준다.

    '복합·불확실'은 상황이 매번 달라서 고정 문구로는 오해를 주므로, 실제로 나빠진 지표를 넣어 만든다.
    '정상'인데 신호만 약하면(detail.weak_signal) 경고 문구를 쓴다.
    """
    if label == "정상" and (detail or {}).get("weak_signal"):
        return weak_signal_text(detail)
    if label == "복합·불확실" and evidence:
        items = [f"{e['항목']} (평소 {_v(e.get('평소'), e.get('단위'))} → 지금 {_v(e.get('현재'), e.get('단위'))})"
                 for e in evidence]
        if len(items) == 1:
            return (f"{items[0]}만 평소와 다릅니다. 이 지표만으로는 문제 구간을 특정하기 어려우므로 "
                    f"잠시 후 다시 진단하세요.")
        return (f"여러 항목이 함께 나빠졌습니다: {', '.join(items)}. 원인을 하나로 특정하기 어려우므로 "
                f"잠시 후 다시 진단하세요.")
    if label == "회선(통신사) 문제":
        return isp_text(detail, isp)
    return FALLBACK.get(label, FALLBACK["복합·불확실"])


def _v(v, unit):
    if v is None:
        return "-"
    num = f"{v:.0f}" if abs(v) >= 10 else f"{v:.1f}"
    return f"{num}{unit or ''}"
