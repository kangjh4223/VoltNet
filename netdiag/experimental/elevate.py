"""외장 측정 어댑터의 경로 우선순위(인터페이스 메트릭)를 잠깐 낮추기 (Windows, 실험).

외장 어댑터가 Wi-Fi 에 붙으면 Windows 가 사용자 트래픽을 그쪽으로 보낼 수 있다. 측정 트래픽은 출발 주소를
묶어서 보내므로, 외장의 메트릭만 크게(우선순위 낮게) 하면 사용자 트래픽은 내장으로 그대로 간다.
메트릭 변경은 관리자 권한이 필요해서, UAC 를 한 번 띄워 작은 도우미(PowerShell)를 관리자로 실행한다.
`wifi-setup` 으로 작업 스케줄러 도우미를 설치해 두면(taskhelper.py, 설치 때 UAC 1번) 그 뒤로는 UAC 없이 띄운다.
도우미는 원래 값을 저장 → 바꿈 → 이 프로그램이 끝나거나(정지 파일) 죽으면(부모 PID 사라짐) 원래 값으로 되돌린다.
도는 동안 'set' 파일로 메트릭을 다시 바꿀 수 있다 (끊김 없이 갈아타기: 잠깐 외장을 기본 경로로. UAC 는 처음 한 번만).
"""
import ctypes
import json
import os
import subprocess
import tempfile
import time

from netdiag.experimental import pending
from netdiag.experimental.pending import norm_guid

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _ps_str(s):
    return "'" + str(s).replace("'", "''") + "'"


FW_RULE = "netdiag-ts-block"     # 도우미가 넣는 방화벽 규칙 이름 (이 이름만 넣고 지운다)
TS_PORT = 41641                  # Tailscale 바깥 UDP 포트 (기본값)


def _restore_block(wait_sec):
    # wait_sec: 정수 또는 PowerShell 식('$waitSec', 작업 도우미가 요청 파일에서 검증한 값)
    """원래 값으로 되돌리는 PowerShell 부분 (도우미·복구 전용 스크립트 공통). $alias, $guid, $dir, $orig 가 있어야 한다.
    어댑터는 GUID 로 찾는다 (다시 꽂으면 이름이 바뀔 수 있음). 없으면 wait_sec 동안 다시 꽂히기를 기다린다
    (그동안 'wait_adapter' 파일). 되돌린 뒤 실제 값을 다시 읽어 확인하고, 결과는 파일 '이름'으로 남긴다
    (done_ok / done_bad / done_missing. 관리자 도우미가 만든 파일 내용은 일반 권한으로 못 읽을 수 있음)."""
    return f"""Get-NetFirewallRule -DisplayName '{FW_RULE}' -ErrorAction SilentlyContinue | Remove-NetFirewallRule
function Find-Alias {{
  if ($guid) {{
    $n = Get-NetAdapter | Where-Object {{ ([string]$_.InterfaceGuid).Trim('{{}}').ToLower() -eq $guid }} | Select-Object -First 1
    if ($n) {{ return $n.Name }}
    return $null }}
  if (Get-NetIPInterface -InterfaceAlias $alias) {{ return $alias }}
  return $null }}
function Restore-Orig($a) {{
  foreach ($o in $orig) {{
    if ($o.auto -eq 'Enabled') {{ Set-NetIPInterface -InterfaceAlias $a -AddressFamily $o.af -AutomaticMetric Enabled }}
    else {{ Set-NetIPInterface -InterfaceAlias $a -AddressFamily $o.af -InterfaceMetric $o.metric }} }}
  $bad = 0
  foreach ($o in $orig) {{
    $i = Get-NetIPInterface -InterfaceAlias $a -AddressFamily $o.af | Select-Object -First 1
    if (-not $i) {{ $bad++ }}
    elseif ($o.auto -eq 'Enabled') {{ if ([string]$i.AutomaticMetric -ne 'Enabled') {{ $bad++ }} }}
    elseif ([int]$i.InterfaceMetric -ne [int]$o.metric) {{ $bad++ }} }}
  return ($bad -eq 0) }}
$deadline = (Get-Date).AddSeconds({wait_sec if isinstance(wait_sec, str) else int(wait_sec)})
$a = Find-Alias
while (-not $a -and (Get-Date) -lt $deadline) {{
  New-Item -ItemType File -Force (Join-Path $dir 'wait_adapter') | Out-Null
  Start-Sleep -Seconds 2
  $a = Find-Alias }}
$res = if (-not $a) {{ 'missing' }} elseif (Restore-Orig $a) {{ 'ok' }} else {{ 'bad' }}
New-Item -ItemType File -Force (Join-Path $dir "done_$res") | Out-Null
Set-Content -Encoding UTF8 (Join-Path $dir 'done') 'ok'
"""


