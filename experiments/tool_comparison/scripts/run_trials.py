"""도구 비교 실험 1단계 실행기. PROTOCOL.md 의 순서대로. 관리자 권한 필요.

python run_trials.py --reps 20      (상황마다 20회, 묶음마다 무작위 순서)
결과: results.jsonl (시행 하나 = 한 줄, 도구 원문 출력 포함)
"""
import argparse, json, os, random, socket, subprocess, sys, threading, time, traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ndf  # noqa: E402

KWIFI = os.path.join(os.path.dirname(HERE), "kwifi")
PY = os.path.join(KWIFI, ".venv", "Scripts", "python.exe")
DB = os.path.join(HERE, "exp.db")
SPEEDTEST = os.path.join(os.path.dirname(HERE), "dl_speedtest", "speedtest.exe")
OUT = os.path.join(HERE, "results.jsonl")
LOG = os.path.join(HERE, "run.log")
IFACE, PROFILE = "Wi-Fi", "본가"
BOGUS_DNS = "192.0.2.53"
HOLD = 180
EXPECTED = {"normal": "정상", "dns": "DNS 문제", "disconnect": "공유기 연결 끊김", "own_traffic": "내 트래픽 포화",
            # 2단계: 사람이 만들어 두는 상황 (노트북 위치·휴대폰 트래픽). 실행기는 아무것도 바꾸지 않음
            "weak": "신호 약함", "isp": "회선(통신사) 문제", "congestion": "Wi-Fi 혼잡·간섭",
            # 5단계(11-27): 원인 두 개를 겹쳐 만든 상황. 라벨에는 첫 번째 원인만 적고, 채점은 PROTOCOL 5단계의 정답 쌍으로
            "weak_cong": "신호 약함", "own_isp": "내 트래픽 포화"}
# 3단계(11-23): 이 PC 의 netsh 출력이 한국어로 바뀜 → 한국어 키를 예전 영어 키 이름으로 저장 (분석 코드는 영어 키를 읽음)
KO_KEYS = {"상태": "State", "밴드": "Band", "대역": "Band", "채널": "Channel", "신호": "Signal",
           "수신 속도(Mbps)": "Receive rate (Mbps)"}
# 3단계(11-23): 이 PC 의 명령 출력 인코딩이 섞임 (netsh 는 UTF-8, PowerShell 은 cp949). 출력마다 UTF-8 먼저, 안 되면 cp949
def dec(b):
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        return b.decode("cp949", "replace")
BASELINE = "공유기옆"   # --baseline (3단계: 자취방)
TSHARK = r"C:\Program Files\Wireshark\tshark.exe"
TSHARK_IF = r"\Device\NPF_{523D9A18-88AA-486D-A5DC-E15913A68DA7}"   # Wi-Fi


class Sampler(threading.Thread):
    """시행 내내 5초마다 노트북 Wi-Fi 상태(신호·대역·채널·BSSID)와 연결된 BSSID 의 채널 사용률(BSS Load) 기록.
    우리 프로그램과 상관없는 독립 측정 (재현 확인용)."""
    def __init__(self):
        super().__init__(daemon=True)
        self.evt = threading.Event()
        self.rows = []

    def run(self):
        while not self.evt.is_set():
            row = {"ts": time.time()}
            try:
                out = dec(subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True,
                                     timeout=10).stdout)
                for line in out.splitlines():
                    k, _, v = line.partition(":")
                    k = KO_KEYS.get(k.strip(), k.strip())
                    if k in ("SSID", "AP BSSID", "Band", "Channel", "Signal", "Rssi", "Receive rate (Mbps)", "State"):
                        row[k] = line.split(":", 1)[1].strip()
                bssid = row.get("AP BSSID")
                if bssid:
                    nets = dec(subprocess.run(["netsh", "wlan", "show", "networks", "mode=bssid"], capture_output=True,
                                          timeout=10).stdout).splitlines()
                    for i, line in enumerate(nets):
                        if bssid in line:
                            for l2 in nets[i + 1:i + 8]:
                                if "Channel Utilization" in l2 or "채널 사용률" in l2:
                                    row["chan_util"] = l2.split(":", 1)[1].strip()
                                    break
                            break
            except Exception as e:
                row["err"] = repr(e)
            self.rows.append(row)
            self.evt.wait(5)

    def stop(self):
        self.evt.set()
        self.join(15)
        return self.rows
DL_URLS = ["https://mirror.kakao.com/ubuntu-releases/24.04/ubuntu-24.04.4-desktop-amd64.iso",  # 약 6GB, 한 번이면 시행 끝까지
           "https://speed.cloudflare.com/__down?bytes=50000000"]   # 예비. 반복하면 가끔 403 (본 실험 1차에서 10번 재현 실패)
DL_RATE = "4M"   # 4 MB/s = 약 32 Mbps
_dl = None
PHASE2 = False
WS_ALL = False   # --wireshark: 1단계 상황에서도 tshark 실행 (보충 실험)


def log(msg):
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def ps(cmd, timeout=60):
    r = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, timeout=timeout)
    return r.returncode, dec(r.stdout) + dec(r.stderr)


