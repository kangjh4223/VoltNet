"""콘솔 버전 화면. 백엔드 개발과 실험은 이걸로 하고, PyQt 화면은 나중에 같은 Engine 위에 붙인다.

사용 예
  python -m netdiag demo                              # Windows 없이 전체 흐름 확인 (가상 데이터, 몇 초)
  python -m netdiag baseline --name "도서관 저녁"      # 기준 측정 10분 (이름은 자유롭게)
  python -m netdiag baseline --name 테스트 --sim --minutes 2
  python -m netdiag diagnose                          # 진단 (Wi-Fi 에 맞는 기준 자동 선택)
  python -m netdiag diagnose --sim                    # 시뮬레이션 진단
  python -m netdiag list
  python -m netdiag replay --session 3 --compare      # 개인 기준 vs 고정 기준 정확도
  python -m netdiag evaluate --session 3 --settle     # 실시간 판정 정확도 (단계 시작 후 75초 제외)
  python -m netdiag experiment --plan plans/home_basic.json   # 단계별 안내 + 정답 라벨 자동 기록
  python -m netdiag experiment --plan plans/home_basic.json --phase 2 --baseline "도서관 저녁"   # 2차 (기준 지정 필수)
  python -m netdiag report                            # 보고서용 표 (reports/)
  python -m netdiag sensitivity                       # 기준값 민감도 분석 (reports/sensitivity.md, 동결 설정은 그대로)
  python -m netdiag recompute-baselines               # 측정 계산을 바꾼 뒤 기준 통계 다시 계산
  python -m netdiag backup --to E:/netdiag_backup     # 날짜 붙은 DB 사본
  python -m netdiag ui [--sim]                        # 데스크톱 화면

진단 중 입력 명령
  mark [메모]            지금 불편함 표시
  label <시나리오> <기대 판정>   실험 정답 구간 시작 (예: label 신호약함실험 "신호 약함")
  end                   정답 구간 끝
  sim <시나리오>          (시뮬레이션) 상황 바꾸기 + 자동으로 정답 라벨 시작
  q                     중지
"""
import argparse
import datetime as dt
import shlex
import sqlite3
import sys
import tempfile
import threading
import time

from netdiag.config import DEFAULT_DB_PATH, load_config
from netdiag.messages import polish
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
        sys.exit("실제 측정은 Windows 에서만 됩니다. 다른 환경에서는 --sim 을 붙이세요.")
    from netdiag.probes.live import LiveProbeSet
    from netdiag.proc_guard import kill_children_on_exit
    kill_children_on_exit()          # 강제 종료돼도 ping -t 자식이 남지 않게 (이 프로그램이 만든 자식만)
    return LiveProbeSet


