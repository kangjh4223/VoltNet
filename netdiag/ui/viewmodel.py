"""화면 표시 로직 (Qt 없음, 순수 파이썬). 판정은 하지 않고 Engine 이 준 결과를 '어떻게 보여 줄지'만 정한다.

- 구간 4칸: '이상' 칸은 판정 이름으로만 정한다 (배너와 어긋나지 않게). 지표 상태는 나머지 칸에만 쓴다.
- 문구에는 개발 용어(윈도우, p90 …)를 쓰지 않는다.
"""
from collections import deque
from dataclasses import dataclass

from netdiag.analysis.rules import (CONGESTION, DISCONNECTED, DNS, ISP, NORMAL, OWN_TRAFFIC, UNCERTAIN, WARMUP,
                                    WEAK_SIGNAL)
from netdiag.analysis.stats import rssi_value
from netdiag.config import measured_label, normalize_name
from netdiag.models import PingResult, SlowSample, TrafficSample
from netdiag.ui import text as T
from netdiag.ui import theme

# ---------------------------------------------------------------- 구간 4칸
SEGMENTS = (
    ("wifi", "Wi-Fi 신호", ("rssi_med",)),
    ("gw", "노트북 ↔ 공유기", ("gw_rtt_p90", "gw_loss_pct", "gw_jitter")),
    ("ext", "공유기 ↔ 인터넷", ("ext_rtt_p90", "ext_loss_pct")),
    ("dns", "DNS", ("dns_med", "dns_fail_pct")),
)
SEG_ORDER = [k for k, _, _ in SEGMENTS]
ISSUE_SEGMENT = {WEAK_SIGNAL: "wifi", CONGESTION: "gw", OWN_TRAFFIC: "gw", DISCONNECTED: "gw", ISP: "ext", DNS: "dns"}
# 고장 난 곳이 없는 판정은 '이상' 대신 다른 말로 (내 트래픽 포화를 Wi-Fi 고장으로 오해하지 않게)
ISSUE_LABEL = {OWN_TRAFFIC: ("내 사용량 많음", "warn")}   # 11-20: 하늘색(정보) → 주의(옅은 주황). 배너가 주황 '문제'라 맞춤.
                                                         # '이상'(굵은 주황 테두리)보다 한 단계 약하게: 고장이 아니라 내 사용량
DEFAULT_ISSUE = ("이상", "issue")
SEG_OF_METRIC = {"rssi_med": "wifi", "gw_rtt_p90": "gw", "gw_loss_pct": "gw", "gw_jitter": "gw",
                 "ext_rtt_p90": "ext", "ext_loss_pct": "ext", "tcp_med": "ext", "dns_med": "dns",
                 "dns_fail_pct": "dns", "bg_mbps": "bg"}
SEG_PHRASE = {"wifi": "신호", "gw": "공유기 구간", "ext": "인터넷 구간", "dns": "DNS", "bg": "내 사용량"}


@dataclass
class Segment:
    key: str
    title: str
    label: str
    tone: str          # ok | issue | busy | affected | warn | check | unknown | pending


def _seg_state(status, key, metrics):
    """구간의 지표 상태 -> 'bad' | 'ok' | 'unknown'."""
    levels = [status[m]["level"] for m in metrics if m in status]
    if key == "ext" and levels and all(lv == "unknown" for lv in levels) and "tcp_med" in status:
        levels = [status["tcp_med"]["level"]]            # 외부 ping 이 '모름'이면 TCP 로 대신 (설계 결정 9)
    if not levels or all(lv == "unknown" for lv in levels):
        return "unknown"
    return "bad" if any(lv in ("bad", "very_bad") for lv in levels) else "ok"


WEAK_PENDING = "신호 약해지는 중 (확인 중)"


