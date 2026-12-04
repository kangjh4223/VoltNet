"""'탐색' 화면 표시 로직 (Qt 없음, 순수 함수). 스캔 결과(연결 전 추정 점수)와 측정 결과(실제로 붙어서 잰 점수)를
목록 한 줄씩으로 정리한다. 판단(갈아탈지)은 하지 않고 실험 기능(choose_switch)이 준 결정을 보여 주기만 한다."""

SIGNAL_WORDS = ((-55, "강함"), (-67, "보통"), (-200, "약함"))


def signal_text(dbm):
    if dbm is None:
        return "-"
    return next(w for lim, w in SIGNAL_WORDS if dbm >= lim)


def band_text(band):
    b = str(band or "").replace("GHz", "").strip()
    return f"{b}GHz" if b else "-"


def _status(row, rec, measured, share_from=None):
    """(글, 색 종류 ok/warn/muted/plain)."""
    from netdiag.experimental.creds import password_kind, short_fail
    if rec is None:
        if share_from and not row.get("connected"):
            return f"'{share_from}' 비밀번호로 시도", "plain"
        if not row.get("eligible") and not row.get("connected"):
            if row.get("reason") == "저장된 비밀번호 없음":
                if password_kind(row.get("auth")) == "enterprise":
                    return "아이디·비밀번호 필요", "muted"
                return "비밀번호 필요", "muted"
            return row.get("reason") or "연결 불가", "muted"
        return ("측정 안 함", "muted") if measured else ("지금 연결" if row.get("connected") else "후보", "plain")
    if rec.get("invalid"):
        return f"측정 실패: {rec['invalid']}", "warn"
    if rec.get("excluded"):
        return f"제외: {rec['excluded']}", "muted"
    if rec.get("password_removed"):
        note = str(rec.get("note"))
        return ("다른 대역 비밀번호로 연결 안 됨" if "같은 비밀번호로는" in note
                else "연결 안 됨 · 입력한 아이디·비밀번호를 지웠습니다" if "아이디" in note
                else "연결 안 됨 · 입력한 비밀번호를 지웠습니다"), "warn"
    if rec.get("connect_ok") is False:
        return short_fail(rec.get("note")), "warn"
    if rec.get("postscore") is None:
        return "인터넷 안 됨", "warn"
    same = (rec.get("line") or {}).get("same_as_current")
    if rec.get("was_connected"):
        return "지금 연결", "plain"
    return {False: ("다른 회선", "ok"), True: ("같은 회선", "plain")}.get(same, ("측정됨", "plain"))


def table(scan, measured=None, share=False):
    """목록 줄들. scan: WifiService.scan() 결과, measured: measure() 결과(없으면 None).
    share: 설정 '다른 대역에 같은 비밀번호 시도'가 켜져 있으면 해당 줄을 후보로 보여 줌.
    enter: 비밀번호를 입력할 수 있는 줄 (저장 안 된 개인용 비밀번호 Wi-Fi, 11-23).
    순서: 지금 연결 → 후보(측정했으면 측정 점수 순, 아니면 추정 점수 순) → 연결할 수 없는 것."""
    from netdiag.experimental.creds import password_kind, siblings
    rows = (scan or {}).get("rows") or []
    sib = siblings(rows) if share else {}
    recs = {r["ssid"]: r for r in ((measured or {}).get("results") or [])}
    dec = (measured or {}).get("decision") or {}
    pick = dec.get("best") if dec.get("switch") else None
    out = []
    cur_bssid = str(((scan or {}).get("current") or {}).get("bssid") or "").lower()
    ext = (scan or {}).get("external")
    ext_have = set((scan or {}).get("ext_profiles") or [])
    for r in rows:
        rec = recs.get(r["ssid"])
        b = r.get("best") or {}
        if r.get("connected") and cur_bssid:     # 같은 이름이 두 대역이면 대표는 신호 센 쪽 -> 지금 줄은 실제로 붙은 공유기 값으로
            b = next((e for e in r.get("bssids") or [] if str(e.get("bssid") or "").lower() == cur_bssid), b)
        st, tone = _status(r, rec, measured is not None, sib.get(r["ssid"]))
        if rec is not None and rec.get("postscore") is not None:
            score, score_kind, sort = f"{rec['postscore']:.0f}점", "measured", rec["postscore"]
        else:
            pre = r.get("prescore")
            score, score_kind, sort = (f"추정 {pre:.0f}" if pre is not None else "-"), "estimate", -1000 + (pre or 0)
        out.append({"ssid": r["ssid"], "current": bool(r.get("connected")), "signal": signal_text(b.get("rssi_dbm")),
                    "dbm": b.get("rssi_dbm"), "band": band_text(b.get("band")), "score": score,
                    "score_kind": score_kind, "status": st, "tone": tone,
                    "pick": bool(pick and pick.get("ssid") == r["ssid"]), "rec": rec,
                    "usable": bool(r.get("connected") or r.get("eligible") or r["ssid"] in sib),
                    "enter": not r.get("profile") and not r.get("connected") and password_kind(r.get("auth")) == "psk",
                    # 아이디·비밀번호: 내장에 없거나, 외장이 있는데 외장에 없으면 (외장으로 재려면 외장에도 필요, 12-02)
                    "login": password_kind(r.get("auth")) == "enterprise"
                    and ((not r.get("profile") and not r.get("connected")) or bool(ext and r["ssid"] not in ext_have)),
                    "auth": r.get("auth"), "_sort": sort})
    out.sort(key=lambda x: (not x["current"], not x["usable"], -x["_sort"]))
    for x in out:
        x.pop("_sort")
    return out


