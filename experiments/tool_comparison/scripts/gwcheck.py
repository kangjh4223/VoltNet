"""공유기·외부 ping 을 동시에 N초 재서 요약. python gwcheck.py <이름> [초]"""
import re, statistics as st, subprocess, sys, threading, time, json, os

name = sys.argv[1]
sec = int(sys.argv[2]) if len(sys.argv) > 2 else 60
out = {}


def run(target, key):
    p = subprocess.run(["ping", "-n", str(sec), target], capture_output=True)
    txt = p.stdout.decode("cp949", "replace")
    rtts = [1 if m.group(1) == "<" else int(m.group(2)) for m in re.finditer(r"[=<](<)?(\d+)ms", txt)
            if True] if False else []
    for line in txt.splitlines():
        m = re.search(r"(?:시간|time)([=<])(\d+)ms", line)
        if m:
            rtts.append(0.5 if m.group(1) == "<" else int(m.group(2)))
    lost = sec - len(rtts)
    s = sorted(rtts)
    out[key] = {"n": len(rtts), "loss": lost,
                "med": st.median(s) if s else None,
                "p90": s[int(len(s) * 0.9)] if s else None,
                "max": s[-1] if s else None,
                "jitter": round(st.mean(abs(a - b) for a, b in zip(rtts, rtts[1:])), 1) if len(rtts) > 2 else None}


try:
    import psutil
    c0 = psutil.net_io_counters(pernic=True).get("Wi-Fi")
except Exception:
    psutil = c0 = None
t0 = time.time()
th = [threading.Thread(target=run, args=a) for a in (("(가림)", "gw"), ("8.8.8.8", "ext"))]
[t.start() for t in th]
[t.join() for t in th]
if c0:
    c1 = psutil.net_io_counters(pernic=True)["Wi-Fi"]
    out["laptop_mbps"] = round(((c1.bytes_recv - c0.bytes_recv) + (c1.bytes_sent - c0.bytes_sent)) * 8 / (time.time() - t0) / 1e6, 2)
out["name"], out["at"] = name, time.strftime("%H:%M:%S")
print(json.dumps(out, ensure_ascii=False))
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "gwcheck.jsonl"), "a", encoding="utf-8") as f:
    f.write(json.dumps(out, ensure_ascii=False) + "\n")
