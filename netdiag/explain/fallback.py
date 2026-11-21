"""화면 '안내' 카드의 판정별 문구 (LLM 은 기본 꺼짐이라 늘 이 문구, 설계 결정 1).
11-20: 2~3문장으로 줄임 — 무슨 일인지 한 문장 + 해 볼 일 한두 문장. 판정 이름은 화면 이름과 따로 (키는 판정 규칙의 이름)."""

FALLBACK = {
    "정상": "측정하는 동안 네트워크는 평소 범위 안에 있었어요. 특정 앱이나 사이트만 느리다면 그 서비스 쪽 문제일 수 있어요.",
    "공유기 연결 끊김": "노트북과 공유기 사이 연결이 거의 끊겼어요. Wi-Fi 를 껐다 켜 보고, 그래도 안 되면 공유기를 다시 켜 보세요.",
    "신호 약함": "Wi-Fi 신호가 평소보다 많이 약해졌어요. 공유기에 더 가까이 가거나 벽 같은 장애물을 피해 보세요.",
    "내 트래픽 포화": "이 노트북이 데이터를 많이 주고받고 있어서 응답이 느려졌어요. "
                 "다운로드, 업로드, 클라우드 동기화, 업데이트를 잠시 멈춰 보세요.",
    "Wi-Fi 혼잡·간섭": "신호는 평소와 같은데 공유기까지의 응답이 느려졌어요. 주변 Wi-Fi 와 겹쳐 혼잡한 것으로 보여요. "
                    "5GHz 로 바꾸거나 자리를 옮겨 보세요.",
    # 노트북에서는 다른 기기가 회선을 채운 것과 통신사 문제를 구분할 수 없어서, 다른 기기부터 확인하게 한다
    "회선(통신사) 문제": "공유기까지는 정상인데 인터넷 쪽 응답이 나빠졌어요. 먼저 같은 Wi-Fi 를 쓰는 다른 기기(TV, 휴대폰, "
                    "다른 컴퓨터)가 큰 파일을 받거나 영상을 보고 있는지 확인해 보세요. 그런 기기가 없는데도 계속되면 "
                    "통신사 회선 문제일 수 있으니 통신사에 문의해 보세요.",
    "DNS 문제": "연결은 정상인데 사이트 주소를 찾는 응답(DNS)만 느려졌어요. DNS 서버를 8.8.8.8 이나 1.1.1.1 로 바꿔 보세요.",
    "복합·불확실": "여러 지표가 함께 나빠져서 원인을 하나로 좁히기 어려워요. 잠시 후 다시 진단해 보세요.",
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
    return (f"신호가 평소보다 약해요{link}. 지금은 응답 속도에 영향이 없지만, 큰 파일을 주고받으면 느릴 수 있어요. "
            f"공유기에 더 가까이 가면 좋아져요.")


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
            return (f"{items[0]}만 평소와 달라졌어요. 이것만으로는 어느 구간의 문제인지 정하기 어려워서, "
                    f"잠시 후 다시 진단해 보세요.")
        return (f"여러 항목이 함께 나빠졌어요: {', '.join(items)}. 원인을 하나로 좁히기 어려우니 "
                f"잠시 후 다시 진단해 보세요.")
    if label == "회선(통신사) 문제" and isp:
        return FALLBACK[label].replace("통신사 회선 문제일 수 있으니 통신사에 문의해 보세요",
                                       f"{isp} 회선 문제일 수 있으니 {isp} 고객센터에 문의해 보세요")
    return FALLBACK.get(label, FALLBACK["복합·불확실"])


def _v(v, unit):
    if v is None:
        return "-"
    num = f"{v:.0f}" if abs(v) >= 10 else f"{v:.1f}"
    return f"{num}{unit or ''}"