def segments(verdict, status, detail=None, evidence=None, pending=None):
    """evidence: 판정 근거 지표. 복합·불확실은 근거 지표가 있는 칸을 '확인 필요'로 (배너 근거와 같게).
    pending: 원판정 (확정 전). 확정은 정상인데 원판정이 신호 약함이면 Wi-Fi 칸을 '약해지는 중'으로 (배너 경고와 같게)."""
    status, detail = status or {}, detail or {}
    states = {k: _seg_state(status, k, ms) for k, _, ms in SEGMENTS}
    if verdict == UNCERTAIN:
        flagged = {SEG_OF_METRIC.get(m) for m in evidence or []}
        if flagged - {None, "bg"}:
            states = {k: ("bad" if k in flagged else ("unknown" if st == "unknown" else "ok")) for k, st in states.items()}
    out = []
    if verdict in (None, WARMUP) or not status:
        return [Segment(k, t, "확인 중", "pending") for k, t, _ in SEGMENTS]
    issue = ISSUE_SEGMENT.get(verdict)
    for k, title, _ in SEGMENTS:
        st = states[k]
        if verdict == NORMAL:
            if k == "wifi" and pending == WEAK_SIGNAL:
                out.append(Segment(k, title, "약해지는 중 (확인 중)", "warn"))
            elif k == "wifi" and detail.get("weak_signal"):
                out.append(Segment(k, title, "약함 (영향 없음)", "warn"))
            else:
                out.append(Segment(k, title, "모름" if st == "unknown" else "정상", "unknown" if st == "unknown" else "ok"))
        elif issue is None:                               # 복합·불확실: '이상' 칸 없이 나쁜 칸만 '확인 필요'
            if st == "bad":
                out.append(Segment(k, title, "확인 필요", "check"))
            else:
                out.append(Segment(k, title, "모름" if st == "unknown" else "정상", "unknown" if st == "unknown" else "ok"))
        elif k == issue:
            label, tone = ISSUE_LABEL.get(verdict, DEFAULT_ISSUE)
            out.append(Segment(k, title, label, tone))
        elif SEG_ORDER.index(k) < SEG_ORDER.index(issue):  # 앞쪽 칸은 정상(또는 모름)
            out.append(Segment(k, title, "모름" if st == "unknown" else "정상", "unknown" if st == "unknown" else "ok"))
        else:                                             # 뒤쪽 칸: 지표가 나쁘면 앞 구간 영향
            if st == "bad":
                out.append(Segment(k, title, "앞 구간 영향", "affected"))
            else:
                out.append(Segment(k, title, "모름" if st == "unknown" else "정상", "unknown" if st == "unknown" else "ok"))
    return out


MARK_LABEL = {CONGESTION: "혼잡 감지", WEAK_SIGNAL: "신호 약함 감지", OWN_TRAFFIC: "내 사용량 많음",
              DISCONNECTED: "연결 끊김 감지", ISP: "인터넷 회선 문제 감지", DNS: "DNS 문제 감지",
              UNCERTAIN: "확인 필요", NORMAL: "정상 복귀"}


def mark_label(verdict):
    """그래프 세로선 라벨."""
    return MARK_LABEL.get(verdict, verdict)


# ---------------------------------------------------------------- 판정 배너
@dataclass
class Banner:
    kind: str          # warmup | normal | normal_warn | busy | problem | uncertain
    title: str
    sub: str
    warn: str = ""


def confirmed_detail(result):
    """원판정이 확정 판정과 같을 때만 원판정 상세를 쓴다 (히스테리시스로 아직 이전 판정이면 상세 없음)."""
    if result is None:
        return {}
    return result.raw.detail or {} if result.raw.label == result.verdict else {}


def weak_signal_line(detail):
    cur, base = detail.get("rx_rate"), detail.get("rx_rate_base")
    link = f" (수신 링크 {T.num(base)} → {T.num(cur)}Mbps)" if cur is not None and base is not None else ""
    return f"신호가 평소보다 약합니다{link}. 현재 응답 속도에는 영향이 없으나 대용량 전송은 느릴 수 있습니다."


def reason_sentence(verdict, evidence, detail=None):
    detail = detail or {}
    if verdict == OWN_TRAFFIC:
        return "이 노트북의 사용량 증가로 응답 지연"
    if verdict == ISP and detail.get("internet_down"):
        return "인터넷 구간 응답 없음"
    if verdict == DISCONNECTED:
        return "공유기 연결 거의 끊김"
    segs = []
    for m in evidence or []:
        s = SEG_OF_METRIC.get(m)
        if s and s not in segs:
            segs.append(s)
    n = len(evidence or [])
    if not segs:
        return "평소와 다른 지표 있음"
    where = "·".join(SEG_PHRASE[s] for s in segs)
    head = "신호 정상, " if verdict == CONGESTION else ""
    return f"{head}{where} 지표 {n}개 평소 범위 초과"


