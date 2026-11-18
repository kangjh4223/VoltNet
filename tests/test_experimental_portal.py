import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

import pytest

from netdiag.experimental.portal import pick_action

BASE = "http://portal.example/login"


def test_click_through_form_is_submitted_with_hidden_and_checkbox():
    html = """<form action="/accept" method="POST">
      <input type="hidden" name="token" value="abc">
      <input type="checkbox" name="agree" value="Y"> 약관에 동의합니다
      <button type="submit" name="btn" value="go">동의하고 연결</button></form>"""
    kind, (method, url, fields, label) = pick_action(html, BASE)
    assert kind == "submit" and method == "post" and url == "http://portal.example/accept"
    assert fields == [("token", "abc"), ("agree", "Y"), ("btn", "go")]
    assert label == "동의하고 연결"


@pytest.mark.parametrize("field", ['<input type="text" name="name">', '<input type="password" name="pw">',
                                   '<input type="tel" name="phone">', '<textarea name="m"></textarea>'])
def test_form_needing_user_info_is_not_submitted(field):
    html = f'<form action="/l" method="post">{field}<input type="submit" value="로그인"></form>'
    kind, why = pick_action(html, BASE)
    assert kind is None and "사용자 입력" in why


def test_prefers_accept_button_form_and_follows_redirect_pages():
    html = """<form action="/search"><input type="hidden" name="q" value=""><input type="submit" value="검색"></form>
              <form action="/ok"><input type="submit" value="Accept"></form>"""
    assert pick_action(html, BASE)[1][1] == "http://portal.example/ok"
    assert pick_action('<meta http-equiv="refresh" content="0; url=/p?a=1&amp;b=2">', BASE) == \
        ("follow", "http://portal.example/p?a=1&b=2")
    assert pick_action("<script>window.location.href='/next';</script>", BASE) == ("follow", "http://portal.example/next")
    assert pick_action("<div onclick='go()'>연결</div>", BASE)[0] is None


@pytest.mark.skipif(sys.platform != "win32", reason="probe_live 는 Windows 전용")
def test_portal_login_against_fake_portal():
    """가짜 포털: 확인 주소 → 302 → 동의 페이지(쿠키 발급) → POST(쿠키·체크 확인) → 인터넷 열림."""
    from netdiag.experimental import probe_live as pl
    state = {"open": False}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body=b"", headers=()):
            self.send_response(code)
            for k, v in headers:
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/connecttest.txt":
                if state["open"]:
                    return self._send(200, b"Microsoft Connect Test")
                return self._send(302, headers=[("Location", "/portal?from=check")])
            if self.path.startswith("/portal"):
                page = ('<html><body><form method="post" action="/accept"><input type="hidden" name="t" value="x1">'
                        '<input type="checkbox" name="agree">약관 동의<button>무료 Wi-Fi 연결</button></form>')
                return self._send(200, page.encode(), [("Set-Cookie", "sid=42; Path=/")])
            self._send(404)

        def do_POST(self):
            n = int(self.headers.get("Content-Length", 0))
            form = parse_qs(self.rfile.read(n).decode())
            if self.path == "/accept" and "sid=42" in (self.headers.get("Cookie") or "") \
                    and form.get("agree") == ["on"] and form.get("t") == ["x1"]:
                state["open"] = True
                return self._send(303, headers=[("Location", "/done")])
            self._send(403)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        check_url = f"http://127.0.0.1:{srv.server_port}/connecttest.txt"
        st, url = pl.connectivity("127.0.0.1", check_url=check_url)
        assert st == "portal" and url.endswith("/portal?from=check")
        ok, steps = pl.portal_login("127.0.0.1", url, {"max_steps": 6, "timeout_sec": 3, "recheck": 1},
                                    check=lambda: pl.connectivity("127.0.0.1", check_url=check_url)[0] == "ok")
        assert ok and state["open"]
        assert any(s.get("submit") for s in steps)
    finally:
        srv.shutdown()
