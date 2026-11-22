"""작업 스케줄러 관리자 도우미 (실험, taskhelper.py): 설치 때 UAC 1번, 그 뒤 UAC 없이. 실제 설치·실행 X."""
import json
import os

from netdiag.experimental import cli as xcli
from netdiag.experimental import elevate, pending, taskhelper


def test_task_script_validates_request_before_anything():
    s = taskhelper.task_script()
    i_read, i_del = s.index("Get-Content -LiteralPath $reqPath -Raw"), s.index("Remove-Item -LiteralPath $reqPath")
    i_allow, i_dir = s.index("$allowed -notcontains $guid"), s.index("StartsWith($root")
    i_change = s.index("Set-NetIPInterface")
    assert i_read < i_del < i_allow < i_dir < i_change          # 요청은 읽자마자 지우고, 검증한 뒤에만 바꿈
    assert "Join-Path $PSScriptRoot 'allowed.json'" in s          # 허용 목록은 관리자 폴더에서
    assert "$metric -ge 1 -and $metric -le 9999" in s and "$waitSec -le 600" in s
    assert "$af -ne 2 -and $af -ne 23" in s                       # 복구 값도 숫자·Enabled/Disabled 만
    assert "InterfaceGuid" in s and "$alias = if ($n)" in s       # 이름은 요청을 믿지 않고 GUID 로
    for bad in ("Invoke-Expression", "iex ", "Start-Process", "& $"):
        assert bad not in s                                       # 요청 내용을 명령으로 실행하지 않음


def test_setup_script_locks_folder_checks_hash_then_registers():
    s = taskhelper.setup_script("PC\\o'brien", "C:/s", "C:/r", "A" * 64, "B" * 64)
    i_owner, i_acl = s.index("/setowner '*S-1-5-32-544'"), s.index("/inheritance:r")
    i_copy, i_hash, i_reg = s.index("Copy-Item"), s.index("Get-FileHash"), s.index("Register-ScheduledTask")
    assert i_owner < i_acl < i_copy < i_hash < i_reg
    assert "'*S-1-5-32-545:(OI)(CI)RX'" in s and "S-1-5-32-545:(OI)(CI)F" not in s     # 사용자는 읽기·실행만
    assert "Remove-Item -LiteralPath $d -Recurse -Force" in s.split("New-Item -ItemType Directory")[0]  # 미리 있던 폴더 지움
    assert "-RunLevel Highest" in s and "-LogonType Interactive" in s and "'PC\\o''brien'" in s
    assert "'A" * 1 in s and "Hidden" not in s.split("New-ScheduledTaskSettingsSet")[1].split("\n")[0]  # 작업은 숨기지 않음


def test_remove_script():
    s = taskhelper.remove_script("C:/r")
    assert "Unregister-ScheduledTask -TaskName 'metric-helper' -TaskPath '\\netdiag\\'" in s
    assert "Remove-Item -LiteralPath (Join-Path $env:ProgramData 'netdiag')" in s and "done_ok" in s


def _install_fake(tmp_path, monkeypatch, guids, registered=True, script=None):
    d = tmp_path / "ProgramData_netdiag"
    d.mkdir()
    taskhelper._write_bom(str(d / "helper.ps1"), script if script is not None else taskhelper.task_script())
    (d / "allowed.json").write_text(json.dumps({"guids": guids}), encoding="utf-8")
    monkeypatch.setattr(taskhelper, "install_dir", lambda: str(d))
    monkeypatch.setattr(taskhelper, "task_registered", lambda: registered)
    monkeypatch.setattr(taskhelper.os, "name", "nt")
    return d


def test_status_and_ready(tmp_path, monkeypatch):
    _install_fake(tmp_path, monkeypatch, ["{E0A1-AB}"])
    st = taskhelper.status()
    assert st == {"registered": True, "files": True, "guids": ["e0a1-ab"], "script_current": True}
    assert taskhelper.ready("E0A1-AB") and not taskhelper.ready("other") and not taskhelper.ready(None)


def test_old_installed_script_falls_back(tmp_path, monkeypatch):
    _install_fake(tmp_path, monkeypatch, ["e0a1-ab"], script="# 예전 버전")
    assert taskhelper.status()["script_current"] is False and not taskhelper.ready("e0a1-ab")
    lines = xcli.setup_status_text(taskhelper.status(), {})
    assert any("예전 버전" in x for x in lines)


