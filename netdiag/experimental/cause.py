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
import sqlite3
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
