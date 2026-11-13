"""콘솔 버전 화면. 백엔드 개발과 실험은 이걸로 하고, PyQt 화면은 나중에 같은 Engine 위에 붙인다.

사용 예
  python -m netdiag demo                              # Windows 없이 전체 흐름 확인 (가상 데이터, 몇 초)
  python -m netdiag baseline --place 도서관            # 기준 측정 10분
  python -m netdiag baseline --place 테스트 --sim --minutes 2
  python -m netdiag diagnose                          # 진단 (Wi-Fi 에 맞는 기준 자동 선택)
  python -m netdiag diagnose --sim                    # 시뮬레이션 진단
  python -m netdiag list
  python -m netdiag replay --session 3 --compare      # 개인 기준 vs 고정 기준 정확도
  python -m netdiag evaluate --session 3              # 실시간 판정 정확도

진단 중 입력 명령
  mark [메모]            지금 불편해요 표시
  label <시나리오> <기대 판정>   실험 정답 구간 시작 (예: label 신호약함실험 "신호 약함")
  end                   정답 구간 끝
  sim <시나리오>          (시뮬레이션) 상황 바꾸기 + 자동으로 정답 라벨 시작
  q                     중지
"""
import argparse
import datetime as dt
import shlex
import sys
import tempfile
import threading
import time

from netdiag.config import DEFAULT_DB_PATH, load_config
from netdiag.engine import Engine
from netdiag.storage.db import Storage

SHORT = {"gw_rtt_p90": "공유기", "gw_loss_pct": "손실", "ext_rtt_p90": "외부", "rssi_med": "신호",
         "dns_med": "DNS", "bg_mbps": "트래픽"}


def _hms(ts=None):
    return dt.datetime.fromtimestamp(ts or time.time()).strftime("%H:%M:%S")


def _v(x, unit=""):
    return "-" if x is None else f"{x:.0f}{unit}" if abs(x) >= 10 else f"{x:.1f}{unit}"


def _probe_factory(args):
    if args.sim is not None:
        from netdiag.probes.sim import SimProbeSet
        scenario = args.sim or "normal"
        return lambda: SimProbeSet(scenario=scenario, block_gw=getattr(args, "block_gw", False))
    if sys.platform != "win32":
        sys.exit("실제 측정은 Windows 에서만 돼요. 다른 환경에서는 --sim 을 붙여 주세요.")
    from netdiag.probes.live import LiveProbeSet
    return LiveProbeSet


def _make_engine(args):
    cfg = load_config(args.config)
    return Engine(Storage(args.db), cfg, _probe_factory(args)), cfg


def _print_event(ev):
    t, d = ev.type, ev.data
    if t == "baseline_progress":
        e = int(d["elapsed"])
        if e % 30 == 0 or e >= d["duration"]:
            print(f"[{_hms()}] 기준 측정 중 {e // 60:02d}:{e % 60:02d} / {int(d['duration']) // 60:02d}:00")
    elif t == "baseline_done":
        print(f"\n{'✔' if d['ok'] else '✘'} {d['name']}: {d['message']}")
    elif t == "diagnosis_started":
        b = d["baseline"] or "없음 (일반 기준값 사용, 정확도 낮음)"
        print(f"진단 시작 (세션 {d['session_id']}) · 비교 기준: {b}\n첫 판정까지 약 1분 걸려요.")
    elif t == "window":
        r = d["result"]
        s = r.stats
        print(f"[{_hms(r.ts)}] {r.verdict:<12} 원판정={r.raw.label:<10} "
              f"공유기 {_v(s.get('gw_rtt_p90'), 'ms')} 손실 {_v(s.get('gw_loss_pct'), '%')} | "
              f"외부 {_v(s.get('ext_rtt_p90'), 'ms')} | 신호 {_v(s.get('rssi_med'))} | "
              f"DNS {_v(s.get('dns_med'), 'ms')} | 트래픽 {_v(s.get('bg_mbps'), 'M')}")
    elif t == "verdict_change":
        r = d["result"]
        print("\n" + "=" * 70)
        print(f"  판정 변경: {r.previous or '-'} → {r.verdict}  (확신도 {r.confidence or '-'})")
        for line in r.reasons:
            print(f"   · {line}")
        print("=" * 70)
    elif t == "explanation":
        print(f"\n[설명{'' if d['ok'] else ' · 기본 문구'}] {d['text']}\n")
    elif t == "probe_note":
        print(f"\n[{_hms()}] ※ {d['message']}")
    elif t in ("network_change", "clock_jump", "error"):
        print(f"\n! {t}: {d}")


def _pump(engine, until="stopped"):
    while True:
        ev = engine.events.get()
        _print_event(ev)
        if ev.type == until:
            return ev


