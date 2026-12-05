# VoltNet (기준 비교 네트워크 진단)

노트북 한 대로 장소별 **평소 네트워크 상태(기준점)** 를 10분 측정해 두고, 인터넷이 느리다고 느낄 때 **진단**을 켜면
최근 1분을 평소와 비교해 **어느 구간이 문제인지** 알려 주는 Windows 데스크톱 프로그램이에요.
네트워크를 잘 모르는 사람도 쓸 수 있게, 판정은 과거 사례와 비교하는 **kNN** 으로 하고 결과는 쉬운 말로 안내해요.

![진단 화면](screenshots/08_diagnosis_congestion.png)

## 무엇을 알려 주나요
판정은 5초마다 하고, 같은 판정이 3번 이어져야 확정해요. 최근 1분의 지표 16개를 기준점과 비교한 값으로 바꾼 뒤,
저장된 과거 사례 1,500개 중 가장 비슷한 사례 7개의 투표로 아래에서 하나를 골라요 (비슷할수록 표가 커요).
'공유기 연결 끊김'만 kNN 전에 먼저 확인해요 (Wi-Fi 연결이 끊겼거나 공유기 ping 이 80% 이상 실패할 때).

| 판정 | 뜻 |
|---|---|
| 공유기 연결 끊김 | Wi-Fi 가 끊겼거나 공유기가 거의 응답하지 않아요 |
| 신호 약함 | Wi-Fi 신호가 많이 약해져서 응답도 나빠졌어요 |
| 내 트래픽 포화 | 이 노트북의 다운로드·영상 등 사용량이 많아서 느려졌어요 |
| Wi-Fi 혼잡·간섭 | 신호는 괜찮은데 노트북↔공유기 구간이 막혀요 |
| 인터넷 회선 문제 | 공유기까지는 괜찮은데 그 바깥(회선)이 느리거나 끊겨요. 같은 Wi-Fi 의 다른 기기가 회선을 채운 경우도 여기에 들어가요 |
| DNS 문제 | 사이트 주소를 찾는 서버만 느리거나 실패해요 |
| 정상 | 평소 범위 안이에요 (사용량이 많거나 신호만 약하면 따로 알려 줘요) |

비교 대상이 '일반적인 값'이 아니라 **그 장소·그 시간대의 평소 값**이라서, 원래 느린 곳을 괜히 문제로 보거나
원래 빠른 곳에서 나빠진 것을 놓치는 일을 줄여요. 다운로드·업로드 속도 측정은 하지 않아요 (회선을 꽉 채우기 때문).

## 준비
- Windows 10/11 노트북, Wi-Fi 연결
- Python 3.10 이상

```powershell
pip install -r requirements.txt
```

`requirements.txt` 에는 psutil(배경 트래픽), PySide6·pyqtgraph(화면), pytest(테스트)가 들어 있어요.
콘솔만 쓸 거면 PySide6·pyqtgraph 는 없어도 돼요.

## 설치 파일로 쓰기 (Python 없이)
설치 파일 `VoltNet-Setup-<버전>.exe` 로 설치하면 Python 없이 시작 메뉴의 **VoltNet** 으로 화면을 띄울 수 있어요.
- 서명하지 않은 설치 파일이라 Windows 가 '알 수 없는 게시자' 경고를 보여 줘요.
- 기록은 `%LOCALAPPDATA%\netdiag\netdiag.db` 에 저장되고, 프로그램을 제거해도 남아요.
- 설치 파일을 만드는 방법과 설치 파일이 하는 일은 [`packaging/README.md`](../packaging/README.md) 에 있어요.

## 화면으로 쓰기
```powershell
python -m netdiag ui
```

1. **기준점 측정 (처음 한 번, 10분)**: 평소 쓰는 자리에서 이름(예: `집`, `도서관`, `카페 2층`)을 정하고 측정해요.
   측정하는 동안에는 큰 다운로드나 영상 시청을 잠시 멈춰 주세요. 측정 날짜와 시간대는 자동으로 기록돼요.
2. **진단**: 인터넷이 느리다고 느낄 때 [진단 시작]. 지금 연결된 Wi-Fi 에 맞는 기준점을 자동으로 고르고(바꿀 수도 있어요),
   1분 뒤부터 판정과 안내가 나와요. 기준점 없이도 진단할 수 있지만 정확도가 낮아요.
   안내대로 조치한 뒤에는 진단을 켜 둔 채로 기다리면 돼요. 나아지면 약 1분 뒤 판정이 저절로 '정상'으로 바뀌어요.