def test_not_registered(tmp_path, monkeypatch):
    _install_fake(tmp_path, monkeypatch, ["e0a1-ab"], registered=False)
    assert not taskhelper.ready("e0a1-ab")


def test_run_writes_request_and_starts_task(tmp_path, monkeypatch):
    monkeypatch.setattr(taskhelper, "request_dir", lambda: str(tmp_path / "helper"))
    calls, got = [], []
    req_path = tmp_path / "helper" / "request.json"

    def fake_run(cmd, **kw):                   # 도우미처럼 요청을 읽고 지움
        calls.append(cmd)
        got.append(json.load(open(req_path)))
        os.remove(req_path)
        return type("R", (), {"returncode": 0})()
    monkeypatch.setattr(taskhelper.subprocess, "run", fake_run)
    ok, why = taskhelper.run({"mode": "guard", "guid": "ab", "dir": "x", "metric": 500, "ppid": 1, "wait": 120})
    assert ok and calls == [["schtasks", "/run", "/tn", "\\netdiag\\metric-helper"]]
    assert got[0]["metric"] == 500


def test_run_withdraws_request_the_helper_never_saw(tmp_path, monkeypatch):
    # 11/22 실기: Claude 앱(MSIX) 안에서 쓴 요청은 가상화돼서 작업 도우미가 못 봄 → 거두고 실패 (호출한 쪽이 UAC 로)
    monkeypatch.setattr(taskhelper, "request_dir", lambda: str(tmp_path / "helper"))
    monkeypatch.setattr(taskhelper.subprocess, "run", lambda cmd, **kw: type("R", (), {"returncode": 0})())
    ok, why = taskhelper.run({"mode": "guard", "guid": "ab"}, pickup_sec=0.3)
    assert not ok and "받지 못했어요" in why and not (tmp_path / "helper" / "request.json").exists()
    monkeypatch.setattr(taskhelper.subprocess, "run", lambda cmd, **kw: type("R", (), {"returncode": 1})())
    assert not taskhelper.run({"mode": "guard", "guid": "ab"})[0] and not (tmp_path / "helper" / "request.json").exists()


def test_launch_prefers_task_and_falls_back_to_uac(monkeypatch, tmp_path):
    from netdiag.experimental import taskhelper as th
    uac = []
    monkeypatch.setattr(elevate, "_launch", lambda script, d: (uac.append(1), (True, ""))[1])
    monkeypatch.setattr(th, "ready", lambda g: True)
    monkeypatch.setattr(th, "run", lambda req: (True, ""))
    assert elevate.launch({"guid": "ab"}, "script", str(tmp_path)) == (True, "", "task") and not uac
    monkeypatch.setattr(th, "run", lambda req: (False, "작업을 실행하지 못했어요"))
    assert elevate.launch({"guid": "ab"}, "script", str(tmp_path)) == (True, "", "uac") and len(uac) == 1
    monkeypatch.setattr(th, "ready", lambda g: False)
    assert elevate.launch({"guid": "ab"}, "script", str(tmp_path))[2] == "uac"


def test_metric_guard_via_task_has_no_uac(monkeypatch, tmp_path):
    monkeypatch.setattr(elevate, "current_metrics", lambda a: [{"af": 2, "metric": 25, "auto": "Enabled"}])
    reqs = []

    def fake_launch(req, script, d):
        reqs.append(req)
        open(os.path.join(req["dir"], "ready"), "w").close()      # 도우미가 바꿨다고 표시
        return True, "", "task"

    monkeypatch.setattr(elevate, "launch", fake_launch)
    g = elevate.MetricGuard("Wi-Fi 2", 500, ready_timeout=2, guid="{AB}", pending_path=str(tmp_path / "p.json"))
    g.__enter__()
    assert g.active and g.via == "task" and "UAC 없음" in g.note
    r = reqs[0]
    assert r["mode"] == "guard" and r["guid"] == "ab" and r["metric"] == 500 and r["ppid"] == os.getpid()
    assert pending.get_metric("ab", str(tmp_path / "p.json")) is not None  # 원래 값 기록은 그대로


def test_setup_status_text():
    none = xcli.setup_status_text({"registered": False, "files": False, "guids": [], "script_current": False}, {})
    assert "설치되어 있지 않아요" in none[0]
    ok = xcli.setup_status_text({"registered": True, "files": True, "guids": ["e0a1543f-2eea"], "script_current": True},
                                {"e0a1543f-2eea": "Wi-Fi 2"})
    assert any("Wi-Fi 2" in x for x in ok) and "UAC 없이" in ok[-1]
