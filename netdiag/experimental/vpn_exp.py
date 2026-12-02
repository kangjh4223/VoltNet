"""VPN 감시(vpnwatch.judge)의 정확도 실험 (실험, 2026-12-02 사용자 결정: '회선 문제인지만 보면 된다').

무엇을 재나: VPN 을 켠 동안 감시가 '예비로 넘길 문제(지금 Wi-Fi 의 회선·Wi-Fi)'와 '넘겨도 소용없는 문제(서버 쪽 회선)'와
'정상'을 맞게 가르는가. 판정만 본다 (넘기지 않음 = 감시의 시험 모드와 같음). 그래야 단계마다 조건이 흔들리지 않는다.

상황 만들기: 출구 서버(오라클 무료 VM, 오사카)의 바깥 어댑터에 tc netem 으로 지연·손실을 넣는다.
  where='internet' : 서버 → 인터넷 쪽만 (터널 UDP 는 뺌)  = 서버 쪽 회선 문제   → 정답 server_line (넘기지 않아야 함)
  where='tunnel'   : 서버 → 노트북 터널 UDP 만             = 노트북~서버 사이 길 문제 → 정답 line (넘겨야 함)
  'tunnel' 은 진짜 집 회선 문제가 아니라 흉내다 (서버에서 노트북 쪽으로 가는 방향만 느려짐). 노트북에서 보면 '서버까지' 구간이
  느려지는 것이라 집 회선 문제와 같게 보이지만, 보고서에는 흉내라고 적는다. 진짜 집 회선 문제는 스팀 단계(수동, 계획 파일 따로).
  넣는 쪽은 서버가 내보내는 방향(egress)만. 응답이 돌아오는 방향은 그대로라 ping 응답 시간에는 넣은 만큼 한 번 더해진다.
  안전장치: netem 을 넣을 때마다 서버에 '단계 시간 + 여유' 뒤에 저절로 지우는 예약(systemd-run)을 같이 건다
  (노트북 프로그램이 죽어도 서버가 계속 느려져 있지 않게).

재현 확인 (판정과 독립, 결과를 보기 전에 정함): 서버 자신이 잰다. 노트북의 판정·측정값은 안 본다.
  server_internet : 서버 → 1.1.1.1 ping 100개(0.1초) 를 단계 끝무렵에. 지연이면 중앙값이 평소보다 넣은 지연의 절반 이상 늘었나,
                    손실이면 손실률이 넣은 손실의 절반 이상인가
  server_tunnel   : 서버 → 노트북 터널 주소 ping (같은 조건). 이 길은 평소에도 크게 흔들려서(12-02: 65~181ms) 중앙값 비교
  home_line       : 집 안 다른 기기에서 1.1.1.1 ping (원격 접속이 되면). 안 되면 '확인 안 함'
  laptop_traffic  : (2판) 노트북 트래픽(1초 값 p90)의 단계 중앙값이 bg_mbps.very_bad.value(10Mbps) 이상 = 정말 크게 받았나
  none            : 확인 안 함 (정상 단계)
정답 평가 (메인 실험과 같은 원칙):
  - 같은 판단이 3번(5초 간격) 이어져야 '확정' (메인 진단의 히스테리시스, 감시의 confirm_polls 와 같음)
  - 단계 시작 뒤 75초는 평가에서 뺌 (윈도우 60초 + 확정 15초), 평소를 재는 처음 base_sec 동안과 그 뒤 15초도 뺌
  - 재현 실패 단계는 정확도에서 빼고 따로 셈
  - 두 가지 정확도: ① 네 갈래(정상·Wi-Fi·지금 회선·서버 쪽, 2판은 + 내 사용량) 그대로 ② '넘길지' 두 갈래 (Wi-Fi·지금 회선 = 넘김)
"""
import json
import os
import re
import subprocess
import threading
import time

from netdiag.experimental import vpn
from netdiag.experimental import vpnwatch as vw

SETTLE_SEC = 75
CONFIRM = 3
SWITCH_KINDS = (vw.WIFI, vw.LINE)
TC, IP = "/usr/sbin/tc", "/usr/sbin/ip"
REPRO_PINGS, REPRO_INTERVAL = 100, 0.1