3. **기준점 관리**: 시작 화면의 저장된 기준점 표에서 ★ 즐겨찾기, × 목록에서 지우기(기록은 남아요).
   같은 이름으로 다시 측정하면 새 측정으로 바뀌어요.

장소가 같아도 시간대마다 평소 상태가 다를 수 있어서(예: 저녁에 더 느린 곳), 자주 쓰는 시간대마다 기준점을 따로 두면 좋아요.

Wi-Fi 이름·신호가 비어 있으면: 설정 > 개인 정보 및 보안 > 위치 에서 위치 서비스와 '데스크톱 앱이 위치에 접근하도록 허용'을 켜 주세요.

## 콘솔로 쓰기
```powershell
python -m netdiag baseline --name "도서관 저녁"   # 기준점 측정 10분 (이름은 자유롭게)
python -m netdiag diagnose                         # 진단 (기준점 자동 선택, --baseline "이름" 으로 지정)
python -m netdiag list                             # 저장된 기준점과 최근 세션
python -m netdiag backup --to E:/netdiag_backup    # 기록(DB) 사본 만들기, 측정 중이어도 돼요
```
기록은 `data/netdiag.db`(SQLite)에 저장돼요. 다른 파일을 쓰려면 `--db 경로` 를 명령 앞에 붙여요.

## 실험과 보고서
지금 판정 버전은 **config-v6 (kNN)** 이에요. 판정에 쓰는 사례는 `config/knn_model.json` 에 있고,
화면에서 지표를 '나쁨'으로 표시하는 기준값은 `config/thresholds.json` 에 있어요.

```powershell
python -m netdiag experiment --plan plans/own_download.json --baseline "집"   # 계획대로 단계 안내 + 정답 기록
python -m netdiag evaluate --session 3 --settle      # 실시간 판정 정확도
python -m netdiag replay --session 3 --compare       # 저장된 측정값으로 다시 판정 (개인 기준 vs 고정 기준)
python -m netdiag report                             # reports/ 에 차수별 정확도 표 (md + csv)
```
실험 계획은 `plans/*.json` (`home_basic`, `home_congestion`, `hotspot`, `own_download`)에 있어요.
지금까지 한 실험의 보고서와 원자료는 [experiments.md](experiments.md) 에 모아 두었어요.

## Windows 없이 확인하기 (시뮬레이션)
```powershell
python -m netdiag demo              # 가상 데이터로 전체 흐름 + 개인 기준 vs 고정 기준 비교 (몇 초)
python -m netdiag ui --sim          # 가짜 측정값으로 화면 (진단 화면 '구간 상태' 아래 '시뮬레이션'에서 상황 바꾸기)
python -m pytest -m "not slow"      # 빠른 테스트 (python -m pytest 는 약 1분짜리 통합 테스트 포함)
```
`ui --sim` 도 기록은 실제 `data/netdiag.db` 에 남아요. 연습할 때는 `python -m netdiag --db scratch/practice.db ui --sim` 처럼
다른 파일을 지정하세요.

## 구성
```
netdiag/
  probes/     측정 (Windows API: ICMP ping, WLAN, IP Helper / 시뮬레이션)
  pipeline/   1분 윈도우를 5초마다 밀며 묶기 (실시간·기준점·재생이 모두 같은 코드)
  analysis/   지표 계산과 판정 (kNN, 순수 함수)
  baseline/   기준점 통계
  explain/    판정별 안내 문구
  storage/    SQLite 저장
  engine.py   측정·판정·저장을 묶는 창구 (화면과 콘솔이 이것만 써요)
  ui/         데스크톱 화면 (PySide6 + pyqtgraph)
  tools/      재생, 실험, 보고서, 민감도 분석, 백업, kNN 모델 만들기
  experimental/  Wi-Fi 탐색·갈아타기, 예비 연결, VPN 감시 (설명은 docs/experimental.md)
config/knn_model.json    kNN 판정에 쓰는 과거 사례
config/thresholds.json   지표 기준값과 판정 설정
plans/                   실험 계획
reports/                 보고서용 표
docs/screenshots/        화면 캡처
```

안내 문구는 정해진 문장만 써요. LLM 설명 기능은 코드에 남아 있지만 기본으로 꺼져 있어요
(환경변수 `NETDIAG_USE_LLM=1` 과 API 키가 모두 있을 때만 켜져요).

설계 결정, 실험 기록, 개발 규칙은 [`dev-notes.md`](dev-notes.md) 에 있어요.