def guard_body():
    """도우미 본문 (UAC 로 띄울 때와 작업 스케줄러로 띄울 때 공통, 순수 함수). 필요한 변수:
    $alias(어댑터 이름) $dir(결과 파일 폴더) $guid $metric(낮출 값) $ppid(부모 PID) $waitSec(빠졌을 때 기다릴 초).
    work_dir 에 state.json / ready / done 파일, 도는 동안 set(바꿀 메트릭, 1~9999 정수만) → set_ok / set_bad.
    fw('순번,대상', 대상은 none / self / other 만) → fw_ok / fw_bad: Tailscale 바깥 UDP 수신 차단 규칙 (12-03, VPN 감시).
      self = 이 도우미의 어댑터, other = 나머지 물리 Wi-Fi 어댑터. 규칙은 이름·포트·방향이 고정 (FW_RULE, 들어오는 UDP TS_PORT),
      새로 넣기 전에 늘 지우고, 시작할 때·끝날 때·복구할 때도 지운다.
      왜: 출구 서버의 Tailscale 은 지연만으로 노트북 주소를 고르고 두 경로가 다 살아 있으면 지금 경로를 유지한다. 떠나는 어댑터로
      들어오는 수신을 막으면 서버가 약 2초 안에 남은 쪽으로 옮기고 머문다 (reports/vpn-watch-live/nudge-fw-summary.md)
    끝나면(정지 파일 또는 부모 PID 사라짐) 원래 값으로. 그때 어댑터가 빠져 있으면 $waitSec 동안 다시 꽂히기를 기다린다."""
    return f"""$fwName = '{FW_RULE}'; $fwPort = {int(TS_PORT)}
Get-NetFirewallRule -DisplayName $fwName -ErrorAction SilentlyContinue | Remove-NetFirewallRule
""" + """$orig = @(Get-NetIPInterface -InterfaceAlias $alias | ForEach-Object {
  [pscustomobject]@{ af = [int]$_.AddressFamily; auto = [string]$_.AutomaticMetric; metric = [int]$_.InterfaceMetric } })
$orig | ConvertTo-Json -Compress | Set-Content -Encoding UTF8 (Join-Path $dir 'state.json')
Set-NetIPInterface -InterfaceAlias $alias -InterfaceMetric $metric
$now = @(Get-NetIPInterface -InterfaceAlias $alias | ForEach-Object { [int]$_.InterfaceMetric }) -join ','
Set-Content -Encoding UTF8 (Join-Path $dir 'ready') $now
$set = Join-Path $dir 'set'
$fw = Join-Path $dir 'fw'
while ((Get-Process -Id $ppid -ErrorAction SilentlyContinue) -and -not (Test-Path (Join-Path $dir 'stop'))) {
  if (Test-Path $set) {
    $p = ([string](Get-Content $set -Raw)).Trim().Split(',')
    Remove-Item $set -Force
    $seq = 0; $v = 0
    $ok = $p.Count -eq 2 -and [int]::TryParse($p[0], [ref]$seq) -and [int]::TryParse($p[1], [ref]$v) -and $v -ge 1 -and $v -le 9999
    if ($ok) {
      Set-NetIPInterface -InterfaceAlias $alias -InterfaceMetric $v
      # 기본 경로는 '경로 메트릭 + 인터페이스 메트릭' 합으로 정해진다. 외장 기본 경로에 경로 메트릭이 붙어 있으면
      # (11/22 핫스팟: 500) 인터페이스 메트릭을 낮춰도 못 넘어가서, 외장 기본 경로의 경로 메트릭은 0 으로 둔다.
      # 평소 값(내장 + 10 이상)으로 되돌려도 경로 0 + 인터페이스 값이라 외장이 계속 뒤에 있다. 경로는 연결이 바뀌면 새로 생김
      Get-NetRoute -InterfaceAlias $alias -DestinationPrefix '0.0.0.0/0','::/0' -ErrorAction SilentlyContinue |
        Where-Object { $_.RouteMetric -ne 0 } | Set-NetRoute -RouteMetric 0
      # 경로 변경 알림 일으키기 (12-03): 인터페이스 메트릭만 바꾸면 Tailscale(netmon)은 기본 경로 캐시만 비우고 '큰 변경'
      # 처리(다시 묶기 + 새 주소 알리기 + 중계 연결 옮기기)를 안 한다. 경로가 바뀌면 그걸 한꺼번에 한다 (v1.104.7 소스,
      # reports/vpn-watch-live/questions-for-other-ai.md 의 답). 외장 IPv4 기본 경로의 경로 메트릭을 1 로 바꿨다 0 으로 되돌림
      Get-NetRoute -InterfaceAlias $alias -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue | Set-NetRoute -RouteMetric 1
      Start-Sleep -Milliseconds 300
      Get-NetRoute -InterfaceAlias $alias -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue | Set-NetRoute -RouteMetric 0
      $now = @(Get-NetIPInterface -InterfaceAlias $alias | ForEach-Object { [int]$_.InterfaceMetric })
      $res = if ($now.Count -gt 0 -and -not ($now | Where-Object { $_ -ne $v })) { 'ok' } else { 'bad' }
      New-Item -ItemType File -Force (Join-Path $dir "set_${res}_$seq") | Out-Null } }
  if (Test-Path $fw) {
    $p = ([string](Get-Content $fw -Raw)).Trim().Split(',')
    Remove-Item $fw -Force
    $seq = 0
    if ($p.Count -eq 2 -and [int]::TryParse($p[0], [ref]$seq) -and @('none', 'self', 'other') -ccontains $p[1]) {
      Get-NetFirewallRule -DisplayName $fwName -ErrorAction SilentlyContinue | Remove-NetFirewallRule
      $targets = @()
      if ($p[1] -eq 'self') { $targets = @($alias) }
      elseif ($p[1] -eq 'other') {
        $targets = @(Get-NetAdapter -Physical | Where-Object { [string]$_.PhysicalMediaType -match '802\\.11' -and $_.Name -ne $alias } |
          ForEach-Object { $_.Name }) }
      $made = 0
      foreach ($t in $targets) {
        if (New-NetFirewallRule -DisplayName $fwName -Direction Inbound -Protocol UDP -LocalPort $fwPort -InterfaceAlias $t -Action Block) { $made++ } }
      $left = @(Get-NetFirewallRule -DisplayName $fwName -ErrorAction SilentlyContinue).Count
      $res = if (($p[1] -eq 'none' -and $left -eq 0) -or ($p[1] -ne 'none' -and $made -gt 0 -and $made -eq $targets.Count)) { 'ok' } else { 'bad' }
      New-Item -ItemType File -Force (Join-Path $dir "fw_${res}_$seq") | Out-Null } }
  Start-Sleep -Milliseconds 200 }
""" + _restore_block("$waitSec")


