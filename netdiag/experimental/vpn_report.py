"""wifi-vpn-roam 기록 모아 보고서용 표 만들기 (wifi-vpn-report).

원본: reports/experimental/vpn-roam-*.json (깃에 안 올림, Wi-Fi 이름 있음)
결과: reports/vpn-roam/ (깃에 올림, Wi-Fi 이름 대신 이름표)
  summary.md   실행별 표 + VPN 끔/켬 묶음 + 측정 방법
  runs.csv     실행별 한 줄 (엑셀·그래프용)
  timeline/<실행>.csv   초 단위 사건 (다운로드 받음·ping·갈아타기·기본 경로 바뀜) → 그래프용
표를 만드는 함수는 순수 함수 (tests/test_experimental_vpn.py).
"""
import csv
import glob
import json
import os
import statistics

RUN_COLS = ["run", "time", "excluded", "vpn", "provider", "exit_node", "from", "to", "tunnel_before", "tunnel_after",
            "other_adapter_connected", "connect_ok", "connect_sec", "survived", "error_after_sec", "error",
            "stream_gap_sec", "ping_gap_sec", "ping_lost_after", "bytes_after", "bytes_total", "same_public_ip",
            "rate_kbps", "dl_host", "code", "note"]


def load_runs(src):
    out = []
    for p in sorted(glob.glob(os.path.join(src, "vpn-roam-*.json"))):
        try:
            with open(p, encoding="utf-8-sig") as f:
                rec = json.load(f)
        except Exception:
            continue
        if rec.get("kind") == "vpn-roam":
            out.append((os.path.basename(p)[len("vpn-roam-"):-len(".json")], rec))
    return out


def label_map(recs):
    """SSID → 이름표 (순수 함수). 기록에 이름표가 있으면 그것, 없으면 처음 나온 순서대로 '네트워크 A', 'B'…"""
    m = {}
    for r in recs:
        lb = r.get("labels") or {}
        for key, ssid in (("from", r.get("from_ssid")), ("to", r.get("to_ssid"))):
            if ssid and lb.get(key) and ssid not in m:
                m[ssid] = lb[key]
    n = 0
    for r in recs:
        for ssid in (r.get("from_ssid"), r.get("to_ssid")):
            if ssid and ssid not in m:
                m[ssid] = f"네트워크 {chr(ord('A') + n)}"
                n += 1
    return m


def run_row(run_id, r, labels):
    s = r.get("summary") or {}
    tun = r.get("tunnel") or {}
    dl = r.get("download") or {}
    others = r.get("other_adapters")
    # 수신 버퍼를 작게 하기 전 기록은 '데이터 멈춤'을 믿을 수 없음 (미리 받아 둔 데이터로 가려짐). 살아남았는지는 그대로
    gap_ok = bool(dl.get("rcvbuf"))
    return {
        "run": run_id, "time": r.get("time"), "vpn": "켬" if r.get("vpn_on") else "끔",
        # 종류 칸 전 기록(12-02 첫 10회)은 Tailscale 만 썼음
        "provider": (r.get("vpn_provider") or "tailscale") if r.get("vpn_on") else "",
        # 출구 서버 칸 전 기록(12-02 오후)은 Tailscale 출구가 집 서버뿐이었음
        "exit_node": r.get("exit_node") or ("sonserver" if r.get("vpn_on") and (r.get("vpn_provider") or "tailscale") == "tailscale"
                                            else ""),
        "from": labels.get(r.get("from_ssid"), ""), "to": labels.get(r.get("to_ssid"), ""),
        "tunnel_before": ((tun.get("before") or {}).get("path") or ""),
        "tunnel_after": ((tun.get("after") or {}).get("path") or ""),
        "other_adapter_connected": ("" if others is None else
                                    "있음" if any(o.get("connected") for o in others) else "없음"),
        "connect_ok": r.get("connect_ok"), "connect_sec": r.get("connect_sec"),
        "survived": s.get("survived"), "error_after_sec": s.get("error_after_sec"), "error": s.get("error") or "",
        "stream_gap_sec": s.get("stream_gap_sec") if gap_ok else None, "ping_gap_sec": s.get("ping_gap_sec"),
        "ping_lost_after": s.get("ping_lost_after"), "bytes_after": s.get("bytes_after"),
        "bytes_total": dl.get("bytes_total", sum(n for _, n in r.get("reads") or [])),
        "same_public_ip": r.get("same_public_ip"), "rate_kbps": r.get("rate_kbps"),
        "dl_host": dl.get("host") or "speed.cloudflare.com",      # 서버 칸 전 기록은 Cloudflare 만 썼음
        "code": r.get("code") or "", "note": r.get("note") or "",
        "excluded": r.get("exclude") or "",      # 집계에서 뺀 이유 (기록에 손으로 적음, 표에는 남김)
    }


