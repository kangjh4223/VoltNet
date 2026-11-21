"""화면에 보이는 문구와 숫자 형식. 개발 용어(윈도우, p90 등)는 쓰지 않는다."""
import datetime as dt

LEVEL_KO = {"ok": "정상", "bad": "나쁨", "very_bad": "매우 나쁨", "unknown": "모름"}
# 사용량 지표(내 기기 트래픽)는 많은 게 나쁜 게 아니라서 배지 글자를 따로 (판정 단계는 그대로: 3 / 10Mbps)
USAGE_KO = {"bad": "많음", "very_bad": "매우 많음"}
USAGE_METRICS = ("bg_mbps",)
# 화면에 보이는 판정 이름. 판정 규칙(동결)의 이름은 그대로 두고 화면에서만 바꿔 부름.
# '회선(통신사) 문제'는 공유기 바깥 구간이 막혔다는 뜻인데, 같은 Wi-Fi 의 다른 기기가 회선을 채운 경우도 여기라(노트북에선 구분 불가)
# 통신사 탓으로 단정하지 않게 '인터넷 회선 문제' (구간 그림의 '인터넷 회선' 선과 같은 말). 11-20
VERDICT_SHOWN = {"회선(통신사) 문제": "인터넷 회선 문제"}


def verdict_name(v):
    """판정 이름 -> 화면 이름 (없으면 그대로)."""
    return VERDICT_SHOWN.get(v, v) if v else v


# 판정의 확신도(근거 지표의 개수·세기)를 화면에서는 무엇을 세는지 그대로. '정확도'는 실험에서 잰 '맞은 비율'이라 쓰지 않음
CONFIDENCE_KO = {"높음": "근거 충분", "보통": "근거 보통", "낮음": "근거 적음"}


def span(sec):
    """측정 길이 '10분', '1분 30초', '30초' (버튼 글자. '10:00' 은 시각처럼 읽혀서 안 씀)."""
    sec = int(round(sec or 0))
    m, s = divmod(sec, 60)
    if m and s:
        return f"{m}분 {s}초"
    return f"{m}분" if m else f"{s}초"


def confidence(conf):
    """판정 확신도('높음'·'보통'·'낮음') -> 화면 글자 ('근거 충분' 등). 없으면 ''."""
    return CONFIDENCE_KO.get(conf, f"근거 {conf}") if conf else ""

# 화면에 나오면 안 되는 개발 용어 (테스트에서 확인)
DEV_TERMS = ("윈도우", "p90", "p10", "window", "rtt_p90", "median", "중앙값", "히스테리시스", "detail", "busy",
             "weak_signal", "None")


def num(v, digits=None):
    if v is None:
        return "-"
    if digits is not None:
        return f"{v:.{digits}f}"
    return f"{v:.0f}" if abs(v) >= 10 else f"{v:.1f}"


def with_unit(v, unit):
    return "-" if v is None else f"{num(v)}{unit}"


def duration(sec):
    """52 -> '52초', 200 -> '3분 20초', 3700 -> '1시간 1분'."""
    sec = int(max(0, sec))
    if sec < 60:
        return f"{sec}초"
    m, s = divmod(sec, 60)
    if m < 60:
        return f"{m}분 {s}초" if s else f"{m}분"
    h, m = divmod(m, 60)
    return f"{h}시간 {m}분"


def clock(sec):
    """200 -> '03:20'."""
    sec = int(max(0, sec))
    return f"{sec // 60:02d}:{sec % 60:02d}"


def stamp(ts, fmt="%m/%d %H:%M"):
    return "-" if not ts else dt.datetime.fromtimestamp(ts).strftime(fmt)


def recent_label(window_sec):
    """판정에 쓰는 최근 구간을 쉬운 말로: 60 -> '최근 1분'."""
    return "최근 1분" if int(window_sec) == 60 else f"최근 {int(window_sec)}초"


_SIGNAL = {"good": 70.0, "weak": 50.0}      # configure(cfg) 가 thresholds.json 값으로 바꿈


def configure(cfg):
    """화면 문구에 쓰는 기준값을 설정에서 읽는다 (화면을 만들 때 한 번).

    신호 양호/보통/약함 경계 = 판정의 신호 경계(rssi_med)를 신호 %로 환산 (설계 결정 15: dBm = 신호%/2 - 100).
    '나쁨' 경계 bad.limit(-65dBm) → 70%, '매우 나쁨' very_bad.floor(-75dBm) → 50%.
    """
    m = (cfg or {}).get("metrics", {}).get("rssi_med", {})
    limit, floor = m.get("bad", {}).get("limit"), m.get("very_bad", {}).get("floor")
    if limit is not None:
        _SIGNAL["good"] = (limit + 100) * 2
    if floor is not None:
        _SIGNAL["weak"] = (floor + 100) * 2


def signal_label(pct):
    """신호 % -> 양호/보통/약함 (경계는 configure 로 thresholds.json 에서: 기본 70%, 50%)."""
    if pct is None:
        return None
    return "양호" if pct >= _SIGNAL["good"] else "보통" if pct >= _SIGNAL["weak"] else "약함"