def metric_script(alias, metric, parent_pid, work_dir, guid="", wait_sec=120):
    """UAC 로 띄우는 도우미 (순수 함수): 값을 머리에 넣고 공통 본문(guard_body)."""
    a, d, g = _ps_str(alias), _ps_str(work_dir), _ps_str(norm_guid(guid))
    return (f"$ErrorActionPreference = 'SilentlyContinue'\n"
            f"$alias = {a}; $dir = {d}; $guid = {g}\n"
            f"$metric = {int(metric)}; $ppid = {int(parent_pid)}; $waitSec = {int(wait_sec)}\n" + guard_body())


def _orig_literal(original):
    """원래 값 목록 → PowerShell 배열 (복구 전용 스크립트). 정수·Enabled/Disabled 만 넣는다 (기록 파일을 고쳐 써도
    명령이 끼어들지 않게)."""
    items = []
    for o in original or []:
        try:
            af, metric = int(o.get("af")), int(o.get("metric") or 0)
        except (TypeError, ValueError):
            continue
        auto = "Enabled" if str(o.get("auto")) == "Enabled" else "Disabled"
        if auto == "Disabled" and not 1 <= metric <= 9999:
            continue
        items.append(f"[pscustomobject]@{{ af = {af}; auto = '{auto}'; metric = {metric} }}")
    return "@(" + ", ".join(items) + ")"


