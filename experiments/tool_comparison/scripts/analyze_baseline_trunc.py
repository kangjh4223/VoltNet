"""탐색 (사후, 11-29): 4·5단계 기준점을 앞 N분만 잘라 다시 계산하고, 저장된 진단 측정값을 v5 로 다시 판정.
python analyze_baseline_trunc.py → summary_baseline_trunc.json  (v5 코드 필요: experiment/v5-live 체크아웃에서 실행)
- 기준점: 기준 측정 세션의 측정값 중 시작 후 N분 안의 것만 → compute_baseline (실제로 N분만 잰 것과 같음).
- 판정: replay (실시간과 같은 Analyzer·히스테리시스), 정답 구간 앞 SETTLE 초 빼고 확정 판정 다수결 (analyze.ours 와 같음).
- 대상: summary4/summary5 에서 제외 안 된 시행. 정답 집합은 analyze5.ACCEPT, 4단계는 상황 이름대로.
- 'full' = 저장된 30분 기준점을 다시 계산한 것 (재생이 원래 결과와 같은지 확인용).
"""
import json, os, shutil, sys, tempfile
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", ".."))   # v5 코드가 있는 체크아웃(experiment/v5-live)에서 실행
from netdiag.baseline.service import compute_baseline   # noqa: E402
from netdiag.config import load_config                  # noqa: E402
from netdiag.storage.db import Storage                  # noqa: E402
from netdiag.tools.replay import replay                 # noqa: E402

sys.path.insert(0, HERE)
from analyze5 import ACCEPT  # noqa: E402

SETTLE = 75
ACC = dict(ACCEPT, normal={"정상"}, congestion={"Wi-Fi 혼잡·간섭"}, isp={"회선(통신사) 문제"})
MINUTES = (1, 3, 5, 10, "full")


def main():
    cfg = load_config(os.path.join(HERE, "..", "..", "..", "config", "thresholds.json"))
    tmp = tempfile.mkdtemp(prefix="trunc_")
    out = {}
    for stage, dbn, summ in ((4, "exp4.db", "summary4.json"), (5, "exp5.db", "summary5.json")):
        path = os.path.join(tmp, dbn)
        shutil.copy(os.path.join(HERE, "..", "data", dbn), path)       # 원본 DB 는 건드리지 않음
        st = Storage(path)
        trials = [t for t in json.load(open(os.path.join(HERE, "..", "data", summ), encoding="utf-8"))["trials"]
                  if not t["excluded"] and t["session"]]
        bases = {}
        for b in st.list_baselines():
            bs = st.baseline_session(b["id"])
            items = st.load_items(bs["id"])
            t0 = items[0].ts
            avail_b = {"gw": bool(b["gw_ping_ok"]), "ext": bool(b["ext_ping_ok"]), "isp": bool(b.get("isp_ping_ok", 1))}
            for m in MINUTES:
                it = items if m == "full" else [x for x in items if x.ts < t0 + m * 60]
                res = compute_baseline(it, cfg)
                bases[b["id"], m] = (res.stats if res.stats else None, avail_b, res.ok, res.windows_used, res.message)
        for m in MINUTES:
            score = {}
            for t in trials:
                s = st.get_session(t["session"])
                stats, avail, ok, nwin, msg = bases[s["baseline_id"], m]
                if not stats:
                    verdict = f"기준점 실패({nwin}창)"
                else:
                    lab = st.get_labels(t["session"])[-1]
                    rs = replay(st.load_items(t["session"]), cfg, stats, avail)
                    vs = [r.verdict for r in rs if lab["start_ts"] + SETTLE <= r.ts <= lab["end_ts"]]
                    verdict = Counter(vs).most_common(1)[0][0] if vs else "판정 없음"
                c = t["cond"]
                d = score.setdefault(c, {"ok": 0, "n": 0, "labels": Counter()})
                d["n"] += 1
                d["ok"] += verdict in ACC[c]
                d["labels"][verdict] += 1
            line = " | ".join(f"{c} {d['ok']}/{d['n']}" for c, d in score.items())
            stab = ", ".join(f"{k[0]}:{'통과' if v[2] else '불안정'}({v[3]}창)" for k, v in bases.items() if k[1] == m)
            print(f"{stage}단계 기준점 {m}분: {line}   [기준점 {stab}]", flush=True)
            out[f"{stage}_{m}"] = {c: {"ok": d["ok"], "n": d["n"], "labels": d["labels"].most_common()} for c, d in score.items()}
    json.dump(out, open(os.path.join(HERE, "..", "data", "summary_baseline_trunc.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