def banner(result, verdict_since=None, now=None, elapsed=None, warmup_sec=60):
    if result is None or result.verdict == WARMUP:
        # 11-22 (사용자 결정): 남은 초 없이 한 문장 (warmup_sec·elapsed 는 호출 쪽 호환으로 받기만)
        return Banner("warmup", "판정 중", "평소 상태와 비교할 측정값을 수집하고 있습니다.")
    v = result.verdict
    dur = f"{T.duration(now - verdict_since)}째" if verdict_since and now else ""
    detail = confirmed_detail(result)
    if v == NORMAL:
        if result.raw.label == WEAK_SIGNAL:       # 원판정은 신호 약함인데 아직 확정 전 (히스테리시스)
            return Banner("normal_warn", "정상", " · ".join(x for x in (dur and dur + " 유지", "응답 속도 평소 수준") if x),
                          warn=WEAK_PENDING)
        if detail.get("weak_signal"):
            return Banner("normal_warn", "정상", " · ".join(x for x in (dur and dur + " 유지", "응답 속도 평소 수준") if x),
                          warn=weak_signal_line(detail))
        if detail.get("busy"):
            return Banner("busy", "정상", " · ".join(x for x in (dur and dur + " 유지",
                                                                "데이터 전송 중이나 응답 속도 평소 수준") if x))
        return Banner("normal", "정상", " · ".join(x for x in (dur and dur + " 유지", "모든 구간 평소 범위 내") if x))
    conf = result.confidence          # 원판정이 확정 판정과 다르면 None (다른 판정의 확신도를 보여 주지 않게)
    evidence = result.raw.evidence if result.raw.label == v else []
    parts = [T.confidence(conf), f"{dur} 지속" if dur else "", reason_sentence(v, evidence, detail)]
    return Banner("uncertain" if v == UNCERTAIN else "problem", T.verdict_name(v), " · ".join(p for p in parts if p))


# ---------------------------------------------------------------- 그래프 머리말, 숫자 카드
def _base(baseline, m):
    return (baseline or {}).get(m) or {}


def badge(status, m):
    """-> (배지 모양, 글자). 사용량 지표(내 기기 트래픽)는 '나쁨' 대신 '많음'·'매우 많음' + 주의 모양 ('usage')."""
    lv = (status or {}).get(m, {}).get("level")
    if m in T.USAGE_METRICS and lv in T.USAGE_KO:
        return "usage", T.USAGE_KO[lv]
    return (lv or "unknown"), T.LEVEL_KO.get(lv or "unknown")


# Windows 알림 (11-23 사용자 결정: 백그라운드에서 돌 때 '지금 인터넷이 느립니다' 같은 쉬운 말로)
NOTICE_BODY = {
    WEAK_SIGNAL: "Wi-Fi 신호가 평소보다 약합니다.",
    CONGESTION: "노트북과 공유기 사이(Wi-Fi)가 평소보다 느립니다.",
    OWN_TRAFFIC: "이 노트북의 사용량이 많아 느려졌습니다.",
    ISP: "공유기 바깥 인터넷 회선이 평소보다 느립니다.",
    DNS: "주소 찾기(DNS)가 평소보다 느립니다.",
    UNCERTAIN: "여러 구간이 평소와 다릅니다.",
}


def verdict_notice(before, verdict):
    """판정이 바뀌었을 때 Windows 알림 (제목, 본문, 문제인지). 알릴 필요 없으면 None (판정 중, 처음 정상, 정상 유지)."""
    if verdict in (None, WARMUP):
        return None
    if verdict == NORMAL:
        if before in (None, NORMAL, WARMUP):
            return None
        return "인터넷이 다시 정상입니다", "모든 구간이 평소 범위로 돌아왔습니다.", False
    if verdict == DISCONNECTED:
        return "인터넷 연결이 끊겼습니다", "공유기와의 연결이 끊겼습니다.", True
    return "인터넷이 느립니다", f"{NOTICE_BODY.get(verdict, '평소와 다른 구간이 있습니다.')} 눌러서 자세히 보기", True


SUMMARY_ORDER = ("gw_rtt_p90", "ext_rtt_p90", "rssi_med", "dns_med", "gw_jitter", "gw_loss_pct", "ext_loss_pct",
                 "tcp_med", "bg_mbps")


