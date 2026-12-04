"""작업 스케줄러 관리자 도우미 (실험): 설치할 때 UAC 한 번, 그 뒤로는 UAC 없이 외장 어댑터 우선순위(메트릭)를 바꾼다.

왜: 외장으로 잴 때마다 UAC 창이 떴다 (메트릭 변경은 관리자 권한). Windows 서비스는 같은 효과에 비해 과하다
(pywin32 의존성, LocalSystem 상주, 통신 통로 보안·로그·업데이트 관리). 설치판(packaging/)도 등록은 이 모듈이 하고, 제거 프로그램은 지우기만 한다 (installed.uninstall_cleanup).

구조
  - 설치(`wifi-setup`, UAC 1번): %ProgramData%\\netdiag\\ 에 helper.ps1 + allowed.json(허용 어댑터 GUID) 을 두고
    '\\netdiag\\metric-helper' 작업을 등록한다 (지금 사용자, 가장 높은 권한, 대화형 로그온).
  - 사용: 앱이 %LOCALAPPDATA%\\netdiag\\helper\\request.json 에 요청을 쓰고 `schtasks /run` → 작업이 helper.ps1 을 관리자로
    실행 → 요청을 읽고 지우고 **검증한 뒤에만** 메트릭을 바꾼다. 결과는 지금처럼 요청의 작업 폴더에 파일 '이름'으로.
  - 제거(`wifi-setup --remove`, UAC 1번): 작업 등록 해제 + %ProgramData%\\netdiag 삭제.
  - 설치 안 돼 있으면 지금처럼 UAC 로 띄운다 (elevate.launch). 설치는 선택이다.

보안 (관리자로 도는 스크립트라 여기가 제일 중요)
  1. helper.ps1·allowed.json 은 **관리자만 고칠 수 있는 폴더**에: 설치가 폴더를 새로 만들고(미리 있던 폴더는 지움: 사용자가
     먼저 만들어 소유자가 되는 것을 막음) 소유자 = Administrators, 상속 끊고 Administrators·SYSTEM 전체 / Users 읽기·실행만.
     설치 직후 SHA-256 으로 내용이 앱이 만든 것과 같은지 확인하고 다르면 지우고 실패.
  2. 요청 파일은 사용자가 쓸 수 있으므로 **데이터로만** 다룬다: mode 는 guard/restore 만, guid 는 allowed.json 목록에 있어야 함,
     어댑터 이름은 요청을 믿지 않고 GUID 로 다시 찾음, metric 1~9999 정수, ppid 정수, wait 0~600, 복구 값은 af 2/23·Enabled/
     Disabled·1~9999 만, 결과 폴더는 %LOCALAPPDATA% 아래 이미 있는 폴더만 (관리자로 아무 데나 파일을 만들지 않게).
  3. 할 수 있는 일은 '등록된 외장 어댑터의 인터페이스 메트릭(+ 그 기본 경로의 경로 메트릭) 바꾸기·되돌리기'와
     (12-03, VPN 감시) 'Tailscale 바깥 UDP(41641) 수신 차단 규칙 하나를 넣고 지우기' 뿐. 규칙 이름·포트·방향은 고정이고
     대상은 none/self/other 세 값만 받는다 (elevate.guard_body). 도우미가 시작·끝·복구할 때 그 규칙을 지운다. 다른 명령은 받지 않는다.
  4. 작업은 지금 사용자에게만 묶임 (다른 사용자가 실행 못 함). 숨기지 않음 (작업 스케줄러에서 보임).
"""
import hashlib
import json
import os
import subprocess
import tempfile
import time

from netdiag.experimental.pending import norm_guid

TASK_PATH, TASK_LEAF = "\\netdiag\\", "metric-helper"
TASK_NAME = TASK_PATH + TASK_LEAF
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SID_ADMINS, SID_SYSTEM, SID_USERS = "*S-1-5-32-544", "*S-1-5-18", "*S-1-5-32-545"   # 로캘과 상관없는 그룹 이름


def install_dir():
    return os.path.join(os.environ.get("ProgramData") or r"C:\ProgramData", "netdiag")


def request_dir():
    return os.path.join(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir(), "netdiag", "helper")


def _ps(s):
    return "'" + str(s).replace("'", "''") + "'"


