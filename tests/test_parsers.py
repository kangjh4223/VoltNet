from netdiag.probes.parsers import classify_ping_line, parse_netsh_wlan


def test_ping_korean():
    assert classify_ping_line("192.168.0.1의 응답: 바이트=32 시간=3ms TTL=64") == ("reply", 3.0)
    assert classify_ping_line("192.168.0.1의 응답: 바이트=32 시간<1ms TTL=64") == ("reply", 0.5)
    assert classify_ping_line("요청 시간이 만료되었습니다.")[0] == "loss"
    assert classify_ping_line("192.168.0.5의 응답: 대상 호스트에 연결할 수 없습니다.")[0] == "loss"


def test_ping_english():
    assert classify_ping_line("Reply from 8.8.8.8: bytes=32 time=31ms TTL=117") == ("reply", 31.0)
    assert classify_ping_line("Request timed out.")[0] == "loss"
    assert classify_ping_line("Reply from 10.0.0.1: TTL expired in transit.")[0] == "loss"
    assert classify_ping_line("Ping statistics for 8.8.8.8:")[0] == "ignore"
    assert classify_ping_line("   ")[0] == "ignore"


NETSH_KO = """
시스템에 1 인터페이스가 있습니다.

    이름                   : Wi-Fi
    설명                   : Intel(R) Wi-Fi 6 AX201 160MHz
    상태                   : 연결됨
    SSID                   : MyHome_5G
    AP BSSID               : 11:22:33:44:55:66
    대역                   : 5GHz
    채널                   : 149
    네트워크 종류          : 인프라
    무선 종류              : 802.11ax
    수신 속도(Mbps)        : 1201
    전송 속도(Mbps)        : 960
    신호                   : 88%
"""

NETSH_EN_RSSI = """
    Name                   : Wi-Fi
    State                  : connected
    SSID                   : Cafe
    BSSID                  : 11:22:33:44:55:66
    Band                   : 2.4 GHz
    Channel                : 6
    Receive rate (Mbps)    : 72
    Transmit rate (Mbps)   : 72
    Signal                 : 54%
    Rssi                   : -61
"""


def test_netsh_korean_estimates_rssi():
    i = parse_netsh_wlan(NETSH_KO)
    assert i["ssid"] == "MyHome_5G" and i["bssid"] == "11:22:33:44:55:66"
    assert i["channel"] == 149 and i["signal_pct"] == 88
    assert i["rssi_dbm"] == -56 and i["rssi_source"] == "signal_pct_estimate"
    assert i["connected"] is True and i["rx_rate_mbps"] == 1201


def test_netsh_english_prefers_real_rssi():
    i = parse_netsh_wlan(NETSH_EN_RSSI)
    assert i["rssi_dbm"] == -61 and i["rssi_source"] == "netsh_rssi"
    assert i["connected"] is True and i["channel"] == 6


# 1일차 검증 때 실제 Windows 11 (Intel AX201) 출력. SSID/주소만 가림.
# 'Connected Akm-cipher', 'QoS ...' 같은 최근 추가된 줄이 다른 키로 잘못 읽히지 않아야 한다.
NETSH_EN_REAL = """
There is 1 interface on the system:

    Name                   : Wi-Fi
    Description            : Intel(R) Wi-Fi 6 AX201 160MHz
    GUID                   : 00000000-0000-0000-0000-000000000000
    Physical address       : aa:bb:cc:dd:ee:ff
    Interface type         : Primary
    State                  : connected
    SSID                   : Home_5G
    AP BSSID               : 11:22:33:44:55:66
    Band                   : 5 GHz
    Channel                : 149
    Connected Akm-cipher   : [ akm = 00-0f-ac:08, cipher =  00-0f-ac:04 ]
    Network type           : Infrastructure
    Radio type             : 802.11ax
    Authentication         : WPA3-Personal  (H2E)
    Cipher                 : CCMP
    Connection mode        : Auto Connect
    Receive rate (Mbps)    : 1201
    Transmit rate (Mbps)   : 1201
    Signal                 : 93%
    Rssi                   : -35
    Profile                : Home_5G
    QoS MSCS Configured         : 0
    QoS Map Configured          : 0
    QoS Map Allowed by Policy   : 0
"""


def test_netsh_english_real_output():
    i = parse_netsh_wlan(NETSH_EN_REAL)
    assert i == {
        "interface": "Wi-Fi", "state": "connected", "connected": True,
        "ssid": "Home_5G", "bssid": "11:22:33:44:55:66", "band": "5 GHz", "channel": 149,
        "rx_rate_mbps": 1201.0, "tx_rate_mbps": 1201.0, "signal_pct": 93,
        "rssi_dbm": -35.0, "rssi_source": "netsh_rssi",
    }
