# ABOUT
- 소프트웨어학부 캡스톤디자인 프로젝트 ( 2026-09 ~ 2026-12 )

## ⚡ VoltNet ⚡
평소와 비교해 Wi-Fi 인터넷의 **어느 구간이 문제인지** 짚어 주는 Windows 프로그램

![VoltNet](assets/banner.png)

**목차** · [Service](#-service) · [Screens](#-screens) · [Architecture](#-architecture) · [Wi-Fi 갈아타기](#-wi-fi-갈아타기--예비-연결-개선-기능) · [Results](#-results) · [Stacks](#stacks) · [Presentation](#-presentation)

## 🐥 TEAM

| <img src="https://github.com/kangjh4223.png" width="110"> | <img src="https://github.com/q09009.png" width="110"> | <img src="https://github.com/hahageri030515.png" width="110"> |
| :---: | :---: | :---: |
| **강지훈** | **손민우** | **최한결** |
| [@kangjh4223](https://github.com/kangjh4223) | [@q09009](https://github.com/q09009) | [@hahageri030515](https://github.com/hahageri030515) |
| 메인 프로그램 · 판정 · 진단 화면 | 측정 · Wi-Fi 탐색 · 갈아타기 · 예비 연결 | 실험 설계 · 기존 도구 비교 · 판정 방식 비교 |

## 🍀 Service

인터넷이 느릴 때 원인은 여러 곳에 있을 수 있어요. 노트북 자체의 트래픽, Wi-Fi 신호, Wi-Fi 혼잡, 인터넷 회선, DNS.
원인마다 해야 할 조치가 다르지만, 일반 사용자는 어느 구간이 문제인지 구분하기 어려워요.

VoltNet 은 장소마다 **평소 네트워크 상태(기준점)** 를 10분 동안 재 두고, 진단을 켜면 최근 1분을 평소와 비교해
문제 구간과 해 볼 조치를 쉬운 말로 알려 줘요.
고정된 기준값(예: 50 ms 넘으면 나쁨)을 쓰지 않아서, 원래 느린 곳을 괜히 문제로 보거나 원래 빠른 곳에서 나빠진 것을 놓치는 일을 줄여요.

| 판정 | 뜻 | 해 볼 일 |
| --- | --- | --- |
| 내 트래픽 포화 | 이 노트북의 다운로드·동기화가 회선을 채움 | 다운로드·동기화를 잠시 멈추기 |
| 신호 약함 | Wi-Fi 신호가 평소보다 크게 약해짐 | 공유기 가까이로 이동 |
| Wi-Fi 혼잡·간섭 | 신호는 괜찮은데 노트북 ↔ 공유기 구간이 느려짐 | 5GHz 로 전환하거나 자리 이동 |
| 회선 문제 | 공유기 바깥(통신사 회선)이 느리거나 끊김 | 다른 기기 확인, 통신사 문의 |
| DNS 문제 | 사이트 주소를 찾는 서버만 느리거나 실패 | DNS 서버 변경 |
| 공유기 연결 끊김 | 노트북과 공유기 사이 연결이 거의 끊김 | Wi-Fi 다시 연결, 공유기 재시작 |

진단 다음 단계로, 문제가 확정되면 **주변의 더 나은 Wi-Fi 로 갈아타기**와 외장 USB 어댑터로 **다른 Wi-Fi 를 미리 잡아 두는 예비 연결**도 지원해요.

## 🎀 App Logo
<img src="assets/logo.png" width="200">

## 🖥 Screens

<img src="assets/screens/congestion.png" width="100%">

| 정상 | DNS 문제 | 공유기 연결 끊김 |
| :---: | :---: | :---: |
| <img src="assets/screens/normal.png"> | <img src="assets/screens/dns.png"> | <img src="assets/screens/disconnect.png"> |
| **내 트래픽 포화** | **신호 약함** | **Wi-Fi 혼잡·간섭** |
| <img src="assets/screens/own_traffic.png"> | <img src="assets/screens/weak_signal.png"> | <img src="assets/screens/congestion.png"> |

> 화면 사진은 시뮬레이션 측정으로 각 상황을 만들어 찍은 예시예요. 판정과 화면은 실제와 같은 코드예요.

## 🐲 Architecture
![Architecture](assets/slides/s05.png)

- **측정**: ping · Wi-Fi 신호 · DNS · TCP 연결 · 트래픽을 Windows API 로 직접 측정 (회선을 채우는 속도 측정은 하지 않아서 계속 켜 둘 수 있어요)
- **판정**: 최근 60초 지표 16개를 5초마다 계산해, 기준점 대비 값으로 바꾼 뒤 **kNN** (과거 사례 1,500개) 으로 판정. 같은 판정이 3번 이어지면 확정
- **저장**: SQLite (기준점 · 측정 원본 · 판정 기록), 서버 없이 노트북에서 동작

### 판정 방법 (kNN)
![판정 방법](assets/slides/s07.png)

| 구간 | 지표 |
| --- | --- |
| Wi-Fi 구간 (5) | 신호 세기, 수신 링크 속도, 공유기 응답 시간·손실률·지터 |
| 인터넷 구간 (7) | 외부(8.8.8.8 등)·통신사 구간 응답 시간과 손실률, TCP 연결 시간 |
| DNS (3) | 설정된 DNS 응답 시간·실패율, 통신사 DNS 시간 |
| 내 기기 (1) | 이 노트북의 트래픽 (수신 + 송신) |

### 사용 흐름
1. **기준점 측정 (장소마다 한 번, 10분)**: 평소 쓰는 자리에서 이름(예: `집`, `도서관 저녁`)을 정하고 재요. 측정 날짜와 시간대도 같이 기록돼요.
2. **진단**: 느리다고 느낄 때 [진단 시작]. 지금 Wi-Fi 에 맞는 기준점을 자동으로 고르고, 1분 뒤부터 판정과 조치 안내가 나와요.
3. **조치 후 다시 확인**: 안내대로 조치한 뒤 전후 수치를 비교해 보여 줘요.
4. **(개선 기능) 더 나은 Wi-Fi 로**: 문제가 확정되면 주변 Wi-Fi 중 효과가 있을 곳만 골라 짧게 재고, 확실히 나을 때만 갈아타요.

## 🛜 Wi-Fi 갈아타기 · 예비 연결 (개선 기능)

진단으로 원인은 알지만 사용자가 직접 할 수 있는 일은 적어요. 그래서 **판정이 나오면 더 나은 Wi-Fi 로 옮겨 주는 기능**을 더했어요.

![갈아타기](assets/slides/s13.png)

- **판정으로 후보 거르기**: 회선 문제면 같은 회선(같은 공유기·같은 공인 IP)은 빼고, Wi-Fi 혼잡이면 같은 공유기의 같은 대역만 빼요. 신호만 보고 옮기는 일반 로밍과 달리 *옮겨도 소용없는 곳*을 먼저 걸러요.
- **짧게 재서 점수 매기기**: 후보마다 ping 3초 + 다운로드 2초를 재서 0~100점으로 바꾸고, **지금보다 10점 이상 나을 때만** 갈아타요.

![점수 계산](assets/slides/s14.png)

### 예비 연결 (외장 USB 어댑터)
외장 USB 어댑터를 다른 Wi-Fi 에 미리 붙여 두고, 진단이 문제를 확정하면 인터넷 경로를 그쪽으로 넘겨요. 갈아타는 동안에도 인터넷이 끊기지 않아요.

![예비 연결](assets/slides/s18.png)

### VPN 으로 열린 연결까지 지키기
Wi-Fi 를 갈아타면 IP 가 바뀌어서 이미 열린 연결(다운로드·화상 통화 등)은 끊겨요. VPN(Tailscale exit node) 터널을 쓰면 바깥에서 보는 주소가 그대로라 연결이 살아남는지 실험했어요 (12-02, 집 2.4G → 집 5G / 휴대폰 핫스팟).

| VPN | 실행 | 연결 살아남음 | 데이터 멈춤 (중앙값) |
| --- | :---: | :---: | :---: |
| 끔 | 9 | **0/9** | - |
| Tailscale | 8 | **8/8** | 0.2초 |
| Cloudflare WARP | 4 | 0/4 | - |

## 📊 Results

### 1. 기존 도구와 비교
![기존 도구의 한계](assets/slides/s03.png)

같은 상황을 직접 만들고 우리 프로그램과 일반 사용자가 쓸 수 있는 기존 도구 6가지를 차례로 돌렸어요 (본가, 75회, 채점 규칙은 결과를 보기 전에 정함).

| 원인 (시행 수) | VoltNet | Windows 진단 | Speedtest | pathping | Wireshark | Acrylic | NetSpot |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 정상 (15) | **15/15** | 15/15 | 15/15 | 15/15 | - | - | - |
| DNS 문제 (15) | **15/15** | 15/15 | 15/15 | 15/15 | - | - | - |
| 공유기 연결 끊김 (15) | **15/15** | 15/15 | 0/15 | 0/15 | - | - | - |
| 내 트래픽 포화 (15) | **12/15** | 0/15 | 0/15 | 0/15 | - | - | - |
| 신호 약함 (10) | **10/10** | 0/10 | 0/10 | 0/10 | 0/10 | 3/3 | 3/3 |
| Wi-Fi 혼잡·간섭 (5) | **5/5** | 0/5 | 0/5 | 0/5 | 0/5 | 0/2 | 0/2 |
| **합계** | **72/75 (96%)** | 45/75 (60%) | 30/75 (40%) | 30/75 (40%) | | | |

- **평소보다 느려진 상황(내 트래픽, 신호 약함, 혼잡)은 기존 도구 중 아무도 원인을 말하지 못했어요.** Windows 진단은 30번 모두 "문제 없음", Speedtest 는 숫자만 보여 주고 평소를 모르니 느린지도 판단하지 않아요.
- 혼잡한 동안(공유기 응답 1 → 30 ms)에도 Acrylic 은 채널 품질을 '좋음'으로 표시했어요.
- 공유기 WAN 속도를 10 Mbps 로 낮춘 자취방에서 **회선(통신사) 문제**도 따로 실험했어요. 유선 기기로 회선을 채운 경우 VoltNet 은 5/5, 같은 Wi-Fi 의 다른 기기로 채운 경우 12/12 를 맞혔고, 기존 도구는 모두 0 이었어요.

> 이 비교 실험은 kNN 으로 바꾸기 전, **규칙 판정 버전**(config-v4 · v5)으로 돌렸어요. 그래서 kNN 정확도가 아니라 *기존 도구가 원인 구간을 말하지 못한다*는 근거로 써요.

### 2. 기준점 비교의 효과 · 알고리즘 비교

| 기준점 비교의 효과 | 알고리즘 비교 |
| :---: | :---: |
| ![기준점 비교의 효과](assets/slides/s10.png) | ![알고리즘 비교](assets/slides/s11.png) |

- 3개 장소에서 6가지 상황을 직접 만들어 모은 사례 1,500개로 평가
- 시험 데이터 평균 재현율 **75.3% → 84.0%** (측정값 그대로 → 기준점 대비)
- 평소 응답이 장소마다 달라 구분이 어려운 **Wi-Fi 혼잡은 24% → 60%** 로 가장 크게 좋아짐

### 3. 오류 분석
![오류 분석](assets/slides/s12.png)

가장 많이 헷갈린 것은 **혼잡 → 회선**이에요. 같은 Wi-Fi 의 다른 기기가 회선을 채우면 무선 구간도 같이 느려져서 두 원인이 섞여 보여요. 자취방 실측에서 회선을 채웠을 때 늘어난 지연은 Wi-Fi 구간 +1 ms, 공유기 바깥 +205 ms 였지만, 공유기 응답도 가끔 튀어서 혼잡처럼 보였어요.

### 4. 기준점은 '같은 시간대'로
아무도 네트워크를 쓰지 않는 밤 7시간 동안 진단을 켜 두고 정상인데 문제라고 한 비율(오경보)을 셌어요.

| 기준점 | 오경보 |
| --- | :---: |
| 저녁에 잰 10분 | 21.2% |
| 같은 밤 10분 | 0.7 ~ 5.2% |
| 같은 밤 30분 | 0.7 ~ 1.4% |

길이보다 **시간대가 맞는지가 더 중요**했어요. 그래서 진단할 때 시간대가 가까운 기준점을 자동으로 골라요.

### 5. 갈아타기 방식 비교
![갈아타기 방식 비교](assets/slides/s16.png)

장애 세기가 매번 달라지지 않게, **장애 한 번 안에서 모든 후보를 길게 재고** 방식마다 "그때 무엇을 골랐을지"를 같은 기록으로 채점했어요.
신호만 보는 방식(A3 · iOS)은 회선·혼잡에서 그대로 있는 것과 점수가 같았고, 우리 방식은 정상·갈 곳 없음에서 불필요하게 옮기지 않으면서 상한(가장 좋은 곳)에 가까웠어요.

## Stacks
### Program
<img src="https://img.shields.io/badge/Python-3776AB?style=for-the-badge&logo=python&logoColor=white"> <img src="https://img.shields.io/badge/PySide6%20(Qt)-41CD52?style=for-the-badge&logo=qt&logoColor=white"> <img src="https://img.shields.io/badge/SQLite-003B57?style=for-the-badge&logo=sqlite&logoColor=white"> <img src="https://img.shields.io/badge/Windows-0078D4?style=for-the-badge&logo=windows&logoColor=white">
### Test
<img src="https://img.shields.io/badge/pytest-0A9EDC?style=for-the-badge&logo=pytest&logoColor=white">
### Network
<img src="https://img.shields.io/badge/Win32%20API%20(ctypes)-0078D4?style=for-the-badge&logo=windows&logoColor=white"> <img src="https://img.shields.io/badge/Tailscale-242424?style=for-the-badge&logo=tailscale&logoColor=white">
### Environment
<img src="https://img.shields.io/badge/Git-F05032?style=for-the-badge&logo=git&logoColor=white"> <img src="https://img.shields.io/badge/GitHub-181717?style=for-the-badge&logo=github&logoColor=white">
### Communication
<img src="https://img.shields.io/badge/Notion-000000?style=for-the-badge&logo=notion&logoColor=white"> <img src="https://img.shields.io/badge/KakaoTalk-FFCD00?style=for-the-badge&logo=kakaotalk&logoColor=black"> <img src="https://img.shields.io/badge/Zoom-0B5CFF?style=for-the-badge&logo=zoom&logoColor=white">

## 📑 Presentation
[발표자료 (PDF)](docs/VoltNet_presentation.pdf)

## 🔗 Links
- 설치·실행 방법, 콘솔 명령, 폴더 구성: [docs/USAGE.md](docs/USAGE.md)
- 실험 기능 (갈아타기·예비 연결·VPN): [docs/experimental.md](docs/experimental.md)
- 실험 보고서: [reports/](reports/)
