"""진단 판정에 따라 갈아탈 후보를 고른다 (실험). 진단 판정(analysis/, 동결)은 읽기만 한다.

느린 원인이 어디냐에 따라 효과 있는 후보가 다르다:
  - 회선(통신사) 문제 → 같은 회선이면 어느 공유기로 가도 소용없음 → **다른 회선만** ('other_line'):
    스캔 단계에서 같은 공유기를 빼고, 측정 뒤 **공인 IP 가 지금과 같은 후보**(같은 회선의 다른 공유기, 메시·증폭기,
    집 Wi-Fi 를 공유하는 핫스팟)도 뺀다 (`lineinfo`, 2026-11-21)
  - DNS 문제·공유기 연결 끊김 → 같은 공유기만 소용없음 → **다른 공유기만** ('other_router')
  - Wi-Fi 혼잡·간섭·신호 약함 → 막힌 곳이 노트북↔공유기 전파 구간이라 같은 공유기의 **다른 대역**도 효과
    → 같은 공유기·같은 대역(같은 전파)만 뺌 ('other_radio')
  - 내 트래픽 포화 → 내가 쓰는 양이 원인이라 어디로 가도 비슷 → 갈아타지 않음 ('stay')
  - 정상 → 고칠 게 없음 → 갈아타지 않음 ('stay')
  - 진단 없음·판정 중·복합·불확실 → 같은 전파(같은 공유기·같은 대역)만 뺌 ('other_radio'). 같은 전파의 다른 SSID 로
    옮겨 봐야 같은 공기를 쓰고, 측정 오차로 옮기는 '헛갈아타기'만 생긴다 (11/21 집: 같은 공유기 5G 로 +2.1점에 갈아탐)
"""
import os
import sqlite3
import subprocess
import time

from netdiag.analysis.rules import (CONGESTION, DISCONNECTED, DNS, ISP, NORMAL, OWN_TRAFFIC, UNCERTAIN,
                                    WEAK_SIGNAL)

OTHER_LINE, OTHER_ROUTER, OTHER_RADIO, STAY = "other_line", "other_router", "other_radio", "stay"

POLICY = {
    ISP: (OTHER_LINE, "회선 문제라 같은 회선(같은 공유기, 공인 IP 가 같은 곳)으로는 소용없어서 다른 회선 후보만 봐요"),
    DNS: (OTHER_ROUTER, "DNS 는 보통 공유기가 전달해서 같은 공유기면 그대로라 다른 공유기 후보만 봐요"),
    DISCONNECTED: (OTHER_ROUTER, "공유기 연결이 끊기는 문제라 다른 공유기 후보만 봐요"),
    CONGESTION: (OTHER_RADIO, "Wi-Fi 혼잡·간섭이라 같은 공유기라도 다른 대역은 후보로 봐요 (같은 대역만 빼요)"),
    WEAK_SIGNAL: (OTHER_RADIO, "신호가 약해서 같은 공유기라도 다른 대역은 후보로 봐요 (같은 대역만 빼요)"),
    OWN_TRAFFIC: (STAY, "이 노트북이 많이 쓰는 게 원인이라 갈아타도 효과가 적어서 갈아타지 않아요"),
    NORMAL: (STAY, "진단 결과가 정상이라 갈아타지 않아요"),
    UNCERTAIN: (OTHER_RADIO, "원인이 불확실해서 같은 공유기·같은 대역만 빼요"),
}
DEFAULT = (OTHER_RADIO, "진단 판정이 없어서 같은 공유기·같은 대역(같은 전파)만 빼요")

# --cause 로 줄 수 있는 짧은 이름
ALIASES = {"회선": ISP, "isp": ISP, "dns": DNS, "끊김": DISCONNECTED, "혼잡": CONGESTION, "신호": WEAK_SIGNAL,
           "내트래픽": OWN_TRAFFIC, "정상": NORMAL, "불확실": UNCERTAIN}


def resolve_cause(text):
    """--cause 값 → 판정 이름. 짧은 이름이나 판정 이름 그대로. 모르면 None."""
    if not text:
        return None
    t = text.strip()
    if t in POLICY:
        return t
    return ALIASES.get(t.lower())


def policy_for(verdict):
    """판정 → (방식, 설명) (순수 함수)."""
    return POLICY.get(verdict, DEFAULT)