def network_line(info, wifi=None, line=None):
    """'LIB_WiFi · 2.4GHz · 채널 6 · 신호 양호 · SK브로드밴드' (line = 회선 정보, 통신사를 알면 끝에)."""
    if not info or not info.ssid:
        return "Wi-Fi 연결을 확인하지 못했어요"
    parts = [info.ssid]
    if info.band:
        parts.append(info.band.replace(" ", ""))
    if info.channel:
        parts.append(f"채널 {info.channel}")
    sig = signal_label((wifi or {}).get("signal_pct"))
    if sig:
        parts.append(f"신호 {sig}")
    if (line or {}).get("isp"):
        parts.append(line["isp"])
    return " · ".join(parts)


# 지표별 화면 표시 (그래프·카드)
METRIC_VIEW = {
    "gw_rtt_p90": {"title": "공유기 RTT", "unit": "ms", "kind": "rtt"},
    "ext_rtt_p90": {"title": "외부 RTT", "unit": "ms", "kind": "rtt"},
    "rssi_med": {"title": "Wi-Fi 신호 세기", "unit": "dBm", "kind": "signal"},
    "dns_med": {"title": "DNS 응답 시간", "unit": "ms", "kind": "dns"},
    "gw_jitter": {"title": "공유기 지터", "unit": "ms"},
    "gw_loss_pct": {"title": "공유기 손실률", "unit": "%"},
    "ext_loss_pct": {"title": "외부 손실률", "unit": "%"},
    "bg_mbps": {"title": "내 기기 트래픽", "unit": "Mbps"},     # 11-20: '배경'은 뜻이 안 와닿아서
    "tcp_med": {"title": "TCP 연결", "unit": "ms"},            # 11-20: '(보조)'는 개발용 표시라 뺌 (대신 쓰인다는 건 ⓘ)
}
# 제목 옆 ⓘ 에 마우스를 올리면(또는 누르면) 보이는 설명: 무엇을 재는지 + 나빠지면 무슨 뜻인지 (네트워크를 모르는 사용자용)
METRIC_HELP = {
    "gw_rtt_p90": "노트북이 공유기에 신호를 보내고 답을 받기까지 걸린 시간이에요. "
                  "평소보다 크게 늘면 노트북과 공유기 사이(Wi-Fi)가 막히고 있다는 뜻이에요.",
    "ext_rtt_p90": "노트북이 인터넷 바깥의 공용 서버까지 다녀오는 데 걸린 시간이에요. "
                   "공유기는 괜찮은데 이것만 늘면 공유기 바깥 인터넷 회선 쪽이 느린 거예요.",
    "rssi_med": "노트북이 받는 Wi-Fi 신호의 세기예요. 공유기에서 멀어지거나 벽이 많으면 약해지고, "
                "많이 약해지면 속도가 떨어지거나 끊길 수 있어요.",
    "dns_med": "사이트 주소(예: naver.com)를 실제 주소로 바꿔 주는 서버가 답하는 데 걸린 시간이에요. "
               "이것만 느리면 사이트가 처음 열릴 때 오래 걸려요.",
    "gw_jitter": "공유기까지의 응답 시간이 얼마나 들쭉날쭉한지예요. "
                 "커지면 영상 통화나 게임이 끊기거나 버벅일 수 있어요.",
    "gw_loss_pct": "공유기로 보낸 신호 중 답이 오지 않은 비율이에요. "
                   "평소에는 거의 0% 라서, 생기면 Wi-Fi 연결이 불안정하다는 신호예요.",
    "ext_loss_pct": "인터넷 바깥 서버로 보낸 신호 중 답이 오지 않은 비율이에요. "
                    "이것만 높으면 공유기 바깥 회선에서 데이터가 버려지고 있는 거예요.",
    "bg_mbps": "이 노트북이 지금 주고받는 데이터 양이에요. 다운로드나 동영상 때문에 많으면 그 자체로 "
               "인터넷이 느려질 수 있어요. 다른 기기의 사용량은 포함되지 않아요.",
    "tcp_med": "웹사이트(google.com)에 실제로 접속하는 데 걸린 시간이에요. "
               "바깥 서버가 응답 확인 신호(ping)를 막는 곳에서는 이걸로 대신 판단해요.",
}
# ⓘ 설명 아래 흐린 글씨 '재는 방법' (예전 그래프 제목 아래 회색 줄 '노트북 ↔ 공유기 · 1초 간격' 을 여기로 옮김)
# {target}: 외부 ping 대상 (8.8.8.8, 막히면 1.1.1.1 로 바뀜)
METRIC_HOW = {
    "gw_rtt_p90": "공유기에 1초마다 확인 신호(ping)를 보내요",
    "ext_rtt_p90": "인터넷 바깥 서버({target})에 1초마다 확인 신호(ping)를 보내요",
    "rssi_med": "5초마다 Wi-Fi 신호 세기(%)를 읽어 dBm 단위로 바꿔요",
    "dns_med": "5초마다 이 PC 가 쓰는 주소 찾기 서버에 직접 물어봐요",
    "gw_jitter": "공유기 확인 신호의 응답 시간이 앞뒤로 얼마나 다른지 최근 1분 동안 봐요",
    "gw_loss_pct": "최근 1분 동안 공유기로 보낸 확인 신호 중 답이 없던 비율이에요",
    "ext_loss_pct": "최근 1분 동안 인터넷 바깥 서버({target})로 보낸 확인 신호 중 답이 없던 비율이에요",
    "bg_mbps": "1초마다 이 노트북이 주고받은 데이터 양을 재요",
    "tcp_med": "5초마다 google.com 에 실제로 접속해 걸린 시간을 재요",
}


def metric_how(m, target="8.8.8.8"):
    return METRIC_HOW[m].format(target=target or "8.8.8.8")

