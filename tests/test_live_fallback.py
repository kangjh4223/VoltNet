"""외부 ping 대체(8.8.8.8 -> 1.1.1.1) 로직. ping.exe 없이 출력 줄을 직접 넣어서 확인한다."""
import queue

import pytest

from netdiag.config import load_config
from netdiag.engine import Engine
from netdiag.models import PingResult, ProbeNote, SlowSample
from netdiag.probes import live
from netdiag.storage.db import Storage

HEADER = "Pinging 8.8.8.8 with 32 bytes of data:"
REPLY = "Reply from 8.8.8.8: bytes=32 time=40ms TTL=117"
LOSS = "Request timed out."


def _drain(q):
    out = []
    while not q.empty():
        out.append(q.get_nowait())
    return out


def _stream(q, n=15, cb=None):
    s = live.PingStream("ext", "8.8.8.8", q, hold_until_reply=n, on_initial_fail=cb)
    s.feed_line(HEADER, ts=0)
    return s


def test_without_hold_emits_immediately():
    q = queue.Queue()
    s = live.PingStream("gw", "192.168.0.1", q)
    s.feed_line("")                      # 빈 줄 무시
    s.feed_line(HEADER, ts=0)            # 헤더 건너뜀
    s.feed_line(LOSS, ts=1)
    s.feed_line(REPLY, ts=2)
    assert _drain(q) == [PingResult("gw", 1, 1, None), PingResult("gw", 2, 2, 40.0)]


def test_hold_released_on_first_reply_with_original_ts():
    q = queue.Queue()
    s = _stream(q)
    for i in range(3):
        s.feed_line(LOSS, ts=10 + i)
    assert q.empty()                     # 첫 응답 전까지 붙잡아 둠
    s.feed_line(REPLY, ts=13)
    s.feed_line(REPLY, ts=14)
    got = _drain(q)
    assert [(p.seq, p.ts, p.rtt_ms) for p in got] == [
        (1, 10, None), (2, 11, None), (3, 12, None), (4, 13, 40.0), (5, 14, 40.0)]


def test_initial_failures_kept_when_callback_declines():
    q, calls = queue.Queue(), []
    s = _stream(q, cb=lambda st: calls.append(st) or False)
    for i in range(14):
        s.feed_line(LOSS, ts=i)
    assert q.empty() and not calls
    s.feed_line(LOSS, ts=14)             # 15번째 연속 실패 -> 콜백
    assert calls == [s]
    got = _drain(q)
    assert len(got) == 15 and all(p.rtt_ms is None for p in got)   # 진짜 손실로 그대로 기록
    s.feed_line(LOSS, ts=15)
    assert len(_drain(q)) == 1           # 이후로는 바로바로


def test_initial_failures_discarded_when_switched():
    q = queue.Queue()

    def switch(st):
        st.discard_held()
        return True

    s = _stream(q, cb=switch)
    for i in range(15):
        s.feed_line(LOSS, ts=i)
    assert q.empty() and s.seq == 0      # 막힌 대상의 손실은 버림, 번호도 안 씀


def test_stop_while_holding_flushes():
    q = queue.Queue()
    s = _stream(q)
    s.feed_line(LOSS, ts=1)
    s.feed_line(LOSS, ts=2)
    s.stop()
    assert len(_drain(q)) == 2           # 측정이 끝나도 측정값을 잃지 않음


# ---------------------------------------------------------------- LiveProbeSet

@pytest.fixture
def probes(monkeypatch):
    monkeypatch.setattr(live.PingStream, "start", lambda self: None)   # ping.exe 를 띄우지 않음
    ps = live.LiveProbeSet()
    ps.out = queue.Queue()
    ps._start_stream("ext", ps.ext_host)
    return ps


def _fail_15(ps):
    s = ps._streams["ext"]
    s.feed_line(HEADER, ts=0)
    for i in range(15):
        s.feed_line(LOSS, ts=i + 1)
    return s


def test_switch_to_fallback_when_tcp_ok(probes, monkeypatch):
    monkeypatch.setattr(live, "tcp_connect_ms", lambda *a, **k: 30.0)
    old = _fail_15(probes)
    new = probes._streams["ext"]
    assert probes.ext_switched and new is not old and new.host == "1.1.1.1"
    items = _drain(probes.out)
    assert len(items) == 1 and isinstance(items[0], ProbeNote)       # 8.8.8.8 손실은 안 나감
    assert "8.8.8.8" in items[0].message and "1.1.1.1" in items[0].message
    new.feed_line("Pinging 1.1.1.1 with 32 bytes of data:", ts=20)
    new.feed_line("Reply from 1.1.1.1: bytes=32 time=35ms TTL=57", ts=21)
    assert _drain(probes.out) == [PingResult("ext", 1, 21, 35.0)]


def test_no_switch_when_tcp_fails(probes, monkeypatch):
    monkeypatch.setattr(live, "tcp_connect_ms", lambda *a, **k: None)   # 진짜 인터넷 단절
    old = _fail_15(probes)
    assert not probes.ext_switched and probes._streams["ext"] is old
    items = _drain(probes.out)
    assert len(items) == 15 and all(isinstance(x, PingResult) and x.rtt_ms is None for x in items)


def test_switch_only_once(probes, monkeypatch):
    monkeypatch.setattr(live, "tcp_connect_ms", lambda *a, **k: 30.0)
    _fail_15(probes)
    _drain(probes.out)
    new = probes._streams["ext"]
    new.feed_line("Pinging 1.1.1.1 with 32 bytes of data:", ts=20)
    for i in range(15):                  # 1.1.1.1 도 막힘 -> 더 바꾸지 않고 손실 기록
        new.feed_line(LOSS, ts=21 + i)
    assert probes._streams["ext"] is new
    items = _drain(probes.out)
    assert len(items) == 15 and [x.seq for x in items] == list(range(1, 16))


def test_no_switch_after_stop(probes, monkeypatch):
    monkeypatch.setattr(live, "tcp_connect_ms", lambda *a, **k: 30.0)
    s = probes._streams["ext"]
    s.feed_line(HEADER, ts=0)
    probes._stop_evt.set()
    for i in range(15):
        s.feed_line(LOSS, ts=i + 1)
    assert not probes.ext_switched


# ---------------------------------------------------------------- 기록 (Engine, Storage)

def test_probe_note_goes_to_session_note_not_measurements():
    st = Storage(":memory:")
    eng = Engine(st, load_config(), probe_factory=None)
    sid = st.create_session("baseline", {}, place="집")
    ctx = {"session_id": sid}
    note = ProbeNote(1_700_000_000.0, "외부 ping 대상을 1.1.1.1 로 바꿨어요.")
    sample = SlowSample(ts=1_700_000_001.0)
    rest = eng._take_notes(ctx, [sample, note])
    assert rest == [sample]
    ev = eng.events.get_nowait()
    assert ev.type == "probe_note" and "1.1.1.1" in ev.data["message"]
    assert "1.1.1.1" in st.get_session(sid)["note"]

    # 끝날 때 남기는 메모(거절 사유)가 앞의 메모를 지우지 않고 덧붙음
    st.finish_session(sid, "rejected", note="유효한 윈도우가 부족해요 (12개).")
    n = st.get_session(sid)["note"]
    assert n.index("1.1.1.1") < n.index("유효한 윈도우") and " / " in n
