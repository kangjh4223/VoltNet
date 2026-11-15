"""화면에 보이는 문구와 숫자 형식. 개발 용어(윈도우, p90 등)는 쓰지 않는다."""
import datetime as dt

LEVEL_KO = {"ok": "정상", "bad": "나쁨", "very_bad": "매우 나쁨", "unknown": "모름"}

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


def network_line(info, wifi=None):
    """'LIB_WiFi · 2.4GHz · 채널 6 · 신호 양호'."""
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
    "bg_mbps": {"title": "내 배경 트래픽", "unit": "Mbps"},
    "tcp_med": {"title": "TCP 연결 (보조)", "unit": "ms"},
}