def restore_script(alias, guid, original, work_dir):
    """복구 전용 도우미 (순수 함수): 지난번에 못 되돌린 메트릭을 기록된 원래 값으로. 기다리지 않는다."""
    return ("$ErrorActionPreference = 'SilentlyContinue'\n"
            f"$alias = {_ps_str(alias)}; $dir = {_ps_str(work_dir)}; $guid = {_ps_str(norm_guid(guid))}\n"
            f"$orig = {_orig_literal(original)}\n" + _restore_block(0))


def bridge_metric(other_metrics):
    """외장을 잠깐 기본 경로로 만들 메트릭 (순수 함수): 다른 어댑터(내장)의 메트릭들보다 작은 값.
    내장이 이미 1 이면 더 낮출 수 없어서 None."""
    m = [x for x in other_metrics if isinstance(x, int)]
    if not m:
        return None
    v = min(m) - 1
    return max(1, min(v, 5)) if v >= 1 else None


def current_metrics(alias):
    out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                          f"Get-NetIPInterface -InterfaceAlias {_ps_str(alias)} | ForEach-Object "
                          "{ \"$([int]$_.AddressFamily),$($_.InterfaceMetric),$($_.AutomaticMetric)\" }"],
                         capture_output=True, text=True, creationflags=NO_WINDOW, timeout=20).stdout
    res = []
    for line in out.split():
        p = line.split(",")
        if len(p) == 3 and p[1].isdigit():
            res.append({"af": int(p[0]), "metric": int(p[1]), "auto": p[2]})
    return res


def _launch(script, work_dir):
    """script 를 관리자 권한으로 숨겨서 실행 (UAC). 반환: (시작했는지, 못 했으면 이유)."""
    path = os.path.join(work_dir, "helper.ps1")
    with open(path, "w", encoding="utf-8-sig") as f:
        f.write(script)
    if is_admin():
        subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", path],
                         creationflags=NO_WINDOW)
        return True, ""
    params = f'-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{path}"'
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", "powershell.exe", params, None, 0)
    return (rc > 32), ("" if rc > 32 else "관리자 권한을 받지 못했어요 (UAC 취소)")


def launch(req, fallback_script, work_dir):
    """관리자 도우미 띄우기. 작업 스케줄러 도우미가 설치돼 있고 이 어댑터가 등록돼 있으면 UAC 없이 (taskhelper),
    아니면 fallback_script 를 UAC 로. req: 작업 도우미 요청 {mode, guid, dir, ...}.
    반환: (시작했는지, 못 했으면 이유, 'task' | 'uac')."""
    from netdiag.experimental import taskhelper
    if taskhelper.ready(req.get("guid")):
        ok, why = taskhelper.run(req)
        if ok:
            return True, "", "task"
    ok, why = _launch(fallback_script, work_dir)
    return ok, why, "uac"


DONE = ("done_ok", "done_bad", "done_missing")


