"""비정상 종료 뒤 정리: 'running' 으로 남은 세션 정리, ping -t 자식이 남지 않게 하는 Job Object."""
import subprocess
import sys
import time

import pytest

from netdiag.config import load_config
from netdiag.engine import Engine
from netdiag.probes.sim import SimProbeSet, generate
from netdiag.storage.db import Storage


def _running_session(st, cfg, last_ago, kind="diagnosis"):
    sid = st.create_session(kind, cfg, place="집")
    items, _ = generate([("normal", 30)], time.time() - last_ago - 30, seed=1)
    st.insert_items(sid, items)
    return sid


def test_stale_running_session_is_aborted_but_data_kept():
    cfg = load_config()
    st = Storage(":memory:")
    old = _running_session(st, cfg, last_ago=1800)                 # 30분 전에 측정이 멈춤 → 정리
    live = _running_session(st, cfg, last_ago=5)                   # 방금까지 측정 중 (다른 창) → 그대로
    n_before = st._one("SELECT COUNT(*) c FROM ping_results WHERE session_id=?", (old,))["c"]
    done = st.abort_stale_sessions()
    assert [d[0] for d in done] == [old]
    s = st.get_session(old)
    assert s["status"] == "aborted" and "비정상 종료" in s["note"]
    assert s["ended_at"] < (time.time() - 1700) * 1000             # 끝난 시각 = 마지막 측정 시각
    assert st.get_session(live)["status"] == "running"
    assert st._one("SELECT COUNT(*) c FROM ping_results WHERE session_id=?", (old,))["c"] == n_before
    assert st.abort_stale_sessions() == []                          # 두 번째는 할 일 없음


def test_completed_sessions_untouched_and_session_without_data_uses_start():
    cfg = load_config()
    st = Storage(":memory:")
    done_sid = _running_session(st, cfg, last_ago=1800)
    st.finish_session(done_sid, "completed")
    empty = st.create_session("baseline", cfg, place="집")         # 측정값 없이 꺼짐
    assert st.abort_stale_sessions(now=time.time() + 600) == [(empty, "baseline", pytest.approx(time.time(), abs=5))]
    assert st.get_session(done_sid)["status"] == "completed"


def test_engine_start_cleans_up_and_notifies():
    cfg = load_config()
    st = Storage(":memory:")
    old = _running_session(st, cfg, last_ago=1800)
    eng = Engine(st, cfg, lambda: SimProbeSet())
    assert [r[0] for r in eng.recovered] == [old]
    ev = eng.events.get_nowait()
    assert ev.type == "notice" and str(old) in ev.data["message"]


CHILD = r"""
import subprocess, sys, time
sys.path.insert(0, {root!r})
from netdiag.proc_guard import kill_children_on_exit
print(kill_children_on_exit(), flush=True)
p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
print(p.pid, flush=True)
time.sleep(60)
"""


def _alive(pid):
    out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
    return str(pid) in out


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job Object")
def test_children_die_when_parent_is_killed():
    """부모(파이썬)를 강제로 죽여도 부모가 만든 자식이 같이 끝나는지. 자식 PID 로만 확인한다 (이름으로 찾지 않음)."""
    import os
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    parent = subprocess.Popen([sys.executable, "-c", CHILD.format(root=root)], stdout=subprocess.PIPE, text=True)
    try:
        assert parent.stdout.readline().strip() == "True"
        child = int(parent.stdout.readline())
        assert _alive(child)
        parent.kill()                                               # TerminateProcess = 강제 종료
        parent.wait(10)
        for _ in range(50):
            if not _alive(child):
                break
            time.sleep(0.1)
        assert not _alive(child)
    finally:
        if parent.poll() is None:
            parent.kill()
