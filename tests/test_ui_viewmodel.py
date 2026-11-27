"""화면 표시 로직 (Qt 없이). 구간 4칸은 판정 이름으로 '이상' 칸을 정하고, 문구에 개발 용어가 없어야 한다."""
import time

import pytest

from netdiag.analysis.analyzer import WindowResult
from netdiag.analysis.rules import (CONGESTION, DISCONNECTED, DNS, ISP, NORMAL, OWN_TRAFFIC, UNCERTAIN, WARMUP,
                                    WEAK_SIGNAL, Verdict, diagnose)
from netdiag.analysis.status import evaluate
from netdiag.config import load_config
from netdiag.models import NetworkInfo, PingResult, SlowSample, TrafficSample
from netdiag.ui import text as T
from netdiag.ui import viewmodel as VM

CFG = load_config()
BASE = {
    "gw_rtt_p90": {"median": 3, "p90": 6}, "gw_loss_pct": {"median": 0, "p90": 0},
    "gw_jitter": {"median": 1, "p90": 2}, "ext_rtt_p90": {"median": 33, "p90": 48},
    "ext_loss_pct": {"median": 0, "p90": 0}, "rssi_med": {"median": -52, "p90": -52},
    "dns_med": {"median": 15, "p90": 22}, "tcp_med": {"median": 36, "p90": 45},
    "rx_rate_med": {"median": 1201, "p90": 1201},
}
OK_STATS = {"gw_rtt_p90": 5, "gw_loss_pct": 0, "gw_jitter": 1, "ext_rtt_p90": 40, "ext_loss_pct": 0,
            "rssi_med": -53, "dns_med": 16, "dns_fail_pct": 0, "tcp_med": 38, "bg_mbps": 0.4, "connected": True,
            "gw_sent": 60, "ext_sent": 60}


def _res(avail=None, **over):
    stats = {**OK_STATS, **over}
    status = evaluate(stats, BASE, CFG, avail)
    raw = diagnose(stats, status, CFG, avail)
    return WindowResult(1000.0, stats, status, raw, raw.label, raw.confidence, True, None, raw.reasons(status))


def _labels(segs):
    return [(s.key, s.label) for s in segs]


# ---------------------------------------------------------------- 구간 4칸
def test_segments_issue_comes_from_verdict():
    r = _res(gw_rtt_p90=48, gw_loss_pct=7, gw_jitter=14, ext_rtt_p90=92)       # 혼잡 + 외부도 나빠짐
    assert r.verdict == CONGESTION
    assert _labels(VM.segments(r.verdict, r.status)) == [
        ("wifi", "정상"), ("gw", "이상"), ("ext", "앞 구간 영향"), ("dns", "정상")]


def test_own_traffic_segment_says_my_usage_not_broken():
    """내 트래픽 포화는 고장 난 곳이 없으니 '이상' 대신 '내 사용량 많음'."""
    r = _res(bg_mbps=17, gw_rtt_p90=25, ext_rtt_p90=120)
    assert r.verdict == OWN_TRAFFIC
    segs = VM.segments(r.verdict, r.status)
    assert _labels(segs) == [("wifi", "정상"), ("gw", "내 사용량 많음"), ("ext", "앞 구간 영향"), ("dns", "정상")]
    assert segs[1].tone == "warn" and all(s.label != "이상" for s in segs)     # 주의 모양 (고장 '이상'보다 약하게)


@pytest.mark.parametrize("verdict, issue", [
    (WEAK_SIGNAL, "wifi"), (CONGESTION, "gw"), (DISCONNECTED, "gw"), (ISP, "ext"), (DNS, "dns")])
def test_issue_segment_mapping(verdict, issue):
    segs = VM.segments(verdict, {m: {"level": "ok"} for m in OK_STATS if m in CFG["metrics"]})
    marked = [s.key for s in segs if s.label == "이상"]
    assert marked == [issue]                    # 지표가 모두 정상이어도 판정이 정한 칸만 '이상'


def test_segments_before_issue_never_show_problem():
    status = {m: {"level": "ok"} for m in CFG["metrics"]}
    status["rssi_med"] = {"level": "bad"}           # 회선 판정인데 신호 지표가 나쁨 -> 앞 칸은 정상으로
    status["ext_rtt_p90"] = {"level": "bad"}
    assert _labels(VM.segments(ISP, status))[:2] == [("wifi", "정상"), ("gw", "정상")]