def exclusion(mode, cand_router, cand_bands, cur_router, cur_band):
    """후보를 뺄 이유 또는 None (순수 함수). cand_bands: 후보가 쓸 수 있는 대역들 (듀얼 SSID 면 여럿).
    지금 연결된 네트워크 자체는 부르는 쪽에서 빼지 않는다 (비교 기준)."""
    if not cur_router or not cand_router or cand_router != cur_router:
        return None
    if mode in (OTHER_ROUTER, OTHER_LINE):
        return "같은 공유기"
    if mode == OTHER_RADIO:
        bands = {b for b in cand_bands or () if b}
        if cur_band and bands and bands <= {cur_band}:
            return "같은 공유기·같은 대역"
    return None


def line_exclusion(mode, same_as_current):
    """측정 뒤 공인 IP 비교로 뺄 이유 또는 None (순수 함수). same_as_current: True/False/None(모름)."""
    if mode == OTHER_LINE and same_as_current is True:
        return "같은 회선 (공인 IP 가 지금과 같음)"
    return None


def latest_diagnosis(db_path, now=None):
    """메인 기능 DB 의 가장 최근 진단 세션과 그 확정 판정 (읽기 전용으로 연다). 없거나 못 읽으면 None.
    반환: {session_id, running, ssid, verdict, ts(초)} — 판정은 마지막 5초 판정의 확정 판정 (진행 중인 진단도 읽음)."""
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2)
    except sqlite3.Error:
        return None
    try:
        row = con.execute("SELECT id, status, ssid FROM sessions WHERE kind = 'diagnosis' "
                          "ORDER BY started_at DESC LIMIT 1").fetchone()
        if not row:
            return None
        w = con.execute("SELECT ts, verdict FROM window_results WHERE session_id = ? ORDER BY ts DESC LIMIT 1",
                        (row[0],)).fetchone()
        return {"session_id": row[0], "running": row[1] == "running", "ssid": row[2],
                "verdict": w[1] if w else None, "ts": w[0] / 1000.0 if w else None}
    except sqlite3.Error:
        return None
    finally:
        con.close()


def usable_diagnosis(diag, ssid, now, max_age_sec=300):
    """최근 진단을 쓸 수 있는지 (순수 함수). 반환: (판정 또는 None, 이유)."""
    if not diag or not diag.get("verdict"):
        return None, "최근 진단이 없어요"
    if diag.get("ssid") != ssid:
        return None, f"최근 진단은 다른 Wi-Fi({diag.get('ssid')})에서 했어요"
    age = now - (diag.get("ts") or 0)
    if age > max_age_sec:
        return None, f"최근 진단이 {age / 60:.0f}분 전이라 지금 상태로 보기 어려워요"
    return diag["verdict"], f"세션 #{diag['session_id']}{' (진행 중)' if diag.get('running') else ''}, {age:.0f}초 전"


def now():
    return time.time()


def main_activity(db_path, now=None, fresh_sec=30):
    """메인 기능이 지금 측정 중인지 (DB 읽기 전용). 반환: {kind, session_id, live, ext_target} 또는 None(DB·세션 없음).
    live: 가장 최근 세션이 'running' 이고 마지막 ping(없으면 시작 시각)이 fresh_sec 안 (비정상 종료로 'running' 이 남은 세션은 빠짐).
    ext_target: 그 세션의 외부 ping 대상 (도중에 바뀌면 바뀐 대상)."""
    now = time.time() if now is None else now
    if not db_path or not os.path.exists(db_path):
        return None
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2)
    except sqlite3.Error:
        return None
    try:
        row = con.execute("SELECT id, kind, status, ext_target, started_at FROM sessions "
                          "ORDER BY started_at DESC LIMIT 1").fetchone()
        if not row:
            return None
        last = con.execute("SELECT MAX(ts) FROM ping_results WHERE session_id = ?", (row[0],)).fetchone()[0]
        ref = (last or row[4]) / 1000.0
        return {"kind": row[1], "session_id": row[0], "ext_target": row[3] or "8.8.8.8",
                "live": row[2] == "running" and now - ref <= fresh_sec}
    except sqlite3.Error:
        return None
    finally:
        con.close()


def is_experiment_note(note):
    """세션 메모가 실험 세션 표시인지 (순수 함수). experiment 명령은 시작하자마자 '실험: <계획 이름>' 을 남기고,
    동결 실험이면 'N차(config-vX)' 도 남긴다 (cli.cmd_experiment, tools/experiment.phase_note)."""
    import re
    n = note or ""
    return "실험:" in n or bool(re.search(r"[1-9]차\(config-", n))