# ---------------------------------------------------------------- 서버에 넣는 지연·손실 (순수 함수: 명령 문자열만 만듦)

def netem_args(spec):
    """{'delay_ms', 'loss_pct'} → 'delay 150ms loss 10%' (순수 함수). 둘 다 없으면 ''."""
    parts = []
    if (spec or {}).get("delay_ms"):
        parts.append(f"delay {int(spec['delay_ms'])}ms")
    if (spec or {}).get("loss_pct"):
        parts.append(f"loss {float(spec['loss_pct']):g}%")
    return " ".join(parts)


def netem_script(spec, iface, tunnel_port, deadman_sec, unit):
    """서버에서 실행할 셸 명령 (순수 함수). 먼저 지우고, 넣고, 저절로 지우는 예약을 건다.
    prio 2칸: 1:1 = 그대로, 1:2 = netem. 'internet' 은 기본을 1:2 로, 터널 UDP(sport) 만 1:1.
    'tunnel' 은 반대로 기본 1:1, 터널 UDP 만 1:2."""
    where = spec.get("where")
    if where not in ("internet", "tunnel"):
        raise ValueError(f"where 는 internet 또는 tunnel: {where}")
    args = netem_args(spec)
    if not args:
        raise ValueError("delay_ms 나 loss_pct 가 필요합니다")
    band_default, band_match = ("1", "0") if where == "internet" else ("0", "1")
    flow_match = "1:1" if band_match == "0" else "1:2"
    priomap = " ".join([band_default] * 16)
    return " && ".join([
        f"sudo {TC} qdisc del dev {iface} root 2>/dev/null; true",
        f"sudo {TC} qdisc add dev {iface} root handle 1: prio bands 2 priomap {priomap}",
        f"sudo {TC} qdisc add dev {iface} parent 1:2 handle 20: netem {args}",
        f"sudo {TC} filter add dev {iface} parent 1: protocol ip prio 1 u32 "
        f"match ip protocol 17 0xff match ip sport {int(tunnel_port)} 0xffff flowid {flow_match}",
        f"sudo systemd-run --quiet --unit={unit} --on-active={int(deadman_sec)} {TC} qdisc del dev {iface} root",
    ])


def clear_script(iface):
    return f"sudo {TC} qdisc del dev {iface} root 2>/dev/null; sudo systemctl stop 'voltnet-netem-*.timer' 2>/dev/null; true"


# ---------------------------------------------------------------- 재현 확인 (순수 함수)

# 영어(time=) 와 한국어 로캘(시간=) 출력 모두 (12-02: 집 서버가 ko_KR 이라 모든 응답을 손실로 읽었음)
_RTT = re.compile(r"(?:time|시간)[=<]([\d.]+) ?ms")


def parse_ping(text, sent=None):
    """리눅스 ping 출력 → {n, ok, loss_pct, median} (순수 함수). sent 가 없으면 'N packets transmitted' 에서."""
    import statistics
    rtts = [float(x) for x in _RTT.findall(text or "")]
    m = re.search(r"(\d+) (?:packets transmitted|패킷이 전송됨)", text or "")
    n = int(m.group(1)) if m else (sent or len(rtts))
    if not n:
        return {"n": 0, "ok": 0, "loss_pct": None, "median": None}
    return {"n": n, "ok": len(rtts), "loss_pct": round(100.0 * (n - len(rtts)) / n, 1),
            "median": round(statistics.median(rtts), 1) if rtts else None}


def repro_ok(kind, spec, normal, measured):
    """재현됐나 (순수 함수, 판정은 안 봄). 반환 (True|False|None, 근거). None = 확인 안 함.
    지연: 중앙값이 평소보다 넣은 지연의 절반 이상 늘었나. 손실: 손실률이 넣은 손실의 절반 이상인가. 둘 다 넣었으면 둘 다
    (spec['any'] 면 둘 중 하나: 스팀처럼 직접 넣지 않은 상황에서 '지연 또는 손실')."""
    if kind in (None, "none"):
        return None, "확인 안 함"
    if not measured or not measured.get("n"):
        return None, "측정 못 함"
    notes, oks = [], []
    d = (spec or {}).get("delay_ms")
    if d:
        b, m = (normal or {}).get("median"), measured.get("median")
        if b is None or m is None:
            return None, "중앙값 없음"
        got = m - b
        oks.append(got >= 0.5 * d)
        notes.append(f"중앙값 {b:.0f} → {m:.0f}ms (+{got:.0f}, 기준 +{0.5 * d:.0f})")
    lp = (spec or {}).get("loss_pct")
    if lp:
        got = measured.get("loss_pct") or 0.0
        oks.append(got >= 0.5 * lp)
        notes.append(f"손실 {got:.0f}% (기준 {0.5 * lp:g}%)")
    if not notes:
        return None, "넣은 것 없음"
    ok = any(oks) if (spec or {}).get("any") else all(oks)
    return ok, ", ".join(notes) + (" (둘 중 하나)" if (spec or {}).get("any") else "")