def test_segments_normal_unknown_uncertain_warmup():
    r = _res(rssi_med=-70)                          # 신호만 나쁨 -> 정상 + 신호 경고
    assert r.verdict == NORMAL
    assert _labels(VM.segments(r.verdict, r.status, VM.confirmed_detail(r)))[0] == ("wifi", "약함 (영향 없음)")
    r = _res(avail={"gw": True, "ext": False}, ext_rtt_p90=None, ext_loss_pct=None)
    segs = VM.segments(r.verdict, r.status)
    assert ("ext", "정상") in _labels(segs)          # 외부 ping '모름'이면 TCP 로 대신 판단
    r = _res(avail={"gw": False, "ext": True})
    assert ("gw", "모름") in _labels(VM.segments(r.verdict, r.status))
    r = _res(tcp_med=200)                           # 복합·불확실: '이상' 없이 '확인 필요'
    assert r.verdict == UNCERTAIN
    assert _labels(VM.segments(r.verdict, r.status, evidence=r.raw.evidence)) == [
        ("wifi", "정상"), ("gw", "정상"), ("ext", "확인 필요"), ("dns", "정상")]
    assert all(s.label == "확인 중" for s in VM.segments(WARMUP, {}))


# ---------------------------------------------------------------- 배너
def test_banner_kinds():
    w = VM.banner(None, elapsed=20, warmup_sec=60)
    assert w.kind == "warmup" and w.sub == "평소 상태와 비교할 측정값을 수집하고 있습니다."
    r = _res(gw_rtt_p90=48, gw_loss_pct=7, gw_jitter=14)
    b = VM.banner(r, verdict_since=948, now=1000)
    assert (b.kind, b.title) == ("problem", CONGESTION)
    assert b.sub == "근거 충분 · 52초째 지속 · 신호 정상, 공유기 구간 지표 3개 평소 범위 초과"
    assert VM.banner(_res(), 900, 1000).kind == "normal"
    weak = _res(rssi_med=-70)
    weak.raw.detail.update(rx_rate=360, rx_rate_base=1201)
    b = VM.banner(weak, 900, 1000)
    assert b.kind == "normal_warn" and "1201 → 360Mbps" in b.warn
    assert VM.banner(_res(bg_mbps=17), 900, 1000).kind == "busy"
    assert "사용량" in VM.banner(_res(bg_mbps=17, gw_rtt_p90=25), 900, 1000).sub


def test_banner_lagging_verdict_hides_confidence_and_detail():
    raw = Verdict(CONGESTION, "높음", ["gw_rtt_p90"], {})
    lag = WindowResult(1000, {}, {}, raw, NORMAL, None)          # 원판정은 혼잡인데 아직 확정은 정상
    b = VM.banner(lag, 900, 1000)
    assert b.kind == "normal" and "높음" not in b.sub
    raw2 = Verdict(NORMAL, None, [], {"weak_signal": True})
    assert VM.confirmed_detail(WindowResult(1000, {}, {}, raw2, CONGESTION, None)) == {}


# ---------------------------------------------------------------- 머리말, 카드, 조치 전후
def test_graph_header_and_cards_use_plain_words():
    r = _res(gw_rtt_p90=48)
    value, unit, (lv, lt), sub = VM.graph_header("gw_rtt_p90", r.stats, r.status, BASE)
    assert (value, unit, lt) == ("48", "ms", "매우 나쁨") and sub == "평소 3.0ms (보통 6.0ms 이하)"
    assert VM.graph_header("rssi_med", r.stats, r.status, BASE)[3] == "평소 -52dBm"     # 11-21: '최근 1분 ·' 은 ⓘ 로
    assert VM.graph_detail("gw_rtt_p90") == "현재 값: 최근 1분 중 느린 편의 응답 시간"
    assert VM.graph_detail("dns_med", 20) == "현재 값: 최근 20초의 중앙값"
    cs = {c["key"]: c for c in VM.cards(_res(gw_loss_pct=6.7).stats, None, BASE, CFG)}
    assert cs["gw_loss_pct"]["sub"] == "평소 0.0%"                              # 짧게: 평소 비교 하나
    assert cs["gw_loss_pct"]["detail"] == "현재: 최근 1분 60개 중 4개 손실"   # 개수는 ⓘ 에
    assert cs["ext_loss_pct"]["sub"] == "평소 0.0%"
    assert cs["ext_loss_pct"]["detail"] == "평소보다 4%p 이상 증가 시 '나쁨'"
    assert cs["bg_mbps"]["sub"] == "많음 기준 3Mbps" and cs["bg_mbps"]["detail"] is None
    blocked = {c["key"]: c for c in VM.cards({}, {}, BASE, CFG, {"gw": False, "ext": False})}
    assert "차단" in blocked["gw_jitter"]["sub"] and "TCP" in blocked["ext_loss_pct"]["sub"]