def live_experiment(db_path, now=None, fresh_sec=30):
    """메인 기능 DB 에 지금 진행 중인 실험 세션이 있으면 그 세션 id, 없으면 None (읽기 전용, 2026-11-23).
    가장 최근 세션만 보지 않는다: 실험 중에 화면에서 진단을 따로 켜도 실험이 진행 중인 것은 그대로라서.
    'running' 이고 마지막 ping(없으면 시작 시각)이 fresh_sec 안인 것만 (비정상 종료로 남은 세션은 빠짐)."""
    now = time.time() if now is None else now
    if not db_path or not os.path.exists(db_path):
        return None
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2)
    except sqlite3.Error:
        return None
    try:
        rows = con.execute("SELECT id, note, started_at FROM sessions WHERE kind = 'diagnosis' AND status = 'running' "
                           "ORDER BY started_at DESC").fetchall()
        for sid, note, started in rows:
            if not is_experiment_note(note):
                continue
            last = con.execute("SELECT MAX(ts) FROM ping_results WHERE session_id = ?", (sid,)).fetchone()[0]
            if now - (last or started) / 1000.0 <= fresh_sec:
                return sid
        return None
    except sqlite3.Error:
        return None
    finally:
        con.close()


EXPERIMENT_BUSY = ("메인 기능이 실험을 진행하는 중입니다. 실험이 끝난 뒤에 실행하세요 "
                   "(실험 도중 Wi-Fi·연결이 바뀌면 실험 결과를 쓸 수 없습니다)")


def busy_reason(act, uses_internal):
    """메인 기능과 겹쳐서 지금 실험 측정을 하면 안 되는 이유 (순수 함수, 2026-11-22). 없으면 None.
    - 기준점 측정 중: 무엇이든 안 함 (우선순위·연결이 바뀌거나 ping 이 겹치면 기준점에 다른 값이 섞임, 설계 결정 4 취지)
    - 진단 중 + 내장 어댑터로 재기(--probe-iface 없음, wifi-bench): 지금 Wi-Fi 를 끊고 다른 곳에 붙으니 진단이 흐트러짐
    진단 중 + 외장으로 재기는 됨 (외부 ping 대상만 진단과 다르게, avoid_target)."""
    if not act or not act.get("live"):
        return None
    if act.get("kind") == "baseline":
        return "메인 기능이 기준점을 측정하는 중이에요. 기준점 측정이 끝난 뒤에 실행해 주세요 (기준점에 다른 값이 섞이지 않게)"
    if uses_internal:
        return ("메인 진단이 켜져 있어요. 진단을 멈춘 뒤에 실행하거나 --probe-iface 로 외장 어댑터를 써 주세요 "
                "(지금 Wi-Fi 를 끊고 다른 곳에 붙어서 재기 때문에 진단이 흐트러져요)")
    return None


ALT_TARGETS = ("8.8.8.8", "1.1.1.1")


def avoid_target(want, main_target):
    """실험 측정의 외부 ping 대상을 메인 기능의 대상과 다르게 (순수 함수). 8.8.8.8 은 같은 공인 IP 에서 10ms 안에 겹쳐 온
    ping 을 하나 버려서(2026-11-22 실측) 같은 대상을 치면 서로 손실이 늘어난다."""
    if not main_target or want != main_target:
        return want
    return next(t for t in ALT_TARGETS if t != main_target) if main_target in ALT_TARGETS else ALT_TARGETS[0]


def main_db_path(explicit=None, default=None, common_dir=None):
    """판정을 읽을 메인 진단 DB 경로. 순서: --db → 이 폴더의 data/netdiag.db (있으면) → git worktree 면 메인 체크아웃의
    data/netdiag.db (있으면) → 이 폴더 경로 그대로(없음). 실험 브랜치 작업 폴더(worktree)에는 data/ 가 없고 화면은 메인 폴더에서
    켜서 DB 가 거기 있다 (2026-11-22). common_dir: 테스트용 (git 을 안 부름)."""
    if explicit:
        return explicit
    from netdiag.config import DEFAULT_DB_PATH, ROOT, is_frozen
    default = default or DEFAULT_DB_PATH
    if os.path.exists(default):
        return default
    if common_dir is None and is_frozen():       # 설치판은 git 작업 폴더가 아님 (기록은 config.user_data_dir())
        return default
    if common_dir is None:
        common_dir = _git_common_dir(ROOT)
    if common_dir:
        cand = os.path.join(os.path.dirname(os.path.normpath(common_dir)), "data", "netdiag.db")
        if os.path.exists(cand):
            return cand
    return default


def _git_common_dir(root):
    """git 저장소들이 같이 쓰는 .git 폴더 (worktree 면 메인 체크아웃의 .git). 못 구하면 None."""
    try:
        r = subprocess.run(["git", "-C", root, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                           capture_output=True, text=True, timeout=5,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() or None if r.returncode == 0 else None
