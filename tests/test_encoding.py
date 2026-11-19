"""출력 인코딩: 콘솔이 아닌 stdout(cp1252 등)에서도 한국어 출력이 죽지 않는지.
(측정은 config-v3 부터 Windows API 라서 ping/netsh 출력 인코딩을 읽지 않는다. 아래 파서 테스트는 예전 방식 기록용)"""
import io
import sys

import pytest

from netdiag import cli
from netdiag.probes.parsers import classify_ping_line, parse_netsh_wlan


def _cp1252_stream():
    # 영어 로캘 Windows 에서 파일로 리다이렉트했을 때의 stdout 과 같은 상태
    return io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict")


def test_cp1252_stream_fails_without_fix():
    s = _cp1252_stream()
    with pytest.raises(UnicodeEncodeError):
        s.write("기준 측정")


def test_force_utf8_stdio(monkeypatch):
    out, err = _cp1252_stream(), _cp1252_stream()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    cli.force_utf8_stdio()
    print("기준 측정 시작")
    print("오류 메시지", file=sys.stderr)
    out.flush()
    err.flush()
    assert out.buffer.getvalue().decode("utf-8").strip() == "기준 측정 시작"
    assert err.buffer.getvalue().decode("utf-8").strip() == "오류 메시지"


def test_force_utf8_stdio_ignores_streams_without_reconfigure(monkeypatch):
    monkeypatch.setattr(sys, "stdout", io.StringIO())
    cli.force_utf8_stdio()           # 예외 없이 지나가야 한다


def test_main_survives_cp1252_stdout(monkeypatch, tmp_path):
    out = _cp1252_stream()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", _cp1252_stream())
    cli.main(["--db", str(tmp_path / "t.db"), "list"])
    out.flush()
    text = out.buffer.getvalue().decode("utf-8")
    assert any("가" <= ch <= "힣" for ch in text)    # 한글이 깨지지 않고 나옴


def test_cp949_bytes_parse():
    """한국어 Windows(OEM 949)에서 파이프로 받은 바이트를 디코딩한 뒤 파서가 읽는지."""
    lines = {
        "192.168.0.1의 응답: 바이트=32 시간=3ms TTL=64": ("reply", 3.0),
        "192.168.0.1의 응답: 바이트=32 시간<1ms TTL=64": ("reply", 0.5),
        "요청 시간이 만료되었습니다.": ("loss", None),
        "8.8.8.8에 대한 Ping 통계:": ("ignore", None),
    }
    for text, expected in lines.items():
        raw = (text + "\r\n").encode("cp949")
        assert classify_ping_line(raw.decode("cp949")) == expected

    netsh = "    이름 : Wi-Fi\r\n    상태 : 연결됨\r\n    SSID : 도서관_WiFi\r\n    신호 : 70%\r\n"
    i = parse_netsh_wlan(netsh.encode("cp949").decode("cp949"))
    assert i["connected"] is True and i["ssid"] == "도서관_WiFi" and i["signal_pct"] == 70