def test_before_after_line():
    before = VM.snapshot(_res(gw_rtt_p90=48, gw_loss_pct=7, gw_jitter=14))
    after = VM.snapshot(_res(gw_rtt_p90=13))
    assert VM.before_after(before, after) == "조치 전: Wi-Fi 혼잡·간섭 → 조치 후: 정상 (공유기 RTT 48ms → 13ms)"
    traffic = VM.snapshot(_res(bg_mbps=17, gw_rtt_p90=25, ext_rtt_p90=120))
    assert "(공유기 RTT 25ms" in VM.before_after(traffic, after)        # 배경 트래픽보다 응답 지표를 보여 줌
    assert VM.before_after(VM.snapshot(_res()), after) == "조치 전: 정상 → 조치 후: 정상"
    assert VM.before_after(None, after) is None and VM.snapshot(None) is None


def test_baseline_rows_and_match_text():
    ts = time.mktime((2026, 11, 15, 14, 0, 0, 0, 0, -1))
    ov = [{"name": "도서관-오후-평일", "ssid": "LIB_WiFi", "duration_sec": 599, "measured_at": ts, "time_slot": "오후",
           "stats": BASE, "experiment_sessions": [15]}]
    [row] = VM.baseline_rows(ov, current_name="도서관-오후-평일")
    assert row["measured"] == "11/15 오후 측정" and row["usual"] == "3.0ms / 33ms" and row["current"]
    assert row["locked"] is True
    info = NetworkInfo(ssid="LIB_WiFi")
    assert VM.match_text({"baseline": {"name": "도서관-오후-평일"}, "exact": True}, info)[1] == \
        "현재 네트워크와 일치하는 기준점: 도서관-오후-평일"
    assert VM.match_text({"baseline": {"name": "x"}, "exact": False}, info)[0] == "warn"
    assert VM.match_text({"baseline": None}, info)[0] == "none"


def test_no_dev_terms_in_visible_text():
    texts = []
    for over in ({}, {"gw_rtt_p90": 48, "gw_loss_pct": 7, "gw_jitter": 14}, {"rssi_med": -70},
                 {"bg_mbps": 17}, {"bg_mbps": 17, "gw_rtt_p90": 25}, {"tcp_med": 200}, {"ext_rtt_p90": 200},
                 {"rssi_med": -80}, {"dns_med": 300}):
        r = _res(**over)
        b = VM.banner(r, 900, 1000)
        texts += [b.title, b.sub, b.warn] + [s.label for s in VM.segments(r.verdict, r.status, VM.confirmed_detail(r))]
        for m in ("gw_rtt_p90", "ext_rtt_p90", "rssi_med", "dns_med"):
            texts += [str(x) for x in VM.graph_header(m, r.stats, r.status, BASE)[:2]] + [VM.graph_header(m, r.stats, r.status, BASE)[3]]
        for c in VM.cards(r.stats, r.status, BASE, CFG):
            texts += [c["title"], c["value"], c["sub"], c["badge"][1]]
    texts.append(VM.banner(None).sub)
    joined = "\n".join(t for t in texts if t)
    for term in T.DEV_TERMS:
        assert term not in joined, term


# ---------------------------------------------------------------- 그래프 버퍼, 문구 형식
def test_live_series():
    ls = VM.LiveSeries(horizon=180)
    ls.feed([PingResult("gw", 1, 100.0, 3.0), PingResult("gw", 2, 101.0, None), PingResult("ext", 1, 100.5, 40.0),
             SlowSample(ts=100.0, rssi_dbm=-39, signal_pct=60, dns_ms=None, dns_ok=False)])
    assert ls.s["gw_rtt_p90"].xy(110.0) == ([-10.0], [3.0]) and ls.s["gw_rtt_p90"].loss_x(110.0) == [-9.0]
    assert ls.s["rssi_med"].xy(110.0)[1] == [-70.0]                 # 신호 % 환산값 (설계 결정 15)
    assert ls.s["dns_med"].loss_x(110.0) == [-10.0]
    ls.mark(105.0, CONGESTION)
    assert ls.marks_x(110.0) == [(-5.0, CONGESTION)]
    assert ls.s["gw_rtt_p90"].xy(400.0) == ([], [])                  # 3분 지나면 지움


