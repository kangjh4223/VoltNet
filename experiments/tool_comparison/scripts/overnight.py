"""야간 정상 장시간 측정 (PROTOCOL '야간 정상 장시간 측정'). python overnight.py <시간(초)>"""
import ctypes, json, os, re, subprocess, sys, threading, time
HERE = os.path.dirname(os.path.abspath(__file__))
KWIFI = os.path.join(os.path.dirname(HERE), "kwifi")
PY = os.path.join(KWIFI, ".venv", "Scripts", "python.exe")
DB = os.path.join(HERE, "exp.db")
DUR = int(sys.argv[1]) if len(sys.argv) > 1 else 7 * 3600
SIDE = ["1.1.1.1", "9.9.9.9", "(가림)"]
ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)


def log(m):
    line = f"[{time.strftime('%H:%M:%S')}] {m}"
    print(line, flush=True)
    open(os.path.join(HERE, "overnight_run.log"), "a", encoding="utf-8").write(line + "\n")


def ping(target, sec, out):
    p = subprocess.run(["ping", "-n", str(sec), target], capture_output=True)
    txt = p.stdout.decode("cp949", "replace")
    r = []
    for line in txt.splitlines():
        m = re.search(r"(?:시간|time)([=<])(\d+)ms", line)
        if m:
            r.append(0.5 if m.group(1) == "<" else int(m.group(2)))
    s = sorted(r)
    out[target] = {"n": len(r), "loss": sec - len(r), "med": s[len(s) // 2] if s else None,
                   "p90": s[int(len(s) * 0.9)] if s else None, "max": s[-1] if s else None}


env = dict(os.environ, PYTHONIOENCODING="utf-8")
diag_log = open(os.path.join(HERE, "overnight_diag.log"), "w", encoding="utf-8")
p = subprocess.Popen([PY, "-m", "netdiag", "--db", DB, "diagnose", "--baseline", "자취방"], cwd=KWIFI,
                     stdin=subprocess.PIPE, stdout=diag_log, stderr=subprocess.STDOUT, env=env)


def send(s):
    p.stdin.write((s + "\n").encode("utf-8"))
    p.stdin.flush()


t0 = time.time()
time.sleep(3)
send('label normal_overnight "정상"')
log(f"시작: 진단 pid {p.pid}, {DUR // 60}분")
next_side = time.time() + 60
try:
    while time.time() - t0 < DUR:
        if p.poll() is not None:
            log(f"진단 프로세스가 끝남 (코드 {p.returncode})")
            break
        if time.time() >= next_side:
            out = {}
            th = [threading.Thread(target=ping, args=(t, 60, out)) for t in SIDE]
            [t.start() for t in th]
            [t.join() for t in th]
            rec = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), **out}
            open(os.path.join(HERE, "overnight_side.jsonl"), "a", encoding="utf-8").write(json.dumps(rec) + "\n")
            log("옆 측정 " + ", ".join(f"{k} {v['med']}ms 손실{v['loss']}" for k, v in out.items()))
            next_side += 1800
        time.sleep(5)
finally:
    try:
        send("end"); time.sleep(2); send("q")
        p.wait(timeout=60)
    except Exception:
        p.kill()
    ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)
    log("종료")
