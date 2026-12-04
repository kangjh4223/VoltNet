param([string]$name, [int]$wait = 100)
# start diagnosis in our UI, wait, capture, stop diagnosis
$s = 'C:\netdiag_experiment\exp'
$ui = Get-Process -Id 220464
& $s\wnd.ps1 -procId $ui.Id -action max; Start-Sleep 2
& $s\click.ps1 -x 245 -y 851
Start-Sleep $wait
& $s\shot.ps1 -out "$s\gui\supp\${name}_ours_1.png" | Out-Null
& $s\click.ps1 -x 2644 -y 173
Start-Sleep 2