def test_text_formats():
    assert T.duration(52) == "52초" and T.duration(200) == "3분 20초" and T.duration(3700) == "1시간 1분"
    assert T.clock(200) == "03:20" and T.signal_label(93) == "양호" and T.signal_label(55) == "보통"
    assert T.network_line(NetworkInfo(ssid="LIB_WiFi", band="2.4 GHz", channel=6), {"signal_pct": 80}) == \
        "LIB_WiFi · 2.4GHz · 채널 6 · 신호 양호"
    assert "확인 실패" in T.network_line(None)


# ---------------------------------------------------------------- 신호가 약해지는 중 (확정 전)
def test_weak_signal_pending_flow_through_hysteresis():
    """원판정이 '신호 약함'인데 확정은 아직 '정상'이면 '약해지고 있어요 (확인 중)', 3번 연속이면 '신호 약함'으로."""
    from netdiag.analysis.hysteresis import Hysteresis
    h = Hysteresis(CFG["hysteresis_n"])
    seq = [_res(rssi_med=-70), _res(rssi_med=-76), _res(rssi_med=-76), _res(rssi_med=-76)]
    shown = []
    for r in seq:
        confirmed, changed, prev = h.update(r.raw.label)
        res = WindowResult(1000.0, r.stats, r.status, r.raw, confirmed, r.raw.confidence if confirmed == r.raw.label
                           else None, changed, prev)
        b = VM.banner(res, 900, 1000)
        segs = VM.segments(res.verdict, res.status, VM.confirmed_detail(res), pending=res.raw.label)
        shown.append((b.title, b.warn, segs[0].label))
    assert shown[0][0] == NORMAL and shown[0][1].startswith("신호가 평소보다 약합니다") and shown[0][2] == "약함 (영향 없음)"
    for title, warn, wifi in shown[1:3]:                         # 확정 전 두 번
        assert (title, warn, wifi) == (NORMAL, VM.WEAK_PENDING, "약해지는 중 (확인 중)")
    assert shown[3][0] == WEAK_SIGNAL and shown[3][1] == "" and shown[3][2] == "이상"


def test_pending_only_for_weak_signal():
    raw = Verdict(CONGESTION, "높음", ["gw_rtt_p90"], {})
    lag = WindowResult(1000, {}, {"gw_rtt_p90": {"level": "bad"}}, raw, NORMAL, None)
    assert VM.banner(lag, 900, 1000).warn == ""                   # 다른 판정은 확정 전 경고를 안 띄움
    assert VM.segments(NORMAL, {"rssi_med": {"level": "ok"}}, pending=CONGESTION)[0].label == "정상"
    assert VM.WEAK_PENDING == "신호 약해지는 중 (확인 중)"


def test_signal_label_limits_come_from_thresholds():
    import copy
    from netdiag.config import load_config
    cfg = load_config()
    T.configure(cfg)
    assert T.signal_label(70) == "양호" and T.signal_label(69) == "보통" and T.signal_label(49) == "약함"
    c2 = copy.deepcopy(cfg)
    c2["metrics"]["rssi_med"]["bad"]["limit"] = -60          # → 80%
    T.configure(c2)
    assert T.signal_label(75) == "보통"
    T.configure(cfg)


def test_live_series_card_graphs():
    """숫자 카드 작은 그래프: 트래픽(수신+송신 Mbps, 판정과 같은 계산), TCP(실패는 손실 점), 지터(판정마다 1분 값),
    손실률 칸 띠(최근 ping 60개)."""
    now = time.time()
    ls = VM.LiveSeries(horizon=180)
    items = [TrafficSample(now - 3, 1500, 500), TrafficSample(now - 2, None, None),
             SlowSample(now - 2, tcp_ms=45.0, tcp_ok=True), SlowSample(now - 1, tcp_ok=False)]
    items += [PingResult("gw", i, now - 70 + i, None if i % 10 == 0 else 5.0) for i in range(70)]
    items.append(PingResult("ext", 1, now, None))
    ls.feed(items)
    ls.feed_window(now, {"gw_jitter": 1.5})
    ls.feed_window(now, {"gw_jitter": None})                   # 값 없으면 건너뜀
    assert ls.s["bg_mbps"].xy(now)[1] == [2.0]                 # (1500+500)/1000, 둘 다 None 이면 안 그림
    assert ls.s["tcp_med"].xy(now)[1] == [45.0] and len(ls.s["tcp_med"].loss_x(now)) == 1
    assert ls.s["gw_jitter"].xy(now)[1] == [1.5]
    assert len(ls.pings["gw"]) == VM.PING_STRIP and ls.pings["gw"].count(False) == 6   # 최근 60개만
    assert list(ls.pings["ext"]) == [False]
    ls.clear()
    assert not ls.pings["gw"] and not ls.s["bg_mbps"].points