def laptop_traffic_ok(values, min_mbps):
    """노트북 다운로드 단계가 재현됐나 (순수 함수, 판정은 안 봄): 단계 안 판단 시점마다의 노트북 트래픽(1초 값 p90)의
    중앙값이 min_mbps 이상인가. 반환 (True|False|None, 근거)."""
    import statistics
    v = [x for x in values or [] if x is not None]
    if not v:
        return None, "노트북 트래픽 기록 없음"
    m = statistics.median(v)
    return m >= min_mbps, f"노트북 트래픽 중앙값 {m:.1f}Mbps (기준 {min_mbps:g}Mbps 이상)"


# ---------------------------------------------------------------- 평가 (순수 함수)

def confirmed(kinds, n=CONFIRM):
    """5초마다의 판단 목록 → 확정 판단 목록 (같은 판단이 n번 이어지면 확정, 그 전엔 앞의 확정 유지. None 은 판단 못 함)."""
    out, cur, last, streak = [], None, None, 0
    for k in kinds:
        if k is None:
            last, streak = None, 0
        elif k == last:
            streak += 1
        else:
            last, streak = k, 1
        if last is not None and streak >= n:
            cur = last
        out.append(cur)
    return out


def should_switch(kind):
    return kind in SWITCH_KINDS


def evaluate(rec, settle=SETTLE_SEC):
    """실험 기록 하나 → 단계별 결과 (순수 함수).
    rec: {'base_done': 초, 'polls': [{t, step, kind}], 'steps': [{i, scenario, expected, accept, start, end, repro}]}
    반환 [{i, scenario, expected, repro, n, correct, correct_switch, counts}] — n 은 평가한 판정 수."""
    polls = rec.get("polls") or []
    conf = confirmed([p.get("kind") for p in polls])
    base_done = rec.get("base_done")
    out = []
    for s in rec.get("steps") or []:
        accept = s.get("accept") or [s.get("expected")]
        want_switch = any(should_switch(a) for a in accept)
        counts, n, ok, ok_sw = {}, 0, 0, 0
        for p, c in zip(polls, conf):
            if p.get("step") != s["i"] or p["t"] < s["start"] + settle:
                continue
            if base_done is None or p["t"] < base_done + CONFIRM * 5:
                continue
            key = c or "판정 중"
            counts[key] = counts.get(key, 0) + 1
            n += 1
            ok += c in accept
            ok_sw += c is not None and should_switch(c) == want_switch
        out.append({"i": s["i"], "scenario": s.get("scenario"), "expected": s.get("expected"), "accept": accept,
                    "repro": (s.get("repro") or {}).get("ok"), "repro_note": (s.get("repro") or {}).get("note"),
                    "n": n, "correct": ok, "correct_switch": ok_sw, "counts": counts})
    return out


def totals(rows):
    """단계 결과들 → 재현 실패를 뺀 합계 {n, correct, correct_switch, failed_steps} (순수 함수)."""
    use = [r for r in rows if r["repro"] is not False]
    return {"n": sum(r["n"] for r in use), "correct": sum(r["correct"] for r in use),
            "correct_switch": sum(r["correct_switch"] for r in use),
            "failed_steps": sum(1 for r in rows if r["repro"] is False)}


# ---------------------------------------------------------------- 서버 원격 실행