def _med(xs):
    xs = [x for x in xs if isinstance(x, (int, float))]
    return round(statistics.median(xs), 1) if xs else None


def group_key(r):
    return "끔" if r["vpn"] == "끔" else f"켬 · {r['provider']}"


# 보고서에 쓸 출구 서버 이름표 (기기 이름 대신)
EXIT_LABELS = {"sonserver": "집 서버 (같은 집 회선)", "measurement-central": "오라클 오사카 (다른 회선)"}


def group_key_exit(r):
    """출구 서버별 (Tailscale 처럼 출구를 고르는 VPN 만 출구 이름이 붙음)."""
    if r["vpn"] == "끔" or not r["exit_node"]:
        return group_key(r)
    return f"{group_key(r)} · {EXIT_LABELS.get(r['exit_node'], r['exit_node'])}"


def group_key_to_exit(r):
    return f"{r['from']} → {r['to']} · {group_key_exit(r)}"


def group_key_to(r):
    return f"{r['from']} → {r['to']} · {group_key(r)}"


def group_stats(rows, key=group_key):
    """VPN 끔 / 켬(종류별) 묶음 (순수 함수). 연결 실패한 실행(갈아타기 자체가 안 됨)은 빼고 셈.
    key=group_key_to 면 갈아탄 곳별로도 나눔."""
    out = {}
    ok_rows = [r for r in rows if r["connect_ok"] and not r["excluded"]]
    keys = sorted({key(r) for r in ok_rows},
                  key=lambda k: (k.split(" · ")[0] if key in (group_key_to, group_key_to_exit) else "", k))
    if key is group_key:
        keys = ["끔"] + [k for k in keys if k != "끔"]
    for v in keys:
        rs = [r for r in ok_rows if key(r) == v]
        out[v] = {"runs": len(rs), "survived": sum(1 for r in rs if r["survived"]),
                  "stream_gap_med": _med([r["stream_gap_sec"] for r in rs if r["survived"]]),
                  "ping_gap_med": _med([r["ping_gap_sec"] for r in rs]),
                  "connect_med": _med([r["connect_sec"] for r in rs]),
                  "error_after_med": _med([r["error_after_sec"] for r in rs if not r["survived"]])}
    return out


def _v(x, unit=""):
    if x is None or x == "":
        return "-"
    if x is True:
        return "예"
    if x is False:
        return "아니오"
    return f"{x}{unit}"