def test_card_refs_match_card_text():
    cfg = load_config()
    base = {"gw_jitter": {"median": 1.0, "p90": 4.0}, "tcp_med": {"median": 40.0, "p90": 60.0}}
    refs = VM.card_refs(base, cfg)
    assert refs == {"gw_jitter": 4.0, "tcp_med": 40.0, "bg_mbps": cfg["metrics"]["bg_mbps"]["bad"]["value"]}
    assert VM.card_refs({}, cfg)["gw_jitter"] is None


def test_problem_spans():
    """문제 판정 구간: 정상→문제 시작, 문제→다른 문제는 이어짐, 문제→정상 끝, 아직 문제면 지금까지, 왼쪽 끝에서 자름."""
    now = 1000.0
    ls = VM.LiveSeries(horizon=180)
    ls.verdict(700, NORMAL)                  # 왼쪽 끝(820) 전부터 정상
    ls.verdict(800, ISP)                     # 왼쪽 끝 전에 시작한 문제
    ls.verdict(850, CONGESTION)              # 문제 → 다른 문제: 이어짐
    ls.verdict(900, NORMAL)
    ls.verdict(950, NORMAL)                  # 정상 → 정상 (신호 경고 등): 구간 없음
    ls.verdict(970, OWN_TRAFFIC)             # 아직 문제: 지금까지
    assert ls.spans_x(now) == [(-180, -100), (-30, 0)]
    assert len(ls.changes) == 5              # 왼쪽 끝 직전 상태 하나(800)만 남기고 버림
    ls2 = VM.LiveSeries(horizon=180)
    ls2.verdict(990, WARMUP)
    ls2.verdict(995, NORMAL)
    assert ls2.spans_x(now) == []            # 판정 중·정상은 칠하지 않음
    ls.clear()
    assert ls.spans_x(now) == []


def test_page_rows_and_buttons():
    rows = [{"name": f"b{i}"} for i in range(12)]
    assert VM.page_rows(rows, 1) == (rows[:5], 1, 3)
    assert VM.page_rows(rows, 3) == (rows[10:], 3, 3)                   # 마지막 페이지는 짧음
    assert VM.page_rows(rows, 9)[1:] == (3, 3)                          # 범위 밖은 당김
    assert VM.page_rows(rows, 0)[1] == 1
    assert VM.page_rows([], 1) == ([], 1, 1)
    assert VM.page_rows(rows[:5], 2) == (rows[:5], 1, 1)                # 5개 이하는 한 페이지
    assert VM.page_buttons(1, 3) == [1, 2, 3]
    assert VM.page_buttons(5, 7) == [3, 4, 5, 6, 7]
    assert VM.page_buttons(1, 9) == [1, 2, 3, 4, 5] and VM.page_buttons(9, 9) == [5, 6, 7, 8, 9]
    assert VM.page_buttons(5, 9) == [3, 4, 5, 6, 7]


def test_favorites_then_current_first():
    ov = [{"name": f"b{i}", "ssid": "Home" if i < 2 else "X", "favorite": i in (4, 6), "measured_at": 0,
           "time_slot": "오후", "stats": {}} for i in range(8)]                 # 최근 순
    rows = VM.baseline_rows(ov, current_name="b7")
    assert [r["name"] for r in rows] == ["b4", "b6", "b7", "b0", "b1", "b2", "b3", "b5"]   # 즐겨찾기 → 현재 위치 → 나머지
    assert [r["name"] for r in VM.page_rows(rows, 1)[0]] == ["b4", "b6", "b7", "b0", "b1"]
    choices = VM.baseline_choices(ov, auto_name="b0", ssid="Home")
    assert [n for _, n in choices] == ["b0", "b1", "b4", "b6", "b2", "b3", "b5", "b7"]   # 묶음(같은 Wi-Fi) 안에서만