def _make_engine(args):
    cfg = load_config(args.config)
    line_lookup = None
    if getattr(args, "sim", None) is None:          # 실제 측정일 때만 회선 정보(공인 IP·통신사) 조회, 표시용
        from netdiag.lineinfo import line_info as line_lookup
        try:                                        # (실험 브랜치) 진단·화면이 회선을 물을 때 갈아타기용 네트워크 기억에도 남김
            from netdiag.experimental.netmemo import wrap_line_lookup
            line_lookup = wrap_line_lookup(line_lookup)
        except ImportError:
            pass
    wifi = None                                     # (실험 브랜치) 화면 '탐색' 칸: Wi-Fi 탐색·측정·갈아타기
    try:
        from netdiag.experimental.service import SimWifiService, WifiService
        if getattr(args, "sim", None) is not None:
            wifi = SimWifiService()
        elif WifiService.available:
            wifi = WifiService()
    except ImportError:
        pass
    return Engine(Storage(args.db), cfg, _probe_factory(args), line_lookup=line_lookup, wifi=wifi), cfg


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
        print(f"진단 시작 (세션 {d['session_id']}) · 비교 기준: {b}\n첫 판정까지 약 1분 걸립니다.")
    elif t == "window":
        r = d["result"]
        s = r.stats
        print(f"[{_hms(r.ts)}] {r.verdict:<12} 원판정={r.raw.label:<10} "
              f"공유기 {_v(s.get('gw_rtt_p90'), 'ms')} 손실 {_v(s.get('gw_loss_pct'), '%')} | "
              f"외부 {_v(s.get('ext_rtt_p90'), 'ms')} | 신호 {_v(s.get('rssi_med'))} | "
              f"DNS {_v(s.get('dns_med'), 'ms')} | 트래픽 {_v(s.get('bg_mbps'), 'M')}{_weak_note(r)}")
    elif t == "verdict_change":
        r = d["result"]
        print("\n" + "=" * 70)
        print(f"  판정 변경: {r.previous or '-'} → {r.verdict}  (확신도 {r.confidence or '-'})")
        for line in r.reasons:
            print(f"   · {line}")
        print("=" * 70)
    elif t == "explanation":
        why = "" if d["ok"] or not d.get("error") else f" ({d['error']})"
        print(f"\n[설명{'' if d['ok'] else ' · 기본 문구'}{why}] {d['text']}\n")
    elif t in ("probe_note", "notice"):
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
    from netdiag.config import baseline_name
    engine, cfg = _make_engine(args)
    # --name: 사용자가 정한 이름 그대로 (앞뒤 공백만 정리). --place: 예전 방식 '장소-시간대-요일' (호환용)
    name = args.name if args.name is not None else baseline_name(args.place, time.time())
    duration = int(args.minutes * 60) if args.minutes else None
    try:
        r = engine.start_baseline(name, confirm_replace=args.yes, duration_sec=duration)
        if r["needs_confirm"]:
            ans = input(f"'{r['name']}' 기준이 이미 있습니다. 새로 측정하면 이전 기록은 삭제됩니다. 계속하시겠습니까? (y/N) ")
            if ans.strip().lower() != "y":
                return
            r = engine.start_baseline(name, confirm_replace=True, duration_sec=duration)
    except ValueError as e:
        sys.exit(str(e))
    print(f"기준 측정 시작: {r['name']} (세션 {r['session_id']})")
    print("측정하는 동안 다운로드나 영상 시청은 잠시 멈추세요. Ctrl+C 로 중단.")
    try:
        _pump(engine)
    except KeyboardInterrupt:
        engine.stop()
        _pump(engine)


def cmd_diagnose(args):
    engine, cfg = _make_engine(args)
    try:
        engine.start_diagnosis(args.baseline)
    except ValueError as e:
        sys.exit(str(e))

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
                print("→ '지금 불편함' 기록")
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
        print(f"\n정답 라벨이 있습니다. 정확도 보기: python -m netdiag evaluate --session {sid}")


def cmd_list(args):
    st = Storage(args.db)
    from netdiag.config import measured_label
    print("저장된 기준")
    for b in st.list_baselines():
        when = measured_label(b["measured_at"] / 1000 if b["measured_at"] else None, b["time_slot"])
        stats = st.get_baseline_stats(b["id"])
        gw = stats.get("gw_rtt_p90", {}).get("median")
        ext = stats.get("ext_rtt_p90", {}).get("median")
        used = st.experiment_sessions(b["id"])
        print(f"  {b['name']:<20} {when}  평소 공유기 {_v(gw, 'ms')} / 외부 {_v(ext, 'ms')}  "
              f"Wi-Fi {b['ssid'] or '-'}  외부 ping {b['ext_target']}"
              f"{'' if b['gw_ping_ok'] else '  (공유기 ping 막힘)'}"
              f"{f'  (실험 세션 {len(used)}개에 쓰임: 교체 안 됨)' if used else ''}"
              f"{'  (화면 목록에서 지움: 기록은 남아 있음)' if b.get('hidden') else ''}")
    print("\n최근 세션")
    for s in st.list_sessions()[:15]:
        print(f"  #{s['id']:<4} {s['kind']:<10} {s['status']:<10} "
              f"{dt.datetime.fromtimestamp(s['started_at'] / 1000):%m/%d %H:%M}  {s['place'] or ''}")
        if s["note"]:
            print(f"        메모: {s['note']}")


def _settle(args, cfg):
    """--settle: 없으면 0, 값 없이 쓰면 자동(윈도우 + 히스테리시스 = 기본 75초), 숫자면 그 초."""
    from netdiag.tools.experiment import auto_settle
    v = getattr(args, "settle", None)
    if v is None:
        return 0
    return auto_settle(cfg) if v == "auto" else float(v)