def cmd_baseline(args):
    engine, cfg = _make_engine(args)
    r = engine.start_baseline(args.place, confirm_replace=args.yes,
                              duration_sec=int(args.minutes * 60) if args.minutes else None)
    if r["needs_confirm"]:
        ans = input(f"'{r['name']}' 기준이 이미 있어요. 새로 측정하면 이전 기록은 삭제돼요. 계속할까요? (y/N) ")
        if ans.strip().lower() != "y":
            return
        r = engine.start_baseline(args.place, confirm_replace=True,
                                  duration_sec=int(args.minutes * 60) if args.minutes else None)
    print(f"기준 측정 시작: {r['name']} (세션 {r['session_id']})")
    print("측정하는 동안 다운로드나 영상 시청은 잠시 멈춰 주세요. Ctrl+C 로 중단.")
    try:
        _pump(engine)
    except KeyboardInterrupt:
        engine.stop()
        _pump(engine)


def cmd_diagnose(args):
    engine, cfg = _make_engine(args)
    engine.start_diagnosis(args.baseline)

    def reader():
        from netdiag.probes.sim import EXPECTED
        for line in sys.stdin:
            try:
                parts = shlex.split(line.strip())
            except ValueError:
                continue
            if not parts:
                continue
            c = parts[0]
            if c == "q":
                engine.stop()
                return
            if c == "mark":
                engine.mark_discomfort(" ".join(parts[1:]) or None)
                print("→ '지금 불편해요' 기록")
            elif c == "label" and len(parts) >= 3:
                engine.label_start(parts[1], parts[2])
                print(f"→ 정답 구간 시작: {parts[1]} (기대 판정: {parts[2]})")
            elif c == "end":
                engine.label_end()
                print("→ 정답 구간 끝")
            elif c == "sim" and len(parts) >= 2:
                if engine.set_sim_scenario(parts[1]):
                    engine.label_start(parts[1], EXPECTED[parts[1]])
                    print(f"→ 시뮬레이션 상황: {parts[1]} (정답 라벨 자동 시작)")
            else:
                print("명령: mark / label <시나리오> <기대 판정> / end / sim <시나리오> / q")

    threading.Thread(target=reader, daemon=True).start()
    try:
        ev = _pump(engine)
    except KeyboardInterrupt:
        engine.stop()
        ev = _pump(engine)
    sid = ev.data["session_id"]
    rows = engine.storage.live_accuracy(sid)
    if rows:
        print(f"\n정답 라벨이 있어요. 정확도 보기: python -m netdiag evaluate --session {sid}")


def cmd_list(args):
    st = Storage(args.db)
    print("저장된 기준")
    for b in st.list_baselines():
        when = dt.datetime.fromtimestamp(b["measured_at"] / 1000).strftime("%m/%d %H:%M") if b["measured_at"] else "-"
        stats = st.get_baseline_stats(b["id"])
        gw = stats.get("gw_rtt_p90", {}).get("median")
        ext = stats.get("ext_rtt_p90", {}).get("median")
        print(f"  {b['name']:<20} 측정 {when}  평소 공유기 {_v(gw, 'ms')} / 외부 {_v(ext, 'ms')}  "
              f"Wi-Fi {b['ssid'] or '-'}  외부 ping {b['ext_target']}"
              f"{'' if b['gw_ping_ok'] else '  (공유기 ping 막힘)'}")
    print("\n최근 세션")
    for s in st.list_sessions()[:15]:
        print(f"  #{s['id']:<4} {s['kind']:<10} {s['status']:<10} "
              f"{dt.datetime.fromtimestamp(s['started_at'] / 1000):%m/%d %H:%M}  {s['place'] or ''}")
        if s["note"]:
            print(f"        메모: {s['note']}")


def cmd_replay(args):
    from netdiag.tools.replay import print_accuracy, replay_session
    st, cfg = Storage(args.db), load_config(args.config)
    _, rows = replay_session(st, args.session, cfg, "fixed" if args.fixed else "personal")
    print_accuracy(rows, "고정 기준" if args.fixed else "개인 기준")
    if args.compare and not args.fixed:
        _, rows2 = replay_session(st, args.session, cfg, "fixed")
        print_accuracy(rows2, "고정 기준 (비교용)")


def cmd_evaluate(args):
    st = Storage(args.db)
    rows = st.live_accuracy(args.session)
    if not rows:
        print("이 세션에는 정답 라벨이 없어요.")
        return
    for r in rows:
        print(f"{r['scenario']:<14}{r['expected']:<16}{r['windows']:>5} 중 {r['correct']:>4} 정답 "
              f"({r['correct'] / r['windows'] * 100:.0f}%)")