def metrics_summary(status, warm=False):
    """좁은 창에서 접혀 있는 '측정 지표'의 한 줄 요약 (11-22 사용자 결정: 결과 위주로 보여 주고 근거는 펴서 봄).
    접혀 있어도 이상이 있으면 알 수 있게 평소보다 나쁜 지표 이름을 적는다. 반환: (글, 나쁜 지표가 있는지).
    판정 단계(나쁨/매우 나쁨)는 Engine 이 준 것 그대로 쓴다 (다시 계산하지 않음)."""
    if warm or not status:
        return "판정 중", False
    bad = [m for m in SUMMARY_ORDER if (status.get(m) or {}).get("level") in ("bad", "very_bad")]
    names = [T.METRIC_VIEW[m]["title"] for m in bad if m not in T.USAGE_METRICS and m in T.METRIC_VIEW]
    usage = [m for m in bad if m in T.USAGE_METRICS]
    parts = []
    if names:
        parts.append(f"평소보다 나쁨 {len(names)}개: " + ", ".join(names))
    if usage:
        parts.append("내 기기 트래픽 많음")
    return (" · ".join(parts) if parts else "모든 지표 평소 범위 내"), bool(names)


def value_color(badge_):
    """지표 카드의 상태 배지 대신 큰 숫자 색 (11-22): 정상 검정, 나쁨·많음 주황, 매우 나쁨·매우 많음 빨강, 모름 회색."""
    level, text = badge_
    if level == "usage":
        return theme.RED if text == T.USAGE_KO["very_bad"] else theme.ORANGE
    return {"bad": theme.ORANGE, "very_bad": theme.RED, "unknown": theme.FAINT}.get(level, theme.TEXT)


def graph_header(m, stats, status, baseline, window_sec=60):
    """-> (큰 값, 단위, 배지(level, 글자), 설명 줄).
    11-21: 설명 줄 앞의 '최근 1분 ·' 은 뺌 (네 그래프 모두 같은 말 반복). 숫자가 무슨 값인지는 ⓘ (graph_detail)."""
    v = (stats or {}).get(m)
    unit = T.METRIC_VIEW[m]["unit"]
    b = _base(baseline, m)
    if m == "rssi_med":
        sub = f"평소 {T.with_unit(b.get('median'), 'dBm')}"
    else:
        sub = f"평소 {T.with_unit(b.get('median'), unit)}"
        if b.get("p90") is not None:
            sub += f" (보통 {T.with_unit(b.get('p90'), unit)} 이하)"
    return T.num(v), unit, badge(status, m), sub


def graph_detail(m, window_sec=60):
    """큰 그래프 ⓘ 의 굵은 줄: 큰 숫자가 무슨 값인지 (선의 마지막 점과 다를 수 있어서)."""
    recent = T.recent_label(window_sec)
    if m.endswith("rtt_p90"):
        return f"현재 값: {recent} 중 느린 편의 응답 시간"
    return f"현재 값: {recent}의 중앙값"


def cards(stats, status, baseline, cfg, availability=None):
    """숫자 카드 5개 -> [{key, title, value, badge, sub, detail}].
    sub: 카드에 보이는 짧은 줄 ('평소 …' 비교 하나). detail: ⓘ 툴팁에 덧붙일 자세한 내용 (손실 개수, 판정 기준) 또는 None."""
    stats, status, availability = stats or {}, status or {}, availability or {"gw": True, "ext": True}
    recent = T.recent_label(cfg.get("window_sec", 60))
    out = []

    def add(m, sub, detail=None):
        lv, lt = badge(status, m)
        out.append({"key": m, "title": T.METRIC_VIEW[m]["title"], "value": T.with_unit(stats.get(m), " " + T.METRIC_VIEW[m]["unit"]),
                    "badge": (lv, lt), "sub": sub, "detail": detail})

    j = _base(baseline, "gw_jitter")
    add("gw_jitter", f"평소 보통 {T.with_unit(j.get('p90'), 'ms')} 이하" if availability.get("gw", True)
        else "공유기 ping 차단됨")
    sent, loss = stats.get("gw_sent"), stats.get("gw_loss_pct")
    detail = f"현재: {recent} {sent}개 중 {round(sent * loss / 100)}개 손실" if sent and loss is not None else None
    if not availability.get("gw", True):
        sub, detail = "공유기 ping 차단됨", None
    elif sent and loss is not None:
        sub = f"평소 {T.with_unit(_base(baseline, 'gw_loss_pct').get('median'), '%')}"   # 개수는 ⓘ 에 (칸 띠가 보여 줌)
    else:
        sub = "응답 수집 중"
    add("gw_loss_pct", sub, detail)
    abs_ = cfg["metrics"]["ext_loss_pct"]["bad"]["abs"]
    if availability.get("ext", True):
        add("ext_loss_pct", f"평소 {T.with_unit(_base(baseline, 'ext_loss_pct').get('median'), '%')}",
            f"평소보다 {abs_:g}%p 이상 증가 시 '나쁨'")
    else:
        add("ext_loss_pct", "외부 ping 비교 불가 · TCP 연결로 대신 판정")
    thr = cfg["metrics"]["bg_mbps"]["bad"]["value"]
    add("bg_mbps", f"많음 기준 {thr:g}Mbps")                # 모든 카드가 최근 1분 값이라 '최근 1분' 은 반복이라 뺌
    add("tcp_med", f"평소 {T.with_unit(_base(baseline, 'tcp_med').get('median'), 'ms')}")
    return out