def run(args, timeout):
    t0 = time.time()
    try:
        r = subprocess.run(args, capture_output=True, timeout=timeout)
        out = dec(r.stdout) + dec(r.stderr)
        return {"rc": r.returncode, "out": out, "sec": round(time.time() - t0, 1)}
    except subprocess.TimeoutExpired as e:
        out = dec((e.stdout or b""))
        return {"rc": None, "out": out + "\n[TIMEOUT]", "sec": round(time.time() - t0, 1)}


# ---------- 상황 만들기 / 되돌리기 ----------
def apply(cond):
    if cond == "dns":
        ps(f'Set-DnsClientServerAddress -InterfaceAlias "{IFACE}" -ServerAddresses {BOGUS_DNS}; ipconfig /flushdns')
    elif cond == "disconnect":
        # 끊기만 하면 Windows 가 3초 만에 같은 공유기의 다른 SSID(_5G)로 자동 연결 → 모든 Wi-Fi 차단 필터
        subprocess.run(["netsh", "wlan", "add", "filter", "permission=denyall", "networktype=infrastructure"],
                       capture_output=True)
        subprocess.run(["netsh", "wlan", "disconnect", f"interface={IFACE}"], capture_output=True)
    elif cond in ("own_traffic", "own_isp"):
        # own_isp(5단계): 회선(WAN 10M)을 유선 노트북이 5개 동시 다운로드로 채우는 중이라, 1개만 받으면 노트북 몫이
        # 약 10/6 ≈ 1.7 Mbps 로 재현 기준(배경 트래픽 ≥ 3 Mbps)에 못 미침 → 같은 방법(curl 4M 제한)을 5개 동시에 (측정 전 수정 11-27)
        global _dl
        _dl = [Downloader() for _ in range(5 if cond == "own_isp" else 1)]
        for d in _dl:
            d.start()


class Downloader(threading.Thread):
    """50MB 씩 이어서 계속 받기 (stop 할 때까지)."""
    def __init__(self):
        super().__init__(daemon=True)
        self.evt = threading.Event()
        self.proc = None
        self.chunks = 0

    def run(self):
        k = 0
        while not self.evt.is_set():
            t0 = time.time()
            self.proc = subprocess.Popen(["curl.exe", "-sL", "-o", "NUL", "--limit-rate", DL_RATE, DL_URLS[k % len(DL_URLS)]],
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.proc.wait()
            self.chunks += 1
            if time.time() - t0 < 5:      # 바로 끝남 = 거절·오류 → 다음 주소
                k += 1
            if self.evt.wait(0.2):
                break

    def stop(self):
        self.evt.set()
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
        self.join(5)


def current_ssid():
    out = dec(subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True).stdout)
    for line in out.splitlines():
        k, _, v = line.partition(":")
        if k.strip() == "SSID":
            return v.strip()
    return None


def restore():
    global _dl
    if _dl is not None:
        for d in _dl:
            d.stop()
        _dl = None
    subprocess.run(["netsh", "wlan", "delete", "filter", "permission=denyall", "networktype=infrastructure"],
                   capture_output=True)
    ps(f'Set-DnsClientServerAddress -InterfaceAlias "{IFACE}" -ResetServerAddresses')
    subprocess.run(["netsh", "wlan", "set", "profileparameter", f"name={PROFILE}", "connectionmode=auto"],
                   capture_output=True)
    if current_ssid() != PROFILE:
        subprocess.run(["netsh", "wlan", "connect", f"name={PROFILE}", f"interface={IFACE}"], capture_output=True)


def traffic_mbps(sec=10):
    import psutil
    a = psutil.net_io_counters(pernic=True)[IFACE]
    time.sleep(sec)
    b = psutil.net_io_counters(pernic=True)[IFACE]
    return ((b.bytes_recv - a.bytes_recv) + (b.bytes_sent - a.bytes_sent)) * 8 / sec / 1e6


def wait_quiet(limit=300, mbps=1.0):
    """시행 전: 노트북 트래픽이 10초 평균 1Mbps 아래가 될 때까지 (업데이트 등 배경 다운로드가 끝나길) 기다림."""
    t0 = time.time()
    while True:
        m = traffic_mbps()
        if m < mbps or time.time() - t0 > limit:
            return round(time.time() - t0, 1), round(m, 2)


def internet_ok():
    try:
        socket.getaddrinfo("www.google.com", 443)
        s = socket.create_connection(("www.google.com", 443), timeout=3)
        s.close()
        return True
    except OSError:
        return False


def wait_recovered(limit=180):
    t0 = time.time()
    while time.time() - t0 < limit:
        if internet_ok() and current_ssid() == PROFILE:
            return round(time.time() - t0, 1)
        if int(time.time() - t0) % 30 == 0:
            restore()
        time.sleep(3)
    return None


