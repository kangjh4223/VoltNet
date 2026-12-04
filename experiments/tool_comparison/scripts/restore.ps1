# 실험이 중간에 멈췄을 때 네트워크를 원래대로 (관리자 PowerShell 에서 실행)
Get-Process curl -ea 0 | Stop-Process -Force
netsh wlan delete filter permission=denyall networktype=infrastructure
Set-DnsClientServerAddress -InterfaceAlias "Wi-Fi" -ResetServerAddresses
netsh wlan set profileparameter name=본가 connectionmode=auto
netsh wlan connect name=본가 interface=Wi-Fi