class Remote:
    def __init__(self, host):
        self.host = host

    def run(self, cmd, timeout=60):
        try:
            r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", self.host, cmd],
                               capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=timeout, creationflags=vpn.NO_WINDOW)
            return r.returncode, r.stdout, r.stderr
        except Exception as e:
            return 255, "", str(e)


def server_info(rm):
    """서버 바깥 어댑터 이름과 Tailscale 이 쓰는 UDP 포트."""
    rc, out, err = rm.run(f"{IP} route show default; sudo ss -ulpn | grep tailscaled")
    if rc != 0:
        return None, None, (err or out).strip()
    m = re.search(r"default via \S+ dev (\S+)", out)
    p = re.search(r"0\.0\.0\.0:(\d+)\s.*tailscaled", out)
    return (m.group(1) if m else None), (int(p.group(1)) if p else None), ""


def server_ping(rm, target, count=REPRO_PINGS, interval=REPRO_INTERVAL):
    rc, out, _ = rm.run(f"sudo ping -n -c {count} -i {interval} -W 1 {target}", timeout=count * interval + 30)
    return parse_ping(out, count)


REPRO_TARGET = {"server_internet": "1.1.1.1"}      # server_tunnel 은 노트북 터널 주소, home_line 은 --home-host


# ---------------------------------------------------------------- 실행