def _settle_title(settle):
    return f" · 정답 구간 시작 후 {settle:.0f}초 제외" if settle else ""


def _maybe_recheck(args, st, cfg):
    """--recheck: 정답 구간의 재현 여부를 지금 설정(rssi_source 등)으로 다시 확인해 저장."""
    if not getattr(args, "recheck", False):
        return
    from netdiag.tools.experiment import recheck_session
    for lid, status, note in recheck_session(st, args.session, cfg):
        print(f"재현 다시 확인: 라벨 #{lid} {status} · {note}")


def cmd_recompute_baselines(args):
    from netdiag.tools.recompute import recompute_baselines
    st, cfg = Storage(args.db), load_config(args.config)
    rows = recompute_baselines(st, cfg, args.name or None)
    if not rows:
        print("저장된 기준이 없습니다.")
    for r in rows:
        print(f"{'✔' if r.ok else '✘'} {r.name}: {r.message}")
        for m, unit in (("rssi_med", "dBm"), ("gw_rtt_p90", "ms"), ("ext_rtt_p90", "ms"), ("rx_rate_med", "Mbps")):
            if r.before.get(m) != r.after.get(m):
                print(f"    {m:<12} {_v(r.before.get(m), unit)} → {_v(r.after.get(m), unit)}")


def cmd_report(args):
    from netdiag.tools.report import MODE_KO, PHASE_KO, write_report
    st, cfg = Storage(args.db), load_config(args.config)
    settle = _settle(args, cfg)
    summary, files = write_report(st, cfg, args.out, settle, set(args.session) if args.session else None)
    if not summary:
        print("정답 라벨이 있는 진단 세션이 없습니다.")
        return
    for phase, d in summary.items():
        t = d["total"]
        print(f"{PHASE_KO[phase]} · 세션 {', '.join(map(str, d['sessions']))} · 재현 실패 {len(d['repro_fail'])}단계")
        for m in ("live", "personal", "fixed"):
            c, w = t[m]
            print(f"    {MODE_KO[m]:<12} {c}/{w}" + (f" ({c / w * 100:.0f}%)" if w else ""))
    print("저장:", ", ".join(files))


def cmd_sensitivity(args):
    from netdiag.tools.sensitivity import write
    st, cfg = Storage(args.db), load_config(args.config)
    settle = _settle(args, cfg)
    rows, used, files = write(st, cfg, args.out, settle, set(args.session) if args.session else None,
                              tuple(args.watch or ()))
    if not used:
        print("정답 라벨이 있는 진단 세션이 없습니다.")
        return
    print(f"평가 세션 {', '.join(f'{sid}({p}차)' for sid, p in used)} · 설정 변형 {len(rows)}개 (동결 설정은 바꾸지 않았습니다)")
    print("저장:", ", ".join(files))


def cmd_replay(args):
    from netdiag.tools.replay import print_accuracy, replay_session
    st, cfg = Storage(args.db), load_config(args.config)
    _maybe_recheck(args, st, cfg)
    settle = _settle(args, cfg)
    _, rows = replay_session(st, args.session, cfg, "fixed" if args.fixed else "personal", settle)
    print_accuracy(rows, ("고정 기준" if args.fixed else "개인 기준") + _settle_title(settle))
    if args.compare and not args.fixed:
        _, rows2 = replay_session(st, args.session, cfg, "fixed", settle)
        print_accuracy(rows2, "고정 기준 (비교용)" + _settle_title(settle))


def cmd_evaluate(args):
    from netdiag.tools.experiment import live_accuracy_rows
    from netdiag.tools.replay import print_accuracy
    st, cfg = Storage(args.db), load_config(args.config)
    if not st.get_labels(args.session):
        print("이 세션에는 정답 라벨이 없습니다.")
        return
    _maybe_recheck(args, st, cfg)
    settle = _settle(args, cfg)
    print_accuracy(live_accuracy_rows(st, args.session, settle), "실시간 판정 정확도" + _settle_title(settle))


def _weak_note(r):
    """정상인데 신호만 약할 때 진행 줄 끝에 붙이는 경고."""
    d = r.raw.detail or {}
    if not d.get("weak_signal"):
        return ""
    cur, base = d.get("rx_rate"), d.get("rx_rate_base")
    link = f", 링크 {_v(base)}→{_v(cur)}Mbps" if cur is not None and base is not None else ""
    return f" ⚠ 신호 약함{link}"


