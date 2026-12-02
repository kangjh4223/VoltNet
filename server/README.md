# VPN 서버 (BYOS: 사용자 자신의 서버)

VoltNet 의 VPN 갈아타기(실험)는 Tailscale exit node 로 켜 둔 기기라면 어느 것이든 서버로 씁니다.
서버 쪽에 VoltNet 코드는 없고, 아래 설정만 하면 됩니다. 노트북 쪽은 `python -m netdiag wifi-vpn`.

## 리눅스 (집 서버·NAS·클라우드 VM)

```bash
# 1. Tailscale 설치 (이미 있으면 건너뜀)
curl -fsSL https://tailscale.com/install.sh | sh

# 2. 패킷 전달 켜기
echo 'net.ipv4.ip_forward = 1' | sudo tee /etc/sysctl.d/99-tailscale.conf
echo 'net.ipv6.conf.all.forwarding = 1' | sudo tee -a /etc/sysctl.d/99-tailscale.conf
sudo sysctl -p /etc/sysctl.d/99-tailscale.conf

# 3. exit node 로 알리기
sudo tailscale set --advertise-exit-node      # 처음 로그인이면: sudo tailscale up --advertise-exit-node
```

4. Tailscale 관리 페이지(Machines) → 서버 → `Edit route settings` → **Use as exit node** 승인

방화벽(firewalld)이 있으면 `sudo firewall-cmd --permanent --add-masquerade && sudo firewall-cmd --reload` 도 필요할 수 있습니다.

## 노트북 쪽

```powershell
python -m netdiag wifi-vpn                       # 상태, 쓸 수 있는 exit node
python -m netdiag wifi-vpn --on sonserver --hold # 켜기 + 메인 진단 측정 대상은 Wi-Fi 로 직접 (Ctrl+C 로 끝)
python -m netdiag wifi-vpn --off
python -m netdiag wifi-vpn-roam --to <다른 Wi-Fi 프로필> --from-label "집 2.4G" --to-label "핫스팟"
                                                 # 갈아탈 때 열린 연결이 살아남는지 (VPN 켜고/끄고 한 번씩)
python -m netdiag wifi-vpn-report                # 기록 모아 reports/vpn-roam/ (보고서용 표, Wi-Fi 이름 대신 이름표)
```

## 서버 위치에 따른 차이

| 서버 | 장점 | 한계 |
|---|---|---|
| 집 서버 | 설정이 쉽고 집 안에서는 지연이 거의 없음 | 인터넷이 집 회선으로 나감 → **집 회선 문제는 갈아타도 못 피함**, 집 전원·회선이 꺼지면 못 씀 |
| 클라우드 (가까운 지역) | 어디서든, 어느 회선 문제든 효과 | 계정·VM 관리, 지연이 조금 늘어남 |

실제 서비스라면 클라우드 쪽을 운영사가 관리하는 유료 기능(관리형 서버)으로 둘 수 있습니다.