# ---------------------------------------------------------------- 관리자로 도는 도우미 (설치되는 파일)
def task_script():
    """작업이 실행하는 helper.ps1 (순수 함수). 요청 파일을 읽고 지운 뒤 검증하고, 통과하면 elevate 의 공통 본문을 돈다."""
    from netdiag.experimental.elevate import _restore_block, guard_body
    return r"""$ErrorActionPreference = 'SilentlyContinue'
# netdiag 실험 기능: 외장 측정 어댑터의 인터페이스 메트릭만 바꾸고 되돌리는 관리자 도우미 (taskhelper.py 가 설치)
$reqPath = Join-Path $env:LOCALAPPDATA 'netdiag\helper\request.json'
if (-not (Test-Path -LiteralPath $reqPath)) { exit 0 }
$raw = Get-Content -LiteralPath $reqPath -Raw
Remove-Item -LiteralPath $reqPath -Force
$req = $null
try { $req = $raw | ConvertFrom-Json } catch { exit 1 }
if (-not $req) { exit 1 }
# 1) 허용된 어댑터만 (설치 때 등록, 관리자만 고칠 수 있는 폴더)
$allowed = @()
try { $allowed = @((Get-Content -LiteralPath (Join-Path $PSScriptRoot 'allowed.json') -Raw | ConvertFrom-Json).guids) } catch { exit 1 }
$guid = ([string]$req.guid).Trim().Trim('{}').ToLower()
if (-not $guid -or ($allowed -notcontains $guid)) { exit 1 }
# 2) 결과 폴더: 사용자 LOCALAPPDATA 아래 이미 있는 폴더만 (관리자로 아무 데나 파일을 만들지 않게)
$root = ([IO.Path]::GetFullPath($env:LOCALAPPDATA)).TrimEnd('\') + '\'
try { $full = [IO.Path]::GetFullPath([string]$req.dir) } catch { exit 1 }
if (-not $full.StartsWith($root, [StringComparison]::OrdinalIgnoreCase)) { exit 1 }
if (-not (Test-Path -LiteralPath $full -PathType Container)) { exit 1 }
$dir = $full
# 3) 어댑터 이름은 요청을 믿지 않고 GUID 로 찾음
$n = Get-NetAdapter | Where-Object { ([string]$_.InterfaceGuid).Trim('{}').ToLower() -eq $guid } | Select-Object -First 1
$alias = if ($n) { $n.Name } else { $null }
$mode = [string]$req.mode
if ($mode -eq 'guard') {
  $metric = 0; $ppid = 0; $waitSec = 0
  if (-not ([int]::TryParse([string]$req.metric, [ref]$metric) -and $metric -ge 1 -and $metric -le 9999)) { exit 1 }
  if (-not ([int]::TryParse([string]$req.ppid, [ref]$ppid) -and $ppid -gt 0)) { exit 1 }
  if (-not ([int]::TryParse([string]$req.wait, [ref]$waitSec) -and $waitSec -ge 0 -and $waitSec -le 600)) { exit 1 }
  if (-not $alias) { exit 1 }
""" + guard_body() + r"""
} elseif ($mode -eq 'restore') {
  $orig = @()
  foreach ($o in @($req.orig)) {
    $af = 0; $m = 0
    if (-not [int]::TryParse([string]$o.af, [ref]$af) -or ($af -ne 2 -and $af -ne 23)) { continue }
    $auto = if ([string]$o.auto -eq 'Enabled') { 'Enabled' } else { 'Disabled' }
    [void][int]::TryParse([string]$o.metric, [ref]$m)
    if ($auto -eq 'Disabled' -and ($m -lt 1 -or $m -gt 9999)) { continue }
    $orig += [pscustomobject]@{ af = $af; auto = $auto; metric = $m } }
  if (-not $alias) { $alias = '' }
""" + _restore_block(0) + r"""
}
"""


def _write_bom(path, text):
    with open(path, "w", encoding="utf-8-sig", newline="\r\n") as f:
        f.write(text)
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest().upper()


