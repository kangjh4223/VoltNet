# disconnect GUI captures in one run (admin). Network is ALWAYS restored in finally + watchdog.
param([int]$uiPid = 25848)
$s = 'C:\netdiag_experiment\exp'; $o = "$s\gui\supp"; $log = "$s\cap_disconnect.log"
function L($m) { ("[{0}] {1}" -f (Get-Date -Format HH:mm:ss), $m) | Add-Content $log }
function Shot($n) { & $s\shot.ps1 -out "$o\$n.png" | Out-Null; L "shot $n" }
function Win($name) { Get-Process $name -ErrorAction SilentlyContinue | Where-Object MainWindowHandle -ne 0 | Select-Object -First 1 }
function Mx($p) { if ($p) { & $s\wnd.ps1 -procId $p.Id -action max; Start-Sleep 2 } }
function Mn($p) { if ($p) { & $s\wnd.ps1 -procId $p.Id -action min } }
$help = "$([char]0xB3C4)$([char]0xC6C0)$([char]0xB9D0)"   # window title of Get Help

# watchdog: even if this script dies, restore network after 15 min
$wd = 'Start-Sleep 900; netsh wlan delete filter permission=denyall networktype=infrastructure; netsh wlan connect name=본가 interface=Wi-Fi'
Start-Process powershell -WindowStyle Hidden -ArgumentList '-NoProfile', '-Command', $wd

try {
  L 'start'
  foreach ($n in 'Acrylic', 'NetSpot', 'chrome') { Mn (Win $n) }
  netsh wlan add filter permission=denyall networktype=infrastructure | Out-Null
  netsh wlan disconnect interface=Wi-Fi | Out-Null
  Start-Sleep 8
  L ('iface: ' + (((netsh wlan show interfaces) -match '^\s+State') -join ' '))

  # 1. our program
  $ui = Get-Process -Id $uiPid -ErrorAction SilentlyContinue
  Mx $ui; & $s\click.ps1 -x 245 -y 851
  Start-Sleep 70; Shot 'disconnect_ours_1'
  Start-Sleep 40; Shot 'disconnect_ours_2'
  & $s\click.ps1 -x 2644 -y 173; Start-Sleep 2; Mn $ui

  # 2. Windows network diagnostics (Get Help)
  Start-Process rundll32.exe -ArgumentList 'ndfapi,NdfRunDllDiagnoseIncident'
  $h = $null; for ($i = 0; $i -lt 20 -and -not $h; $i++) { Start-Sleep 3; $h = Get-Process | Where-Object { $_.MainWindowTitle -eq $help } | Select-Object -First 1 }
  Start-Sleep 20; if ($h) { & $s\wnd.ps1 -procId $h.Id -action front }; Start-Sleep 3; Shot 'disconnect_ndf_1'
  Start-Sleep 20; if ($h) { & $s\wnd.ps1 -procId $h.Id -action front }; Start-Sleep 2; Shot 'disconnect_ndf_2'
  Get-Process | Where-Object { $_.MainWindowTitle -eq $help } | Stop-Process -Force

  # 3. Speedtest website (page loaded beforehand), press GO, then reload
  $c = Win 'chrome'; Mx $c
  & $s\click.ps1 -x 1283 -y 893; Start-Sleep 30; Shot 'disconnect_speedtest_1'
  (New-Object -ComObject WScript.Shell).SendKeys('{F5}'); Start-Sleep 10; Shot 'disconnect_speedtest_2'
  Mn $c

  # 4. Wireshark 30 s capture + expert info
  Start-Process 'C:\Program Files\Wireshark\Wireshark.exe' -ArgumentList '-i', 'Wi-Fi', '-k', '-a', 'duration:30'
  Start-Sleep 42; Mx (Win 'Wireshark'); Shot 'disconnect_wireshark_1'
  & $s\click.ps1 -x 33 -y 1683; Start-Sleep 5; Shot 'disconnect_wireshark_2'
  Stop-Process -Name Wireshark -Force -ErrorAction SilentlyContinue

  # 5. Acrylic: start capture
  $a = Win 'Acrylic'; Mx $a
  & $s\click.ps1 -x 83 -y 180; Start-Sleep 25; Shot 'disconnect_acrylic_1'
  Start-Sleep 10; Shot 'disconnect_acrylic_2'
  & $s\click.ps1 -x 83 -y 180; Start-Sleep 1; Mn $a

  # 6. NetSpot (scanning live)
  $n = Win 'NetSpot'; Mx $n
  Start-Sleep 20; Shot 'disconnect_netspot_1'
  Start-Sleep 10; Shot 'disconnect_netspot_2'
  Mn $n
}
catch { L ("ERROR: " + $_) }
finally {
  L 'restore'
  netsh wlan delete filter permission=denyall networktype=infrastructure | Out-Null
  Set-DnsClientServerAddress -InterfaceAlias 'Wi-Fi' -ResetServerAddresses
  netsh wlan set profileparameter name=본가 connectionmode=auto | Out-Null
  netsh wlan connect name=본가 interface=Wi-Fi | Out-Null
  $ok = $false; for ($i = 0; $i -lt 20 -and -not $ok; $i++) { Start-Sleep 2; $ok = Test-Connection 8.8.8.8 -Count 1 -Quiet }
  L "restored, internet=$ok"
}