def done_state(work_dir):
    """도우미가 남긴 결과 파일 이름 → 'ok' / 'bad' / 'missing' / 'waiting'(어댑터 기다리는 중) / None(아직)."""
    for name in DONE:
        if os.path.exists(os.path.join(work_dir, name)):
            return name[5:]
    if os.path.exists(os.path.join(work_dir, "wait_adapter")):
        return "waiting"
    return None


def restore_metrics(alias, guid, original, timeout=90.0):
    """지난번에 못 되돌린 메트릭을 원래 값으로 (복구 전용 도우미, UAC). 반환: (되돌렸는지, 설명)."""
    d = tempfile.mkdtemp(prefix="netdiag_metric_fix_")
    req = {"mode": "restore", "guid": norm_guid(guid), "dir": d, "orig": original}
    ok, why, _ = launch(req, restore_script(alias, guid, original, d), d)
    if not ok:
        return False, why
    t0 = time.time()
    while time.time() - t0 < timeout:
        st = done_state(d)
        if st in ("ok", "bad", "missing"):
            import shutil
            shutil.rmtree(d, ignore_errors=True)
            return st == "ok", {"ok": "원래대로 돌렸어요", "bad": "바꿨는데 확인해 보니 원래 값과 달라요",
                                "missing": "어댑터를 찾지 못했어요"}[st]
        time.sleep(0.3)
    return False, "도우미가 끝나지 않았어요"