def _brief(r):
    """실험 진행 줄에 붙일 지금 상태 요약."""
    if r is None:
        return "첫 판정을 기다리는 중"
    s = r.stats
    verdict = "준비 중 (첫 1분)" if r.verdict == "판정 중" else r.verdict
    raw = f"(원판정 {r.raw.label}) " if r.raw.label not in (r.verdict, "판정 중") else ""
    return (f"판정 {verdict} {raw}· 신호 {_v(s.get('rssi_med'))} · 공유기 {_v(s.get('gw_rtt_p90'), 'ms')} · "
            f"외부 {_v(s.get('ext_rtt_p90'), 'ms')} · 트래픽 {_v(s.get('bg_mbps'), 'M')}{_weak_note(r)}")


def cmd_experiment(args):
    import dataclasses

    from netdiag.analysis.reproduction import NO_DATA, NOT_REPRODUCED, REPRODUCED
    from netdiag.tools.experiment import (CURRENT_PHASE, FREEZE_TAGS, ExperimentRunner, auto_settle, check_step,
                                          fmt_duration,
                                          freeze_status, live_accuracy_rows, load_plan, phase2_condition,
                                          phase_note)
    from netdiag.tools.replay import print_accuracy
    try:
        name, desc, steps = load_plan(args.plan)
    except (OSError, ValueError) as e:
        sys.exit(f"계획 파일을 읽을 수 없습니다: {e}")
    if args.step_sec:
        steps = [dataclasses.replace(s, sec=args.step_sec) for s in steps]
    notes = [f"실험: {name}"]
    frozen = args.phase is not None and args.phase >= 2          # 동결 실험 (2차 = config-v1, 3차 = config-v2, 4차 = config-v3)
    if frozen and not args.baseline:
        sys.exit(f"{args.phase}차 실험은 비교 기준을 직접 정해야 합니다: --baseline <기준 이름> "
                 "(이름은 python -m netdiag list 로 확인)")
    if frozen:
        tag = FREEZE_TAGS[args.phase]
        same, commit, msg = freeze_status(tag)
        notes.append(phase_note(args.phase, tag, commit))
        if args.phase != CURRENT_PHASE:
            print(f"⚠ 지금 코드의 동결 차수는 {CURRENT_PHASE}차({FREEZE_TAGS[CURRENT_PHASE]})입니다. "
                  f"새 실험은 --phase {CURRENT_PHASE} 로 진행하세요.")
        if same:
            print(f"{args.phase}차 실험 ({tag}, 커밋 {commit}): {msg}")
        else:
            print("=" * 70 + f"\n  ⚠ {msg}\n  {args.phase}차 실험은 동결된 버전({tag})으로만 해야 합니다 "
                  "(docs/dev-notes.md 동결 규칙).\n" + "=" * 70)
            try:
                ans = input(f"그래도 {args.phase}차로 기록하며 진행하시겠습니까? (y/N) ")
            except EOFError:
                ans = ""
            if ans.strip().lower() != "y":
                sys.exit("실험을 시작하지 않았습니다.")
            notes.append(f"동결 확인 실패: {msg}")
    elif args.phase == 1:
        notes.append(phase_note(1))
    engine, cfg = _make_engine(args)
    settle = 0 if args.no_settle else auto_settle(cfg)
    baseline = args.baseline
    if frozen:                          # 다른 Wi-Fi 의 기준·기준 없음은 실험 조건 위반 → 시작하지 않음
        net = engine.probe_factory().network_info()
        b = engine.storage.get_baseline(args.baseline)
        if b is None:
            sys.exit(f"{args.phase}차 실험을 시작하지 않았습니다: ‘{args.baseline}’ 이라는 기준이 없습니다 (python -m netdiag list 로 확인).")
        why = phase2_condition(b, net.ssid if net else None)
        if why:
            sys.exit(f"{args.phase}차 실험을 시작하지 않았습니다: {why}")
        baseline = b["name"]            # 확인한 기준으로 시작 (start_diagnosis 가 다시 고르지 않게)
        print(f"비교 기준: {baseline} (지금 Wi-Fi 와 같은 Wi-Fi 에서 잰 기준)")

    print(f"실험: {name}" + (f" — {desc}" if desc else ""))
    print(f"단계 {len(steps)}개, 측정 시간 합계 {fmt_duration(sum(s.sec for s in steps))} "
          f"(단계 사이 준비 시간 제외)")
    print("단계마다 안내를 읽고, 안내대로 상황을 만든 다음 Enter 를 누르면 그 단계가 시작됩니다.")
    if settle:
        print(f"평가할 때 각 단계 시작 후 {fmt_duration(settle)}는 제외합니다 (판정이 새 상황을 따라오는 시간).")

    try:
        sid = engine.start_diagnosis(baseline)
    except ValueError as e:
        sys.exit(str(e))
    try:                                   # 실험 기능의 예비 연결이 다른 창에서 도는지 (11-23, 기록만. 예비 연결은 실험 중 멈춤)
        from netdiag.experimental import heartbeat
        if heartbeat.fresh():
            print("⚠ 다른 창에서 실험 기능 '예비 연결'이 켜져 있습니다. 실험 중에는 전환하지 않고 기다리지만, "
                  "실험 전에 설정에서 끄세요.")
            notes.append("예비 연결 켜져 있었음(실험 중 대기)")
    except Exception:
        pass
    engine.storage.append_session_note(sid, " / ".join(notes))
    shared = {"last": None}
    stopped = threading.Event()

    def printer():
        while True:
            ev = engine.events.get()
            if ev.type == "window":            # 5초 판정은 진행 줄에 요약해서 보여 줌
                shared["last"] = ev.data["result"]
                continue
            _print_event(ev)
            if ev.type == "stopped":
                stopped.set()
                return

    threading.Thread(target=printer, daemon=True).start()
    def step_end(label_id, i, step):
        """단계가 끝나면 측정값만으로 상황 재현 여부 확인 (판정은 안 봄)."""
        status, note = check_step(engine.storage, sid, label_id, cfg)
        note = polish(note)                        # 동결 모듈 문구 -> 콘솔 문체 (DB 기록은 그대로)
        if status == REPRODUCED:
            return f"  재현 확인: ✔ 재현됨 · {note}"
        if status == NOT_REPRODUCED:
            return f"  재현 확인: ✘ 재현 실패 · {note}" + chr(10) + "    → 이 단계는 정확도 계산에서 제외됩니다."
        if status == NO_DATA:
            return f"  재현 확인: ? 측정값 부족 · {note}"
        return None

    runner = ExperimentRunner(engine, name, steps, sim=args.sim is not None, status=lambda: _brief(shared["last"]),
                              on_step_end=step_end)
    finished = False
    try:
        finished = runner.run()
    except KeyboardInterrupt:
        print("\n실험을 중단했습니다.")
    finally:
        engine.stop()
        stopped.wait(15)

    print(f"\n실험 {'완료' if finished else '중단'}: {runner.completed}/{len(steps)}단계 · 세션 {sid}")
    rows = live_accuracy_rows(engine.storage, sid, settle)
    if rows:
        print_accuracy(rows, "시나리오별 정확도 (실시간 판정" + _settle_title(settle) + ")")
        print(f"\n같은 데이터로 개인 기준 vs 고정 기준 비교: python -m netdiag replay --session {sid} --compare --settle")
    else:
        print("기록된 정답 구간이 없습니다.")


