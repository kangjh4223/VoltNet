"""5단계 LLM 채점 (PROTOCOL '5단계 · 채점'). llm_eval 결과는 정답을 DB 의 첫 원인 하나로 채점하므로, 여기서 다시 센다.
python llm5_score.py llm_eval5.json summary5.json → llm5_score.json
- 세션 → 상황은 summary5.json 의 trials 에서 (재현 실패·통제 실패 세션은 빼고, 남은 세션이 llm_eval 에 없으면 경고).
- 주 지표 (own_isp·weak_cong): 창마다 상위 2개 후보 = 정답 쌍 이고 둘 다 확률 ≥ 0.2 → '둘 다 짚음' 창.
  세션은 창 3개 중 2개 이상이면 '둘 다 짚음'.
- 대조 (isp_wired·isp_wifi): 창마다 회선(통신사) 문제가 아닌 원인을 확률 ≥ 0.2 로 냄 → '잘못 둘' 창. 세션은 같은 방식.
- LLM 답이 없는(오류) 창은 '아님'으로 센다 (분모는 늘 고른 창 수). 세션 판정 정답 수(규칙 / 규칙+LLM / LLM)는 정답 집합으로.
"""
import json, os, sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from analyze5 import ACCEPT, ISP  # noqa: E402

PAIR = {"own_isp": ACCEPT["own_isp"], "weak_cong": ACCEPT["weak_cong"]}
P_MIN = 0.2
NEED = 2


def window_flag(cond, llm):
    if not llm or not llm.get("candidates"):
        return False
    cands = [(c, p) for c, p, _ in llm["candidates"]]
    if cond in PAIR:
        top2 = cands[:2]
        return len(top2) == 2 and {c for c, _ in top2} == PAIR[cond] and all(p >= P_MIN for _, p in top2)
    return any(c != ISP and p >= P_MIN for c, p in cands)


def main():
    ev = json.load(open(sys.argv[1], encoding="utf-8"))
    s5 = json.load(open(sys.argv[2], encoding="utf-8"))
    cond_of = {t["session"]: t["cond"] for t in s5["trials"] if not t["excluded"] and t["session"]}
    rows, score = [], defaultdict(lambda: {"sessions": 0, "flag_sessions": 0, "flag_windows": 0, "windows": 0,
                                           "rule": 0, "hybrid": 0, "llm": 0})
    seen = set()
    for r in ev["sessions"]:
        c = cond_of.get(r["session"])
        if c is None:
            continue
        seen.add(r["session"])
        flags = [window_flag(c, x["llm"]) for x in r["answers"]]
        flag = sum(flags) >= NEED
        d = score[c]
        d["sessions"] += 1
        d["windows"] += len(flags)
        d["flag_windows"] += sum(flags)
        d["flag_sessions"] += flag
        for k in ("rule", "hybrid", "llm"):
            d[k] += r[k] in ACCEPT[c]
        rows.append({"session": r["session"], "cond": c, "windows": len(flags), "flags": flags, "flag": flag,
                     "rule": r["rule"], "hybrid": r["hybrid"], "llm": r["llm"],
                     "top2": [[(cc, round(p, 2)) for cc, p, _ in (x["llm"] or {}).get("candidates", [])[:2]]
                              for x in r["answers"]]})
    missing = sorted(set(cond_of) - seen)
    name = {"own_isp": "둘 다 짚음", "weak_cong": "둘 다 짚음", "isp_wired": "잘못 둘", "isp_wifi": "잘못 둘"}
    for c, d in score.items():
        print(f"{c:9s} {name[c]} 세션 {d['flag_sessions']}/{d['sessions']} (창 {d['flag_windows']}/{d['windows']})"
              f"  세션 판정 정답 규칙 {d['rule']} / 규칙+LLM {d['hybrid']} / LLM {d['llm']} (/{d['sessions']})")
    ov = [score[c] for c in PAIR if c in score]
    ct = [score[c] for c in ("isp_wired", "isp_wifi") if c in score]
    summ = {"overlap_both": [sum(d["flag_sessions"] for d in ov), sum(d["sessions"] for d in ov)],
            "control_false_two": [sum(d["flag_sessions"] for d in ct), sum(d["sessions"] for d in ct)]}
    print("겹친 상황 '둘 다 짚음'", summ["overlap_both"], " 대조 '잘못 둘'", summ["control_false_two"])
    if missing:
        print("경고: llm_eval 결과에 없는 세션", missing)
    json.dump({"p_min": P_MIN, "need_windows": NEED, "summary": summ, "score": score, "missing": missing,
               "prompt_version": ev.get("prompt_version"), "sessions": rows},
              open(os.path.join(HERE, "llm5_score.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