class MetricGuard:
    """with MetricGuard('Wi-Fi 2', 500) as g: ...  (g.active: 바꿨는지, g.note: 설명,
    g.restored: 끝날 때 원래대로 돌렸는지 True/False, 바꾸지 않았으면 None)

    바꾸기 전에 원래 값을 pending 기록에 적고, 원래대로 돌린 게 확인될 때만 지운다. 끝날 때 어댑터가 빠져 있으면
    도우미가 adapter_wait_sec 동안 다시 꽂히기를 기다리고, 그래도 없으면 기록이 남아 다음 실행 때 되돌린다."""

    def __init__(self, alias, metric=500, ready_timeout=60.0, guid=None, description=None,
                 pending_path=None, adapter_wait_sec=120, force=False):
        # force: 이미 우선순위가 낮아도 도우미를 띄운다 (이중 연결은 실행 중에 우선순위를 바꿔야 해서 도우미가 늘 필요)
        self.alias, self.metric, self.ready_timeout, self.force = alias, metric, ready_timeout, force
        self.guid, self.description = norm_guid(guid), description
        self.pending_path, self.adapter_wait_sec = pending_path, adapter_wait_sec
        self.active, self.note, self.dir, self.restored, self.via = False, "", None, None, None
        self.block = None        # 지금 걸린 수신 차단 대상 (set_block)

    def __enter__(self):
        cur = current_metrics(self.alias)
        if cur and all(c["metric"] >= self.metric for c in cur) and not self.force:
            self.note = f"이미 우선순위가 낮아요 (메트릭 {', '.join(str(c['metric']) for c in cur)})"
            return self
        if self.guid and cur:
            pending.add_metric(self.guid, self.alias, self.description, cur, self.pending_path)
        self.dir = tempfile.mkdtemp(prefix="netdiag_metric_")
        req = {"mode": "guard", "guid": self.guid, "dir": self.dir, "metric": int(self.metric), "ppid": os.getpid(),
               "wait": int(self.adapter_wait_sec)}
        ok, why, self.via = launch(req, metric_script(self.alias, self.metric, os.getpid(), self.dir, self.guid,
                                                      self.adapter_wait_sec), self.dir)
        if not ok:
            self.note = why
            if self.guid:
                pending.drop_metric(self.guid, self.pending_path)  # 도우미가 안 떴으니 바뀐 것 없음
            return self
        t0 = time.time()
        while time.time() - t0 < self.ready_timeout:
            if os.path.exists(os.path.join(self.dir, "ready")):
                self.active = True
                self.note = (f"메트릭 {self.metric} 으로 낮춤 (끝나면 원래대로"
                             + (", 등록된 관리자 작업이라 UAC 없음)" if self.via == "task" else ")"))
                return self
            time.sleep(0.3)
        # 늦게 뜬 도우미가 바꿨다가 정지 파일을 보고 되돌릴 수 있으니 기록은 남긴다 (다음 실행이 값을 보고 정리)
        self.note = "도우미가 시작되지 않았어요"
        open(os.path.join(self.dir, "stop"), "w").close()
        return self

    def set_metric(self, metric, timeout=10.0):
        """도우미가 도는 동안 메트릭을 다시 바꾼다. 반영되면 True."""
        if not (self.active and self.dir):
            return False
        # 결과는 파일 '이름'으로만 받는다: 관리자 도우미가 만든 파일은 일반 권한으로 못 읽을 수 있음
        # (2026-11-19 집 실기: set_ok 내용을 못 읽어서 메트릭은 바뀌었는데 실패로 봤음)
        self._seq = getattr(self, "_seq", 0) + 1
        path = os.path.join(self.dir, "set")
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="ascii") as f:
            f.write(f"{self._seq},{int(metric)}")
        os.replace(tmp, path)  # 도우미가 반쯤 쓴 파일을 읽지 않게
        ok_path = os.path.join(self.dir, f"set_ok_{self._seq}")
        bad_path = os.path.join(self.dir, f"set_bad_{self._seq}")
        self.last_set = None
        t0 = time.time()
        while time.time() - t0 < timeout:
            if os.path.exists(ok_path):
                self.last_set = "ok"
                return True
            if os.path.exists(bad_path):
                self.last_set = "다른 값"
                return False
            time.sleep(0.2)
        return False

    def set_block(self, target, timeout=15.0):
        """Tailscale 바깥 UDP 수신 차단: 'none'(풀기) / 'self'(이 어댑터) / 'other'(나머지 물리 Wi-Fi). 반영되면 True.
        도우미가 끝날 때(정상·부모 죽음)와 복구할 때 규칙을 지운다."""
        if not (self.active and self.dir) or target not in ("none", "self", "other"):
            return False
        self._fseq = getattr(self, "_fseq", 0) + 1
        path = os.path.join(self.dir, "fw")
        with open(path + ".tmp", "w", encoding="ascii") as f:
            f.write(f"{self._fseq},{target}")
        os.replace(path + ".tmp", path)
        ok_path, bad_path = (os.path.join(self.dir, f"fw_{r}_{self._fseq}") for r in ("ok", "bad"))
        t0 = time.time()
        while time.time() - t0 < timeout:
            if os.path.exists(ok_path):
                self.block = target
                return True
            if os.path.exists(bad_path):
                return False
            time.sleep(0.2)
        return False

    def original(self):
        try:
            with open(os.path.join(self.dir, "state.json"), encoding="utf-8-sig") as f:
                v = json.load(f)
            return v if isinstance(v, list) else [v]
        except Exception:
            return None

    def __exit__(self, *exc):
        if not self.dir:
            return False
        open(os.path.join(self.dir, "stop"), "w").close()
        if not self.active:
            return False
        st, t0 = None, time.time()
        while time.time() - t0 < 15:
            st = done_state(self.dir)
            if st is not None:
                break
            time.sleep(0.3)
        self.restored = st == "ok"
        if st == "ok":
            if self.guid:
                pending.drop_metric(self.guid, self.pending_path)
            import shutil
            shutil.rmtree(self.dir, ignore_errors=True)
        elif st == "waiting":
            self.note = (f"측정 어댑터({self.alias})가 빠져 있어서 우선순위를 아직 못 돌렸어요. "
                         f"{max(1, self.adapter_wait_sec // 60)}분 안에 다시 꽂으면 자동으로 돌리고, "
                         "아니면 다음에 실행할 때 돌려요")
        elif st in ("bad", "missing"):
            self.note = "원래 우선순위로 돌리지 못했어요. 다음에 실행할 때 다시 돌려요"
        else:
            self.note = "원래 값으로 되돌렸는지 확인하지 못했어요. 다음에 실행할 때 확인해요"
        return False