def cmd_backup(args):
    """DB 를 날짜가 붙은 사본으로 복사 (USB·클라우드 폴더로)."""
    from netdiag.tools.backup import backup_db
    try:
        dest, info = backup_db(args.db, args.to)
    except (OSError, sqlite3.Error) as e:
        sys.exit(f"백업하지 못했습니다: {e}")
    print(f"백업했습니다: {dest} ({info['bytes'] / 1e6:.1f}MB, 무결성 검사 {info['integrity']})")
    print(f"  기준 {info['baselines']}개 · 세션 {info['sessions']}개 · ping {info['ping_results']}개 · "
          f"판정 {info['window_results']}개 · 정답 라벨 {info['ground_truth']}개")
    if info["integrity"] != "ok":
        sys.exit("사본의 무결성 검사가 실패했습니다. 다시 시도하세요.")


def cmd_knn_build(args):
    """kNN 판정 모델 파일 만들기 (윈도우 CSV -> config/knn_model.json)."""
    import os
    from netdiag.config import ROOT
    from netdiag.tools.knn_build import build, write
    out = args.out or os.path.join(ROOT, "config", "knn_model.json")
    try:
        model = build(args.csv, note=args.note or "")
    except (OSError, KeyError, ValueError) as e:
        sys.exit(f"모델을 만들지 못했습니다: {e}")
    write(model, out)
    print(f"모델을 저장했습니다: {out}")
    print(f"  사례 {len(model['x'])}개 · 단계 {len(model['step_label'])}개 · 라벨별 {model['counts']} · "
          f"k={model['k']} · 거리 {model['distance']} · 표준화 {model['scale']}")


