"""캡티브 포털(연결 후 '동의' 버튼만 누르면 되는 공공 Wi-Fi) 페이지 해석 (순수 함수, 실험).

자동으로 누르는 건 동의 버튼만 있는 form 뿐이다. 이름·전화번호·이메일·아이디·비밀번호처럼 사용자 정보를
넣어야 하는 칸이 있으면 누르지 않는다 (사용자 정보를 대신 넣지 않음). JavaScript 로만 동작하는 페이지도 못 누른다.
"""
import re
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urljoin

# 사용자가 직접 채워야 하는 입력 칸 (값이 미리 있어도 사용자 정보일 수 있어서 거절)
USER_INPUT_TYPES = {"text", "email", "tel", "password", "number", "search", "url", "date", "file"}
ACCEPT_WORDS = ("동의", "연결", "접속", "시작", "확인", "인터넷", "무료", "accept", "agree", "connect",
                "continue", "login", "log in", "start", "free", "ok", "go")


class _FormParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.forms, self.cur, self.meta_refresh, self.links = [], None, None, []
        self._text_target = None

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v if v is not None else "") for k, v in attrs}
        if tag == "form":
            self.cur = {"action": a.get("action", ""), "method": (a.get("method") or "get").lower(),
                        "inputs": [], "buttons": [], "blocked": []}
            self.forms.append(self.cur)
        elif tag == "meta" and a.get("http-equiv", "").lower() == "refresh":
            m = re.search(r"url\s*=\s*['\"]?([^'\";]+)", a.get("content", ""), re.I)
            if m:
                self.meta_refresh = m.group(1).strip()
        elif self.cur is None:
            return
        elif tag == "input":
            t = (a.get("type") or "text").lower()
            if t in ("submit", "image"):
                self.cur["buttons"].append({"name": a.get("name", ""), "value": a.get("value", ""),
                                            "label": a.get("value", "") or a.get("alt", "")})
            elif t in USER_INPUT_TYPES:
                self.cur["blocked"].append(t if not a.get("name") else f"{t}:{a['name']}")
            elif t != "reset" and t != "button":
                self.cur["inputs"].append({"type": t, "name": a.get("name", ""), "value": a.get("value", ""),
                                           "checked": "checked" in a})
        elif tag == "button":
            t = (a.get("type") or "submit").lower()
            if t == "submit":
                b = {"name": a.get("name", ""), "value": a.get("value", ""), "label": ""}
                self.cur["buttons"].append(b)
                self._text_target = b
        elif tag in ("textarea", "select"):
            self.cur["blocked"].append(tag)

    def handle_data(self, data):
        if self._text_target is not None:
            self._text_target["label"] += data.strip()

    def handle_endtag(self, tag):
        if tag == "button":
            self._text_target = None
        elif tag == "form":
            self.cur = None


def parse_page(html):
    """{'forms': [...], 'meta_refresh': url|None, 'js_redirect': url|None}"""
    p = _FormParser()
    try:
        p.feed(html)
        p.close()
    except Exception:
        pass
    m = re.search(r"(?:window\.|document\.|top\.)?location(?:\.href)?\s*=\s*['\"]([^'\"]+)['\"]", html)
    if not m:
        m = re.search(r"location\.(?:replace|assign)\(\s*['\"]([^'\"]+)['\"]", html)
    return {"forms": p.forms, "meta_refresh": p.meta_refresh and unescape(p.meta_refresh),
            "js_redirect": m and unescape(m.group(1))}


def _button_score(b):
    label = (b.get("label") or b.get("value") or "").lower()
    return 1 if any(w in label for w in ACCEPT_WORDS) else 0


def accept_form(form, page_url):
    """자동으로 제출해도 되는 form 이면 (method, url, fields 목록, 버튼 이름), 아니면 (None, 이유)."""
    if form["blocked"]:
        return None, f"사용자 입력 칸이 있음 ({', '.join(form['blocked'][:3])})"
    fields, radios = [], {}
    for i in form["inputs"]:
        if not i["name"]:
            continue
        if i["type"] == "checkbox":  # 약관 동의 체크
            fields.append((i["name"], i["value"] or "on"))
        elif i["type"] == "radio":
            if i["checked"] or i["name"] not in radios:
                radios[i["name"]] = i["value"]
        else:
            fields.append((i["name"], i["value"]))
    fields += list(radios.items())
    label = ""
    if form["buttons"]:
        b = max(form["buttons"], key=_button_score)
        if b["name"]:
            fields.append((b["name"], b["value"]))
        label = b["label"] or b["value"]
    return (form["method"] if form["method"] in ("get", "post") else "get",
            urljoin(page_url, form["action"] or page_url), fields, label), ""


def pick_action(html, page_url):
    """포털 페이지에서 다음 할 일. ('submit', (method, url, fields, label)) / ('follow', url) / (None, 이유)"""
    page = parse_page(html)
    reasons = []
    cands = []
    for f in page["forms"]:
        act, why = accept_form(f, page_url)
        if act:
            cands.append((max([_button_score(b) for b in f["buttons"]] or [0]), act))
        else:
            reasons.append(why)
    if cands:
        return "submit", max(cands, key=lambda c: c[0])[1]
    for k in ("meta_refresh", "js_redirect"):
        if page[k]:
            return "follow", urljoin(page_url, page[k])
    if reasons:
        return None, reasons[0]
    return None, "누를 form 이 없음 (JavaScript 로만 동작하는 페이지일 수 있음)"
