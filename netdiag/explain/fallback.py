"""LLM 을 못 쓸 때(오프라인, API 오류, 시간 초과) 보여 줄 기본 안내 문구."""

FALLBACK = {
    "정상": "측정하는 동안 네트워크는 평소 범위 안에 있었어요. 특정 앱이나 사이트만 느리다면 그 서비스 쪽 문제일 수 있어요. "
           "가끔씩만 끊긴다면 진단을 켜 둔 채로 다시 기다려 보세요.",
    "공유기 연결 끊김": "노트북과 공유기 사이 연결이 거의 끊긴 상태예요. Wi-Fi 를 껐다 켜서 다시 연결해 보고, "
                    "그래도 안 되면 공유기를 재부팅해 보세요.",
    "신호 약함": "Wi-Fi 신호가 평소보다 많이 약해졌어요. 공유기에 더 가까이 가거나 벽 같은 장애물을 피해 보세요. "
             "5GHz 보다 2.4GHz 가 멀리까지 닿아요.",
    "내 트래픽 포화": "이 노트북에서 데이터를 많이 주고받고 있어서 응답이 느려졌어요. 다운로드, 업로드, 클라우드 동기화, "
                 "업데이트를 잠시 멈춰 보세요.",
    "Wi-Fi 혼잡·간섭": "신호 세기는 평소와 같은데 공유기까지의 응답이 느려지고 일부 데이터가 사라지고 있어요. 주변 기기나 "
                    "다른 Wi-Fi 와 겹쳐 혼잡한 상황으로 보여요. 5GHz 로 바꾸거나, 자리를 옮기거나, 중요한 작업이면 유선 연결을 써 보세요.",
    "회선(통신사) 문제": "공유기까지는 정상인데 인터넷 바깥쪽 응답이 나빠졌어요. 통신사 회선 문제일 수 있어요. 잠시 후 다시 확인해 보고, "
                    "계속되면 NIA 인터넷 품질측정(유선)으로 최저 보장 속도 미달 여부를 확인한 뒤 통신사에 문의해 보세요.",
    "DNS 문제": "연결 자체는 정상인데 주소를 찾는 DNS 응답만 느려졌어요. DNS 서버를 8.8.8.8 이나 1.1.1.1 로 바꿔 보세요.",
    "복합·불확실": "여러 지표가 함께 나빠져서 원인을 하나로 좁히기 어려워요. 잠시 후 다시 진단하거나, 아래 비교표에서 가장 많이 "
               "나빠진 항목을 확인해 보세요.",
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


def fallback_text(label, evidence=None, detail=None):
    """기본 문구. evidence: build_payload 의 '근거 지표' 목록 [{항목, 평소, 현재, 단위, 상태}]. detail: 판정 상세.

    '복합·불확실'은 상황이 매번 달라서 고정 문구로는 오해를 주므로, 실제로 나빠진 지표를 넣어 만든다.
    '정상'인데 신호만 약하면(detail.weak_signal) 경고 문구를 쓴다.
    """
    if label == "정상" and (detail or {}).get("weak_signal"):
        return weak_signal_text(detail)
    if label == "복합·불확실" and evidence:
        items = [f"{e['항목']} (평소 {_v(e.get('평소'), e.get('단위'))} → 지금 {_v(e.get('현재'), e.get('단위'))})"
                 for e in evidence]
        if len(items) == 1:
            return (f"{items[0]}만 평소와 달라졌어요. 이것만으로는 어느 구간의 문제인지 정하기 어려워요. "
                    f"잠시 후 다시 진단해 보고, 계속 느리면 진단을 켜 둔 채로 지켜봐 주세요.")
        return (f"여러 항목이 함께 나빠졌어요: {', '.join(items)}. 이 조합으로는 원인을 하나로 좁히기 어려워요. "
                f"잠시 후 다시 진단하거나, 가장 많이 나빠진 항목부터 확인해 보세요.")
    return FALLBACK.get(label, FALLBACK["복합·불확실"])


def _v(v, unit):
    if v is None:
        return "-"
    num = f"{v:.0f}" if abs(v) >= 10 else f"{v:.1f}"
    return f"{num}{unit or ''}"