# ---------------------------------------------------------------- 설치·제거 스크립트 (UAC 로 한 번)
def setup_script(user, src_dir, result_dir, helper_sha, allowed_sha):
    """설치 (순수 함수). src_dir 의 helper.ps1·allowed.json 을 관리자 폴더로 복사 → 해시 확인 → 권한 → 작업 등록.
    결과는 result_dir 에 done_ok / done_bad (+ error.txt)."""
    return f"""$ErrorActionPreference = 'Stop'
$res = {_ps(result_dir)}; $src = {_ps(src_dir)}
try {{
  $d = Join-Path $env:ProgramData 'netdiag'
  if (Test-Path -LiteralPath $d) {{ Remove-Item -LiteralPath $d -Recurse -Force }}
  New-Item -ItemType Directory -Path $d | Out-Null
  & icacls $d /setowner '{SID_ADMINS}' | Out-Null
  & icacls $d /inheritance:r /grant:r '{SID_ADMINS}:(OI)(CI)F' '{SID_SYSTEM}:(OI)(CI)F' '{SID_USERS}:(OI)(CI)RX' | Out-Null
  Copy-Item -LiteralPath (Join-Path $src 'helper.ps1') -Destination (Join-Path $d 'helper.ps1')
  Copy-Item -LiteralPath (Join-Path $src 'allowed.json') -Destination (Join-Path $d 'allowed.json')
  if ((Get-FileHash -Algorithm SHA256 (Join-Path $d 'helper.ps1')).Hash -ne '{helper_sha}' -or
      (Get-FileHash -Algorithm SHA256 (Join-Path $d 'allowed.json')).Hash -ne '{allowed_sha}') {{
    Remove-Item -LiteralPath $d -Recurse -Force
    throw '복사한 파일 내용이 앱이 만든 것과 달라요 (중간에 바뀜)' }}
  $act = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument ('-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + (Join-Path $d 'helper.ps1') + '"')
  $pr = New-ScheduledTaskPrincipal -UserId {_ps(user)} -LogonType Interactive -RunLevel Highest
  $set = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances Parallel -ExecutionTimeLimit (New-TimeSpan -Hours 2)
  Register-ScheduledTask -TaskName '{TASK_LEAF}' -TaskPath '{TASK_PATH}' -Action $act -Principal $pr -Settings $set -Description 'netdiag: 외장 측정 어댑터 우선순위(메트릭) 바꾸기·되돌리기, VPN 감시용 Tailscale UDP 수신 차단 규칙 넣고 지우기 (wifi-setup --remove 로 제거)' -Force | Out-Null
  New-Item -ItemType File -Force (Join-Path $res 'done_ok') | Out-Null
}} catch {{
  Set-Content -Encoding UTF8 (Join-Path $res 'error.txt') $_.Exception.Message
  New-Item -ItemType File -Force (Join-Path $res 'done_bad') | Out-Null
}}
"""


def remove_script(result_dir):
    """제거 (순수 함수): 작업 등록 해제 + 관리자 폴더 삭제."""
    return f"""$ErrorActionPreference = 'SilentlyContinue'
$res = {_ps(result_dir)}
Unregister-ScheduledTask -TaskName '{TASK_LEAF}' -TaskPath '{TASK_PATH}' -Confirm:$false
Get-NetFirewallRule -DisplayName 'netdiag-ts-block' -ErrorAction SilentlyContinue | Remove-NetFirewallRule
Remove-Item -LiteralPath (Join-Path $env:ProgramData 'netdiag') -Recurse -Force
$left = (Get-ScheduledTask -TaskName '{TASK_LEAF}' -TaskPath '{TASK_PATH}' -ErrorAction SilentlyContinue) -or (Test-Path (Join-Path $env:ProgramData 'netdiag'))
New-Item -ItemType File -Force (Join-Path $res $(if ($left) {{ 'done_bad' }} else {{ 'done_ok' }})) | Out-Null
"""


# ---------------------------------------------------------------- 상태·실행 (관리자 권한 없이)
def task_registered():
    try:
        r = subprocess.run(["schtasks", "/query", "/tn", TASK_NAME], capture_output=True, creationflags=NO_WINDOW,
                           timeout=15)
        return r.returncode == 0
    except Exception:
        return False


def allowed_guids():
    try:
        with open(os.path.join(install_dir(), "allowed.json"), encoding="utf-8-sig") as f:
            return [norm_guid(g) for g in json.load(f).get("guids") or []]
    except (OSError, ValueError, AttributeError):
        return []


def status():
    """{registered, files, guids, script_current} — 설치 상태 (관리자 권한 없이 읽기만).
    script_current: 설치된 helper.ps1 이 지금 앱이 만들 내용과 같은지 (앱을 고친 뒤엔 다시 설치해야 함)."""
    helper = os.path.join(install_dir(), "helper.ps1")
    try:
        with open(helper, "rb") as f:
            cur = hashlib.sha256(f.read()).hexdigest().upper()
    except OSError:
        cur = None
    want = hashlib.sha256(task_script().replace("\n", "\r\n").encode("utf-8-sig")).hexdigest().upper()
    return {"registered": task_registered(), "files": cur is not None, "guids": allowed_guids(),
            "script_current": cur == want}


def ready(guid):
    """이 어댑터(GUID)로 UAC 없이 띄울 수 있는지: 작업 등록 + 파일 있음 + 허용 목록에 있음 + 설치된 스크립트가 최신."""
    g = norm_guid(guid)
    if not g or os.name != "nt":
        return False
    st = status()
    return st["registered"] and st["files"] and st["script_current"] and g in st["guids"]


