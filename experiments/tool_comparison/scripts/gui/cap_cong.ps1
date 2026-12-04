# congestion GUI captures (phone+pad downloading on same 5GHz channel). network stays up
param([int]$uiPid = 25848)
$s = 'C:\netdiag_experiment\exp'; $o = "$s\gui\supp"; $log = "$s\cap_cong.log"
function L($m) { ("[{0}] {1}" -f (Get-Date -Format HH:mm:ss), $m) | Add-Content $log }
function Sig { ((netsh wlan show interfaces) -match '^\s+(Band|Channel|Signal|Rssi)\s' | ForEach-Object { $_.Trim() -replace '\s+', ' ' }) -join ' | ' }
function Shot($n) { & $s\shot.ps1 -out "$o\$n.png" | Out-Null; L ("shot $n  " + (Sig)) }
function Win($name) { Get-Process $name -ErrorAction SilentlyContinue | Where-Object MainWindowHandle -ne 0 | Select-Object -First 1 }
function Mx($p) { if ($p) { & $s\wnd.ps1 -procId $p.Id -action max; Start-Sleep 2 } }
function Mn($p) { if ($p) { & $s\wnd.ps1 -procId $p.Id -action min } }
$help = "$([char]0xB3C4)$([char]0xC6C0)$([char]0xB9D0)"

function Gw { $r = Test-Connection (가림) -Count 10 -ErrorAction SilentlyContinue | Measure-Object ResponseTime -Average -Maximum; 'gw avg {0:N1} ms max {1} ms' -f $r.Average, $r.Maximum }
L ('start  ' + (Sig) + '  ' + (Gw))
foreach ($n in 'Acrylic', 'NetSpot', 'chrome') { Mn (Win $n) }

# 1. our program
$ui = Get-Process -Id $uiPid -ErrorAction SilentlyContinue
Mx $ui; & $s\click.ps1 -x 245 -y 851
Start-Sleep 70; Shot 'cong_ours_1'
Start-Sleep 40; Shot 'cong_ours_2'
& $s\click.ps1 -x 2644 -y 173; Start-Sleep 2; Mn $ui

# 2. Windows network diagnostics (Get Help)
Start-Process rundll32.exe -ArgumentList 'ndfapi,NdfRunDllDiagnoseIncident'
$h = $null; for ($i = 0; $i -lt 20 -and -not $h; $i++) { Start-Sleep 3; $h = Get-Process | Where-Object { $_.MainWindowTitle -eq $help } | Select-Object -First 1 }
Start-Sleep 20; if ($h) { & $s\wnd.ps1 -procId $h.Id -action front }; Start-Sleep 3; Shot 'cong_ndf_1'
Get-Process | Where-Object { $_.MainWindowTitle -eq $help } | Stop-Process -Force

# 3. Speedtest website
Start-Process chrome.exe -ArgumentList '--new-window', '--start-maximized', 'https://www.speedtest.net/'
Start-Sleep 15; & $s\click.ps1 -x 1283 -y 893; Start-Sleep 55; Shot 'cong_speedtest_1'
(New-Object -ComObject WScript.Shell).SendKeys('^+w'); Start-Sleep 1

# 4. Wireshark 30 s capture + expert info
Start-Process 'C:\Program Files\Wireshark\Wireshark.exe' -ArgumentList '-i', 'Wi-Fi', '-k', '-a', 'duration:30'
Start-Sleep 42; Mx (Win 'Wireshark'); Shot 'cong_wireshark_1'
& $s\click.ps1 -x 33 -y 1683; Start-Sleep 5; Shot 'cong_wireshark_2'
Stop-Process -Name Wireshark -Force -ErrorAction SilentlyContinue

# 5. Acrylic (capture was stopped) and 6. NetSpot
$a = Win 'Acrylic'; Mx $a
& $s\click.ps1 -x 83 -y 180; Start-Sleep 25; Shot 'cong_acrylic_1'
& $s\click.ps1 -x 83 -y 180; Start-Sleep 1; Mn $a
$n = Win 'NetSpot'; Mx $n; Start-Sleep 15; Shot 'cong_netspot_1'; Mn $n
L ('done  ' + (Sig) + '  ' + (Gw))