# ---------- 우리 프로그램 ----------
def run_ours(cond):
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    p = subprocess.Popen([PY, "-m", "netdiag", "--db", DB, "diagnose", "--baseline", BASELINE], cwd=KWIFI,
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env)

    def send(s):
        p.stdin.write((s + "\n").encode("utf-8"))
        p.stdin.flush()

    try:
        time.sleep(3)
        if cond in ("disconnect", "own_traffic", "own_isp"):
            time.sleep(5)
            apply(cond)
        label_ts = time.time()
        send(f'label {cond} "{EXPECTED[cond]}"')
        time.sleep(HOLD)
        send("end")
        time.sleep(1)
        send("q")
        out, _ = p.communicate(timeout=60)
    except Exception:
        p.kill()
        out, _ = p.communicate()
    return label_ts, out.decode("utf-8", "replace")[-4000:]


def latest_session():
    import sqlite3
    c = sqlite3.connect(DB)
    try:
        return c.execute("SELECT max(id) FROM sessions WHERE kind='diagnosis'").fetchone()[0]
    finally:
        c.close()


# ---------- 다른 도구 ----------
def run_others():
    res = {}
    try:
        res["ndf"] = ndf.diagnose("https://www.google.com/", wait_ms=60000)
    except Exception as e:
        res["ndf"] = {"error": repr(e)}
    res["speedtest"] = run([SPEEDTEST, "--accept-license", "--accept-gdpr", "-f", "json"], 120)
    res["pathping"] = run(["pathping", "-n", "-q", "10", "-p", "100", "-h", "12", "www.google.com"], 150)
    if PHASE2 or WS_ALL:
        # Wireshark (tshark): 30초 캡처 + 전문가 정보(Expert Info) 요약 = Wireshark 가 스스로 내놓는 '진단'
        r = run([TSHARK, "-i", TSHARK_IF, "-a", "duration:30", "-q", "-z", "expert"], 90)
        r["out"] = r["out"][-6000:]
        res["wireshark"] = r
    return res


def trial(i, cond):
    rec = {"trial": i, "cond": cond, "start": time.time()}
    try:
        if current_ssid() != PROFILE:
            restore(); wait_recovered()
        rec["quiet_wait_sec"], rec["pre_mbps"] = wait_quiet()
        rec["ssid"] = current_ssid()
        if cond == "dns":
            apply(cond)
            time.sleep(2)
        smp = Sampler(); smp.start()
        try:
            rec["label_ts"], rec["ours_console"] = run_ours(cond)
            rec["session_id"] = latest_session()
            rec["others"] = run_others()
        finally:
            rec["wifi_samples"] = smp.stop()
    except Exception:
        rec["error"] = traceback.format_exc()
    finally:
        restore()
        rec["recover_sec"] = wait_recovered()
    rec["end"] = time.time()
    with open(OUT, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def main():
    global HOLD, OUT, PHASE2, WS_ALL, PROFILE, BASELINE, KWIFI, DB, LOG
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", default=PROFILE, help="되돌릴 Wi-Fi 프로필 (3단계: 자취방)")
    ap.add_argument("--baseline", default=BASELINE, help="우리 프로그램 기준점 이름 (3단계: 자취방)")
    ap.add_argument("--reps", type=int, default=15)
    ap.add_argument("--seed", type=int, default=20261120)
    ap.add_argument("--hold", type=int, default=180)
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--only", default=None, help="이 상황만 (시험용)")
    ap.add_argument("--wireshark", action="store_true", help="모든 상황에서 tshark 30초 캡처")
    # 4단계(11-26): 우리 프로그램 코드 폴더(v5 = kwifi-v5, 파이썬은 kwifi/.venv 그대로)·DB·로그 파일을 인자로
    ap.add_argument("--code", default=KWIFI, help="우리 프로그램 코드 폴더 (python -m netdiag 를 여기서 실행)")
    ap.add_argument("--db", default=DB)
    ap.add_argument("--log", default=LOG)
    a = ap.parse_args()
    KWIFI, DB, LOG = os.path.abspath(a.code), os.path.abspath(a.db), os.path.abspath(a.log)
    HOLD, OUT, PROFILE, BASELINE = a.hold, a.out, a.profile, a.baseline
    PHASE2 = a.only in ("weak", "isp", "congestion", "weak_cong", "own_isp")
    WS_ALL = a.wireshark
    rng = random.Random(a.seed)
    order = []
    for _ in range(a.reps):
        blk = [a.only] if a.only else ["normal", "dns", "disconnect", "own_traffic"]
        rng.shuffle(blk)
        order += blk
    done = 0
    if os.path.exists(OUT):
        done = sum(1 for _ in open(OUT, encoding="utf-8"))
    log(f"시작: 총 {len(order)}회, 이미 {done}회 완료 → 이어서")
    try:
        for i, cond in enumerate(order):
            if i < done:
                continue
            log(f"시행 {i + 1}/{len(order)}: {cond}")
            r = trial(i, cond)
            log(f"  끝 (세션 {r.get('session_id')}, 복구 {r.get('recover_sec')}초){' 오류' if 'error' in r else ''}")
            time.sleep(15)
    finally:
        restore()
        log("종료, 네트워크 설정 되돌림")


if __name__ == "__main__":
    main()