def card_refs(baseline, cfg):
    """숫자 카드 작은 그래프의 점선: 카드 설명 줄과 같은 값 -> {지표: 값 또는 None}.
    판정 경계를 화면에서 다시 계산하지 않는다 (판정은 analysis/ 만). 지터 = 평소 보통(p90), TCP = 평소(중앙값),
    배경 트래픽 = '많음 기준'(thresholds.json bg_mbps.bad.value)."""
    return {"gw_jitter": _base(baseline, "gw_jitter").get("p90"),
            "tcp_med": _base(baseline, "tcp_med").get("median"),
            "bg_mbps": cfg["metrics"]["bg_mbps"]["bad"]["value"]}


# ---------------------------------------------------------------- 조치 전후 비교
def snapshot(result):
    """조치 전후 비교에 쓸 결과 요약."""
    if result is None or result.verdict == WARMUP:
        return None
    ev = result.raw.evidence if result.raw.label == result.verdict else []
    return {"verdict": result.verdict, "evidence": list(ev), "stats": dict(result.stats)}


def before_after(before, after):
    """'조치 전: Wi-Fi 혼잡·간섭 → 조치 후: 정상 (공유기 RTT 48ms → 13ms)'."""
    if not before or not after:
        return None
    line = f"조치 전: {T.verdict_name(before['verdict'])} → 조치 후: {T.verdict_name(after['verdict'])}"
    keys = [m for m in before.get("evidence", []) if m != "bg_mbps" and m in T.METRIC_VIEW] or \
           [m for m in before.get("evidence", []) if m in T.METRIC_VIEW]
    if keys:
        m = keys[0]
        v1, v2 = before["stats"].get(m), after["stats"].get(m)
        if v1 is not None and v2 is not None:
            u = T.METRIC_VIEW[m]["unit"]
            line += f" ({T.METRIC_VIEW[m]['title']} {T.num(v1)}{u} → {T.num(v2)}{u})"
    return line


# ---------------------------------------------------------------- 시작 화면
def baseline_rows(overview, current_name=None):
    """시작 화면 표의 줄. 즐겨찾기(그 안은 최근 순) → '현재 위치' 기준 → 나머지(최근 순)."""
    rows = []
    for b in overview:
        gw = (b["stats"].get("gw_rtt_p90") or {}).get("median")
        ext = (b["stats"].get("ext_rtt_p90") or {}).get("median")
        rows.append({"name": b["name"], "current": b["name"] == current_name, "favorite": bool(b.get("favorite")),
                     "measured": measured_label(b.get("measured_at"), b.get("time_slot")),   # '· 10분' 은 늘 같아서 뺌
                     "locked": bool(b.get("experiment_sessions")),     # 실험에 쓰인 기준: 교체·지우기 안 됨
                     "usual": f"{T.with_unit(gw, 'ms')} / {T.with_unit(ext, 'ms')}",
                     "wifi": b.get("ssid") or "-"})
    return sorted(rows, key=lambda r: (not r["favorite"], not r["current"]))   # 안정 정렬: 묶음 안의 최근 순은 그대로