def run(req, pickup_sec=8.0):
    """요청을 쓰고 작업을 실행한다 (UAC 없음). 반환: (실행했는지, 못 했으면 이유).
    도우미는 요청 파일을 읽자마자 지운다 → pickup_sec 안에 안 사라지면 도우미가 못 본 것이라 요청을 거두고 실패로
    (호출한 쪽이 UAC 로). 2026-11-22 실기: Claude 데스크톱 앱(MSIX) 안에서 띄운 프로세스는 %LOCALAPPDATA% 쓰기가 앱 전용
    폴더로 가상화돼서, 패키지 밖에서 도는 작업 도우미가 요청을 못 보고 '요청 없음'으로 끝났다 (작업 결과 0)."""
    d = request_dir()
    try:
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, "request.json")
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(req, f, ensure_ascii=False)
        os.replace(tmp, path)
        r = subprocess.run(["schtasks", "/run", "/tn", TASK_NAME], capture_output=True, creationflags=NO_WINDOW,
                           timeout=15)
        if r.returncode != 0:
            _withdraw(path)
            return False, "작업을 실행하지 못했어요"
        t0 = time.time()
        while time.time() - t0 < pickup_sec:
            if not os.path.exists(path):
                return True, ""
            time.sleep(0.2)
        if _withdraw(path):
            return False, "작업 도우미가 요청을 받지 못했어요 (앱 패키지 안에서 실행 등)"
        return True, ""                          # 거두려는 순간 도우미가 가져감
    except Exception as e:
        return False, f"작업을 실행하지 못했어요 ({type(e).__name__})"


def _withdraw(path):
    """요청 파일을 거둔다. 지웠으면 True (도우미가 아직 안 가져감)."""
    try:
        os.remove(path)
        return True
    except OSError:
        return False


def _elevated(script_text, work_dir, timeout=120.0):
    """설치·제거 스크립트를 UAC 로 한 번 실행하고 결과를 기다린다. 반환: (성공, 설명)."""
    from netdiag.experimental.elevate import _launch
    ok, why = _launch(script_text, work_dir)
    if not ok:
        return False, why
    t0 = time.time()
    while time.time() - t0 < timeout:
        if os.path.exists(os.path.join(work_dir, "done_ok")):
            return True, ""
        if os.path.exists(os.path.join(work_dir, "done_bad")):
            try:
                with open(os.path.join(work_dir, "error.txt"), encoding="utf-8-sig") as f:
                    return False, f.read().strip()
            except OSError:
                return False, "관리자 스크립트가 실패했어요"
        time.sleep(0.5)
    return False, "시간 안에 끝나지 않았어요 (UAC 창을 확인해 주세요)"


def _work_dir(base, prefix):
    """관리자 스크립트와 주고받을 폴더. tempfile.mkdtemp 는 쓰지 않는다: Python 3.13+ Windows 의 mkdtemp 는 '소유자만'
    권한(OWNER RIGHTS)으로 만들어서, 관리자 스크립트가 쓴 error.txt(소유자 Administrators)를 일반 권한으로 못 읽었다
    (2026-11-22 설치 실패 때 이유가 안 보임). 보통 폴더로 만들어 LOCALAPPDATA 권한(사용자 전체)을 물려받게 한다."""
    import uuid
    d = os.path.join(base, prefix + uuid.uuid4().hex[:10])
    os.makedirs(d)
    return d


def install(guids, user=None):
    """설치 (UAC 1번). guids: 허용할 외장 어댑터 GUID 목록. 반환: (성공, 설명)."""
    guids = sorted({norm_guid(g) for g in guids if norm_guid(g)})
    if not guids:
        return False, "허용할 어댑터가 없어요"
    user = user or f"{os.environ.get('USERDOMAIN', '')}\\{os.environ.get('USERNAME', '')}".strip("\\")
    base = os.path.join(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir(), "netdiag")
    os.makedirs(base, exist_ok=True)
    work = _work_dir(base, "setup_")
    # 설치할 파일은 하위 폴더에: UAC 로 띄우는 설치 스크립트가 work 에 'helper.ps1' 이라는 같은 이름으로 저장돼서
    # 도우미를 덮어썼다 (2026-11-22 첫 설치, 해시 확인이 잡아서 설치 안 됨)
    src = os.path.join(work, "files")
    os.makedirs(src)
    h = _write_bom(os.path.join(src, "helper.ps1"), task_script())
    a = _write_bom(os.path.join(src, "allowed.json"), json.dumps({"guids": guids}))
    return _elevated(setup_script(user, src, work, h, a), work)


def remove():
    base = os.path.join(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir(), "netdiag")
    os.makedirs(base, exist_ok=True)
    work = _work_dir(base, "remove_")
    return _elevated(remove_script(work), work)