def live_rows(rows, live):
    """빠른 측정 중 줄 상태 (2026-11-25): live = {"plan": [잴 SSID 순서], "cur": 지금 재는 SSID 또는 None}.
    잴 목록에 있는 줄만 바꾼다: 지금 재는 줄 '측정 중…'(파랑), 앞에서 잰 줄 '측정 완료', 아직 차례가 아니면 '대기'(흐림).
    rows 를 고쳐 쓰고 그대로 돌려준다."""
    plan = (live or {}).get("plan") or []
    if not plan:
        return rows
    cur = live.get("cur")
    at = plan.index(cur) if cur in plan else -1
    for r in rows:
        if r["ssid"] not in plan:
            continue
        k = plan.index(r["ssid"])
        r["status"], r["tone"] = (("측정 중…", "ok") if k == at else ("측정 완료", "plain") if k < at
                                  else ("대기", "muted"))
    return rows


def live_summary(live):
    """위쪽 요약 한 줄과 진행 바 값(0~1). 측정 중이 아니면 ("", None)."""
    plan = (live or {}).get("plan")
    if plan is None:
        return "", None
    if not plan:
        return "잴 후보가 없습니다", None
    cur = live.get("cur")
    if cur not in plan:
        return f"후보 {len(plan)}개 측정 준비 중…", 0.0
    i = plan.index(cur) + 1
    return f"{i} / {len(plan)} 측정 중 · {cur}", (i - 1) / len(plan)


def current_line(scan):
    cur = (scan or {}).get("current") or {}
    if not cur.get("ssid"):
        return "Wi-Fi 에 연결되어 있지 않음"
    parts = [cur["ssid"]]
    if cur.get("band"):
        parts.append(band_text(cur["band"]))
    return " · ".join(parts)


def decision_line(measured):
    """측정 뒤 판단 한 줄 + 갈아탈 대상 (없으면 None)."""
    if not measured:
        return "", None
    dec = measured.get("decision") or {}
    best = dec.get("best") if dec.get("switch") else None
    return polish(dec.get("reason") or ""), best


def polish(text):
    """실험 기능의 '~해요' 문구를 화면 문체로 (짧은 판단 문장만, 개발용 표현은 그대로)."""
    for a, b in (("그대로 둬요", "그대로 둡니다"), ("가장 좋아요", "가장 좋습니다"), ("높아요", "높습니다"),
                 ("없어요", "없습니다"), ("안 돼요", "안 됩니다"), ("믿을 수 없어요", "믿을 수 없습니다")):
        text = text.replace(a, b)
    return text
