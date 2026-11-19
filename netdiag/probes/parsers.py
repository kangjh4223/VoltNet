"""Windows 명령 출력 파서 (순수 함수, 한국어/영어 Windows). config-v3 부터 측정에는 안 쓴다 (probes/winapi.py).
예전 세션(config-v2 까지)의 측정 방식 기록과 비교 확인용으로 남겨 둔다."""
import re

_RTT_RE = re.compile(r"([=<])\s*(\d+)\s*ms", re.IGNORECASE)


def classify_ping_line(line):
    """`ping -t` 출력 한 줄 -> ('reply', rtt_ms) | ('loss', None) | ('ignore', None).

    - 응답 줄에는 'TTL=' 이 있다: '...의 응답: 바이트=32 시간=3ms TTL=64' / 'Reply from ...: time=3ms TTL=64'
    - 'TTL expired in transit' 은 'TTL=' 이 아니므로 손실로 친다.
    - 첫 줄(헤더)과 빈 줄은 호출하는 쪽에서 건너뛴다.
    - 통계 줄('Ping 통계', 'Packets:' 등)은 ping 이 끝날 때만 나오므로 무시한다.
    """
    s = line.strip()
    if not s:
        return "ignore", None
    if "TTL=" in s.upper():
        m = _RTT_RE.search(s)
        if not m:
            return "loss", None
        val = float(m.group(2))
        if m.group(1) == "<":        # '<1ms' -> 0.5ms
            val /= 2
        return "reply", val
    low = s.lower()
    if any(k in low for k in ("통계", "statistics", "packets", "패킷", "왕복", "round trip",
                              "minimum", "최소", "control-c", "control-break")):
        return "ignore", None
    return "loss", None


def parse_netsh_wlan(text):
    """`netsh wlan show interfaces` -> dict. 첫 번째 무선 인터페이스만.

    최신 Windows/드라이버는 'Rssi' 줄을 직접 주기도 한다. 있으면 그 값을 쓰고,
    없으면 신호 %를 Microsoft 정의(0%=-100dBm, 100%=-50dBm, 선형)로 환산한다.
    """
    info = {}
    seen_name = False
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, val = line.split(":", 1)
        key, val = key.strip(), val.strip()
        k = key.lower()
        if k in ("name", "이름"):
            if seen_name:
                break
            seen_name = True
            info["interface"] = val
        elif key == "SSID":
            info["ssid"] = val
        elif key.upper().endswith("BSSID"):
            info["bssid"] = val
        elif k == "rssi":
            try:
                info["rssi_dbm"] = float(val.split()[0])
                info["rssi_source"] = "netsh_rssi"
            except (ValueError, IndexError):
                pass
        elif "signal" in k or k == "신호":
            try:
                info["signal_pct"] = int(val.replace("%", "").strip())
            except ValueError:
                pass
        elif "channel" in k or k == "채널":
            try:
                info["channel"] = int(val.split()[0])
            except (ValueError, IndexError):
                pass
        elif k == "band" or k == "대역":
            info["band"] = val
        elif "receive" in k or "수신" in k:
            info["rx_rate_mbps"] = _num(val)
        elif "transmit" in k or "전송" in k:
            info["tx_rate_mbps"] = _num(val)
        elif k in ("state", "상태"):
            info["state"] = val

    if "rssi_dbm" not in info and info.get("signal_pct") is not None:
        info["rssi_dbm"] = info["signal_pct"] / 2.0 - 100
        info["rssi_source"] = "signal_pct_estimate"
    if "state" in info:
        st = info["state"].lower()
        info["connected"] = ("connected" in st and "disconnected" not in st) or st == "연결됨"
    return info


def _num(v):
    try:
        return float(v.split()[0])
    except (ValueError, IndexError):
        return None
