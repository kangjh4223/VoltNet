$host.UI.RawUI.WindowTitle = "신호 세기 확인 (닫아도 됨)"
while ($true) {
  $o = netsh wlan show interfaces
  $sig = ($o | Select-String "^\s*Signal").ToString().Split(":")[1].Trim()
  $rssi = ($o | Select-String "^\s*Rssi").ToString().Split(":")[1].Trim()
  $band = ($o | Select-String "^\s*Band").ToString().Split(":")[1].Trim()
  $p = [int]($sig.TrimEnd('%'))
  $ok = if ($p -le 50) { "충분히 약함 (목표)" } elseif ($p -le 70) { "약함 (조금 더 멀리도 가능)" } else { "아직 셈 - 더 멀리" }
  Clear-Host
  Write-Host ""
  Write-Host "   신호  $sig    ($band, RSSI $rssi dBm)" -ForegroundColor Cyan
  Write-Host "   $ok" -ForegroundColor Yellow
  Write-Host ""
  Write-Host "   목표: 50~70% 사이, 인터넷은 계속 되는 자리"
  Start-Sleep 2
}