def cmd_ui(args):
    """데스크톱 화면 (PySide6 + pyqtgraph)."""
    import os
    if args.capture:                                 # 캡처는 저장된 화면 설정(테마 등)을 안 씀 (늘 같은 화면). 화면 모듈보다 먼저
        os.environ.setdefault("NETDIAG_NO_PREFS", "1")
    try:
        from netdiag.ui.app import run
    except ImportError as e:
        sys.exit(f"화면을 띄우려면 PySide6 와 pyqtgraph 가 필요합니다: pip install PySide6 pyqtgraph ({e})")
    if args.capture and args.db == DEFAULT_DB_PATH:
        # 캡처는 정해진 흐름(시뮬레이션 기준점 측정·진단)을 실제로 돌리므로 실제 DB 에 쓰면 안 됨 (11-22: 캡처가 실제 DB 에
        # 시뮬레이션 기준점 '도서관 오후'와 세션을 남겼고, 두 번째 캡처는 같은 이름 교체 확인 창에서 멈췄음) -> 빈 임시 DB
        args.db = os.path.join(tempfile.mkdtemp(prefix="netdiag_capture_"), "capture.db")
    engine, cfg = _make_engine(args)
    code = run(engine, cfg, sim=args.sim is not None, baseline_sec=args.baseline_sec, capture=args.capture)
    sys.exit(code)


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

    print("\n※ 가상 데이터라 숫자 자체는 의미가 없습니다. 파이프라인 동작 확인과 실험 방법 예시용입니다.")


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


RECHECK_HELP = "정답 구간의 상황 재현 여부를 지금 설정으로 다시 확인 (측정값만 사용)"
SETTLE_HELP = "정답 구간 시작 직후는 평가에서 빼기 (값 없이 쓰면 윈도우+히스테리시스=75초, 숫자면 그 초)"