def render_md(rows, stats, skipped=0):
    L = ["# VPN 갈아타기 실험: 열린 연결이 살아남는가", "",
         "`python -m netdiag wifi-vpn-report` 가 `reports/experimental/vpn-roam-*.json` 에서 만든 파일입니다 (손으로 고치지 말 것).",
         "Wi-Fi 이름은 이름표로 바꿨습니다.", "",
         "## 방법", "",
         "- 다운로드 서버: 처음 10회는 Cloudflare 속도 측정 서버, WARP 부터는 Kakao 미러 (WARP 로는 Cloudflare 가 거부함). 실행별 '서버' 칸",
         "- 내장 Wi-Fi 로 다운로드 하나(TCP 연결 하나, 읽는 속도 제한)와 ping(9.9.9.9, 0.2초 간격)을 돌리는 중에",
         "  갈아타기 전 10초 → 다른 네트워크로 연결 → 갈아탄 뒤 30초 기록. 같은 순서를 VPN(Tailscale exit node) 끔/켬으로 반복",
         "- **살아남음** = 갈아탄 뒤에도 같은 연결로 데이터를 계속 받고 오류 없이 끝까지 감. 다시 연결하지 않음",
         "- **데이터 멈춤** = 갈아탄 뒤 다운로드가 아무것도 못 받은 가장 긴 시간 (살아남은 실행만). 수신 버퍼를 32KB 로 고정해서 잰다.",
         "  12-02 첫 실행 2번은 버퍼를 고정하기 전이라(미리 받아 둔 데이터가 멈춤을 가림) '-' 로 뺐다. 살아남았는지는 영향 없음",
         "- **ping 끊김** = 갈아탄 뒤 ping 응답 사이 가장 긴 시간 (외장 어댑터가 연결돼 있으면 그쪽으로 넘어가 짧을 수 있음)",
         "- 터널 경로: lan = 서버와 같은 네트워크, direct = 인터넷 너머 직접, relay = Tailscale 중계 서버 경유", "",
         "## 요약 (갈아타기 연결에 성공한 실행만, '집계 제외' 표시한 실행 빼고)", "",
         "| VPN | 실행 | 연결 살아남음 | 데이터 멈춤 중앙값 | ping 끊김 중앙값 | 끊긴 시점 중앙값 | 연결 시간 중앙값 |",
         "|---|---|---|---|---|---|---|"]
    for v, s in stats.items():
        L.append(f"| {v} | {s['runs']} | {s['survived']}/{s['runs']} | {_v(s['stream_gap_med'], '초')} | "
                 f"{_v(s['ping_gap_med'], '초')} | {_v(s['error_after_med'], '초 뒤')} | {_v(s['connect_med'], '초')} |")
    by_exit = group_stats(rows, key=group_key_to_exit)
    if any(" · 켬 · " in k and k.count(" · ") >= 3 for k in by_exit):
        L += ["", "### 출구 서버별 (갈아탄 곳별)", "",
              "집 서버는 노트북과 같은 집 회선으로 나가고, 오라클 서버는 다른 회선(일본 오사카)으로 나간다.",
              "다른 회선 서버는 집 회선이 막혔을 때도 피해 갈 수 있지만 터널이 더 멀다 (12-02: 노트북에서 약 70~110ms).", "",
              "| 원래 → 갈아탄 곳 · VPN · 출구 | 실행 | 연결 살아남음 | 데이터 멈춤 중앙값 | ping 끊김 중앙값 | 끊긴 시점 중앙값 | 연결 시간 중앙값 |",
              "|---|---|---|---|---|---|---|"]
        for v, s in by_exit.items():
            L.append(f"| {v} | {s['runs']} | {s['survived']}/{s['runs']} | {_v(s['stream_gap_med'], '초')} | "
                     f"{_v(s['ping_gap_med'], '초')} | {_v(s['error_after_med'], '초 뒤')} | {_v(s['connect_med'], '초')} |")
    by_to = group_stats(rows, key=group_key_to)
    if by_to:
        L += ["", "### 갈아탄 곳별", "",
              "| 원래 → 갈아탄 곳 · VPN | 실행 | 연결 살아남음 | 데이터 멈춤 중앙값 | ping 끊김 중앙값 | 끊긴 시점 중앙값 | 연결 시간 중앙값 |",
              "|---|---|---|---|---|---|---|"]
        for v, s in by_to.items():
            L.append(f"| {v} | {s['runs']} | {s['survived']}/{s['runs']} | {_v(s['stream_gap_med'], '초')} | "
                     f"{_v(s['ping_gap_med'], '초')} | {_v(s['error_after_med'], '초 뒤')} | {_v(s['connect_med'], '초')} |")
    L += ["", "## 실행별", "",
          "| 실행 | VPN | 원래 → 갈아탄 곳 | 외장 연결 | 터널 경로 | 연결 | 연결 살아남음 | 끊긴 시점·이유 | 데이터 멈춤 | ping 끊김·손실 | 갈아탄 뒤 받은 양 | 공인 IP 같음 | 서버 | 코드 | 메모 |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        tun = r["tunnel_before"] + (f" → {r['tunnel_after']}" if r["tunnel_after"] and r["tunnel_after"] != r["tunnel_before"] else "")
        err = f"{r['error_after_sec']}초 뒤 · {r['error'].split(':')[0]}" if r["error"] else "-"
        L.append(f"| {r['run']} | {group_key_exit(r)} | {r['from']} → {r['to']} | {_v(r['other_adapter_connected'])} | {tun or '-'} | "
                 f"{_v(r['connect_sec'], '초') if r['connect_ok'] else '실패'} | {_v(r['survived'])} | {err} | "
                 f"{_v(r['stream_gap_sec'], '초') if r['survived'] else '-'} | {_v(r['ping_gap_sec'], '초')} · {_v(r['ping_lost_after'], '개')} | "
                 f"{(r['bytes_after'] or 0) / 1e6:.1f}MB | {_v(r['same_public_ip'])} | {r['dl_host'].split('.')[-2] if '.' in r['dl_host'] else r['dl_host']} | {r['code'] or '-'} | {('**집계 제외: ' + r['excluded'] + '** ') if r['excluded'] else ''}{r['note'] or ''} |")
    if skipped:
        L += ["", f"읽지 못한 기록 {skipped}개는 뺐습니다."]
    L += ["", "## 한계", "",
          "- VPN 서버가 노트북과 같은 집 회선(집 서버)이면 인터넷은 집 회선으로 나간다: 집 회선 자체가 문제일 때는 갈아타도 효과 없음",
          "- 공인 IP '같음'은 VPN 켬일 때 터널을 탄다는 증거지만, 집에서 VPN 끔으로 시작하면 원래 같을 수 있음 (갈아탄 뒤 비교)",
          "- 실행 수가 적으면 중앙값은 참고용"]
    return "\n".join(L) + "\n"


def load_kind(src, prefix):
    out = []
    for p in sorted(glob.glob(os.path.join(src, f"{prefix}-*.json"))):
        try:
            with open(p, encoding="utf-8-sig") as f:
                out.append((os.path.basename(p)[len(prefix) + 1:-5], json.load(f)))
        except Exception:
            continue
    return out


DIAG_METRICS = [("gw_rtt_p90", "공유기 RTT p90 (ms)"), ("gw_loss_pct", "공유기 손실 (%)"), ("ext_rtt_p90", "외부 RTT p90 (ms)"),
                ("ext_loss_pct", "외부 손실 (%)"), ("dns_med", "DNS (ms)"), ("tcp_med", "TCP 연결 (ms)"),
                ("rssi_med", "신호 (dBm)"), ("isp_rtt_p90", "통신사 RTT p90 (ms)"), ("isp_loss_pct", "통신사 손실 (%)")]


def render_extra(diags, costs):
    """A(메인 진단 측정이 그대로인지)·C(VPN 비용) 기록을 표로 (순수 함수). 없으면 빈 문자열."""
    L = []
    for run, d in diags:
        ph = d.get("phases") or []
        L += ["", f"## VPN 을 켜도 메인 진단 측정이 그대로인가 ({run}, 단계마다 {d.get('sec')}초, 마지막 1분)", "",
              "메인 진단과 같은 측정 코드(동결 probes, 60초 윈도우)를 VPN 끔 → 켬 → 끔으로 돌림. 켬일 때는 측정 대상만 Wi-Fi 로 직접 보내는 경로를 붙임. DB 에는 안 남김.", "",
              "| 지표 | " + " | ".join(f"VPN {p['phase']}" for p in ph) + " |", "|---|" + "---|" * len(ph)]
        L.append("| 읽은 어댑터 | " + " | ".join(str(p.get("interface")) for p in ph) + " |")
        L.append("| 외부 ping 대상 | " + " | ".join(str(p.get("ext_target")) for p in ph) + " |")
        for k, name in DIAG_METRICS:
            L.append(f"| {name} | " + " | ".join(_v((p.get("stats") or {}).get(k)) for p in ph) + " |")
    for run, c in costs:
        s = c.get("summary") or {}
        L += ["", f"## VPN 비용 ({run}, 끔/켬 번갈아 {len(c.get('rounds') or []) // 2}회, 중앙값)", "",
              "| | ping 중앙값 (ms) | ping p90 (ms) | TCP 연결 (ms) | 다운로드 (Mbps) |", "|---|---|---|---|---|"]
        for ph, name in (("off", "끔"), ("on", "켬")):
            x = s.get(ph) or {}
            L.append(f"| {name} | {_v(x.get('ping_med'))} | {_v(x.get('ping_p90'))} | {_v(x.get('tcp_med'))} | {_v(x.get('dl_mbps'))} |")
    return "\n".join(L) + ("\n" if L else "")


def timeline_rows(r):
    """초 단위 사건 (순수 함수): (초, 사건, 값). 사건: switch / connected / end / route / read / ping / ping_lost / error / eof."""
    ev = []
    t = r.get("t") or {}
    for k in ("switch", "connected", "end"):
        if k in t:
            ev.append((t[k], k, ""))
    for tt, name in r.get("routes") or []:
        ev.append((tt, "route", name))
    for tt, n in r.get("reads") or []:
        ev.append((tt, "read", n))
    for tt, rtt in r.get("pings") or []:
        ev.append((tt, "ping" if rtt is not None else "ping_lost", "" if rtt is None else rtt))
    dl = r.get("download") or {}
    if dl.get("error"):
        ev.append((dl["error"][0], "error", dl["error"][1]))
    if dl.get("eof") is not None:
        ev.append((dl["eof"], "eof", ""))
    return sorted(ev, key=lambda e: (e[0], e[1]))


def cmd_wifi_vpn_report(args):
    runs = load_runs(args.src)
    if not runs:
        print(f"기록이 없습니다: {args.src}/vpn-roam-*.json")
        return 1
    labels = label_map([r for _, r in runs])
    rows = [run_row(i, r, labels) for i, r in runs]
    stats = group_stats(rows)
    os.makedirs(os.path.join(args.out, "timeline"), exist_ok=True)
    with open(os.path.join(args.out, "summary.md"), "w", encoding="utf-8") as f:
        f.write(render_md(rows, stats) + render_extra(load_kind(args.src, "vpn-diag"), load_kind(args.src, "vpn-cost")))
    with open(os.path.join(args.out, "runs.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=RUN_COLS)
        w.writeheader()
        w.writerows(rows)
    for i, r in runs:
        with open(os.path.join(args.out, "timeline", f"{i}.csv"), "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["sec", "event", "value"])
            w.writerows(timeline_rows(r))
    for v, s in stats.items():
        print(f"VPN {v}: {s['runs']}회 중 연결 살아남음 {s['survived']}회")
    print(f"→ {args.out}/summary.md, runs.csv, timeline/ ({len(runs)}개)")
    return 0


def add_parsers(sub):
    s = sub.add_parser("wifi-vpn-report", help="(실험) wifi-vpn-roam 기록을 모아 보고서용 표 (md·csv, Wi-Fi 이름은 이름표로)")
    s.add_argument("--src", default="reports/experimental")
    s.add_argument("--out", default="reports/vpn-roam")
    s.set_defaults(func=cmd_wifi_vpn_report)