# ---------------------------------------------------------------- 큰 그래프 세로축
# 11-20: 예전엔 응답 시간 0~80ms·DNS 0~60ms 고정이라 평소 12ms 인 공유기 RTT 가 아래 1/4 에 눌려 보였다.
# 위쪽 끝 = max(평소 범위 위쪽(p90) x 2.5, 보이는 값 최대 x 1.25, 최소값) 을 10 단위로 올림.
# 평소 범위 띠와 같은 숫자(기준 p90)만 쓰고 판정 경계는 화면에서 다시 계산하지 않는다.
GRAPH_TOP_BASE = 2.5
GRAPH_TOP_DATA = 1.25
GRAPH_TOP_MIN = 20.0


def graph_top(ys, base_p90=None, floor=GRAPH_TOP_MIN):
    """큰 그래프(응답 시간·DNS)의 세로축 위쪽 끝."""
    import math
    top = max([floor] + [v * GRAPH_TOP_DATA for v in ys if v is not None]
              + ([base_p90 * GRAPH_TOP_BASE] if base_p90 else []))
    return math.ceil(top / 10 - 1e-9) * 10


# 신호 세기(dBm) 그래프 범위. 11-20: -90~-30 고정은 위쪽 1/3 이 늘 비었음 (판정 신호값 = 신호%/2-100 이라 -50 이 최고).
# 위쪽 = max(-45, 보이는 값 최대 + 3), 아래쪽 = min(평소 값 - 20, 보이는 값 최소 - 5) 를 5 단위로 (집 -52.5 -> -75~-45).
# 기준이 없으면(기준 측정 중) 평소 값 대신 -65 -> -85~-45.
SIGNAL_TOP = -45.0
SIGNAL_SPAN = 20.0
SIGNAL_REF = -65.0


def signal_range(ys, base_median=None):
    """신호 세기 그래프의 (아래, 위)."""
    import math
    vals = [v for v in ys if v is not None]
    ref = base_median if base_median is not None else SIGNAL_REF
    lo = min([ref - SIGNAL_SPAN] + [v - 5 for v in vals])
    hi = max([SIGNAL_TOP] + [v + 3 for v in vals])
    return math.floor(lo / 5 + 1e-9) * 5, math.ceil(hi / 5 - 1e-9) * 5


HOME_ROWS = 5      # 시작 화면 '저장된 기준' 표의 한 페이지 줄 수
PAGE_BUTTONS = 5   # 페이지 번호 버튼은 최대 이만큼 (지금 페이지가 가운데 오게 밀림)


def filter_rows(rows, query):
    """시작 화면 표 검색: 기준점 이름에 검색어가 들어간 줄만 (대소문자·앞뒤 공백 무시). 빈 검색어면 그대로."""
    q = (query or "").strip().lower()
    return [r for r in rows if q in r["name"].lower()] if q else list(rows)