def main(argv=None):
    force_utf8_stdio()
    p = argparse.ArgumentParser(prog="netdiag", description="VoltNet: 기준 비교 네트워크 진단")
    p.add_argument("--db", default=DEFAULT_DB_PATH)
    p.add_argument("--config", default=None)
    sub = p.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("baseline", help="기준 측정")
    bn = b.add_mutually_exclusive_group(required=True)
    bn.add_argument("--name", help='기준 이름 (자유롭게, 예: "도서관 저녁"). 시간대·요일은 측정 시각으로 자동 기록')
    bn.add_argument("--place", help="(호환용) 장소만 주면 예전 방식 이름 '장소-시간대-요일'")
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
    r.add_argument("--settle", nargs="?", const="auto", default=None, help=SETTLE_HELP)
    r.add_argument("--recheck", action="store_true", help=RECHECK_HELP)
    r.set_defaults(func=cmd_replay)

    e = sub.add_parser("evaluate", help="실시간 판정 정확도 (정답 라벨 기준)")
    e.add_argument("--session", type=int, required=True)
    e.add_argument("--settle", nargs="?", const="auto", default=None, help=SETTLE_HELP)
    e.add_argument("--recheck", action="store_true", help=RECHECK_HELP)

    rp = sub.add_parser("report", help="보고서용 표 (1차/2차 나눠서, 마크다운 + CSV)")
    rp.add_argument("--out", default="reports", help="저장할 폴더 (기본 reports)")
    rp.add_argument("--settle", nargs="?", const="auto", default="auto", help=SETTLE_HELP + " (기본 75초)")
    rp.add_argument("--session", type=int, action="append", help="이 세션만 (여러 번 쓸 수 있음)")
    rp.set_defaults(func=cmd_report)

    sv = sub.add_parser("sensitivity", help="기준값 민감도 분석: 기준값을 하나씩 바꿔 재생 (동결 설정은 그대로)")
    sv.add_argument("--out", default="reports", help="저장할 폴더 (기본 reports)")
    sv.add_argument("--settle", nargs="?", const="auto", default="auto", help=SETTLE_HELP + " (기본 75초)")
    sv.add_argument("--session", type=int, action="append", help="이 세션만 (여러 번 쓸 수 있음)")
    sv.add_argument("--watch", type=int, action="append",
                    help="정답 라벨이 없는 세션의 경고 수도 같이 보기 (예: --watch 30)")
    sv.set_defaults(func=cmd_sensitivity)

    rb = sub.add_parser("recompute-baselines", help="저장된 기준 측정값으로 기준 통계 다시 계산 (측정 방식을 고친 뒤)")
    rb.add_argument("--name", action="append", help="이 기준만 (여러 번 쓸 수 있음)")
    rb.set_defaults(func=cmd_recompute_baselines)
    e.set_defaults(func=cmd_evaluate)

    x = sub.add_parser("experiment", help="계획 파일대로 실험 (단계별 안내 + 정답 라벨 자동 기록)")
    x.add_argument("--plan", required=True, help="예: plans/home_basic.json")
    x.add_argument("--baseline", default=None, help="비교할 기준 이름 (없으면 자동, --phase 2 에서는 꼭 지정)")
    x.add_argument("--sim", nargs="?", const="normal", default=None,
                   help="시뮬레이션 (단계의 scenario 로 상황이 자동으로 바뀜)")
    x.add_argument("--block-gw", action="store_true")
    x.add_argument("--no-settle", action="store_true", help="단계 시작 직후도 평가에 넣기")
    x.add_argument("--step-sec", type=float, default=None, help="모든 단계 시간을 이 초로 (연습용)")
    x.add_argument("--phase", type=int, choices=(1, 2, 3, 4, 5), default=None,
                   help="1 = 1차(조정용), 2 = 2차(동결 config-v1), 3 = 3차(동결 config-v2), 4 = 4차(동결 config-v5, 규칙 판정), 5 = 5차(동결 config-v6, kNN 판정). "
                        "동결 태그와 같은지 확인 후 기록, report 가 이 표시로 나눕니다")
    x.set_defaults(func=cmd_experiment)

    sub.add_parser("demo", help="가상 데이터로 전체 흐름 확인").set_defaults(func=cmd_demo)

    kb = sub.add_parser("knn-build", help="kNN 판정 모델 파일 만들기 (윈도우 CSV -> config/knn_model.json)")
    kb.add_argument("--csv", required=True, help="사례 윈도우 CSV (scratch/knn_dataset.py 의 windows.csv 형식, 모든 줄을 씀)")
    kb.add_argument("--out", default=None, help="저장할 파일 (기본 config/knn_model.json)")
    kb.add_argument("--note", default=None, help="모델 파일에 남길 메모")
    kb.set_defaults(func=cmd_knn_build)

    bk = sub.add_parser("backup", help="DB 를 날짜가 붙은 사본으로 복사 (측정 중이어도 됨)")
    bk.add_argument("--to", required=True, help="저장할 폴더 (예: USB 나 클라우드 동기화 폴더)")
    bk.set_defaults(func=cmd_backup)

    u = sub.add_parser("ui", help="데스크톱 화면")
    u.add_argument("--sim", nargs="?", const="normal", default=None, help="시뮬레이션 (화면에서 상황을 바꿀 수 있음)")
    u.add_argument("--block-gw", action="store_true")
    u.add_argument("--baseline-sec", type=int, default=None, help="기준 측정 시간(초). 연습·확인용")
    u.add_argument("--capture", default=None, help="정해진 흐름을 자동으로 돌리며 화면을 이 폴더에 저장하고 끝냄")
    u.set_defaults(func=cmd_ui)

    from netdiag.experimental.cli import add_parsers as add_experimental_parsers
    add_experimental_parsers(sub)

    args = p.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
