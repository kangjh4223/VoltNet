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
| 클라우드 (국내 지역) | 어디서든, 어느 회선 문제든 효과 | 계정·VM 관리, 지연이 조금 늘어남 |
| 클라우드 (해외, 예: 오라클 무료 오사카) | 무료 | **노트북에서 약 70~110ms → 쓸 수 없음** (아래) |

## 서버까지 30ms 넘으면 쓸 수 없음 (2026-12-02 결정)

VPN 을 켜면 모든 통신이 서버를 거쳐 가서 서버까지 지연이 **모든 연결에 더해집니다** (국내 사이트도 서버를 돌아 옴).
그래서 `wifi-vpn --on` 과 `wifi-vpn-watch` 는 시작하기 전에 서버 터널 주소에 ping 10개를 보내 중앙값이 30ms 를 넘으면
거절합니다 (`config/wifi_switch.json` 의 `vpn.max_server_rtt_ms`). `--on` 만 쓰면 기준을 넘지 않는 첫 번째 서버를 고릅니다.

| 서버 | 노트북에서 (12-02, 집) | 결과 |
|---|---|---|
| 집 서버 (`sonserver`) | 7ms | 사용 가능 |
| 오라클 무료 (오사카, `measurement-central`) | 107ms | 거절 |

오라클 서버는 VPN 감시의 **정확도 실험용**으로만 씁니다 (`wifi-vpn-exp`, 서버에 지연·손실을 넣어 상황을 만듦. 집 회선과 서버 회선을
떼어 내려고). 측정·실험 도구(`wifi-vpn-exp`, `wifi-vpn-cost`, `wifi-vpn-diagcheck`, `wifi-vpn-roam`)는 일부러 느린 서버를 재야 해서
이 검사를 하지 않습니다.

실제 서비스라면 국내에 서버를 빌려 운영사가 관리하는 유료 기능(관리형 서버)으로 둘 수 있습니다 (지연 기준을 맞추기 쉬움).

