"""5단계 0번: WAN 10M 제한 확인. python wancheck.py <이름>  → Speedtest 1회, 숫자만 wancheck5.jsonl 에 (IP 는 저장 안 함).
다운로드 ≤ 12 Mbps 면 통과 (PROTOCOL 5단계)."""
import json, os, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import analyze2 as B
from run_trials import SPEEDTEST, dec

r = subprocess.run([SPEEDTEST, "--accept-license", "--accept-gdpr", "-f", "json"], capture_output=True, timeout=120)
dl, ping = B.st_numbers({"out": dec(r.stdout) + dec(r.stderr)})
row = {"name": sys.argv[1] if len(sys.argv) > 1 else "wan", "ts": time.time(), "dl_mbps": dl, "ping_ms": ping,
       "pass": dl is not None and dl <= 12}
open(os.path.join(HERE, "wancheck5.jsonl"), "a", encoding="utf-8").write(json.dumps(row, ensure_ascii=False) + "\n")
print(row if dl is not None else ("Speedtest 숫자 없음", (dec(r.stdout) + dec(r.stderr))[-300:]))