def page_rows(rows, page=1, size=HOME_ROWS):
    """-> (이 페이지의 줄, 실제 페이지 번호(1부터, 범위 안으로 당김), 전체 페이지 수).
    순서는 baseline_rows 그대로라 즐겨찾기·현재 위치가 앞 페이지에 온다. 줄이 줄면(숨기기) 마지막 페이지로 당긴다."""
    pages = max(1, -(-len(rows) // size))
    page = min(max(1, page), pages)
    return list(rows[(page - 1) * size: page * size]), page, pages


def page_buttons(page, pages, count=PAGE_BUTTONS):
    """보여 줄 페이지 번호들 (예: 7쪽 중 5쪽 -> [3, 4, 5, 6, 7])."""
    start = min(max(1, page - count // 2), max(1, pages - count + 1))
    return list(range(start, min(pages, start + count - 1) + 1))


def name_hint(name, known):
    """기준점 이름 입력칸 바로 아래 한 줄 안내 -> (종류, 글자) 또는 None.
    known: {이름: 실험에 쓰였는지}. 실험에 쓰인 기준점은 교체가 안 돼서(설계 결정 2) 다른 이름을 쓰게 하고 ('blocked'),
    그냥 같은 이름이면 측정이 끝나면 예전 기록이 바뀐다고 알려 줌 ('replace')."""
    name = normalize_name(name or "")
    if not name or name not in known:
        return None
    if known[name]:
        return "blocked", "실험에 사용된 기준점입니다. 다른 이름을 입력하세요."
    return "replace", "같은 이름의 기준점이 있습니다. 측정이 끝나면 기존 기록이 교체됩니다."


def baseline_choices(overview, auto_name=None, ssid=None):
    """시작 화면 '비교 기준' 드롭다운: [(표시 문구, 기준 이름 또는 None)].
    같은 Wi-Fi 기준 먼저 (자동으로 고른 것에 '자동' 표시), 다른 Wi-Fi 기준은 뒤에 '다른 Wi-Fi' 표시.
    각 묶음 안에서는 즐겨찾기 먼저 (자동 선택 자체는 즐겨찾기와 무관).
    같은 Wi-Fi 기준이 없으면 맨 앞에 '일반 기준값' (None = 기준 없이 진단)."""
    fav_first = sorted(overview, key=lambda b: not b.get("favorite"))        # 각 묶음 안에서 즐겨찾기 먼저
    same = [b for b in fav_first if ssid and b.get("ssid") == ssid]
    other = [b for b in fav_first if b not in same]
    out = [] if same else [("일반 기준값 (이 Wi-Fi 의 기준 없음)", None)]
    for b in same:
        tag = " · 자동" if b["name"] == auto_name else ""
        out.append((f"{b['name']} ({measured_label(b.get('measured_at'), b.get('time_slot'))}{tag})", b["name"]))
    for b in other:
        out.append((f"{b['name']} (다른 Wi-Fi)", b["name"]))
    return out


OTHER_WIFI_WARN = "선택한 기준점은 현재 Wi-Fi 와 다른 네트워크에서 측정되었습니다. 비교 결과 해석에 주의하세요."


def other_wifi(name, ssid_of, current_ssid):
    """비교 기준으로 고른 기준점이 지금 Wi-Fi 와 다른 곳에서 잰 것인지 (둘 다 알 때만). 시작 화면 주의 줄 (11-22)."""
    if not name or not current_ssid:
        return False
    measured = (ssid_of or {}).get(name)
    return bool(measured) and measured != current_ssid


def diag_desc(name, no_match=False):
    """시작 화면 '진단 시작' 설명 한 문장 (11-21: 대화체 -> 간결한 합니다체)."""
    if name:                                     # 고른 기준점 이름은 바로 아래 안내 줄·드롭다운에 보임
        return "선택한 기준점과 현재 네트워크 상태를 비교하여 성능 저하 구간을 진단합니다."
    if no_match:
        return "이 네트워크의 기준점이 없어 <b>일반 기준값</b>과 비교합니다 (정확도 낮음)."
    return "<b>일반 기준값</b>과 비교하여 진단합니다 (정확도 낮음)."


def match_text(match, info):
    b = (match or {}).get("baseline")
    ssid = info.ssid if info and info.ssid else None
    if b and match.get("exact"):
        return "ok", f"현재 네트워크와 일치하는 기준점: {b['name']}"     # Wi-Fi 이름은 머리글에
    if b:
        when = measured_label(b.get("measured_at") / 1000 if b.get("measured_at") else None, b.get("time_slot"))
        return "warn", f"같은 Wi-Fi({ssid})의 기준점이 있으나 측정 시간대가 다릅니다: {b['name']} ({when})"
    if not ssid:                                 # 11-22: '현재 네트워크(현재 네트워크)' 처럼 겹쳐 나왔음
        return "none", "Wi-Fi 에 연결되어 있지 않아 일치하는 기준점을 찾을 수 없습니다 (일반 기준값으로 진단 가능)."
    return "none", f"현재 네트워크({ssid})와 일치하는 기준점이 없습니다 (일반 기준값으로 진단 가능)."


# ---------------------------------------------------------------- 실시간 그래프 버퍼
class Series:
    """최근 horizon 초의 (시각, 값). None 값은 손실 눈금으로."""

    def __init__(self, horizon=180):
        self.horizon = horizon
        self.points = deque()
        self.losses = deque()

    def add(self, ts, value):
        (self.losses if value is None else self.points).append((ts, value))

    def prune(self, now):
        for d in (self.points, self.losses):
            while d and d[0][0] < now - self.horizon:
                d.popleft()

    def xy(self, now):
        self.prune(now)
        return [t - now for t, _ in self.points], [v for _, v in self.points]

    def loss_x(self, now):
        return [t - now for t, _ in self.losses]

    def clear(self):
        self.points.clear()
        self.losses.clear()


PING_STRIP = 60     # 손실률 카드의 칸 띠: 최근 ping 개수 (1분 윈도우에 약 60개)


class LiveSeries:
    """tick 이벤트의 측정값 -> 큰 그래프 4개 (공유기·외부 RTT 는 응답마다, 신호·DNS 는 5초마다)
    + 숫자 카드의 작은 그래프 (배경 트래픽 1초, TCP 5초, 공유기 지터는 판정마다의 1분 값)
    + 손실률 카드의 칸 띠 (최근 ping 60개의 응답/손실)."""

    def __init__(self, rssi_src="signal_pct", horizon=180):
        self.rssi_src = rssi_src
        self.s = {m: Series(horizon) for m in ("gw_rtt_p90", "ext_rtt_p90", "rssi_med", "dns_med",
                                                "gw_jitter", "bg_mbps", "tcp_med")}
        self.pings = {"gw": deque(maxlen=PING_STRIP), "ext": deque(maxlen=PING_STRIP)}   # True = 응답, False = 손실
        self.marks = deque()            # (시각, 판정) 판정 변경 세로선
        self.changes = deque()          # (시각, 문제인지) 확정 판정이 바뀐 시각 -> 문제 판정 구간
        self.horizon = horizon

    def feed(self, items):
        for x in items:
            if isinstance(x, PingResult):
                # 그래프는 공유기·외부(8.8.8.8) ping 만. 11-27: config-v5 의 통신사 DNS('isp')·다른 통신사 DNS('peer:…') ping 이
                # '공유기가 아니면 외부'로 들어가 외부 RTT 선·손실 점에 섞였음 (그 지표는 아직 화면에 안 보여 줌)
                if x.target not in ("gw", "ext"):
                    continue
                self.s["gw_rtt_p90" if x.target == "gw" else "ext_rtt_p90"].add(x.ts, x.rtt_ms)
                if x.target in self.pings:
                    self.pings[x.target].append(x.rtt_ms is not None)
            elif isinstance(x, SlowSample):
                r = rssi_value(x, self.rssi_src)
                if r is not None:
                    self.s["rssi_med"].add(x.ts, r)
                if x.dns_ok is not None:
                    self.s["dns_med"].add(x.ts, x.dns_ms if x.dns_ok else None)
                if x.tcp_ok is not None:
                    self.s["tcp_med"].add(x.ts, x.tcp_ms if x.tcp_ok else None)
            elif isinstance(x, TrafficSample):
                if x.rx_kbps is not None or x.tx_kbps is not None:      # 판정의 bg_mbps 와 같은 계산 (수신+송신)
                    self.s["bg_mbps"].add(x.ts, ((x.rx_kbps or 0) + (x.tx_kbps or 0)) / 1000.0)

    def feed_window(self, ts, stats):
        """5초 판정마다: 공유기 지터는 1초 값이 들쭉날쭉해서, 카드 숫자와 같은 '최근 1분 값'의 흐름을 그린다."""
        v = (stats or {}).get("gw_jitter")
        if v is not None:
            self.s["gw_jitter"].add(ts, v)

    def mark(self, ts, verdict):
        self.marks.append((ts, verdict))

    def marks_x(self, now):
        while self.marks and self.marks[0][0] < now - self.horizon:
            self.marks.popleft()
        return [(t - now, v) for t, v in self.marks]

    def verdict(self, ts, verdict):
        """확정 판정이 바뀔 때마다. '정상'(신호 경고 포함)·'판정 중'이 아니면 문제."""
        self.changes.append((ts, verdict not in (NORMAL, WARMUP)))

    def spans_x(self, now):
        """문제 판정 구간 [(시작, 끝)] (지금 기준 초, -horizon..0). 문제에서 다른 문제로 바뀌면 이어지고,
        아직 문제면 '지금'(0)까지. 그래프 왼쪽 끝 이전에 시작한 구간은 왼쪽 끝부터."""
        lo = now - self.horizon
        while len(self.changes) > 1 and self.changes[1][0] <= lo:   # 왼쪽 끝 직전 상태 하나는 남김
            self.changes.popleft()
        spans, start = [], None
        for t, problem in self.changes:
            if problem and start is None:
                start = t
            elif not problem and start is not None:
                spans.append((start, t))
                start = None
        if start is not None:
            spans.append((start, now))
        return [(max(a, lo) - now, b - now) for a, b in spans if b > lo]

    def clear(self):
        for s in self.s.values():
            s.clear()
        for d in self.pings.values():
            d.clear()
        self.marks.clear()
        self.changes.clear()