def test_usage_badge_says_much_not_bad():
    """내 기기 트래픽은 많은 게 나쁜 게 아니라서 '많음'·'매우 많음' (판정 단계 그대로), 다른 지표는 그대로 '나쁨'."""
    st = {"bg_mbps": {"level": "bad"}, "gw_rtt_p90": {"level": "bad"}}
    assert VM.badge(st, "bg_mbps") == ("usage", "많음")
    assert VM.badge({"bg_mbps": {"level": "very_bad"}}, "bg_mbps") == ("usage", "매우 많음")
    assert VM.badge({"bg_mbps": {"level": "ok"}}, "bg_mbps") == ("ok", "정상")
    assert VM.badge(st, "gw_rtt_p90") == ("bad", "나쁨")
    cs = {c["key"]: c for c in VM.cards({}, {"bg_mbps": {"level": "very_bad"}}, {}, CFG)}
    assert cs["bg_mbps"]["badge"] == ("usage", "매우 많음")


def test_confidence_words():
    """화면에서는 '확신도'(근거 지표 개수·세기)를 '근거 충분/보통/적음'으로. '정확도'(맞은 비율)와 헷갈리지 않게."""
    assert [T.confidence(c) for c in ("높음", "보통", "낮음")] == ["근거 충분", "근거 보통", "근거 적음"]
    assert T.confidence(None) == ""


def test_name_hint_for_existing_names():
    known = {"집 오후": False, "집-오후-주말": True}
    assert VM.name_hint("새 장소 오후", known) is None and VM.name_hint("", known) is None
    assert VM.name_hint("  집 오후 ", known) == ("replace", "같은 이름의 기준점이 있습니다. 측정이 끝나면 기존 기록이 교체됩니다.")
    assert VM.name_hint("집-오후-주말", known) == ("blocked", "실험에 사용된 기준점입니다. 다른 이름을 입력하세요.")
    assert T.span(600) == "10분" and T.span(90) == "1분 30초" and T.span(30) == "30초"


def test_isp_verdict_shown_as_internet_line():
    """'회선(통신사) 문제'는 화면에서 '인터넷 회선 문제' (통신사 탓으로 단정하지 않게). 판정 이름 자체는 그대로."""
    assert ISP == "회선(통신사) 문제" and T.verdict_name(ISP) == "인터넷 회선 문제"
    assert T.verdict_name(CONGESTION) == CONGESTION and T.verdict_name(None) is None
    assert VM.mark_label(ISP) == "인터넷 회선 문제 감지"
    r = _res(ext_loss_pct=15)
    assert r.verdict == ISP and VM.banner(r, 900, 1000).title == "인터넷 회선 문제"
    line = VM.before_after({"verdict": ISP, "evidence": [], "stats": {}}, {"verdict": NORMAL, "evidence": [], "stats": {}})
    assert line.startswith("조치 전: 인터넷 회선 문제 → 조치 후: 정상")


def test_graph_top_follows_baseline():
    """큰 그래프 세로축: 평소 p90 x 2.5 / 값 최대 x 1.25 / 최소 20 중 큰 값, 10 단위 올림 (11-20)."""
    assert VM.graph_top([]) == 20
    assert VM.graph_top([3, 19, 8], 16) == 40                    # 집 공유기: 예전 0~80 -> 0~40
    assert VM.graph_top([40, 88], 50) == 130                     # 외부: 값 최대 88 x 1.25 = 110 < 50 x 2.5 = 125 -> 130
    assert VM.graph_top([300], 16) == 380                        # 크게 튀면 늘어남
    assert VM.graph_top([2, 4], None) == 20                      # 기준 없음 (기준 측정 중)
    assert VM.graph_top([None, 5], 4) == 20


def test_signal_range_follows_baseline():
    """신호 세기 그래프: 위 max(-45, 최대+3), 아래 min(평소-20, 최소-5), 5 단위 (11-20)."""
    assert VM.signal_range([], None) == (-85, -45)                   # 기준 없음
    assert VM.signal_range([-52, -53.5], -52.5) == (-75, -45)        # 집: '매우 나쁨' -75 가 아래 끝
    assert VM.signal_range([-52, -76], -52.5) == (-85, -45)          # 멀어지면 아래로 늘어남
    assert VM.signal_range([-34, -36], -35) == (-55, -30)            # 예전 RSSI 기준 (-50 보다 높음)
    assert VM.signal_range([None, -55], -55) == (-75, -45)