def _load_plan(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _freeze_note(tag):
    """판정 코드가 정해 둔 태그와 같은지 (실험 전에 기준을 고정). 반환 (같음 bool|None, 메모)."""
    files = ["netdiag/experimental/vpnwatch.py", "config/thresholds.json", "netdiag/experimental/vpn_exp.py"]
    try:
        if subprocess.run(["git", "rev-parse", "-q", "--verify", f"refs/tags/{tag}"], capture_output=True,
                          creationflags=vpn.NO_WINDOW).returncode != 0:
            return None, f"태그 {tag} 없음 (판정 기준이 고정되지 않은 상태)"
        diff = subprocess.run(["git", "diff", "--stat", tag, "--"] + files, capture_output=True, text=True,
                              creationflags=vpn.NO_WINDOW).stdout.strip()
        return (not diff), (f"{tag} 와 같음" if not diff else f"{tag} 와 다름: {diff.splitlines()[-1]}")
    except Exception as e:
        return None, f"확인 못 함: {e}"


def restore_exit_node(prev, now_name):
    """출구 서버를 실험 전 상태로 (켠 채 끝나면 서버가 죽었을 때 노트북 인터넷이 막힘, 12-02 실제로 겪음)."""
    if prev == now_name:
        return None
    ok, _ = vpn.use_exit_node(prev) if prev else vpn.clear_exit_node()
    return ok


def cmd_wifi_vpn_exp(args):
    """실험 전 출구 서버 상태를 기억했다가, 어떤 이유로 끝나든(일찍 끝남·오류·Ctrl+C) 되돌린다."""
    prev = (vpn.status().get("exit_node") or {}).get("name")
    try:
        return _run_exp(args)
    finally:
        now_name = (vpn.status().get("exit_node") or {}).get("name")
        ok = restore_exit_node(prev, now_name)
        if ok is not None:
            print("출구 서버를 실험 전 상태로 되돌렸습니다 (" + (prev or "끔") + ")" + ("" if ok else " ← 실패! tailscale set --exit-node= 로 끄세요"))


def _run_exp(args):
    from netdiag.config import load_config
    from netdiag.experimental import probe_live as pl
    from netdiag.experimental.vpn_cli import _git_rev, _fmt, _save_rec, _nic_bytes, _Traffic

    plan = _load_plan(args.plan)
    server = args.server or plan.get("server")
    node = args.exit_node or plan.get("exit_node")
    frozen, freeze_note = _freeze_note(args.tag)
    print(f"실험: {plan.get('name')} · {plan.get('description', '')}")
    print(f"판정 기준 고정: {freeze_note}")

    rm = Remote(server)                                 # 출구 서버를 켜기 전에 서버부터 확인 (켠 뒤 서버가 죽어 있으면 인터넷이 막힘)
    iface, tport, err = server_info(rm)
    if not iface or not tport:
        print(f"서버 정보를 못 읽었습니다 ({server}): {err}. 출구 서버를 켜지 않고 끝냅니다")
        return 1
    rm.run(clear_script(iface))
    st = vpn.status()
    en = st.get("exit_node")
    if not (en and en.get("online") and en.get("ip")) or (node and en.get("name") != node):
        print(f"출구 서버 {node} 를 켭니다")
        ok, msg = vpn.use_exit_node(node)
        st = vpn.wait_exit_node(True)
        en = st.get("exit_node")
        if not (ok and en and en.get("online")):
            print(f"출구 서버를 켜지 못했습니다: {msg}")
            return 1

    print(f"서버 {en['name']} · 바깥 어댑터 {iface} · 터널 UDP {tport} · 연결 {en.get('path')}")

    main_cfg = load_config(None)
    metrics = main_cfg["metrics"]
    cut = (main_cfg.get("rules") or {}).get("disconnect_loss_pct", 80)
    cfg = dict(vw.DEFAULT)
    alias = args.iface
    pip, pgw, _ = pl.ip_config(alias)
    if not pip:
        print(f"{alias} 에 주소가 없습니다")
        return 1
    self_ip = st.get("self_ip")

    print("서버에서 평소 값을 잽니다 (인터넷·노트북 쪽, 각 10초)")
    normal = {"server_internet": server_ping(rm, REPRO_TARGET["server_internet"]),
              "server_tunnel": server_ping(rm, self_ip)}
    if args.home_host:
        normal["home_line"] = server_ping(Remote(args.home_host), "1.1.1.1")
        print(f"  집 안 기기 → 인터넷 중앙값 {_fmt(normal['home_line']['median'])}ms (손실 {_fmt(normal['home_line']['loss_pct'])}%)")
    print(f"  서버 → 인터넷 중앙값 {_fmt(normal['server_internet']['median'])}ms · "
          f"서버 → 노트북 중앙값 {_fmt(normal['server_tunnel']['median'])}ms")

    p = {"gw": pl.Pinger(pip, pgw, cfg["ping_interval"]) if pgw else None,
         "srv": pl.Pinger("0.0.0.0", en["ip"], cfg["ping_interval"]),
         "ext": pl.Pinger("0.0.0.0", cfg["ext_host"], cfg["ping_interval"])}
    for x in p.values():
        if x:
            x.start()
            time.sleep(0.25)
    traffic = _Traffic([alias])

    def samples(key):
        return (p[key].samples.get("idle") if p.get(key) else None) or []

    traffic.start()
    print("내 기기 트래픽: " + (f"터널({traffic.tunnel}) 기준" if traffic.tunnel else "터널 어댑터를 못 찾아 실제 어댑터 기준"))
    t0 = time.time()
    rel = lambda t: round(t - t0, 1)  # noqa: E731
    base, base_done, polls, steps, paths = None, None, [], [], []
    stop_all = False
    try:
        for i, s in enumerate(plan["steps"]):
            spec = s.get("netem")
            print(f"\n=== 단계 {i + 1}/{len(plan['steps'])}: {s.get('title', s['scenario'])} "
                  f"({s['sec']}초, 정답 {', '.join(vw.KIND_KO.get(a, a) for a in (s.get('accept') or [s['expected']]))})")
            if s.get("instruction"):
                print(s["instruction"])
            if s.get("manual") and not args.auto:
                input("준비되면 Enter ")
            start = time.time()
            unit = f"voltnet-netem-{int(start)}"
            if spec:
                rc, out, err = rm.run(netem_script(spec, iface, tport, s["sec"] + 120, unit))
                if rc != 0:
                    print(f"서버에 지연·손실을 넣지 못했습니다: {(err or out).strip()}")
                    stop_all = True
                    break
                print(f"서버: {spec['where']} 쪽에 {netem_args(spec)} (단계 끝나면 지움, 안전 예약 {s['sec'] + 120}초)")
            step = {"i": i, "scenario": s["scenario"], "title": s.get("title"), "expected": s["expected"],
                    "accept": s.get("accept"), "netem": spec, "start": rel(start), "end": None, "repro": None}
            steps.append(step)
            repro_kind = s.get("repro", "none")
            repro_res, repro_thread = {}, None
            end = start + s["sec"]
            while time.time() < end:
                left = end - time.time()
                if repro_thread is None and repro_kind not in ("none", "laptop_traffic") \
                        and left <= REPRO_PINGS * REPRO_INTERVAL + 8:
                    target = {"server_tunnel": self_ip, "home_line": "1.1.1.1"}.get(repro_kind,
                                                                                    REPRO_TARGET.get(repro_kind))
                    host = Remote(args.home_host) if repro_kind == "home_line" else rm
                    if repro_kind == "home_line" and not args.home_host:
                        host = None
                    if host:
                        repro_thread = threading.Thread(
                            target=lambda h=host, tg=target: repro_res.update(m=server_ping(h, tg)), daemon=True)
                        repro_thread.start()
                    else:
                        repro_thread = False
                time.sleep(min(5.0, max(0.1, end - time.time())))
                now = time.time()
                gw, srv, ext = (vw.stats(samples(k), now - cfg["window_sec"], now) for k in ("gw", "srv", "ext"))
                if base is None:
                    if now - t0 < cfg["base_sec"]:
                        print(f"[{time.strftime('%H:%M:%S')}] 평소 재는 중 ({now - t0:.0f}/{cfg['base_sec']}초) · "
                              f"공유기 {_fmt(gw['p90'])} · 서버까지 {_fmt(srv['p90'])} · 인터넷 {_fmt(ext['p90'])}ms")
                        continue
                    g0, s0, e0 = (vw.stats(samples(k), t0, now) for k in ("gw", "srv", "ext"))
                    base, base_done = vw.make_base(g0, s0, e0), rel(now)
                    print(f"평소: 공유기 p90 {_fmt(g0['p90'])} · 서버까지 p90 {_fmt(s0['p90'])} · "
                          f"인터넷 p90 {_fmt(e0['p90'])}ms (손실 {_fmt(s0['loss_pct'])}/{_fmt(e0['loss_pct'])}%)")
                    continue
                own = vw.traffic_mbps(traffic.out, now - cfg["window_sec"], now)
                kind, why = vw.judge(gw, srv, ext, base, metrics, cut, cfg["min_samples"], own, cfg["own_traffic_level"])
                polls.append({"t": rel(now), "step": i, "kind": kind, "why": why, "gw": gw, "srv": srv, "ext": ext,
                              "own_mbps": own, "phys_mbps": vw.traffic_mbps(traffic.out_phys, now - cfg["window_sec"], now),
                              "nic_bytes": _nic_bytes([alias])})
                print(f"[{time.strftime('%H:%M:%S')}] 단계 {i + 1} {now - start:4.0f}초 · 공유기 {_fmt(gw['p90'])}·"
                      f"서버까지 {_fmt(srv['p90'])}·인터넷 {_fmt(ext['p90'])}ms (손실 공유기 {_fmt(gw['loss_pct'])}/서버까지 "
                      f"{_fmt(srv['loss_pct'])}/인터넷 {_fmt(ext['loss_pct'])}%) · 내 기기 {_fmt(own)}Mbps "
                      f"→ {vw.KIND_KO.get(kind, '판단 못 함')}: {why}")
            if repro_thread:
                repro_thread.join(REPRO_PINGS * REPRO_INTERVAL + 40)
            if spec:
                rm.run(clear_script(iface))
            ref = normal.get("server_tunnel" if repro_kind == "server_tunnel" else "server_internet")
            if repro_kind == "home_line":
                ref = normal.get("home_line")
            ok, note = repro_ok(repro_kind, spec or s.get("repro_spec"), ref, repro_res.get("m"))
            if repro_kind == "laptop_traffic":      # 노트북이 정말 크게 받았나 (판정 기준과 같은 경계 '매우 많음', 판정은 안 봄)
                ok, note = laptop_traffic_ok(
                    [q.get("own_mbps") for q in polls if q["step"] == i and q["t"] >= step["start"] + SETTLE_SEC],
                    metrics["bg_mbps"]["very_bad"]["value"])
            step.update(end=rel(time.time()), repro={"kind": repro_kind, "ok": ok, "note": note,
                                                     "measured": repro_res.get("m")})
            paths.append({"step": i, "path": (vpn.status().get("exit_node") or {}).get("path")})
            if repro_kind != "none":
                print(f"재현 확인: {'됨' if ok else ('안 됨' if ok is False else '확인 안 함')} ({note})")
    except KeyboardInterrupt:
        print("\n중단합니다")
    finally:
        rm.run(clear_script(iface))
        for x in p.values():
            if x:
                x.stop()
        traffic.stop()
    rec = {"kind": "vpn-watch-exp", "version": 1, "rule_version": vw.RULE_VERSION,
           "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t0)),
           "code": _git_rev(), "freeze": {"tag": args.tag, "same": frozen, "note": freeze_note},
           "plan": plan.get("name"), "plan_file": args.plan, "note": args.note, "exit_node": en["name"],
           "server_location": plan.get("server_location"), "config": cfg,
           "rules": {k: metrics[k] for k in ("gw_rtt_p90", "gw_loss_pct", "ext_rtt_p90", "ext_loss_pct", "bg_mbps")},
           "server_normal": normal, "base": base, "base_done": base_done, "steps": steps, "paths": paths,
           "polls": polls, "aborted": stop_all,
           "samples": {k: [(rel(t), r) for t, r in samples(k)] for k in p if p[k]},
           "traffic": traffic.record(rel)}
    _save_rec(args.save, "vpn-exp", rec)
    rows = evaluate(rec)
    tot = totals(rows)
    print("\n단계별 (75초 뺀 뒤, 확정 판단 기준):")
    for r in rows:
        rp = {True: "재현됨", False: "재현 실패", None: "확인 안 함"}[r["repro"]]
        print(f"  {r['i'] + 1}. {r['scenario']:<14} 정답 {r['correct']}/{r['n']} · 넘길지 {r['correct_switch']}/{r['n']} "
              f"· {rp} · {r['counts']}")
    if tot["n"]:
        print(f"합계 (재현 실패 {tot['failed_steps']}단계 뺌): 네 갈래 {tot['correct']}/{tot['n']} = "
              f"{100 * tot['correct'] / tot['n']:.0f}% · 넘길지 {tot['correct_switch']}/{tot['n']} = "
              f"{100 * tot['correct_switch'] / tot['n']:.0f}%")
    return 0


# ---------------------------------------------------------------- 보고서

def cmd_wifi_vpn_exp_report(args):
    import csv
    import glob
    files = sorted(glob.glob(os.path.join(args.src, "vpn-exp-*.json")))
    recs = []
    for f in files:
        with open(f, encoding="utf-8") as fh:
            r = json.load(fh)
        if r.get("exclude"):
            continue
        recs.append((os.path.basename(f), r))
    os.makedirs(args.out, exist_ok=True)
    lines = ["# VPN 감시 정확도 실험", "",
             "만든 명령: `python -m netdiag wifi-vpn-exp-report` (기록 `" + args.src + "/vpn-exp-*.json`)", "",
             "## 방법", "",
             "- VPN(테일스케일 출구 서버)을 켠 채 감시의 판단만 기록 (넘기지 않음). 출구 서버의 바깥 어댑터에 지연·손실을 넣어 상황을 만듦",
             "- '서버 쪽'(서버 → 인터넷) 문제는 넘기지 않아야 정답, '노트북~서버 길'(터널) 문제는 넘겨야 정답. 터널 쪽은 집 회선 문제의 흉내",
             "- 확정 = 같은 판단 3번 연속. 단계 시작 뒤 75초와 평소를 재는 처음 2분(+15초)은 평가에서 뺌",
             "- 재현 확인은 서버가 직접 잰 값으로만 (노트북 판정을 안 봄). 재현 실패 단계는 정확도에서 빼고 수를 따로 적음",
             "- 판정 기준은 메인 진단의 외부 응답 시간·손실 규칙 그대로 (평소의 1.5배 AND +20ms, 손실 +4%p)", ""]
    allrows, csv_rows = [], []
    lines += ["## 실행별", "", "| 기록 | 시각 | 기준 고정 | 연결 | 네 갈래 | 넘길지 | 재현 실패 단계 |", "|---|---|---|---|---|---|---|"]
    for name, r in recs:
        rows = evaluate(r)
        tot = totals(rows)
        allrows += rows
        paths = sorted({x.get("path") or "?" for x in r.get("paths") or []})
        pct = (lambda a, b: f"{a}/{b} ({100 * a / b:.0f}%)" if b else "-")
        lines.append(f"| {name} | {r.get('time')} | {(r.get('freeze') or {}).get('note', '-')} | {', '.join(paths)} | "
                     f"{pct(tot['correct'], tot['n'])} | {pct(tot['correct_switch'], tot['n'])} | {tot['failed_steps']} |")
        for row in rows:
            csv_rows.append({"file": name, **{k: row[k] for k in ("i", "scenario", "expected", "repro", "n", "correct",
                                                                 "correct_switch")},
                             "repro_note": row["repro_note"], "counts": json.dumps(row["counts"], ensure_ascii=False)})
    lines += ["", "## 상황별 (모든 실행 합계, 재현 실패 단계 뺌)", "",
              "| 상황 | 정답 | 단계 수 | 네 갈래 | 넘길지 | 확정 판단 내역 |", "|---|---|---|---|---|---|"]
    by = {}
    for row in allrows:
        if row["repro"] is False:
            continue
        b = by.setdefault(row["scenario"], {"expected": row["expected"], "k": 0, "n": 0, "c": 0, "s": 0, "counts": {}})
        b["k"] += 1
        b["n"] += row["n"]
        b["c"] += row["correct"]
        b["s"] += row["correct_switch"]
        for k, v in row["counts"].items():
            b["counts"][k] = b["counts"].get(k, 0) + v
    for sc, b in by.items():
        pct = (lambda a, n: f"{a}/{n} ({100 * a / n:.0f}%)" if n else "-")
        cnt = ", ".join(f"{vw.KIND_KO.get(k, k)} {v}" for k, v in sorted(b["counts"].items(), key=lambda x: -x[1]))
        lines.append(f"| {sc} | {vw.KIND_KO.get(b['expected'], b['expected'])} | {b['k']} | {pct(b['c'], b['n'])} | "
                     f"{pct(b['s'], b['n'])} | {cnt} |")
    t = totals(allrows)
    if t["n"]:
        lines += ["", f"**합계**: 네 갈래 {t['correct']}/{t['n']} = {100 * t['correct'] / t['n']:.1f}%, "
                      f"넘길지 {t['correct_switch']}/{t['n']} = {100 * t['correct_switch'] / t['n']:.1f}%, "
                      f"재현 실패 {t['failed_steps']}단계 (뺌)"]
    with open(os.path.join(args.out, "summary.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    with open(os.path.join(args.out, "steps.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["file", "i", "scenario", "expected", "repro", "repro_note", "n", "correct",
                                          "correct_switch", "counts"])
        w.writeheader()
        w.writerows(csv_rows)
    print(f"보고서: {os.path.join(args.out, 'summary.md')} (실행 {len(recs)}개)")
    return 0


def add_parsers(sub):
    s = sub.add_parser("wifi-vpn-exp", help="(실험) VPN 감시 정확도: 출구 서버에 지연·손실을 넣고 판단을 정답과 비교")
    s.add_argument("--plan", default="plans/vpn_watch.json")
    s.add_argument("--server", default=None, help="출구 서버 원격 접속 (예: opc@100.67.0.75). 없으면 계획 파일의 값")
    s.add_argument("--exit-node", default=None, help="출구 서버 이름. 없으면 계획 파일의 값")
    s.add_argument("--iface", default="Wi-Fi")
    s.add_argument("--home-host", default=None, help="집 회선 재현 확인용 집 안 기기 원격 접속 (예: root@sonserver)")
    s.add_argument("--tag", default="vpnwatch-v2", help="판정 기준을 고정한 태그 (다르면 경고하고 기록에 남김)")
    s.add_argument("--auto", action="store_true", help="수동 단계도 Enter 없이 진행")
    s.add_argument("--note", default=None)
    s.add_argument("--save", nargs="?", const="reports/vpn-watch-exp", default="reports/vpn-watch-exp")
    s.set_defaults(func=cmd_wifi_vpn_exp)
    s = sub.add_parser("wifi-vpn-exp-report", help="(실험) VPN 감시 정확도 실험 기록 → 보고서")
    s.add_argument("--src", default="reports/vpn-watch-exp")
    s.add_argument("--out", default="reports/vpn-watch-exp")
    s.set_defaults(func=cmd_wifi_vpn_exp_report)