def cmd_demo(args):
    """Windows 없이 전체 흐름을 몇 초 만에: 가상 기준 10분 + 가상 진단(상황 7가지) -> 정확도."""
    from netdiag.baseline.service import compute_baseline
    from netdiag.probes.sim import generate
    from netdiag.tools.replay import accuracy, print_accuracy, replay

    cfg = load_config(args.config)
    t0 = time.time() - 3600
    base_items, _ = generate([("normal", 600)], t0, seed=1)
    b = compute_baseline(base_items, cfg)
    print(f"가상 기준 측정 10분: {b.message} (윈도우 {b.windows_used}개, 제외 {b.windows_excluded}개)")
    for m in ("gw_rtt_p90", "ext_rtt_p90", "rssi_med", "dns_med"):
        s = b.stats[m]
        print(f"  {m:<12} 중앙값 {_v(s['median'])}  p90 {_v(s['p90'])}")

    plan = [("normal", 180), ("weak_signal", 180), ("normal", 120), ("congestion", 180), ("normal", 120),
            ("own_traffic", 180), ("normal", 120), ("isp", 180), ("normal", 120), ("dns", 180),
            ("normal", 120), ("disconnect", 120)]
    items, labels = generate(plan, t0 + 1200, seed=2)
    # 상황이 바뀐 직후 윈도우가 차는 동안(60초 + 히스테리시스 15초)은 평가에서 뺀다
    settle = cfg["window_sec"] + cfg["step_sec"] * cfg["hysteresis_n"]
    labels = [(s + settle, e, sc, ex) for s, e, sc, ex in labels]

    print_accuracy(accuracy(replay(items, cfg, b.stats, b.availability), labels), "A. 상황 7가지 · 개인 기준")
    print_accuracy(accuracy(replay(items, cfg, None), labels), "A. 상황 7가지 · 고정 기준")

    # B, C: 개인 기준이 필요한 이유
    for title, base_sc, plan2 in [
        ("B. 원래 아주 빠른 집 회선이 살짝 나빠짐", "home_normal",
         [("home_normal", 180), ("home_isp_mild", 240), ("home_normal", 180)]),
        ("C. 원래 느린 카페 회선 (평소 상태)", "cafe_normal", [("cafe_normal", 420)]),
    ]:
        bi, _ = generate([(base_sc, 600)], t0, seed=3)
        bb = compute_baseline(bi, cfg)
        it, lb = generate(plan2, t0 + 1200, seed=4)
        lb = [(s + settle, e, sc, ex) for s, e, sc, ex in lb]
        print_accuracy(accuracy(replay(it, cfg, bb.stats, bb.availability), lb), f"{title} · 개인 기준")
        print_accuracy(accuracy(replay(it, cfg, None), lb), f"{title} · 고정 기준")

    print("\n※ 가상 데이터라 숫자 자체는 의미가 없어요. 파이프라인 동작 확인과 실험 방법 예시용이에요.")


def force_utf8_stdio():
    """stdout/stderr 를 UTF-8 로 바꾼다.

    콘솔 창이 아니면(파일 리다이렉트, 파이프, IDE) Windows 에서 stdout 이 시스템 코드페이지
    (예: cp1252)가 되어 한국어 print 에서 UnicodeEncodeError 로 죽는다.
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass                     # reconfigure 가 없는 대체 스트림이면 그대로 둔다


def main(argv=None):
    force_utf8_stdio()
    p = argparse.ArgumentParser(prog="netdiag", description="기준 비교 네트워크 진단기")
    p.add_argument("--db", default=DEFAULT_DB_PATH)
    p.add_argument("--config", default=None)
    sub = p.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("baseline", help="기준 측정")
    b.add_argument("--place", required=True)
    b.add_argument("--minutes", type=float, default=None)
    b.add_argument("--yes", action="store_true", help="같은 이름 기준이 있어도 묻지 않고 교체")
    b.add_argument("--sim", nargs="?", const="normal", default=None, help="시뮬레이션 (시나리오)")
    b.add_argument("--block-gw", action="store_true", help="(시뮬레이션) 공유기 ping 막힌 네트워크")
    b.set_defaults(func=cmd_baseline)

    d = sub.add_parser("diagnose", help="진단")
    d.add_argument("--baseline", default=None, help="비교할 기준 이름 (없으면 자동)")
    d.add_argument("--sim", nargs="?", const="normal", default=None)
    d.add_argument("--block-gw", action="store_true")
    d.set_defaults(func=cmd_diagnose)

    sub.add_parser("list", help="기준, 세션 목록").set_defaults(func=cmd_list)

    r = sub.add_parser("replay", help="저장된 진단 세션 다시 판정")
    r.add_argument("--session", type=int, required=True)
    r.add_argument("--fixed", action="store_true", help="일반 기준값으로 판정")
    r.add_argument("--compare", action="store_true", help="개인 기준과 고정 기준 모두")
    r.set_defaults(func=cmd_replay)

    e = sub.add_parser("evaluate", help="실시간 판정 정확도 (정답 라벨 기준)")
    e.add_argument("--session", type=int, required=True)
    e.set_defaults(func=cmd_evaluate)

    sub.add_parser("demo", help="가상 데이터로 전체 흐름 확인").set_defaults(func=cmd_demo)

    args = p.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