def test_filter_rows_by_name():
    rows = [{"name": "집 오후"}, {"name": "도서관 저녁"}, {"name": "Cafe"}]
    assert [r["name"] for r in VM.filter_rows(rows, " 집 ")] == ["집 오후"]
    assert [r["name"] for r in VM.filter_rows(rows, "cafe")] == ["Cafe"]
    assert VM.filter_rows(rows, "") == rows



def test_other_wifi_warning():
    ssid_of = {"집": "HOME", "핫스팟": "PHONE", "옛날": None}
    assert VM.other_wifi("핫스팟", ssid_of, "HOME") and not VM.other_wifi("집", ssid_of, "HOME")
    assert not VM.other_wifi("옛날", ssid_of, "HOME") and not VM.other_wifi(None, ssid_of, "HOME")
    assert not VM.other_wifi("핫스팟", ssid_of, None)                 # 지금 Wi-Fi 를 모르면 안 띄움



def test_no_wifi_texts_do_not_repeat():
    """Wi-Fi 에 안 붙어 있을 때 'Wi-Fi · Wi-Fi 연결…'·'현재 네트워크(현재 네트워크)' 처럼 겹치지 않게 (11-22)."""
    info = NetworkInfo(ssid=None)
    assert T.network_line(info) == "Wi-Fi 연결 없음" and T.network_line(None) == "Wi-Fi 연결 확인 실패"
    tone, text = VM.match_text({"baseline": None}, info)
    assert tone == "none" and "현재 네트워크(" not in text and "연결되어 있지 않아" in text



def test_value_color_replaces_badges():
    """11-22: 지표 상태 배지 대신 숫자 색. 정상 검정, 나쁨·많음 주황, 매우 나쁨·매우 많음 빨강, 모름 회색."""
    from netdiag.ui import theme
    assert VM.value_color(("ok", "정상")) == theme.TEXT
    assert VM.value_color(("bad", "나쁨")) == theme.ORANGE and VM.value_color(("very_bad", "매우 나쁨")) == theme.RED
    assert VM.value_color(("usage", "많음")) == theme.ORANGE and VM.value_color(("usage", "매우 많음")) == theme.RED
    assert VM.value_color(("unknown", "모름")) == theme.FAINT


def test_metrics_summary_for_collapsed_panel():
    from netdiag.ui import viewmodel as VM
    assert VM.metrics_summary({}, warm=True) == ("판정 중", False)
    ok = {"gw_rtt_p90": {"level": "ok"}, "bg_mbps": {"level": "ok"}}
    assert VM.metrics_summary(ok) == ("모든 지표 평소 범위 내", False)
    bad = {"gw_rtt_p90": {"level": "very_bad"}, "ext_rtt_p90": {"level": "bad"}, "dns_med": {"level": "unknown"},
           "bg_mbps": {"level": "bad"}}
    text, problem = VM.metrics_summary(bad)
    assert problem and text == "평소보다 나쁨 2개: 공유기 RTT, 외부 RTT · 내 기기 트래픽 많음"
    assert VM.metrics_summary({"bg_mbps": {"level": "very_bad"}}) == ("내 기기 트래픽 많음", False)   # 사용량만 많음은 문제 아님



def test_live_series_ignores_isp_and_peer_pings():
    """외부 RTT 그래프·손실 칸 띠는 8.8.8.8(ext) ping 만 (11-27: 통신사 DNS·다른 통신사 DNS ping 이 섞였던 버그)."""
    from netdiag.models import PingResult
    ls = VM.LiveSeries()
    now = 1_700_000_000.0
    ls.feed([PingResult("ext", 1, now, 45.0), PingResult("isp", 1, now, 10.0), PingResult("peer:SK브로드밴드", 1, now, None),
             PingResult("gw", 1, now, 4.0)])
    assert [v for _, v in ls.s["ext_rtt_p90"].points] == [45.0] and not ls.s["ext_rtt_p90"].losses
    assert [v for _, v in ls.s["gw_rtt_p90"].points] == [4.0]
    assert list(ls.pings["ext"]) == [True] and list(ls.pings["gw"]) == [True]
