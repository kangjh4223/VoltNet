# Builds the VoltNet installer: build\dist\VoltNet\ (PyInstaller) -> dist\VoltNet-Setup-<version>.exe (Inno Setup).
# Usage (from anywhere):  powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -Version 1.0.0
# Details in packaging\README.md. Comments are ASCII on purpose: Windows PowerShell 5.1 reads a .ps1 without a BOM
# in the system code page, which breaks Korean text.
param(
    [string]$Version = "1.0.0",
    [string]$Python = "python",     # interpreter used to create the build venv
    [switch]$SkipInstaller          # stop after the PyInstaller folder (no Inno Setup needed)
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$build = Join-Path $root "build"
$venv = Join-Path $build "venv"
$py = Join-Path $venv "Scripts\python.exe"

function Assert-Ok($what) {
    if ($LASTEXITCODE -ne 0) { throw "$what failed (exit code $LASTEXITCODE)" }
}

New-Item -ItemType Directory -Force $build | Out-Null
if (-not (Test-Path $py)) {
    & $Python -m venv $venv
    Assert-Ok "creating the build venv"
}
& $py -m pip install --quiet --disable-pip-version-check -r (Join-Path $root "requirements.txt") pyinstaller
Assert-Ok "pip install"

& $py (Join-Path $PSScriptRoot "make_icon.py") (Join-Path $root "netdiag\ui\assets\app_icon_light.png") (Join-Path $build "VoltNet.ico")
Assert-Ok "make_icon.py"

& $py -m PyInstaller --noconfirm --clean --log-level WARN `
    --distpath (Join-Path $build "dist") --workpath (Join-Path $build "work") (Join-Path $PSScriptRoot "voltnet.spec")
Assert-Ok "PyInstaller"
$exe = Join-Path $build "dist\VoltNet\VoltNet.exe"
if (-not (Test-Path $exe)) { throw "PyInstaller did not produce $exe" }

# License notices shipped with the app; fails the build if a GPL-only Qt module got bundled.
& $py (Join-Path $PSScriptRoot "collect_licenses.py") (Split-Path $exe)
Assert-Ok "collect_licenses.py"
Write-Host "App folder: $(Split-Path $exe)"
if ($SkipInstaller) { return }

$iscc = @(
    (Get-Command ISCC.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source),
    (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"),
    (Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe"),
    (Join-Path $env:ProgramFiles "Inno Setup 6\ISCC.exe")
) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 (ISCC.exe) not found. Install it: winget install JRSoftware.InnoSetup" }

& $iscc /Qp "/DAppVersion=$Version" (Join-Path $PSScriptRoot "voltnet.iss")
Assert-Ok "Inno Setup"
Write-Host "Installer: $(Join-Path $root "dist\VoltNet-Setup-$Version.exe")"
