# 기준 비교 네트워크 진단 (컴퓨터공학부 캡스톤디자인)

## 한 줄 요약
노트북 한 대로 장소별 **평소 네트워크 상태(기준)**를 10분 측정해 저장해 두고, 사용자가 불편할 때 **진단**을 켜면 최근 60초를 기준과 비교해 **어느 구간이 문제인지 규칙으로 판정**하고, 판정을 **정해진 쉬운 문구로 설명**한다 (LLM 은 쓰지 않음, 설계 결정 1).

- 대상: 네트워크 지식이 없는 일반 사용자, **Windows 노트북**, Wi-Fi
- 언어: Python 3.10+, 표준 라이브러리 위주 (psutil 선택), DB는 SQLite
- 마감: 약 3주. **범위를 늘리지 말 것.** 완성도와 실험 결과가 우선.

## 확정된 설계 결정 (임의로 바꾸지 말 것. 바꾸려면 먼저 사용자에게 물어보기)
1. **판정은 규칙 기반, LLM은 설명만.** LLM 출력으로 판정을 바꾸지 않는다. LLM이 실패하면 `explain/fallback.py` 기본 문구.
   - **LLM API 는 쓰지 않는다** (2026-11-18, 사용자 결정). 사용자에게 보이는 설명은 전부 `explain/fallback.py` 기본 문구.
     코드(`explain/llm.py`)는 지우지 않고 '구현했지만 쓰지 않는 선택 기능'으로 남긴다. **코드에서 기본 꺼짐** (2026-11-20):
     API 키가 있어도 환경변수 `NETDIAG_USE_LLM=1` 을 따로 켜야만 부른다 (`llm.ENABLE_ENV`). 계기: 개발 PC 의 Windows 사용자
     환경변수에 `ANTHROPIC_API_KEY` 가 있어서 11/18 결정 뒤에도 LLM 설명이 28번 나가고 있었음 (판정엔 영향 없음, 설명만 길고 매번 다름).
     `thresholds.json` 의 `llm.provider` 는 동결 파일이라 그대로 둔다. 설명 문구를 다듬으려면 `fallback.py` 를 고친다 (동결 규칙상 허용).
     보고서: 판정 = 규칙, 설명 = 정해진 문구, LLM 은 선택 기능·한계로 (11/15~11/20 실사용 세션 일부는 LLM 설명이었음)
2. **기준 측정 10분, 기준 이름은 사용자가 자유롭게** (예: `도서관 저녁`, `집`). 앞뒤 공백만 정리. (2026-11-15 변경, 사용자 결정)
   - ~~입력칸에 추천 이름을 미리 채움~~ → **미리 채우지 않음** (2026-11-20, 사용자 결정): 추천('같은 Wi-Fi 기준의 장소 + 지금 시간대')이
     '집1115 새벽'처럼 엇나가거나 이미 있는 이름('집 새벽')을 내놓아 실수로 교체할 위험. 측정 시각은 따로 기록되니 '집'처럼
     장소만 써도 됨. 빈칸 + 예시('예: 집, 도서관, 카페 2층'), 이름을 쓰기 전에는 측정 버튼 비활성화, 같은 이름이면 안내 한 줄.
     (`Engine.suggest_baseline_name`·`config.suggest_name` 삭제)
   - 시간대(새벽/오전/오후/저녁)·요일(평일/주말)은 고르는 칸 없이 **측정 시각으로 자동 기록만** (`baselines.time_slot/day_type`).
     목록에는 `11/15 오후 측정`. 예전 이름(`집-오후-주말` 등)은 그대로. CLI `baseline --name`, `--place` 는 예전 방식(호환용).
   - 진단 때 자동 선택: **같은 Wi-Fi 기준만** 후보 → 기록된 측정 시간대가 지금과 같은 것(없으면 가까운 것) → 그래도 여럿이면
     최근 측정 (`Engine.match_baseline`). 시작 화면·진단 화면 드롭다운으로 바꿀 수 있음.
   - **실험에 쓰인 기준**(정답 라벨이 있거나 experiment 메모가 있는 진단 세션이 비교한 기준)은 같은 이름 재측정으로 교체하지 않는다
     (교체하면 이전 측정이 지워져 실험을 재현할 수 없음). 다른 이름으로 측정. `Storage.experiment_sessions`.
   - 2차 실험은 `experiment --phase 2 --baseline <이름>` 으로 기준을 직접 지정해야 한다 (자동 선택 안 함, 조건이 흔들리지 않게).
3. **같은 이름으로 다시 측정하면 교체**: 새 측정이 안정성 검사를 통과한 뒤에만 이전 기준 세션을 **삭제**한다. 기준 합치기(누적)는 하지 않는다. 실패·중단이면 기존 기준 유지.
4. **진단 데이터는 절대 기준에 섞지 않는다.**
5. **슬라이딩 윈도우 60초, 5초마다 판정**, 같은 판정이 **3번 연속**(히스테리시스)이어야 확정. 첫 60초는 '판정 중'.
6. **기준도 같은 60초 윈도우를 밀며 계산**한 지표들의 분포(중앙값, p10, p90, max)로 저장 → 진단 윈도우와 같은 조건으로 비교.
7. 판정 기준: 상대 기준(배수) **AND** 최소 절대 차이. 값은 `config/thresholds.json`. 세션마다 `sessions.config_json`에 복사해 재현 가능.
   (config-v2, 2026-11-17: 외부 손실률 '나쁨' 최소 차이 3 → 4%p. 1분에 ping 3개 이상 끊겨야 나쁨. 아래 동결 규칙)
8. **ping 결과는 1초 칸에 맞추지 않고 응답 하나하나 저장**. 손실률 분모 = 실제로 보낸 개수.
9. **ping 이 막힌 네트워크**(학교·공용 Wi-Fi)는 기준 측정 때 감지해서 해당 지표를 '모름'으로 처리. 외부 ping 이 막히면 TCP 연결 시간으로 대신 판정.
10. 배경 트래픽은 **기본 경로 인터페이스 하나만** (VPN·가상 어댑터 제외).
11. **Engine 이 백엔드의 유일한 창구.** 화면은 `Engine.events` 큐를 꺼내 그리기만 한다. 측정 스레드에서 UI 를 건드리지 않는다.
    **읽기 전용 조회 메서드는 Engine 에 둔다** (`request_network_info`(백그라운드 조회 → `network_info` 이벤트, 측정 중이면 세션 정보),
    `baseline_overview`, `match_baseline`, `session_info`, `recent_diagnosis`). 화면이 Storage·프로브를 직접 읽지 않는다.
    느린 명령(`start_baseline`/`start_diagnosis`)은 화면 쪽(`ui/controller.py`)에서 백그라운드로 부른다.
12. 다운로드/업로드 속도 측정은 하지 않는다 (회선을 꽉 채워서 계속 켜 둘 수 없음).
13. 화면은 백엔드가 콘솔에서 다 돌아간 뒤에 붙인다. 데스크톱 앱(PyQt/PySide + pyqtgraph). 웹 서버 구조로 바꾸지 않는다.
14. **외부 ping 대상(ext_target)은 기준과 진단이 같아야 한다.** 대상마다 RTT 가 달라서(이 집: 8.8.8.8 약 42ms, 1.1.1.1 약 10ms).
    `baselines.ext_target`·`sessions.ext_target` 에 저장(기본 '8.8.8.8'), 진단은 기준의 ext_target 으로 시작.
    외부 ping 이 처음 15개 연속 실패 + TCP 성공이면 세션당 한 번 다른 대상(1.1.1.1 ↔ 8.8.8.8)으로 교체.
    진단 중 교체되어 기준과 달라지면 이후 `ext_rtt_p90`·`ext_loss_pct` 는 '모름', TCP 연결 시간으로 대신 판정(결정 9와 같은 방식).
    재생(replay)도 세션과 기준의 ext_target 이 다르면 같은 처리.
15. **판정용 신호 세기(rssi_med)는 신호 % 환산값**(signal_pct/2 - 100)으로 계산한다. RSSI 값은 저장만 하고 판정에 안 쓴다.
    (config-v3 부터 신호 % = WLAN API `wlanSignalQuality`, RSSI = `wlan_intf_opcode_rssi`. 둘 다 netsh 가 보여 주던 값과 같다)
    이 PC 드라이버는 Rssi 를 가끔만 갱신해서 멀어져도 -39 에 멈춰 있었고(WLAN API 로 읽어도 같은 값), 신호 % 는 95→50~60% 로 따라왔다.
    `thresholds.json` 의 `rssi_source`(기본 `signal_pct`, 예전 방식 `netsh_rssi`). 신호 % 가 없는 측정값(시뮬레이션)은 rssi_dbm.
    실시간·기준·재생·재현 확인 모두 `stats.window_stats(w, rssi_source(cfg))` 를 거친다. 소스를 바꾸면 `recompute-baselines`.

## 판정: 원인 8가지 (위에서부터 처음 맞는 것)
| 순서 | 판정 | 조건 요약 |
|---|---|---|
| 1 | 공유기 연결 끊김 | Wi-Fi 연결 안 됨, 또는 공유기 ping 손실 ≥ 80% |
| 2 | 신호 약함 | RSSI 매우 나쁨(단독으로도), 또는 RSSI 나쁨 + 공유기(또는 외부) 지표 나쁨 ※ |
| 3 | 내 트래픽 포화 | 배경 트래픽(1초 값 p90) ≥ 3Mbps + **성능 지표 하나라도 나쁨**(공유기 RTT·손실·지터, 외부 RTT·손실, DNS 응답·실패율, TCP. config-v4. v1~v3 는 공유기 또는 외부 RTT 만, `rules.own_traffic_symptoms`) |
| 4 | Wi-Fi 혼잡·간섭 | 신호 정상 + 공유기 RTT/손실/지터 중 하나 이상 나쁨 |
| 5 | 회선(통신사) 문제 | 공유기 정상 + 외부 RTT/손실 나쁨 (외부 손실 ≥ 80% 면 '인터넷 단절' detail). 공유기 바깥 구간이 막힘 — 같은 Wi-Fi 의 다른 기기가 회선을 채운 경우도 여기 (노트북에선 구분 불가) → 안내는 다른 기기 확인을 먼저 |
| 6 | DNS 문제 | 공유기·외부 정상 + DNS 응답 또는 실패율 나쁨 |
| 7 | 정상 | 나쁜 지표 없음. **맥락 지표(배경 트래픽, 신호 세기)는 빼고 본다** → 트래픽만 높으면 `detail.busy`, 신호만 '나쁨'이면 `detail.weak_signal` (+ 수신 링크 속도 `rx_rate`/`rx_rate_base`) |
| 8 | 복합·불확실 | 그 밖의 조합 (근거도 맥락 지표 제외, 맥락 플래그는 detail 에). 기본 문구에 나빠진 지표 이름·평소값·현재값을 넣음 |
확신도: 근거 지표 중 '매우 나쁨'이 있거나 3개 이상 → 높음, 2개 → 보통, 1개 → 낮음.

※ RSSI 는 상대 조건만 쓰면 아주 강한 기준(예: -34dBm)에서 -44dBm 같은 좋은 신호도 '나쁨'이 되므로 절대 조건을 함께 쓴다.
  - 나쁨: 평소(중앙값)보다 **10dB 이상 하락 AND 값이 -65dBm 이하** (`thresholds.json` rssi_med.bad.abs / limit)
  - 매우 나쁨: 평소와 상관없이 **-75dBm 이하** (rssi_med.very_bad.floor)
  - `limit` 은 다른 지표에도 쓸 수 있는 일반 조건이다 (`status._hit`: dir=down 이면 값 ≤ limit, up 이면 값 ≥ limit).
  - dBm 값은 신호 % 환산값이다 (설계 결정 15): -65dBm ≈ 70%, -75dBm ≈ 50%. 집 기준 95% ≈ -52.5.
  - 신호는 **원인 후보(맥락 지표)**: '나쁨'만 있고 RTT·손실이 정상이면 '정상' + `detail.weak_signal`. 이때 콘솔 진행 줄에 경고,
    히스테리시스 횟수(3번) 이어지면 설명 한 번("신호가 평소보다 약해요 (수신 링크 속도 평소 1201 → 지금 360Mbps). 지금은 응답 속도에
    영향이 없지만 큰 파일 전송은 느릴 수 있어요"). 1차 실험에서 이런 경우를 발견해서 규칙과 정답 정의를 보완했다.

## 실험·평가 원칙
- **재현 실패 단계는 정확도에서 뺀다.** 상황 재현에 실패한 단계(예: 멀어지기에서 신호가 -65dBm 아래로 안 내려감,
  업로드해도 공유기·외부 RTT 가 기준 p90 안)는 '재현 실패'로 표시하고 정확도 계산에서 뺀다.
- 이 판단은 **결과(판정)를 보기 전에, 측정값 기준으로만** 한다. (판정을 보고 빼면 정확도를 부풀리게 됨)
- 보고서에는 **재현 실패 단계 수를 따로** 적는다.
- **재현 조건은 판정 규칙과 독립적으로 정한다.** 재현 조건은 '만든 상황이 실제로 일어났는가'(측정값)만 본다.
  판정 규칙과 똑같이 맞추면 '규칙이 판정할 조건이 갖춰진 구간'만 평가돼서 정확도가 항상 100%가 되는 순환 평가가 된다.
- **정답은 '원인을 알아챘는가' 기준으로 허용 판정 목록을 둘 수 있다.** plan 단계의 `accept`(예: `["신호 약함", "정상+weak_signal"]`)
  → `ground_truth.accept_json`. `판정+플래그` 는 확정 판정이 그 판정이고 원판정 상세에 플래그가 있을 때 (`tools/replay.py` `matches`).
  멀어지기: '신호 약함' 또는 '정상 + 신호 약함 경고'면 정답, 그 밖(혼잡, 회선, 복합·불확실, 경고 없는 정상)은 오답.
  accept 가 없으면 expected 하나만 정답. 실시간 평가는 `window_results.detail_json`(원판정 상세)을 쓴다 (이 칸이 생기기 전 세션은 상세 없음 → replay 로 평가).
- 구현: `analysis/reproduction.py` (순수 함수). 단계가 끝날 때 그 단계 안의 **원래 측정값**으로 60초 윈도우 지표를 다시 계산해
  (판정과 같은 `window_stats`·`rssi_source`, 저장된 판정은 안 읽음) 중앙값으로 확인하고 `ground_truth.repro` 에 저장.
  기준선은 판정 기준값을 그대로 쓴다. 측정 방식을 고친 뒤 예전 실험은 `evaluate/replay --recheck` 로 다시 확인.
  - 재현 확인 종류는 plan 단계의 `repro` 로 정하고(→ `ground_truth.repro_check`), 없으면 기대 판정으로 정한다.
  - `weak_signal`(신호 약함 기본): 신호 중앙값 ≤ `rssi_med.bad.limit`(-65dBm)
  - `own_traffic`(내 트래픽 포화 기본): 트래픽 ≥ `bg_mbps.bad.value`(3Mbps) AND (공유기 RTT 또는 외부 RTT 가 기준 대비 '나쁨' 경계 이상.
    외부 ping 이 '모름'이면 TCP 연결 시간)
  - `own_download`(config-v4, `plans/own_download.json`): 노트북 트래픽 ≥ 3Mbps 만 (= 실험자가 정말 다운로드했는가).
    느려졌는지는 정답 목록 accept [내 트래픽 포화, 정상+busy] 가 나눔 (다른 곳 탓 = 오답). 성능 지표를 넣으면 v4 판정 규칙과
    같아져 순환 평가라 넣지 않음
  - `other_traffic`(다른 기기 트래픽 단계): 노트북 트래픽 < `bg_mbps.bad.value` (내 트래픽이 아닌지)만 확인
  - `none`(그 밖 기본): '확인 안 함'(정확도에 포함)
- 단계 시작 직후 75초(윈도우 + 히스테리시스)는 평가에서 뺀다 (`--settle`, 실험 모드는 기본).
- **2차 실험은 동결된 버전으로만 하고, 결과를 보고 다시 고치지 않는다.** 1차(조정용) 데이터로 규칙·기준값 조정이 끝나면
  `thresholds.json` 과 코드를 동결하고 `git tag config-v1` 을 단다. 2차 실험은 이 태그의 코드로만 돌리고, 2차 결과를 보고
  규칙·기준값·정답 정의를 바꾸지 않는다 (바꾸면 그 결과는 다시 조정용 데이터가 되고, 새 실험이 필요하다).
- 통제하지 않은 실제 사건(예: 정상 단계 중 휴대폰 회선 지연)이 생긴 구간도 라벨을 고치거나 빼지 않는다. 그대로 두고 기록에 남긴다.

## 동결 규칙 (config-v1 2026-11-14 → v2 11-17 → v3 11-19 (측정 Windows API) → **config-v4 2026-11-20 (내 트래픽 포화 조건)**, 지금은 v4)
- **고쳐도 되는 것**: `ui/`, 콘솔 출력, 안내 문구(`explain/fallback.py`, LLM 프롬프트), 판정과 무관한 버그,
  실험·보고 도구의 기록 기능(`experiment --phase`, `tools/report.py`. 판정·정답 계산 방식은 그대로)
- **고치면 안 되는 것**: `analysis/`, `config/thresholds.json`, `probes/` 측정 방식, `baseline/` 계산
  (+ 정답 평가 방식: `tools/replay.py` 의 accuracy·허용 판정 매칭, `analysis/reproduction.py`)
- 고쳐야 하면 새 버전으로 올리고(새 태그), 이전 버전으로 한 결과는 **그대로 보고**한다. 새 버전은 새 실험으로 평가한다.
- **config-v2** (2026-11-17, 사용자 결정): `ext_loss_pct.bad.abs` 3 → 4%p 하나만 바꿈. 판정 코드는 그대로.
  - 계기: 세션 30(라벨 없는 실사용, 집 다운로드 80Mbps)에서 응답 시간·TCP·DNS 는 정상인데 외부 ping 이 1분에 2개(3.4%)
    끊긴 것만으로 '회선 문제'(확신도 낮음). 손실 앞뒤 응답은 평소 그대로라 대기열이 넘친 게 아니었고, 트래픽 0일 때 더 많이 끊김.
  - 민감도 분석(v1 기준): +4%p 는 1차·2차 라벨 결과가 똑같고 세션 30 경고 41 → 17. +5%p 는 3/60 = 정확히 5.0% 라
    '3개 이상'이 경계에 걸려서(윈도우 ping 은 대부분 60개, 61개도 있음) 4%p 로 정함. 공유기 손실률은 3%p 그대로
    (공유기 ping 은 거의 안 끊겨서 끊기면 진짜 신호).
  - 정직하게 적을 것: 2차 뒤에, 2차 데이터로 한 민감도 분석과 라벨 없는 세션을 보고 고른 값이다. 그래서 v2 는 2차 데이터로
    평가하지 않고 **3차 실험(`experiment --phase 3`)으로만** 평가한다. 2차(v1) 결과 99% 는 그대로 주 결과로 보고한다.
  - 3차 최소: 집 `home_congestion` 1회 (다른 기기 다운로드의 외부 손실을 v2 도 잡는지). 가능하면 빠른 회선에서 노트북
    대용량 다운로드 단계(기대 '정상', 실험 전에 plan 에 정함)로 세션 30 상황이 조용해졌는지도.
- **config-v3** (2026-11-19, 팀 결정): 측정을 셸 명령 출력 파싱(ping -t, netsh, PowerShell)에서 **Windows API** 로 바꿈
  (`probes/winapi.py`). 판정 코드·`thresholds.json` 은 v2 그대로.
  - 계기: 개발 PC 로캘이 한국어로 바뀌자 netsh 가 UTF-8 로 출력해서 동결 코드(OEM 949 로 읽음)가 신호 %·연결 상태·링크 속도를
    못 읽었다. 대상 사용자(한국어 Windows 일반 사용자)에게 그대로 생길 문제. 명령 출력의 언어·인코딩에 기대는 구조 자체의 약점.
  - ping 은 ping.exe 가 내부에서 쓰는 `IcmpSendEcho` 를 같은 규칙으로 불러 측정 특성을 유지 (RTT 밀리초 정수, 0 → 0.5).
    Wi-Fi 신호 %·RSSI·링크 속도·채널은 netsh 가 보여 주던 값 그대로. → 같은 시간 나란히 비교 결과는 진행 상황 참고
  - 바뀐 점: Wi-Fi 를 '첫 번째 무선 인터페이스'가 아니라 **기본 경로 어댑터**에서 읽는다 (외장 어댑터를 꽂으면 netsh 는 다른 어댑터를 읽을 수 있었음).
    기본 경로 = `GetBestInterface(8.8.8.8)` (라우트 + 인터페이스 메트릭. v2 는 RouteMetric 만 봤음).
  - 평가: **4차 실험(`experiment --phase 4`)**. 3차(v2)는 그대로 둔다 (3차는 다른 노트북에서 했을 수 있음).
    측정 값이 같은 것을 비교로 확인했으므로 기존 기준(v2 이하로 잰 것)을 그대로 쓸 수 있다. 다만 4차 보고에는 기준을 v3 로
    다시 재서 쓰는 것을 권장 (조건을 깔끔하게).
- **config-v4** (2026-11-20, 사용자 결정): '내 트래픽 포화' 두 번째 조건을 'RTT 나쁨'에서 '성능 지표 하나라도 나쁨'으로
  (`thresholds.json` `rules.own_traffic_symptoms: any`, 칸이 없으면 예전 `rtt`). 트래픽만 많고 아무것도 안 느려지면 그대로 정상(busy).
  - 계기 (라벨 없는 실사용 2건): 세션 72(도서관, 다운로드 ~100Mbps + 4K 영상, 유튜브 버퍼링): ping 그대로, DNS 6→116ms·TCP
    40→145ms → 'DNS 문제' 20윈도우. 세션 77(집, 86Mbps): RTT 그대로, 외부 ping 손실 0→5~13%(다운로드 시작과 동시, 회선이 넘치는
    패킷을 버림) → '회선 문제' 64윈도우. 둘 다 내 다운로드를 다른 곳 탓으로 돌림. v4 재생: 모두 '내 트래픽 포화', 정상 윈도우는 그대로
  - 조건 2를 아예 없애는 안은 기각: 회선 용량을 안 재서(설계 결정 12) 트래픽 양만으로 '포화'를 알 수 없고, 저장 판정 중 3Mbps 이상
    949윈도우 중 아무것도 안 느려진 482개가 모두 오탐이 됨 (지금 규칙 308 → v4 467 → 없앰 949)
  - 라벨 있는 세션 12개 v4 재생: 바뀌는 곳은 세션 48(3차)의 단계 전환 직후 14윈도우뿐 (휴대폰 다운로드가 끝난 뒤 노트북 트래픽이
    6~9.5Mbps 로 튐, 회선 → 내 트래픽). 75초 제외 구간이라 정확도는 그대로. 한계: 다른 기기가 회선을 채우는 중에 노트북도 많이
    쓰면 내 탓으로 봄 (안내대로 다운로드를 멈추고 다시 확인하면 회선 문제로 다시 나옴)
  - report 재생: v1~v3 동결 세션 설정에는 이 칸이 없어서 `replay_config` 가 rtt 로 맞춤 → 2·3차 재생 숫자 그대로 (확인함)
  - 정직하게 적을 것: 라벨 없는 세션을 보고 고친 규칙. **4차 실험으로만 평가**. 4차 세션이 하나도 없을 때 바꿔서 4차 = v4,
    v3 는 측정값 나란히 비교로만 확인한 중간 버전 (따로 실험 안 함)
  - 4차 최소: 집 `own_download` 1회(세션 77 상황) + 집 `home_congestion` 1회(다른 기기는 여전히 '회선 문제'인지),
    가능하면 도서관 `own_download` 1회(세션 72 상황. 저녁이면 숨긴 '도서관 오후 6시' 기준 대신 새로 측정 권장)
- 차수 ↔ 태그: `tools/experiment.py` 의 `FREEZE_TAGS = {2: config-v1, 3: config-v2, 4: config-v4}`, `CURRENT_PHASE = 4`.
  세션 메모 'N차(태그) @ 커밋' → report 가 1차/2차/3차로 나눔. report 의 재생은 동결 실험 세션이면 그 세션이 실제로 쓴
  설정(`sessions.config_json`)으로 해서, v2 로 바꿔도 2차(v1) 재생 결과가 안 바뀐다 (바꾼 뒤 report 숫자 같음 확인).
  `reports/sensitivity.md` 는 v1 기준으로 만든 스냅샷(v2 의 근거)이라 다시 만들지 않았다.
- 확인: `git diff config-v4 -- netdiag/analysis config/thresholds.json netdiag/probes netdiag/baseline netdiag/tools/replay.py`
  가 비어 있어야 한다. `experiment --phase 4` 는 시작할 때 이걸 확인해서 다르면 경고하고 세션 메모에 남긴다.
  (`--phase 2`·`--phase 3` 은 config-v1·v2 와 비교하므로 지금 코드로는 경고가 뜬다(probes/ 가 바뀜). 새 실험은 --phase 4)
- **혼잡은 실측 근거 없이 동결했다.** 집에서는 다른 기기(휴대폰) 트래픽으로도 공유기 RTT 가 14→19ms 수준만 올라서
  'Wi-Fi 혼잡·간섭' 판정이 한 번도 나오지 않았다. 혼잡 규칙과 지터(trim10)의 실제 혼잡 민감도는 시뮬레이션·테스트로만 확인 (보고서 한계).

## 측정 항목
| 측정 | 간격 | 방법 (Windows) | 지표 |
|---|---|---|---|
| 공유기 ping | 응답마다(약 1초) | ICMP API `IcmpSendEcho` (ping.exe 와 같은 API·규칙: 32바이트, 시간 초과 1초, 결과 뒤 1초 쉼). v2 까지는 `ping -t` 출력 파싱 | p90, 손실률, 지터(연속 RTT 차이의 절댓값, **trim10** = 큰 쪽 10% 빼고 평균) |
| 외부 ping | 응답마다 | ICMP API (`8.8.8.8`) | p90, 손실률 |
| Wi-Fi | 5초 | WLAN API `WlanQueryInterface`, **기본 경로 어댑터**의 것 (v2 까지는 netsh 첫 번째 무선 인터페이스). 판정용 신호 = 신호 % 환산값(신호%/2-100, 설계 결정 15). RSSI 는 저장만 | 신호 중앙값(dBm), 연결 상태 |
| DNS | 5초 | 시스템 DNS 서버에 UDP 질의 직접 전송 (캐시 우회) | 중앙값, 실패율 |
| TCP | 5초 | google.com:443 연결 시간 (보조) | 중앙값 |
| 배경 트래픽 | 1초 | psutil pernic, 기본 인터페이스 | 윈도우 안 1초 값(수신+송신)의 **p90** Mbps. 기준 측정의 트래픽 제외 조건도 같은 지표 |

## 폴더 구조
```
netdiag/
  config.py            설정 로드, 시간대/요일/기준 이름
  models.py            PingResult, SlowSample, TrafficSample, NetworkInfo, WindowData
  engine.py            ★ Engine: 상태 기계(대기/기준 측정 중/진단 중), 스레드, 이벤트 큐
  cli.py               콘솔 화면 + 명령 (baseline, diagnose, list, replay, evaluate, experiment, report,
                       recompute-baselines, backup, demo, ui)
  proc_guard.py        Windows Job Object: 강제 종료돼도 이 프로그램이 만든 자식 프로세스가 같이 끝남 (v2 까지의 ping -t. v3 는 자식 없음)
  lineinfo.py          인터넷 회선 정보 (표시용, 판정 X): 공인 IP(Cloudflare trace) + 통신사(RDAP) → 'SK브로드밴드'
  netwatch.py          Wi-Fi 변경 알림 (표시용, 측정 X): WlanRegisterNotification → 화면이 Wi-Fi 정보를 다시 읽음
  probes/
    winapi.py          Windows API 직접 호출 (ctypes): ICMP echo(Pinger), WLAN 연결 정보(wifi_status), 기본 경로(IP Helper)
    parsers.py         ping 줄 / netsh 출력 파서 (v2 까지 측정에 씀. 지금은 비교 확인용)
    live.py            실제 측정 (Windows). PingStream, 느린 프로브, 트래픽 (v3: winapi 사용)
    sim.py             시뮬레이션 측정 (상황 프로필, generate() 는 순수 생성기)
  pipeline/window.py   WindowBuilder, iter_windows  ← 실시간/기준/재생이 모두 이걸 거침
  analysis/            ★ 순수 함수만 (네트워크·DB·파일·시계 접근 금지)
    stats.py           window_stats, summarize_windows, METRICS
    status.py          지표별 정상/나쁨/매우 나쁨/모름
    rules.py           원인 8가지 판정, METRIC_KO
    hysteresis.py
    analyzer.py        Analyzer.step(window, now) -> WindowResult, ping 차단 감지
    reproduction.py    실험 단계의 상황 재현 여부 (측정값만, 판정 안 봄)
  baseline/service.py  compute_baseline (윈도우 분포, 트래픽 큰 윈도우 제외, 안정성 검사)
  explain/
    llm.py             build_payload(개인정보 없음), Explainer (Anthropic API, urllib)
    fallback.py        판정별 기본 문구
  storage/
    schema.sql         9개 테이블
    db.py              Storage (WAL, 연결 하나 + lock)
  tools/replay.py      재생 실험, 정확도 표 (개인 기준 vs 고정 기준)
  tools/recompute.py   recompute-baselines: 저장된 기준 측정값으로 기준 통계만 다시 계산 (측정 방식을 고친 뒤)
  tools/experiment.py  실험 모드: plan 파일대로 단계 안내 + 정답 라벨 자동 기록, 단계 시작 후 제외(settle) 정확도,
                       --phase 2 동결 확인(freeze_status)
  ui/                  데스크톱 화면 (python -m netdiag ui). analysis/ 는 읽기만
    theme.py / text.py 색(어두운 테마)·글꼴 / 화면 문구 (개발 용어 없음: '최근 1분', '보통 6ms 이하', '10분 측정 · 11/14 15:20')
    viewmodel.py       ★ Qt 없는 표시 로직 (테스트): 구간 4칸, 배너, 카드, 조치 전후 비교, 그래프 버퍼
    controller.py      Engine.events 를 0.2초마다 비워 Qt 신호로, 느린 명령은 백그라운드, 알림(toast)
    main_window.py     화면 전환, 확인 대화상자, 측정 중 닫기(확인 → stop → stopped 기다린 뒤 닫기).
                       알림 영역 아이콘이 있으면 측정 중 X 는 창만 숨김(측정 계속), 끝내기는 아이콘 메뉴 '완전히 종료'
    tray.py            알림 영역(날짜 옆 ^) 아이콘 (2026-11-22): 더블클릭=창 열기, 메뉴(창 열기/측정 멈추기/완전히 종료),
                       마우스 올리면 '진단 중 · 정상', 창이 숨은 동안 판정 변화·기준 측정 끝을 Windows 알림. 판정엔 관여 안 함.
                       --capture 실행과 알림 영역이 없는 환경에서는 만들지 않음 (예전처럼 닫기 = 측정 끝)
    screens/           first_run(①) home(②) baseline_run(기준 측정 중) diagnosis(③) diagnosis_idle(진단 탭 대기)
    widgets/           카드·배지·아이콘, 왼쪽 바(nav_rail), 측정 지표 영역(metrics_panel), 판정 배너, 구간 4칸, 그래프(pyqtgraph), 숫자 카드(+작은 그래프), 설명, 판정 기록
    capture.py         --capture: 정해진 흐름을 자동으로 돌리며 화면 저장 (docs/screenshots)
    winframe.py        Windows 11 제목 표시줄 색·각진 모서리 (DWM, 안 되면 그대로)
  tools/report.py      보고서용 표: 1차/2차 나눠서 실시간·재생(개인/고정) 정확도, 시나리오별, 정상 오탐률, 혼동 행렬 → md + csv
                       (맨 위: 개인 vs 고정 결과가 갈린 곳. 2차인데 기준과 다른 Wi-Fi 세션은 제외, Wi-Fi 바뀜·시계 점프 표시)
  tools/sensitivity.py sensitivity: 기준값을 하나씩 바꾼 설정 사본으로 재생 → 정확도·정상 오탐 변화 (동결 설정은 그대로,
                       평가 구간·재현 여부는 v1 그대로) → reports/sensitivity.md·csv
  tools/backup.py      backup --to <폴더>: SQLite 백업 API 로 날짜 붙은 DB 사본 (WAL 내용 포함, 무결성 검사)
  experimental/        (실험 브랜치, CLI 전용·화면 X) 주변 Wi-Fi 짧게 재서 갈아타기. 동결 대상은 읽기만
    wlanapi.py         wlanapi.dll ctypes (WlanScan, BSS 목록+IE, 사용 가능 네트워크·프로필). --interface 로 외장 어댑터
    ies.py / scan.py   비콘 IE 파서(BSS Load·규격·폭·스트림) / 연결 전 점수·후보 (프로필 있음 + 신호 ≥ min_rssi)
    probe.py           연결 후 측정 요약·점수(postscore), 갈아탈지(choose_switch: 점수 최고로, 실험용 min_gain),
                       열린 Wi-Fi 임시 프로필 XML, netsh 여러 인터페이스 나누기 (순수 함수)
    portal.py          캡티브 포털 페이지 해석: 자동 제출해도 되는 동의 form 고르기 / meta·JS 리다이렉트 (순수 함수)
    elevate.py         외장 측정 어댑터 메트릭 보호 (UAC 1번, 끝나면/부모가 죽으면 자동 복구).
                       도는 동안 set_metric 으로 다시 바꿀 수 있음 (끊김 없이 갈아타기, bridge_metric)
    probe_live.py      후보에 연결 → 그 인터페이스 IP 에 묶어서(source bind) 3초 ping(ICMP API 50ms)·DNS·TCP
                       + 2초 다운로드(사용 중 지연) → 원래 네트워크로. 외장 어댑터가 기본 경로면 내장을 끊어도 인터넷 유지
    설정: config/wifi_switch.json (thresholds.json 과 무관)
tests/                 pytest (slow 마커 = 실제 시간 통합 테스트 약 1분)
config/thresholds.json 판정 기준값, 일반 기준값, LLM 설정
plans/*.json           실험 계획 (steps: scenario, expected, sec, instruction, accept, repro). home_basic, hotspot, home_congestion
```

## DB (storage/schema.sql)
baselines(ext_target, hidden=목록에서 지움) · sessions(kind=baseline|diagnosis, config_json, gw_ping_ok, ext_ping_ok, ext_target, note) · ping_results(응답 하나하나) · slow_samples(5초) · traffic_samples(1초) · baseline_stats · window_results(5초 판정, 비교표 JSON) · events(type=verdict_change|user_mark|network_change|clock_jump + LLM 요청/응답, llm_error=실패 이유) · ground_truth(실험 정답 라벨, accept_json=허용 판정 목록, repro=상황 재현 여부·repro_note=근거). window_results.detail_json=원판정 상세.
시간은 DB 에서 epoch 밀리초 정수, 파이썬에서는 초(float). 변환은 `storage/db.py` 의 `ms()`, `sec()` 에서만.

## 실행
```bash
pip install psutil pytest          # psutil 은 선택 (배경 트래픽)
python -m netdiag demo             # Windows 없이 전체 흐름 + 개인 기준 vs 고정 기준 비교 (몇 초)
python -m pytest -m "not slow"     # 빠른 테스트
python -m pytest                   # 통합 테스트 포함 (약 1분)

# Windows 실제 측정
python -m netdiag baseline --name "도서관 저녁"          # 이름은 자유롭게 (--place 도서관 은 예전 방식 이름)
python -m netdiag diagnose
python -m netdiag list
python -m netdiag replay --session 3 --compare
python -m netdiag evaluate --session 3 --settle          # --settle: 정답 구간 시작 후 75초(윈도우+히스테리시스) 제외
python -m netdiag experiment --plan plans/home_basic.json # 단계별 안내, Enter 로 단계 시작, 라벨 자동, 끝나면 정확도
python -m netdiag recompute-baselines                     # rssi_source 등 측정 계산을 바꾼 뒤 기준 통계 다시 계산
python -m netdiag replay --session 6 --compare --settle --recheck   # --recheck: 재현 여부를 지금 설정으로 다시 확인
python -m netdiag experiment --plan plans/own_download.json --phase 4 --baseline "집1115"  # 4차(config-v4): 기준 지정 필수,
                                                          # config-v4 동결 확인 + 같은 Wi-Fi 기준 확인, 메모 "4차(config-v4) @ 커밋"
                                                          # (집 혼잡도 --plan plans/home_congestion.json --phase 4)
                                                          # (2차 = --phase 2 = config-v1, 3차 = --phase 3 = config-v2)
python -m netdiag sensitivity --watch 30                  # 기준값 민감도 분석 (reports/sensitivity.md). 기준값을 고르는 용도 아님
python -m netdiag report                                  # reports/ 에 report.md, steps.csv, summary.csv, confusion.csv (1차/2차 나눔)

# 화면 (PySide6 + pyqtgraph)
python -m netdiag ui                       # 실제 측정
python -m netdiag ui --sim                 # 시뮬레이션 (진단 화면 위쪽에서 상황 바꾸기)
python -m netdiag --config config/demo_fast.json ui --sim --baseline-sec 60 --capture docs/screenshots  # 흐름 확인 + 캡처 (임시 DB)
                                          # demo_fast.json 은 thresholds.json 을 "_base" 로 이어받고 시간 값만 줄임 (실험용 아님)
python -m netdiag backup --to E:/netdiag_backup   # DB 사본 (측정 중이어도 됨). USB·클라우드 폴더로 자주
python -m netdiag wifi-scan -v [--save]            # (실험) 주변 Wi-Fi 연결 전 평가·후보 순위
python -m netdiag wifi-probe [--iface Wi-Fi] [-v]  # (실험) 후보에 차례로 연결해 짧게 재고 원래대로 (갈아타지 않음)
python -m netdiag wifi-switch [--dry-run] [-v]     # (실험) 같은 측정 후 측정 점수 최고로 갈아탐 (자동 연결 순서는 안 바꿈)
                                                   # 둘 다 같은 공유기·대역 SSID 는 하나만 잼 (scan.group_targets, --no-group 이면 전부)
                                                   # 열린 Wi-Fi(신호 기준 이상)는 잴지 물어봄 (--open/--no-open). 임시 프로필(manual)은 끝나면 지움
                                                   # 로그인 페이지(캡티브 포털)는 동의 버튼만 있는 HTML form 이면 자동 제출
                                                   # (portal.py, 이름·전화·비밀번호 칸이 있거나 JS 전용이면 안 누름. --no-auto-portal)
python -m netdiag wifi-probe --probe-iface "Wi-Fi 2" -v   # (실험) 외장 어댑터로 재고 내장(--iface) 연결은 안 끊음.
                                                   # 내장 프로필을 외장에 복사(export → add user=current, manual, 끝나면 지움)
                                                   # 재는 동안 외장 메트릭을 500 으로 (elevate.MetricGuard: UAC 요청 →
                                                   # 숨은 PowerShell 도우미가 원래 값 저장·변경, 이 프로그램이 끝나면(강제 종료 포함) 원래대로.
                                                   # --no-metric-guard). wifi-switch --probe-iface 는 외장으로 재고 내장을 갈아탐
                                                   # 끊김 없이(기본): 외장을 1등에 붙임 → 외장 메트릭을 내장보다 낮게(기본 경로를 외장으로)
                                                   # → 내장 갈아탐(실패면 원래 네트워크로) → 외장 메트릭 500 → 외장 정리.
                                                   # 외장 준비 실패(권한·프로필·인터넷)면 보통 방식. --no-seamless 로 끔.
                                                   # 새 연결은 안 끊기고, 이미 열린 연결(TCP)은 IP 가 바뀌어 다시 연결됨
python -m netdiag wifi-bench [--rounds 3] [--gap 0]   # (실험) 짧은 측정 신뢰도: 네트워크마다 긴 측정(30+10초) 한 번에서 앞부분을
                                                   # 잘라 짧은 측정(3+2 ~ 20+10초)과 비교 (bench.py). 점수차·1등 일치·지표별 오차·
                                                   # 라운드 간 범위 → reports/experimental/bench-*.json. --analyze FILE 로 다시 분석
python -m netdiag wifi-setup --probe-iface "Wi-Fi 2"  # (실험) 관리자 작업 설치 (UAC 1번) → 이후 외장 측정에 UAC 없음 (taskhelper.py)
python -m netdiag wifi-setup --status                 #        설치 상태 (허용 어댑터, 도우미가 최신인지)
python -m netdiag wifi-setup --remove                 #        작업·도우미 파일 삭제 (UAC 1번). 앱 코드(도우미)를 고친 뒤엔 다시 설치
python -m netdiag wifi-dual --probe-iface "Wi-Fi 2" [--backup 프로필] [--minutes 10] [--dry-run] [--standby] [--db <메인 DB, 기본 자동>]
                                                   # (실험) 이중 연결: 평소엔 내장만 지켜보다가 메인 진단이 문제를 확정하면 그때
                                                   # 외장으로 나은 곳을 찾아 우선순위를 바꿔 새 연결을 예비로, 원래가 회복되면 되돌림 (dual.py).
                                                   # --standby: 예전 방식 (예비를 미리 붙여 두고 늘 잼, 전환이 빠름)

# 시뮬레이션 (어느 OS 든)
python -m netdiag baseline --name 테스트 --sim
python -m netdiag diagnose --sim   # 진단 중 'sim congestion' 입력하면 상황 변경 + 정답 라벨 자동
python -m netdiag experiment --plan plans/home_basic.json --sim --step-sec 60   # 실험 순서 연습
```
LLM: 쓰지 않음 (설계 결정 1, 2026-11-18). 코드에서 기본 꺼짐 (키가 있어도 `NETDIAG_USE_LLM=1` 일 때만, 2026-11-20). 키를 코드나 깃에 넣지 말 것.

## 코딩 규칙
- 사용자에게 보이는 문자열은 한국어. **문체 (2026-11-22, 사용자 결정, 화면·안내 문구·Engine 메시지·콘솔·실험 계획 모두)**:
  상태·측정 결과·진단 결과 설명은 '~합니다/~입니다', 사용자에게 할 일을 요청·안내할 때는 **'~하세요'** (11-21 의 '~하십시오' 를 대신함),
  버튼·메뉴는 명사형 또는 짧은 동작('측정 시작', '진단 중지'), 상태 줄은 명사형('모든 구간 평소 범위 내'), 확인 대화상자는 '~하시겠습니까?'.
  대화체('~해요', '~해 주세요', '~있어요')와 과하게 친절한 문장은 쓰지 않음. 동결 모듈(baseline/, probes/, analysis/reproduction.py)의
  '~해요' 문구는 직접 못 고쳐서 `netdiag/messages.py` `polish()` 가 화면·콘솔로 보내기 전에 바꿈 (DB 기록은 원래 문구 그대로)
- `analysis/` 는 순수 함수만. 새 판정 로직은 여기에 넣고 `tests/test_analysis.py` 에 케이스 추가.
- 실시간 진단, 기준 계산, 재생 실험은 같은 `WindowBuilder` + `window_stats` + `Analyzer` 를 써야 한다. 한쪽만 고치지 말 것.
- 새 지표를 추가할 때 함께 고칠 곳: `stats.METRICS`, `window_stats`, `thresholds.json`, `rules.py`(+`METRIC_KO`, `METRIC_UNIT`, 맥락 지표면 `CONTEXT_METRICS`/`CONTEXT_FLAGS`). 설명에만 쓰면 `stats.INFO_METRICS`, `sim.PROFILES`, 테스트.
- 판정 기준 숫자를 코드에 하드코딩하지 말고 `thresholds.json` 에.
- 프로브는 실패해도 예외로 죽지 않고 None/실패 값을 낸다.
- 스레드끼리는 큐로만 주고받는다 (측정 → Engine, Engine → 화면은 `Engine.events`).
- DB 는 `Storage` 하나(연결 하나 + lock)로만 쓴다. 잠금이 쓰기를 한 번에 하나씩으로 만든다. 측정값·판정은 Engine 스레드가
  쓰고, 세션 만들기·정답 라벨·LLM 응답·비정상 종료 정리는 명령을 부른 스레드나 설명 스레드에서도 `Storage` 를 거쳐 쓴다.
  `Storage` 밖에서 sqlite 에 직접 쓰지 않는다 (backup·확인 스크립트는 읽기 전용으로 연다).
- 변경 후 `python -m pytest -m "not slow"` 와 `python -m netdiag demo` 가 통과해야 한다.

## 진행 상황
- **실험 브랜치(wifi-switch) 아이디어 메모** (2026-11-19)
  - **일정 (사용자 결정, 2026-11-19)**: 11/22(일)까지는 본 기능(진단기) 문제 해결과 직접 측정·데이터 모으기에 집중.
    실험 브랜치 확장은 11/23 주에 여유가 있으면
  - **실기 검증 방법**: 외장을 꽂아 그쪽으로 인터넷을 유지한 채 내장을 갈아탄다 (외장을 뽑으면 개발 도구 연결이 끊김).
    출시 목표는 내장만. 내장만 썼을 때의 끊김은 내장 IP 에 묶은(source bind) 연결 확인으로 따로 잰다
  - 하고 싶음
    - [x] **끊김 없이 갈아타기** (2026-11-19 만듦, `cli._seamless_switch`, `tests/test_experimental_seamless.py`).
      **집 실기 성공** (2.4G → SK_WiFiGIGABE84, 0.2초 간격 새 연결 1188번 중 실패 0). 실기에서 버그 2개 수정
      (관리자 도우미가 만든 결과 파일을 일반 권한으로 못 읽음 → 파일 이름으로 받음, 시간 제한이 UAC 대기까지 셈).
      **같은 공유기 안 갈아타기의 내장만 끊김: 0.8초** (로그의 '완료 6.4초'는 netsh·PowerShell 확인 대기 포함).
      외장이 어디든 연결돼 있으면 Windows 가 알아서 넘겨서 우선순위를 안 바꿔도 끊김 0 → 우선순위 넘기기의 효과는
      아직 못 보임 (필요한 경우: 내장이 IP 는 받았는데 인터넷이 아직 안 될 때, 외장이 인터넷 안 되는 곳일 때).
      우선순위의 진짜 역할은 **측정 중 사용자 트래픽이 옮겨 다니는 외장으로 새지 않게** 하는 것 (지금 외장 IPv4 가
      500 고정이라 UAC 없이도 괜찮았던 것, 새 PC 에서는 아님). 다른 공유기·회선으로 갈아탈 때 끊김은 아직 안 잼
    - [x] **외장 어댑터 오류 처리** (2026-11-21, `tests/test_experimental_adapter.py`). 코드·테스트만, **뽑기 실기는 아직**
      - 못 되돌린 설정 기록 `experimental/pending.py` (`%LOCALAPPDATA%\netdiag\experimental_pending.json`):
        우선순위(메트릭)를 바꾸기 **전에** 원래 값을 적고, 되돌린 게 확인될 때만 지움. 임시 프로필도 같이.
        어댑터는 이름 대신 **GUID** 로 찾음 (다른 USB 포트에 꽂으면 'Wi-Fi 3' 처럼 이름이 바뀔 수 있음).
        계기: Windows 는 메트릭을 어댑터별로 저장해서, 끊김 없이 갈아타기 중(외장이 기본 경로)에 빠지면 다시 꽂았을 때
        사용자 트래픽이 말없이 외장으로 갈 수 있음 (추정, 실기로 확인할 것)
      - 도우미(`elevate.metric_script`): 끝날 때 어댑터가 없으면 2분 동안 다시 꽂히기를 기다렸다 되돌리고, **되돌린 뒤 값을 다시
        읽어 확인** → 결과 파일 이름 done_ok / done_bad / done_missing (wait_adapter = 기다리는 중). 예전엔 실패해도 'done'
      - 다음 실행(wifi-probe/switch/bench 시작) 때 `cli.cleanup_leftovers`: 꽂혀 있고 값이 다르면 복구 전용 도우미(UAC)로 되돌림,
        이미 같으면 기록만 지움, 안 꽂혀 있으면 알리고 기록 유지. 남은 임시 프로필도 지움
      - 측정 도중 빠짐: 후보마다 시작 전·측정 뒤 어댑터 확인(`cli.measure_problem`). 사라졌거나 측정 중 연결이 바뀐 결과는
        `invalid` 로 표시하고 점수 비교에서 뺌. **`choose_switch` 는 invalid 가 하나라도 있으면 갈아타지 않음** (지금 네트워크
        측정이 손실투성이가 되면 '인터넷 안 됨 → 갈아타기'로 잘못 갈 수 있어서). 남은 후보는 건너뜀. bench 도 같은 확인
      - 시작할 때 안내(`cli._require_adapter`): 이름이 없으면 지금 보이는 무선 어댑터 목록·'이름이 바뀔 수 있어요',
        드라이버가 없거나 문제 있는 장치(`Get-PnpDevice` 상태 OK 아님, 네트워크 또는 종류 모름)면 그 이름과 드라이버 안내.
        무선이 꺼져 있으면(WLAN API 무선 상태, `wlanapi.radio_summary`) 비행기 모드·스위치 안내 후 끝
      - 확인한 것: 없는 이름 안내(실제 실행), GUID 로 이름 찾기·무선 상태 읽기(실제 어댑터), 나머지는 가짜 함수로 테스트.
        복구 스크립트 실제 실행은 네트워크 설정을 바꾸는 명령이라 사용자가 직접 확인
      - **실기 확인 할 것** (외장 뽑기·꽂기는 사용자): ① 재는 도중 뽑기 → '사라짐'으로 빼고 갈아타지 않는지
        ② 끊김 없이 갈아타기 중 뽑기 → 2분 안에 다시 꽂으면 메트릭 원래대로인지 (`Get-NetIPInterface -InterfaceAlias "Wi-Fi 2"`)
        ③ 뽑은 채 끝내고 나중에 꽂아 다시 실행 → 시작할 때 되돌리는지 ④ 다른 USB 포트에 꽂아 이름이 바뀌어도 ③이 되는지
        ⑤ 비행기 모드에서 시작 → 안내
      - 실기에서 확인된 것 (11/21 집): 정상 종료 때 GUID 로 찾아 되돌리고 값 확인(done_ok) → 기록 지움 (4번),
        UAC 를 놓치면 기록을 지우고 보통 방식으로 갈아탐 (1번). 오류 상황(뽑기)은 아직
    - [x] **연결 다시 요청** (2026-11-21, `probe_live.connect`): 요청한 네트워크 대신 다른 네트워크에 붙으면 최대 2번 다시 요청
      (요청 뒤 4초는 예전 네트워크가 보여도 무시). 계기: 3번(11/19 bench 2.4G·11/21 dry-run 핫스팟·11/21 갈아타기 핫스팟)
      요청한 곳 대신 자동 연결 프로필(집 Wi-Fi·5G)에 붙어 '다른 네트워크에 붙음' 실패. 추정: 핫스팟이 느린(연결 10~13초) 사이
      Windows 자동 연결이 먼저 붙음. 연결 기록 `connect_trace`(초·보인 SSID·요청)를 결과 JSON 에, 실패면 `-v` 에 출력.
      연결 제한 20 → 30초. 실기에서는 고친 뒤 실패가 안 나와서 다시 요청은 테스트로만 확인
    - **핫스팟 갈아타기 실험** (2026-11-21 집, 외장 측정 `wifi-switch --probe-iface`, `reports/experimental/switch-20261121-*.json`)
      - 조용한 회선(dry-run 2번): 집 74~76점 vs 핫스팟 54점 → '그대로' (맞음, 차이 20점)
      - 브라우저 다운로드 중: 집 57.7·집 5G 59.8·핫스팟 59.5 → **같은 공유기 5G 로 +2.1점 헛갈아타기** (회선이 덜 막힘.
        흔들림 6점보다 작은 차이로 같은 회선 안에서 옮김. UAC 를 놓쳐 보통 방식, 6.4초)
      - 스팀 다운로드 중 ①: 핫스팟 60.9 vs 집 5G 55.6 (+5.3) → 갈아타기 판단은 맞았지만 실패
        (외장으로 넘겼는데 5초 안에 기본 경로가 안 바뀜 + 내장이 핫스팟 대신 집 Wi-Fi 에 붙음). 실패 뒤 원래대로 다 돌아옴
      - 스팀 다운로드 중 ② (연결 고친 뒤): 핫스팟 56.6 vs 집 5G 42.3 (+14.3, 집 5G 외부 손실 9%) → **끊김 없이 갈아타기 성공**
        (기본 경로 외장으로 넘어감, 내장 6.3초, 정리 모두 정상). 다시 요청은 안 쓰임. ①의 기본 경로 문제는 재현 안 됨(원인 모름)
      - **점수 계산 문제**: 회선이 꽉 차면 집이 훨씬 나쁜데(다운 4 vs 21Mbps, 외부 115 vs 73ms) 점수 차이가 작음.
        다운로드 점수가 300Mbps 까지 직선이라 저속 차이가 안 보이고(4 → 0.4점, 21 → 2.1점), '사용 중 지연'은 평소부터 막혀 있으면
        0 → 만점(15점). 손실이 없으면 min_gain 6점에서 못 갈아탐
        → **고침 (11/21, `probe._dl_item`·`_load_item`, `wifi_switch.json` `dl_scale: log`·`load_mode: loaded`)**:
        다운로드 로그 눈금(1Mbps 0점 ~ 300Mbps 만점), 사용 중 = 다운로드 중 외부 응답 시간 자체(30ms 만점 ~ 250ms 0점, 이름
        '사용 중 응답'). 화면 '사용중' 칸도 늘어난 값 대신 응답 시간. 설정에 칸이 없으면 예전 방식이라 예전 결과 JSON 은 그대로 재분석됨.
        저장된 결과 다시 계산 (판단은 min_gain 0 기준): 스팀 ① 핫스팟−집 5.3 → **16.0점**, ② 핫스팟−집 Wi-Fi 1.0 → **12.9점**,
        조용할 때 집−핫스팟 20 → 20점(집 90점대), 11/18·19 판단 17개 중 16개 같음(바뀐 1개는 집 Wi-Fi·5G 0.3점 차 동점).
        bench 재분석: 핫스팟 vs 막힌 집 1·2등 차 22~25 → 31~34점, 같은 네트워크 라운드 흔들림은 0.5~9.3점(예전 0.9~5.9)으로
        비슷. 브라우저 다운로드 때는 집 5G 가 집 Wi-Fi 보다 6.7점 높게 나와서 **같은 공유기 후보 빼기가 따로 필요**.
        점수 눈금이 넓어져서 min_gain 은 흔들림을 보고 다시 정해야 함 → 11/22 **10점**으로 (아래 근거)
      - 같은 공유기·대역 후보는 '※ 같은 공유기·대역' 표시만 하고 후보에 남음 → 갈아탈 대상에서 빼는 게 맞아 보임
      - 끊긴 시간(초)은 따로 재지 않음
      - **조용할 때 bench** (11/21 저녁, 새 점수): 핫스팟이 꺼져 있어 집 3개만 (`bench-20261121-195121`): 3+2초 오차 평균 1.8
        최대 5.5, 1등 3/3. 라운드 흔들림 집 Wi-Fi 3.4·5G 1.1·2.4G 14.9점(다운로드 23~37Mbps 오르내림).
        핫스팟 포함 재측정(`bench-20261121-200401`)은 **쓸 수 없음**: 다운로드 서버가 집 IP 를 429 로 막아(아래) 집 다운로드가 전부 빠짐.
        `min_gain` 근거(새 점수): 같은 네트워크 흔들림 조용할 때 1~3점(2.4G 15), 막혔을 때 2.5~9.3점 vs 진짜 차이 13~34점 → 10점 근처.
        핫스팟 포함 조용한 데이터가 없어서 확정 전
      - **조용할 때 bench, 핫스팟 포함** (11/22 오후, `bench-20261122-171655`, 429 풀린 뒤): 집 88.9~90.7·5G 90.3~90.4·
        2.4G 83.9~85.8·핫스팟 70.6~73.0. 같은 네트워크 흔들림 0.1~2.4점, 3+2초 오차 평균 0.8 최대 4.0, 1등 3/3
      - **min_gain 근거 (지금 점수 방식으로 bench 7개 전부 다시 계산)**:
        - 사실상 같은 곳(집 SK_WiFiGIGABE84 vs _5G = 같은 공유기·같은 5G)의 3+2초 점수 차이 15쌍: 조용할 때 0.2~5.1,
          회선이 막혔을 때 0.2~15.7 (11.6·15.7 두 번이 10 넘음) → 측정만으로 생기는 가짜 차이
        - 진짜로 나은 후보(막힌 집 → 다른 회선 핫스팟)의 차이: bench 16.6·20.4·25.8, 11/21 실제 갈아타기 지금 연결 대비 16.0·24.6
        - 겹치는 구간 12~16. **10점**이면 가짜 차이 15번 중 13번을 막고 진짜 갈아타기는 다 통과, 12점이면 14번 막고 다 통과.
          같은 전파 후보는 이제 판정 규칙(other_radio)으로 아예 빠지므로 남는 위험은 '다른 공유기인데 비슷한 곳'(데이터 적음)
        - **결정 (11/22, 사용자): `wifi_switch.json` `switch.min_gain_abs` 0 → 10** (`min_gain_pct` 는 0 그대로).
          `wifi-switch --min-gain-abs 0` 으로 끌 수 있음. 11/21 브라우저 다운로드 때 헛갈아타기(+1.8~2.1)는 막히고 스팀 때
          핫스팟 갈아타기(+16)는 통과 (테스트). wifi-dual 은 이 값이 아니라 자기 규칙(예비가 확실히 나음)을 씀
    - [x] **다운로드 실패 처리** (2026-11-21): `speed.cloudflare.com` 이 하루에 25~90MB 를 여러 번 받은 집 IP 를
      **429 Too Many Requests** (Retry-After 약 50분)로 막음 (1MB 는 됨, 핫스팟은 IP 가 달라서 됨). 예전엔 조용히 '다운 -'이고,
      점수는 못 잰 항목을 빼고 100점 환산이라 **다운로드를 못 잰 쪽이 오히려 높게** 나왔다(집 96점, 평소 90점대).
      - 실패 이유를 결과에 (`raw.dl_error`, `probe_live.dl_fail_text`: '다운로드 서버가 막음 (많이 받아서, 약 N분 뒤 풀림)',
        응답 코드, 연결 오류, 종량제라 안 받음) 남기고 측정 줄에 표시
      - 후보끼리 다운로드 측정 여부가 섞이면 **모두 다운로드를 빼고** 다시 매김 (`probe.align_download`, 원래 점수는
        `postscore_with_dl`). bench 도 같음(`bench.analyze` note). 예전 결과 JSON 도 `--analyze` 로 다시 보면 적용됨
      - 실험할 때: 하루에 bench 를 여러 번 돌리면 막힐 수 있음 (bench 한 번 = 네트워크당 90MB x 라운드)
    - [x] **진단 판정에 따라 후보 고르기** (2026-11-21, `experimental/cause.py`, `wifi-switch --cause`, `tests/test_experimental_cause.py`)
      - 회선(통신사)·DNS·공유기 연결 끊김 → **다른 공유기만** (같은 공유기는 대역이 달라도 같은 회선·공유기).
        Wi-Fi 혼잡·간섭·신호 약함·복합·불확실·판정 없음 → **같은 공유기·같은 대역(같은 전파)만 뺌** (다른 대역은 후보).
        내 트래픽 포화·정상 → 재지도 않고 '갈아타지 않음' (`--cause none` 이면 판정 무시하고 잼)
      - 판정 출처: `--cause` (회선·dns·끊김·혼잡·신호·내트래픽·정상·불확실 또는 판정 이름), 기본 `auto` = 메인 기능 DB 의
        **가장 최근 진단 세션의 마지막 확정 판정**(진행 중이어도). 같은 Wi-Fi(SSID) + 5분 안일 때만 씀. DB 는 읽기 전용(`mode=ro`).
        DB 는 기본 이 폴더의 `data/netdiag.db` → 진단 화면을 다른 폴더(예: 메인 체크아웃)에서 켰으면 `--db` 로 그 DB
      - 스캔 단계에서 BSSID 로 추정해 빼고(`cli.cause_targets`, 지금 연결은 비교 기준이라 남김), 측정 뒤 실제로 붙은
        공유기·대역으로 한 번 더 확인(`cli.mark_cause_exclusions` → `excluded`, `choose_switch` 가 비교에서 뺌)
      - 오늘 결과(11/21 switch 5개)에 적용: 브라우저 다운로드 때 헛갈아타기(같은 공유기 5G +2.1)는 빠짐 → 대신 핫스팟 +1.8 로
        갈아탐 (여전히 흔들림 안의 차이라 **min_gain 이 따로 필요**). 스팀 때 핫스팟 판단은 그대로. 조용할 때 '그대로'도 그대로
      - ~~한계: 같은 회선의 '다른 공유기'는 못 가림~~ → 아래 '같은 회선 가리기'로 해결 (회선 문제일 때)
      - 실기: 진행 중인 진단 '정상'을 읽어 재지 않고 끝남 (11/21). 회선 문제 쪽 실기는 아직
    - [x] **같은 회선의 다른 공유기 가리기** (2026-11-21, 메인 PR `q09009-line-info` 의 `netdiag/lineinfo.py` 를 이 브랜치에
      먼저 합쳐서 씀. PR 이 바뀌면 다시 합칠 것)
      - 후보마다 측정 뒤 그 연결로(출발 주소 묶음) 공인 IP 를 물어 지금 네트워크(내장)의 공인 IP 와 비교
        (`cli._line_of` → `rec["line"] = {isp, same_as_current}`). 측정 줄 아래 '회선: SK브로드밴드 · 지금과 같은 회선'.
        **공인 IP 는 결과 JSON 에 안 남기고** 같음/다름·통신사 이름만. 통신사 조회(RDAP)는 IP 마다 한 번
      - 회선(통신사) 문제 판정은 모드 `other_line`: 스캔 단계에서 같은 공유기를 빼고, 측정 뒤 **공인 IP 가 같은 후보도 뺌**
        (`cause.line_exclusion`, 같은 회선의 메시·증폭기·건물 AP, 집 Wi-Fi 를 공유하는 핫스팟). 모르면(조회 실패) 안 뺌.
        DNS·공유기 끊김(other_router)·혼잡·신호(other_radio)는 공인 IP 로 빼지 않음 (회선이 원인이 아니라서)
      - 실기 (11/21 집): 내장(집 2.4G)과 외장(집 5G)을 비교 → 'SK브로드밴드 · 지금과 같은 회선' (같은 공유기라 맞음).
        **핫스팟 실기 (11/21 밤, `wifi-probe --probe-iface "Wi-Fi 2" --profile 뜨거운자리 --no-download`)**:
        휴대폰 Wi-Fi 끔(휴대폰 데이터) → 핫스팟 'LG유플러스 · 다른 회선' / 휴대폰 Wi-Fi 켬(집 Wi-Fi 공유) → 핫스팟
        'SK브로드밴드 · 지금과 같은 회선'. 집 2.4G 는 두 번 다 'SK브로드밴드 · 같은 회선'. **세 경우 모두 맞음** →
        회선 문제일 때 11/19 처럼 집 Wi-Fi 를 공유하는 핫스팟으로 헛갈아타는 일이 막힘. 측정 줄 문구 버그(변수 이름 겹침:
        '※ 지금과 같은 회선 와 같은 공유기·대역') 고침
      - 비용: 후보마다 요청 1~2번(공인 IP 0.2초 안팎 + 처음 보는 IP 면 RDAP 0.5~1초)
      - 한계: 공인 IP 가 다르면 '다른 회선'으로 보지만 같은 통신사 같은 지역 장비를 같이 쓸 수는 있음 (첫 공인 홉 비교는 나중)
    - [x] **네트워크 기억** (2026-11-21, `experimental/netmemo.py`, `tests/test_experimental_netmemo.py`, 사용자 제안)
      - **잘 안 바뀌는 것만** 저장해서 **연결하기 전에** 후보를 거름 (연결 6~13초 + 측정 5초를 아낌. 회선 확인 자체는 1초 안팎):
        같은 회선 묶음(line_id = 공인 IP 의 솔트 해시, **IP 그대로는 안 남김**)·통신사 이름 7일, 측정 어댑터별 '못 붙음'
        (보안 방식·Enterprise 처럼 다시 해도 같은 이유만) 14일. 마지막 점수도 남기지만 **판단에는 안 씀** (성능은 몇 분 만에
        바뀜: 11/21 집 47 → 94점, 핫스팟 날마다 4~5배). 파일 `%LOCALAPPDATA%\netdiag\experimental_networks.json` (솔트 포함)
      - 쓰는 곳: `_run_probes` 는 이 측정 어댑터로 못 붙는다고 기억한 후보를 시도하지 않음(빼기). 측정할 때마다 회선·점수를
        기억에 씀. `--no-memo` 면 안 읽고 안 남김
      - **회선 기억은 순서용만** (2026-11-21 사용자 결정, 처음엔 '연결 전에 빼기'였음): 회선 문제(other_line)면
        `cli.memo_line_order` 가 지난번에 지금과 **다른 회선 → 모름 → 같은 회선** 순으로 잼 (시간 제한 120초 안에 진짜 후보 먼저).
        '(참고) 지난번엔 지금과 같은 회선이었어요 (SK브로드밴드, 3일 전) → 뒤에 재요'. 빼지 않는 이유: 회선은 바뀔 수 있다
        (핫스팟 Wi-Fi 공유를 켰다 끔, 주 회선이 끊기면 예비 회선으로 넘어가는 공유기 = 하필 회선 문제일 때). 기억으로 빼면 막상
        필요할 때 유일한 탈출구를 재지도 않고, 재지 않으니 기억도 7일 동안 안 고쳐짐. 기억으로 빼는 이득은 작음(같은 공유기는
        BSSID 로 이미 빠지고, 남는 건 메시·건물 AP·공유 핫스팟 정도, 후보당 15초). 같은 회선 판단은 늘 실제 측정
      - `line_changes`: 같은 네트워크에서 회선 해시가 바뀐 횟수 (유동 IP 도 셈). 나중에 데이터가 쌓여 '정말 안 바뀌는
        네트워크'가 보이면 그때 '여러 번 같으면 검사 생략'을 근거 있게 다시 생각
      - 갈아탈 1등은 저장값과 상관없이 연결해서 다시 재고 회선도 다시 확인 (저장값이 틀려도 잘못 갈아타지 않게)
      - 테스트는 `tests/conftest.py` 가 기억·못 되돌린 설정 파일을 임시 폴더로 돌림 (사용자 파일 안 건드림)
      - 실기 (11/21 밤): 측정하면 기억에 'SK_WiFiGIGABE84_2.4G · SK브로드밴드 · 해시 · 95.3점'이 남음 (IP 없음).
        순서 바꾸기 실기 (11/21 밤, `wifi-switch --probe-iface "Wi-Fi 2" --cause 회선 --dry-run` 두 번, 휴대폰 데이터 핫스팟):
        같은 공유기(집 Wi-Fi·5G)는 '(빼요) 같은 공유기', 1번째에 핫스팟이 'LG유플러스 · 다른 회선'으로 기억되고 2번째에
        '(참고) 뜨거운자리: 지난번엔 지금과 다른 회선이었어요 (LG유플러스, 1분 전)' → 앞에 잼. 판단은 두 번 다 '그대로'
        (조용한 집 95점 vs 핫스팟 85점, 회선 문제를 `--cause` 로 준 것이라 실제로 집이 막히진 않음)
      - **스캔·진단할 때도 기억** (2026-11-21, 사용자 제안):
        - 연결 없이 아는 것은 스캔할 때 바로 (`netmemo.remember_scan_rows`, wifi-scan·probe·switch·bench 의 스캔 단계):
          본 시각·대역·보안 방식·프로필 있음·열린 Wi-Fi. **갈아탈 수 있는 것(프로필 있음·열린 Wi-Fi·지금 연결)만** 남김
          (이웃 공유기까지 남기면 학교·카페에서 커지기만 함). 60일 동안 안 보이고 다른 기록도 없으면 지움(`prune`)
        - 진단할 때: 메인 기능이 회선을 물을 때(화면 네트워크 줄·진단 시작·콘솔 진단) `cli._make_engine` 이 조회 함수를
          `netmemo.wrap_line_lookup` 으로 감싸서 지금 네트워크(기본 경로 무선, WLAN API 로 SSID·BSSID)의 회선을 기억에 남김.
          메인 쪽 판정·DB·표시는 그대로이고 기억이 망가져도 조회 결과는 그대로 (실험 브랜치의 `netdiag/cli.py` 에만 4줄,
          실험 모듈이 없으면 ImportError 로 건너뜀)
        - 실기 (11/21 밤): wifi-scan + 진단 쪽 조회만 했는데 기억에 집 SSID 3개(대역·프로필)와 지금 연결의 회선
          'SK브로드밴드 (해시)'가 남음. 파일에 IP 주소 없음 확인
    - [x] **UAC 창 줄이기 = 작업 스케줄러 관리자 도우미** (2026-11-22, `experimental/taskhelper.py`, `wifi-setup`,
      `tests/test_experimental_taskhelper.py`). **중요 (사용자 결정): 개발·시연은 `wifi-setup` 명령, 배포할 때는 인스톨러가
      같은 등록을 대신 한다** (Inno Setup 등이 설치 때 관리자로 작업 등록·폴더 권한, 제거 때 해제). 설치는 선택: 안 하면 지금처럼 UAC
      - 고른 이유: (A) 외장 우선순위 영구 고정은 UAC 가 설치 때 1번이지만 끊김 없이 갈아타기(갈아탈 때 외장 우선순위를 잠깐 올림)를
        못 함. (C) Windows 서비스는 효과(UAC 없음)는 같은데 pywin32 의존성·LocalSystem 상주·통신 통로(named pipe) 보안·로그·
        업데이트 관리가 커서 캡스톤엔 과함, 서비스가 유리한 '로그인 없이 계속 일하기'가 우리에겐 필요 없음. (B) 작업 스케줄러는
        설치 때 UAC 1번, 그 뒤 실행 중에도 우선순위를 자유롭게 바꿀 수 있어서 끊김 없이 갈아타기·이중 연결(나중)까지 됨
      - 구조: 설치(UAC 1번)가 `%ProgramData%\netdiag\helper.ps1` + `allowed.json`(허용 외장 어댑터 GUID) 을 두고 작업
        `\netdiag\metric-helper`(지금 사용자, 가장 높은 권한, 대화형 로그온, 숨기지 않음)를 등록. 사용할 때는 앱이
        `%LOCALAPPDATA%\netdiag\helper\request.json` 에 요청({mode guard|restore, guid, dir, metric, ppid, wait | orig})을 쓰고
        `schtasks /run` → 작업이 helper.ps1 을 관리자로 → 요청을 읽자마자 지우고 검증 → 기존 도우미 본문과 같은 동작
        (`elevate.guard_body` 공통: 원래 값 저장 → 바꿈 → set 파일로 다시 바꿈 → 부모 PID 가 사라지거나 stop 파일이면 되돌리고
        값 확인, 결과는 파일 이름). `elevate.launch` 가 설치돼 있으면 작업, 아니면(또는 작업 실행 실패) UAC 로 같은 본문
      - **보안 (관리자로 도는 스크립트라 제일 중요)**:
        ① 도우미·허용 목록은 관리자만 고칠 수 있는 폴더에: 설치가 미리 있던 `%ProgramData%\netdiag` 를 지우고 새로 만들어
        소유자 Administrators, 상속 끊고 Administrators·SYSTEM 전체 / Users 읽기·실행만 (`icacls`, 로캘 무관 SID).
        복사 뒤 SHA-256 이 앱이 만든 내용과 다르면 지우고 실패 (사용자 폴더에 잠깐 있는 동안 바뀌는 것 막음).
        ② 요청 파일은 사용자가 쓸 수 있으니 **데이터로만**: mode 2가지만, GUID 는 허용 목록에 있어야, 어댑터 이름은 요청을 안 믿고
        GUID 로 다시 찾음, metric 1~9999, ppid 정수, wait 0~600, 복구 값은 af 2/23·Enabled/Disabled·1~9999 만, 결과 폴더는
        `%LOCALAPPDATA%` 아래 이미 있는 폴더만. 요청 내용을 명령으로 실행하지 않음 (테스트가 Invoke-Expression 등 없음 확인).
        ③ 할 수 있는 일은 '허용된 외장 어댑터의 인터페이스 메트릭 바꾸기·되돌리기' 하나. ④ 작업은 지금 사용자에게만 묶임
      - 앱(도우미 본문)을 고치면 설치된 helper.ps1 과 내용이 달라짐 → `taskhelper.status()["script_current"]` 가 False →
        **자동으로 UAC 방식으로 돌아감** (예전 도우미를 쓰지 않음). `wifi-setup` 다시 실행하면 최신으로
      - 테스트: `tests/conftest.py` 가 모든 테스트에서 '설치 안 됨'으로 시작 (이 PC 에 실제로 설치돼 있어도 테스트가 작업을 실행해
        메트릭을 바꾸지 않게). 생성되는 PowerShell 5개(작업·설치·제거·UAC 도우미·복구)는 PowerShell 파서로 구문 확인(실행 X)
      - **실기 (11/22 저녁, 집, 사용자가 UAC 승인)**: 설치 → `--status` 등록됨 → `C:\ProgramData\netdiag` 소유자 Administrators,
        Users (RX) 만, 일반 권한으로 파일 만들기·도우미 고치기 거부 확인 → 작업 `\netdiag\metric-helper` (sonl, Interactive, Highest,
        `-WindowStyle Hidden`) → `wifi-dual --dry-run --minutes 2` 가 **UAC 없이** "등록된 관리자 작업이라 UAC 없음", 끝난 뒤 메트릭 원래대로.
        설치는 그대로 둠 (지우기 `wifi-setup --remove`). 실기에서 찾아 고친 버그 3개:
        ① 설치 실패 이유가 안 보임: 작업 폴더를 `tempfile.mkdtemp` 로 만들었는데 Python 3.13+ Windows 의 mkdtemp 는 '소유자만' 권한이라
          관리자 스크립트가 쓴 error.txt 를 못 읽음 → 보통 폴더(`taskhelper._work_dir`)로. (MetricGuard 쪽은 원래 결과를 파일 '이름'으로만 받아서 영향 없음)
        ② 설치 실패 '복사한 파일 내용이 달라요': UAC 로 띄우는 설치 스크립트가 같은 폴더에 같은 이름 `helper.ps1` 로 저장돼 설치할 도우미를
          덮어씀 → 설치할 파일은 하위 폴더 `files/` 로. **해시 확인이 잘못된 도우미 설치를 막았음**
        ③ 작업은 도는데(결과 0) 도우미가 안 뜸: **Claude 데스크톱 앱(MSIX)이 띄운 프로세스의 %LOCALAPPDATA% 쓰기는 앱 전용 폴더
          (`Packages\Claude_…\LocalCache\Local`)로 가상화**돼서 패키지 밖에서 도는 작업 도우미가 `request.json` 을 못 봄
          (UAC 도우미는 패키지 안에서 떠서 지금까지 문제없었음. 파이썬 프로세스엔 패키지 ID 가 없어서 GetCurrentPackageFullName 으로는 감지 안 됨).
          → `taskhelper.run`: 작업 실행 뒤 8초 안에 요청 파일이 안 사라지면 거두고 실패 → UAC 로. 사용자 터미널·배포 앱에서는 안 생김.
          Claude 앱에서 UAC 없는 경로를 시험하려면 `explorer.exe <bat>` 로 패키지 밖에서 띄움 (`scratch/dual_task_test.bat`).
          같은 이유로 Claude 앱에서 돌린 실행의 `experimental_pending.json`·`experimental_networks.json` 은 가상 폴더에 따로 있음
      - 배포(인스톨러)에서 할 일: 설치 때 위 setup 스크립트와 같은 일(폴더 생성·권한·해시 확인·작업 등록), 허용 어댑터는 첫 실행에서
        고르거나 '외장 어댑터 등록' 화면, 제거 때 remove 스크립트와 같은 일. 사용자 계정마다 작업이 따로라 여러 사용자면 각자 등록
    - [x] **이중 연결 + 진단으로 우선순위 바꾸기** (2026-11-22, `experimental/dual.py`, `wifi-dual`, `tests/test_experimental_dual.py`).
      내장·외장을 서로 다른 Wi-Fi 에 붙여 두고 Windows 는 끊길 때만 넘기지만 이 프로그램은 느려진 걸 알아채고 구간을 판정해서
      미리 바꿈 (보고서 소재). 사용자 결정 3가지 (11/22):
      1. **전환 근거 = 메인 진단 판정**: 최근 30초 안, 같은 Wi-Fi(원래 SSID)의 확정 판정. 판정별 효과 있는 예비만
         (`dual.backup_fits` = cause 규칙: 회선 → 예비가 **다른 회선으로 확인돼야**(모르면 안 감), DNS·끊김 → 다른 공유기,
         혼잡·신호 → 다른 공유기 또는 다른 대역, 내 트래픽·정상·불확실 → 안 바꿈) + 예비를 직접 재서 **확실히 나을 때만**
         (외부 손실 4%p 이상 적거나 외부 p90 이 0.7배 이하, 예비 손실 5% 이하) + 5초 간격 2번 연속(10초)
      2. **복귀 = 자동**: 원래 네트워크를 내장 IP 로 묶어 계속 재서(외부 ping 1초), 손실 2% 이하·외부 p90 이 예비의 1.2배+10ms
         이하가 **3분** 이어지면 되돌림. 예비에 최소 3분 머묾, 되돌린 뒤 2분은 다시 안 바꿈 (왕복 막기)
      3. **예비 = 자동 (다른 회선 우선)**: 외장으로 후보를 재서 지금과 같은 전파(같은 공유기·대역)는 빼고 다른 회선 →
         다른 공유기 → 회선 모름 → 점수 순 (`dual.choose_backup`). `--backup` 으로 지정 가능
      4. **언제 찾나 = 문제 때만 (기본, 11/22 저녁 사용자 결정 = 처음 구상)**. 처음 구현은 시작할 때 예비를 골라 붙여 두고 1초마다
         재는 방식이었는데(이건 사용자에게 묻지 않고 정했음), 사용자 구상은 '평소엔 내장 진단만, 문제라고 판단할 때만 외장도 재서
         우선순위 변경' → 기본을 바꾸고 예전 방식은 `--standby` 로 남김.
         - 문제 때만(`dual.OnDemand`): 평소 외장은 연결·측정 없음(메트릭 보호만). 문제 판정 2번 연속 → 외장으로 원인에 맞는 후보만
           재기(`_targets` + `cause_targets` + `mark_cause_exclusions` + `backup_fits`) → 예비에 붙여 `confirm_sec`(15초) 재서
           `backup_better` → 나으면 전환, 아니면 외장을 원래 상태로 + `search_cooldown_sec`(5분) 동안 다시 안 찾음.
           복귀는 같은 규칙, 되돌리면 외장도 원래 상태로. 문제 확정 뒤 전환까지 약 1분(후보 수에 따라)
         - `--standby`(`dual.Controller`): 전환 약 10초, 대신 핫스팟을 계속 붙잡고 있음
         - 찾는 동안 원래 네트워크의 가벼운 측정은 따로 담았다가 버림 (후보 측정이 같은 1.1.1.1 을 0.25초마다 쳐서 겹침:
           실기에서 찾은 뒤 원래 쪽 손실 5~6% → 고친 뒤 0%)
         - '확실히 나음'에 최소 차이 추가 (`better_abs_ms` 20): 실기에서 조용할 때 외부 p90 22 → 12ms 도 '나음'이 됐음. 메인 판정처럼 배수 + 최소 차이
         - 실기 (11/22 21:50, 판정만 가짜 '혼잡'으로 넣고 `--dry-run`, 패키지 밖 실행이라 UAC 없음): ① 후보 2.4G 가 '인터넷 안 됨'(일시)
           → "효과 있는 후보 없음" → 5분 대기 ② `--backup` 2.4G → 붙여서 15초 → (최소 차이 추가 전) 나음 → 시험 모드 전환 → 예비 상태로
           최소 머묾. 두 번 다 끝난 뒤 외장 메트릭·연결 원래대로. 그때 메인 진단이 실제로 켜져 있어서 실험 측정이 1.1.1.1 로 자동 전환됨
      - **전환 뒤에는 메인 판정을 안 씀**: 메인 진단(동결 probes)은 시작할 때의 어댑터 기준이라 전환 뒤엔 공유기 ping·Wi-Fi·
        트래픽은 내장, 외부 ping·DNS·TCP 는 기본 경로(외장)를 따라가 **섞인다** → '정상'처럼 보여 왕복 전환이 생김.
        그래서 복귀는 직접 잰 값으로만, 전환할 때 "진단 화면 숫자는 지금부터 섞여요" 안내. 메인 코드는 안 고침(동결)
      - 우선순위: 외장 평소 = max(500, 내장 최대 + 10) (이 PC 는 내장 IPv4 도 500 수동이라 같은 값이면 애매), 전환 = 내장보다
        낮은 값(`bridge_metric`), 복귀 = 평소 값. 실행 중에 바꿔야 해서 MetricGuard `force=True` (이미 낮아도 도우미를 띄움).
        작업 스케줄러 도우미가 설치돼 있으면 UAC 없음. 끝날 때(Ctrl+C·`--minutes`) 전환돼 있으면 되돌리고 외장도 원래 네트워크로
      - 주의: 이미 열린 연결(TCP)은 원래 어댑터에 남음(새 연결만 예비로). 둘 다 2.4GHz 면 같은 채널끼리 방해(경고 출력).
        `--dry-run` 이면 판단만 ('여기서 바꿨을 거예요'). 기록 `reports/experimental/dual-*.json` (전환·복귀 시각·이유·측정값)
      - **8.8.8.8 동시 ping 손실** (11/22 저녁 실측, 고침): 같은 공인 IP 에서 8.8.8.8 로 10ms 안에 겹쳐 보낸 ping 은 하나가 버려짐
        (같은 노트북 두 스레드 20개 중 9~10개, 다른 프로세스끼리 0ms 8개·10ms 4개·50ms 0개, 같은 공유기에 붙은 내장·외장 동시 14/20.
        대상이 다르면(8.8.8.8 + 1.1.1.1) 0, 공유기 ping 은 겹쳐도 0) → 처음 dry-run 이 원래·예비 모두 손실 50~70% 로 보이고 직접 판정이
        '회선 문제'로 오판. **메인 진단(8.8.8.8)과 같이 돌면 메인 진단 외부 손실도 올릴 수 있음**. → wifi-dual 가벼운 측정은 1.1.1.1
        (`dual.DEFAULT ext_host`), 원래·예비·공유기 ping 시작을 0.5초씩 엇갈림. 고친 뒤 손실 0%.
        정직하게: 11/22 새벽 이중 연결 실기는 메인 진단과 wifi-dual 이 둘 다 집 공인 IP 에서 8.8.8.8 을 쳤으므로 원래 쪽 손실(7%)과
        메인 '회선 문제' 일부가 이 때문일 수 있음 (스팀으로 회선을 채운 건 사실, 정도는 모름). 메인 실험(1~3차)은 실험 기능을 같이 안 돌려서 무관.
        일반 기준값(외부 p90 70ms)은 8.8.8.8 기준이라 1.1.1.1(이 집 약 10ms)에는 느슨함
      - **메인 기능과 겹치지 않게** (2026-11-22, 사용자 결정 '진단이랑 dual 안 겹치게, 나머지도 겹칠 수 있으면'):
        `cause.main_activity`(메인 DB 읽기 전용: 가장 최근 세션이 running 이고 마지막 ping 이 30초 안이면 '측정 중', 그 세션의 ext_target)
        → 실험 명령 전부(`_prepare` 를 거치는 probe·switch·bench·dual) 시작할 때와 후보마다(bench 는 네트워크마다) `main_conflict`:
        ① **기준점 측정 중이면 아무것도 안 함** (끝남/건너뜀). ② **진단 중 + 내장으로 재기**(--probe-iface 없는 probe·switch, bench)는 안 함
        (지금 Wi-Fi 를 끊어서 진단이 흐트러짐. 흐름은 '진단 멈추고 갈아타기'). ③ 진단 중 + 외장으로 재기는 됨, 외부 ping 대상만 진단과 다르게
        (`cause.avoid_target`: 8.8.8.8 ↔ 1.1.1.1). dual 평소 측정도 메인 대상과 다른 쪽, 도는 중에 기준점 측정이 시작되면 원래 네트워크로
        되돌리고(`Controller.force_primary`) 끝날 때까지 기다림. 실기: CLI 진단을 켜고 확인 → 외장 측정 1.1.1.1 로 바뀜, `wifi-switch` 거절
        (이 확인용 진단 세션 8(라벨 없음)은 강제 종료라 다음 Engine 시작 때 aborted 로 정리됨)
      - **진단 DB 자동 찾기 + 판정 없을 때 직접 판정** (2026-11-22, 사용자 결정): 작업 폴더(worktree)에는 `data/` 가 없고 화면은
        메인 폴더에서 켜서 `--db` 를 빠뜨리면 '진단 DB 없음'으로 전환을 못 했음 → `cause.main_db_path`: `--db` → 이 폴더
        `data/netdiag.db` → git 메인 체크아웃(`git rev-parse --git-common-dir` 의 부모)의 `data/netdiag.db` (wifi-switch `--cause auto` 도).
        진단 판정을 못 쓰면(DB 없음·진단 안 켬·30초 넘게 오래됨·다른 Wi-Fi) `dual.fallback_verdict`: 원래 네트워크를 내장 IP 로 묶어
        직접 잰 공유기·외부 ping(최근 60초)을 **일반 기준값**(`thresholds.json` `default_baseline`, 메인의 '고정 기준')과 메인과 같은
        나쁨 조건(`status.level_for`)으로 비교 → 공유기 손실 ≥ 80% 끊김(인터넷이 되면 공유기만 ping 막음으로 보고 공유기 지표 모름) /
        나쁜 것 없음 정상 / 내장 트래픽 1초 값 p90 ≥ 3Mbps 면 내 트래픽 포화 / 공유기 지표 나쁨 혼잡·간섭 / 외부만 나쁨 회선 문제.
        지터·DNS·TCP·신호는 안 봄. 콘솔 줄 '진단 …' 대신 '직접 …', 근거가 바뀔 때 한 줄, 전환 기록에 `source`·`verdict_why`.
        일반 기준값은 평소 지연이 큰 곳(핫스팟 저녁 등)에서 오판할 수 있어 메인 진단 판정이 있으면 늘 그쪽을 먼저 씀
      - **실기 성공 (11/22 새벽, 집)**: 메인 진단(콘솔, 일반 기준값, 세션 5) + `wifi-dual --probe-iface "Wi-Fi 2" --no-download
        --minutes 15 --db <메인 DB>`, 데스크탑 스팀으로 회선 채움. 예비 자동 = 핫스팟 'LG유플러스 · 다른 회선' (`dual-20261122-004621.json`)
        | 시각 | 일 |
        | 00:31:25 | 진단 '회선 문제' + 예비가 나음(외부 손실 7% → 0%) → 전환, 8.8.8.8 경로가 외장으로 |
        | 00:33:57 | 스팀 끔 → 원래 회선 회복(외부 p90 145 → 37ms), 예비 최소 머묾 중 |
        | 00:36:48 | 회복 3분 → 원래 네트워크로 복귀 |
        | ~00:46 | 다시 전환 없음 (00:42:52 진단이 잠깐 '회선 문제'로 튀었지만 예비가 낫지 않아서 그대로) |
        전환 뒤 메인 진단은 예상대로 섞여서 원래 회선이 회복된 뒤에도 '회선 문제'·'정상'을 오감 → 복귀를 직접 잰 값으로 한 게 맞음.
        끝난 뒤 외장 메트릭·연결 원래대로, 못 되돌린 설정 기록 없음
      - **실기에서 찾은 버그 (고침)**: 첫 실행은 전환 판단만 하고 실제로 안 넘어감. Windows 는 '경로 메트릭 + 인터페이스 메트릭'
        합으로 기본 경로를 고르는데 핫스팟 기본 경로에 경로 메트릭 500 이 붙어 있어(외장 5+500=505 > 내장 500+0) 인터페이스
        메트릭만 낮춰서는 못 넘어감 (11/21 끊김 없이 갈아타기 ①의 '기본 경로가 안 바뀌었어요'도 같은 원인으로 보임).
        → 도우미가 메트릭을 바꿀 때(set) 외장 기본 경로(IPv4·IPv6)의 경로 메트릭을 0 으로 (`guard_body`, ActiveStore 라
        연결이 바뀌면 새 경로가 생김). 평소 값으로 되돌려도 경로 0 + 인터페이스 510 이라 외장이 계속 뒤. 전환 뒤 5초 안에
        실제로 기본 경로가 외장인지 확인해 기록(`routed`). 작업 스케줄러 도우미가 설치돼 있었다면 내용이 바뀌어 자동으로 UAC 로 돌아감
    - [x] **화면 '탐색' 칸** (2026-11-22 밤, 사용자 설계, GUI 붙이기 1단계): 왼쪽 바 홈 / 진단 / **탐색(돋보기)** / 기준점.
      위 = 'Wi-Fi 탐색' + 지금 연결 + 오른쪽 새로고침 아이콘(↻, 글자 없음, 누르면 다시 스캔). 측정 방법 회색 줄은 뺌 (사용자: AI 같음,
      외장을 꽂거나 뽑아도 바로 안 바뀜) → 외장 여부는 누를 때 확인 (`Engine.wifi_external`). 측정 진행 문구는 나중에 다시 정함,
      가운데 = 목록(이름·신호(강함/보통/약함 + dBm)·대역·점수·상태), 아래 = [빠른 측정] → 점수를 목록에 반영 → 확실히 나은 곳이 있으면
      [갈아타기: SSID] (확인 대화상자). 처음 들어가면 자동 스캔. 측정 후 바로 갈아타기·원클릭 옵션은 설정 화면에 (나중, 사용자 결정)
      - 구조: `experimental/service.py` `WifiService` (scan / measure / switch) 가 cli 함수(_scan_rows, _prepare, _measure_phase,
        choose_switch, _seamless_switch, _switch_internal)를 그대로 써서 명령과 규칙이 같음. 명령의 print 는 진행 문구(wifi_progress)로.
        Engine(`wifi=`)이 유일한 창구 (설계 결정 11): `request_wifi_scan/measure/switch` → 백그라운드 → 이벤트 wifi_scan / wifi_measured /
        wifi_switched / wifi_idle, 한 번에 하나(`wifi_busy`). 겹침은 Engine 상태를 넘겨(`main_activity`, args.main_act) cli.main_conflict
        규칙 그대로. 진단 중이면 그 판정으로 원인에 맞는 후보만 (정상·내 트래픽이어도 사용자가 누른 측정이라 같은 전파만 빼고 잼)
      - 외장이 없으면: 측정 전에 '인터넷이 잠깐씩 끊김' 확인, 진단 중이면 막음(알림), 갈아타기는 보통 방식. 외장이 있으면 확인 없이 측정,
        갈아타기는 끊김 없이(`_seamless_switch`, 작업 스케줄러 도우미면 UAC 없음)
      - 표시(`ui/scanview.py`, 순수): 지금 연결 → 후보(측정했으면 측정 점수 순) → 연결 불가. 지금 줄은 실제로 붙은 BSSID 값 (같은 이름이 두 대역이면
        대표가 신호 센 2.4GHz 로 나와서 5GHz 연결이 2.4GHz 로 보였음). 상태: 지금 연결 / 다른 회선(파랑) / 같은 회선 / 인터넷 안 됨(주황) / 제외: 이유
      - 시뮬레이션(`--sim`)은 `SimWifiService`(정해진 4개 목록·점수), 캡처 `05c_scan_narrow`·`05d_scan_measured_narrow`, `tests/test_ui_scan.py`
      - 다음: 진단 화면에서 [더 나은 Wi-Fi 찾기](탐색으로 연결)·예비 자동 전환(이중 연결), 설정 화면(측정 후 바로 갈아타기·원클릭)
    - [x] **설정 화면** (2026-11-22 밤, 왼쪽 아래 톱니바퀴, 사용자 설계: 항목을 범주로 묶음, 기존 디자인 스타일)
      화면(테마 밝게/어둡게) / 실행(백그라운드 실행) / 외장 어댑터(인식 상태 + 다시 확인 ↻, UAC 없이 사용 설정·해제) /
      Wi-Fi 갈아타기(측정 후 바로 갈아타기, 원클릭 갈아타기, 예비 자동 전환). 외장·갈아타기 범주는 실험 창구가 있을 때만
      - 값: `ui/prefs.py` (QSettings 'netdiag/netdiag-ui', 테스트·캡처는 메모리). 판정·측정 기준값과 무관
      - **테마**: `theme.DARK_PALETTE` (11-21 짙은 회색 테마 바탕, 지금 색 이름에 맞춤). theme.py 가 시작할 때 설정을 읽어 정함 →
        바꾸면 '다시 시작하면 적용됩니다'. 테스트·캡처는 `NETDIAG_NO_PREFS` 로 늘 밝게, `NETDIAG_THEME=dark` 로 어둡게 확인 가능
      - **백그라운드 실행**(기본 켬): 끄면 알림 영역 아이콘이 있어도 측정 중 X = 확인 후 측정 끝 (`closeEvent`)
      - **외장 어댑터**: `WifiService.adapter_info`(기본 경로가 아닌 무선 어댑터, 설명·연결 SSID), `helper_status/install/remove`
        (taskhelper 그대로, 설치·제거 때 UAC 1번). Engine `request_wifi_adapter`(측정 중에도) / `request_wifi_helper` → 이벤트
      - **측정 후 바로 갈아타기**: 빠른 측정 결과가 '갈아탐'이면 확인 없이 (`_pending_switch` → wifi_idle 에서 요청)
      - **원클릭 갈아타기**: 진단 안내 카드에 [더 나은 Wi-Fi 로 갈아타기] (문제 판정, 내 트래픽 포화 제외) → 탐색 화면으로 가서
        측정 → 확인 없이 갈아타기. 외장이 없고 진단 중이면 진단을 멈춘 뒤 잼
      - **예비 자동 전환** (11-22 밤): 외장이 인식될 때만 켤 수 있음. 켜면 `Engine.start_dual` → `WifiService.run_dual` 이
        `cmd_wifi_dual`(문제 때만 방식, 다운로드 측정 뺌)을 백그라운드에서 끌 때까지 (args.stop_event: 1초마다 확인, 끄는 중엔 판단 안 함,
        끝나면 전환돼 있으면 되돌리고 우선순위·외장 원래대로). 진단 판정은 같은 DB 에서 (`Storage.path`), 진단이 없으면 직접 측정.
        args.on_event 로 watching / search / switch / return / hold 를 dual_event 로 → 설정 줄에 상태('켜짐 · 지켜보는 중', '예비 사용 중 ·
        SSID'), 전환·복귀는 알림 + 진단 판정 기록 한 줄 + 창이 숨어 있으면 Windows 알림. 도는 동안 탐색 측정·갈아타기는 막음(외장을 씀).
        시작할 때 저장값이 켜져 있으면 1.5초 뒤 켬. 백그라운드 실행이면 예비 전환이 돌 때도 X = 창만 숨김, 끝낼 때는 끄고(최대 20초) 끝냄
        - 명령 출력 가로채기를 스레드별로 (`service._Router`): 예전 전역 잠금이면 몇 시간 도는 예비 전환이 탐색 측정을 막았음.
          진행 문구를 받는 쪽이 다시 print 하면 끝없이 돌던 것도 막음 (실기 스크립트에서 발견)
    - **학교·회사 로그인 Wi-Fi(Enterprise)를 외장으로 재기**: 지금은 이유를 알려 주고 건너뜀
      (`probe.profile_copy_problem`/`add_profile_problem`). 사용자 선호: **내장 저장소의 로그인 정보를 외장 프로필로
      직접 옮기기** (레지스트리의 사용자별 EAP 데이터, 공개 안 된 구조라 업데이트에 깨질 수 있음). 대안:
      `WlanSetProfileEapXmlUserData` (공식, PEAP-MSCHAPv2 XML, 하지만 매번 비밀번호 평문 입력이라 불편).
      외장(MediaTek USB) 드라이버는 WPA3-Enterprise 미지원이라 Smart-CAU·Smart-CAU_2.4G 는 어떤 방법으로도 안 됨
    - **진단 중 미리 재 두기** (외장): 진단이 켜져 있으면 외장이 후보를 조용히 재 둠 → 문제가 확정되면 바로 추천.
      가볍게 하려면 다운로드 측정 빼고 ping·DNS·TCP 만(몇 KB), 주기 길게 또는 원판정이 나빠질 때만,
      스캔은 외장만(내장 스캔은 RTT 를 튀게 함). **주의**: 외장이 같은 채널에서 트래픽을 내면 진단 중인 내장의 공유기
      RTT 를 올릴 수 있고, 배경 트래픽은 기본 경로 인터페이스만 세서(설계 결정 10) 진단이 그걸 혼잡·회선으로 볼 수 있음
      → 측정 시각을 events 에 남기고, 동결 실험 세션(`--phase`) 중에는 끄기
  - 나중에 테스트할 때 해 볼 것
    - **나쁜 후보 일찍 건너뛰기**: 연결 후 처음 1초 ping 이 명백히 나쁘거나 사전 점수가 1등보다 한참 낮으면 다운로드 생략
    - **갈아탄 뒤 확인·되돌리기**: 짧은 측정 신뢰도(wifi-bench)를 더 보고 정함. 지금까지(11/18, 집, 같은 공유기 5G·2.4G
      2개, 3라운드 x 2번): 3+2초 측정의 1등이 긴 측정(30+10초)과 6/6 일치, 점수차 평균 약 4.5 최대 14. 같은 네트워크의
      긴 측정 점수도 라운드마다 3~30 점 흔들림 → 짧은 측정 오차보다 네트워크 자체 변동이 큼. 점수가 비슷한 후보끼리는 아직 안 봄
    - **같은 회선인지 확인** (공인 IP 또는 traceroute 2~3번째 홉): 판정이 '회선 문제'일 때 같은 회선 후보를 빼는 용도.
      의미 있는 곳: 공유기·AP 가 여러 대인데 회선은 하나인 곳(BSSID 가 달라 `group_targets` 로 안 묶임),
      가게 Wi-Fi 옆에 통신사 무료 Wi-Fi·옆 가게·핫스팟이 같이 보이는 곳. 공유기 하나짜리 카페면 의미 없음
  - 학교 실기에서 본 것 (2026-11-19, 고치지 않음)
    - 점수가 비슷하면 판단이 흔들림: 같은 공유기 SSID 3개 48.4~48.9점, 한 번은 +0.5점으로 '갈아타기', 다음엔 '그대로'.
      min_gain 0 이라 측정 오차로도 갈아탐 (내장만이면 갈아탈 때마다 끊김)
    - 외부 ping 손실 20~33%: 3초 구간에 응답 6~10개뿐이고 2개가 빠짐. 따로 보낸 ping 은 1초·0.25초 간격 모두 16/16
      → 연결 직후 짧은 측정 구간의 문제로 보임, 원인 미확인. 모든 후보가 같아 순위는 안 바뀌지만 점수 차이를 줄임
    - 내장 첫 스캔에서 지금 연결된 공유기 1개만 나옴, 다시 스캔하니 17개
    - 다운로드 8~16Mbps (학교 제한 또는 측정 서버 영향, 확인 안 함)
  - 안 함: 측정 기록 쌓기 (SSID·시간대별 과거 점수)
- [x] **기준 목록에서 지우기** (2026-11-18): 시작 화면 표 오른쪽 × → 확인 → **숨기기**(`baselines.hidden=1`, `Engine.hide_baseline`).
      진짜로 지우지 않는 이유: 기준 행을 지우면 그 기준과 비교한 진단 세션의 `baseline_id` 가 NULL 이 되어(SET NULL) 개인 기준
      재생을 못 함 (예: 도서관·카페 기준은 라벨 없는 세션 32·34·39·40 의 개인 vs 고정 비교 근거라 '실험에 쓰임'에도 안 걸림).
      숨기면 시작 화면 목록·드롭다운·자동 선택·추천 이름에서만 빠지고(`list_baselines(visible_only=True)`), 재생·보고서·
      recompute·CLI `list`(표시 '화면 목록에서 지움')는 그대로. 실험에 쓰인 기준은 × 비활성화(툴팁) + Engine 도 거절,
      측정 중·시작 준비 중에도 거절. 같은 이름으로 다시 측정하면 교체 확인('예전에 목록에서 지운 기준') 후 다시 보임.
      되살리기 화면은 없음 (기록은 남아 있으니 필요하면 DB `hidden=0`)
- [x] **기준 이름 단순화** (2026-11-15, 설계 결정 2): 시간대·요일 선택(10c5650)은 취소하고 되돌림 → 자유 이름 + 추천 이름,
      시간대·요일은 자동 기록, 같은 Wi-Fi·가까운 시간대·최근 순 자동 선택(시작 화면 드롭다운), 실험에 쓰인 기준 교체 막기
      (지금 5개: 집-새벽/오전/오후-주말, 핫스팟-오후/저녁-주말), 2차는 `--baseline` 필수. 같은 이름 재측정 때 기록된 시간대·장소도 갱신.
      없는 기준 이름으로 진단하면 일반 기준값으로 조용히 가지 않고 오류. 판정·측정(동결 대상)은 그대로
- [x] 뼈대: 분석/판정/기준/저장/엔진/콘솔/재생/시뮬레이션, 테스트 14개 통과
- [x] **Windows 1일차 검증** (`probes/live.py` 상단 TODO) — 2026-11-13, 개발 노트북(Win11, Intel AX201)
  - [x] `ping -t` 파이프: 한 줄씩 바로 나옴. 응답 간격 평균 1.01초(0.98~1.04). 손실(타임아웃)이면 2초 간격
        → 손실이 많은 윈도우는 ping 개수가 줄어듦. 손실률 분모가 '보낸 개수'라 문제없음.
  - [x] netsh 에 `Rssi` 줄 있음, 위치 권한 없이 나옴. Rssi -35 / Signal 93% → % 환산 -53.5 로 약 18dB 차이
        → ~~실제 RSSI 우선 사용이 맞음~~ **정정 (2026-11-14, 1차 실험)**: 이 드라이버의 Rssi 는 가끔만 갱신된다.
        멀어지기 단계에서 신호 % 95→50~60, 수신 링크 1201→324Mbps 로 떨어지는 동안 Rssi 는 -39 에 고정.
        `WlanQueryInterface(wlan_intf_opcode_rssi)` 도 같은 값(`scratch/check_wlan_rssi.py`). 정지 상태 1일차 검증으로는 알 수 없었다.
        → 판정은 신호 % 환산값 (설계 결정 15). 기존 기준 2개는 `recompute-baselines` 로 다시 계산(rssi_med -34/-36 → -52).
  - [x] psutil pernic 키와 PowerShell InterfaceAlias 일치 (`Wi-Fi`).
  - [x] 인코딩: ping/netsh/powershell 은 OEM 코드페이지로 출력 → `live.ENC = "oem"`.
        콘솔이 아닌 stdout(리다이렉트·파이프)은 cp1252 라 한글 print 가 죽음 → `cli.force_utf8_stdio()`.
        `chcp 65001` 은 출력이 달라지지 않아 쓰지 않음.
  - [ ] **이 PC 는 영어 로캘**(표시 언어만 한국어, ACP 1252 / OEM 437)이라 ping·netsh 가 영어로 나옴.
        한국어 Windows 실기 확인은 아직 (`scratch/check_ping.py`, `check_cp949.py` 로 확인).
        **2026-11-18 발견**: 이 PC 로캘이 한국어(ACP/OEM 949)로 바뀐 뒤, 창 없이(CREATE_NO_WINDOW) 실행한 netsh 는
        한국어를 **UTF-8** 로, ping 은 cp949 로 내보낸다. 동결된 `live.run` 은 oem(949)로만 읽어서 `get_wifi()` 가
        SSID·Rssi 만 남고 신호 %·연결 상태·링크 속도를 잃는다. 또 한국어 netsh 의 대역 키는 '밴드'(파서는 '대역'만).
        probes/ 는 동결이라 안 고침 (실험 모듈 `probe_live.run` 은 UTF-8 먼저 시도). 고치려면 새 버전(config-v3)
- [ ] 실제 기준 측정 → 진단 콘솔 동작 확인 (집, 학교)
  - [x] 집 기준 `집-새벽-주말` 10분 측정 성공 (2026-11-14): 공유기 RTT p90 중앙값 12.2ms, 외부 47.1ms, RSSI -34, DNS 9.6ms, TCP 46.4ms
  - [x] 학교 Wi-Fi 는 ping 을 막지 않음 (사용자 확인). 설계 결정 9(ping 차단 → '모름'·TCP 대신)는 실측 기회가 없어 시뮬레이션·테스트로만 확인
  - [ ] 학교 기준 측정 + 진단 (집과 '평소 상태'가 다른 두 번째 장소 → 개인 기준 vs 고정 기준 실측 근거)
- [x] 외부 ping 차단 시 1.1.1.1 대체: 처음 15개 연속 실패 + TCP 성공이면 세션당 한 번 교체, 막힌 대상의 손실은 버리고
      `ProbeNote` → `sessions.note` 에 기록 (`live.py` 상단 설명, `tests/test_live_fallback.py`)
  - [x] 기준과 진단의 외부 ping 대상 일치 (설계 결정 14). 기존 DB 는 `Storage._migrate()` 가 ALTER TABLE 로 칸 추가
- [x] 실제 진단 관찰 (2026-11-14 새벽, 집, 세션 4)
  - [x] 다운로드 약 65Mbps 에도 RTT 그대로(빠른 회선) → '복합·불확실'로 오판 → 배경 트래픽만 높으면 정상으로 수정
  - [x] '내 트래픽 포화' 재현: 집 회선은 다운로드·업로드로도 안 참(재현 실패로 기록) → 핫스팟 대용량 다운로드로 재현 (세션 8·19·20)
  - [x] 공유기에서 멀어지기: 신호 % 50~60(≈ -70)까지 내려갔지만 RTT 정상 → 정상 + 신호 약함 경고가 맞는 답 (실험 1차)
- [x] **LLM 설명 실제 호출 확인** (2026-11-15, claude-haiku-5-5): `temperature: 0` 을 보내면 400(기본값이 아닌 sampling 값 거부)
      → 설명이 늘 기본 문구였음. temperature 제거, `effort: low`, `max_tokens` 2000(생각도 이 안에서 씀), `stop_reason`
      (max_tokens·refusal·빈 응답)도 실패로. 실패 이유는 `events.llm_error` + `explanation` 이벤트 `error`(콘솔에 표시).
      2차 판정 변경 3건(신호 약함·회선·내 트래픽 포화)의 저장된 요청으로 실제 호출 3/3 성공, 2~4초.
      **v1.4**: '내 트래픽 포화'를 다른 기기·통신사 탓으로 설명하던 것 → '배경 트래픽 = 이 노트북 자신의 사용량' 명시,
      목록 없이 5문장
- [x] 실험 모드 (`experiment`): 손으로 label/end 를 치다 빠뜨리는 문제 해결. 실험은 이걸로 한다
- [x] **실험 1차 (조정용)** — 2026-11-14 오전, 집, 세션 6 (`home_basic`, 기준 `집-오전-주말`)
  - 정상 3단계: 100%. 멀어지기: netsh Rssi 멈춤 때문에 처음엔 '재현 실패'로 보임 → 신호 % 로 보니 -70(재현됨)이지만
    공유기·외부 RTT 는 정상 → **신호만 약하고 성능은 정상인 경우 발견 → 규칙(신호 = 맥락 지표)과 정답 정의(기대 판정 '정상') 보완**
  - 업로드: 17Mbps(최대 44)에도 RTT 그대로 → 재현 실패. 이 집 회선은 업로드로도 안 참
  - 새 규칙 replay(75초 제외): 재현 실패 1구간 제외 60/60 (개인·고정 기준 같음. 이 실험에는 차이가 나는 단계가 없음)
  - 평가 방식 보완: 정답 정의를 판정 규칙에 맞추지 않고(순환 평가 방지) 멀어지기 단계에 허용 판정 목록
    [신호 약함, 정상+weak_signal]. 재현 조건은 신호 중앙값 ≤ -65 그대로 → 재현됨.
    새 규칙 replay 60/60(멀어지기 21/21), 실험 당시 실시간 판정(예전 규칙·멈춘 Rssi) 38/59 = 64%(멀어지기 0/21)
- [x] **핫스팟 실험 1차 (조정용)** — 2026-11-14 오후, iPhone 핫스팟, 세션 8 (`hotspot`, 기준 `핫스팟-오후-주말`)
  - 대용량 다운로드: 재현됨(외부 RTT p90 493ms, 나쁨 경계 99ms) → '내 트래픽 포화' 21/21. 처음으로 재현
  - 첫 정상 단계 7/21: **통제하지 않은 실제 회선 지연** (13:17:45~13:19:20, 노트북 트래픽 0.1Mbps 인데 외부 ping 300~650ms 몰림,
    외부 RTT p90 64→222ms, 기준 측정의 p99 110ms). 판정은 혼잡 5 → 회선 9. 라벨은 고치지 않고 그대로 둠
  - 전체 72%(실시간) / 73%(replay, 개인·고정 기준 같음. 핫스팟 평소 외부 64ms 가 일반 기준값 70ms 와 비슷)
  - 발견 1: 다운로드 시작 직후 '회선 문제' 약 30초 (트래픽 60초 평균이 RTT p90 보다 늦게 오름). 단계 사이·75초 제외 구간이라
    정확도에는 안 드러남 → **배경 트래픽을 1초 값 p90 으로** 바꿔서 해결 ('회선 문제' 없어지고 포화 확정 20초 빨라짐, 끝난 직후도 문제없음).
    기준 3개 recompute-baselines
  - 발견 2: 공유기 ping 하나(294ms)로 지터 3→16ms → '혼잡' 30초. 지터 계산 방식 비교(세션 4·6·8, `scratch/compare_jitter.py`):
    median/trim10 은 세션 8 의 혼잡 5개가 회선으로 바뀜(혼잡 7→0), 세션 4·6 은 변화 없음. 시뮬레이션 혼잡은 세 방식 모두 21/21
    (RTT·손실도 같이 올라서 지터만의 차이는 이 데이터로 못 가림).
    → **`jitter_method: trim10` 으로 결정** (2026-11-14). mean 은 이상치 하나에 민감했고(세션 8 실측: ping 하나 294ms 로
    지터 3→16ms, '혼잡' 30초), median 은 차이의 절반 이상이 커야 반응해서 진짜 혼잡에 둔감할 위험. trim10 은 10% 미만의
    튀는 값은 무시하고 넓게 퍼진 지터에는 반응. 기준 3개 recompute-baselines (공유기 지터 중앙값 집 5.6→4.3, 핫스팟 2.5→1.6)
  - 한계: 휴대폰 자체 트래픽(앱 동기화 등)은 노트북에서 안 보임 → '회선 문제'로 보임. 집에서도 다른 기기 트래픽은 마찬가지
- [ ] 다음 실험
  - [x] **집 혼잡 1차(조정용)** — 2026-11-14 오후, 세션 12 (기준 `집-오후-주말`, 5/5 완료)
    - 세션 10·11 은 실험자 실수(진행 착오)로 사용자 판단에 따라 삭제 (백업 `scratch/netdiag_backup_before_delete_s10_s11.db`).
      두 세션 모두 정확도 100% 여서 삭제가 결과를 좋게 만들지는 않음
    - 결과(75초 제외, 실시간·replay·고정 기준 모두): 81/81 = 100%. 정상 단계 오탐 0
    - 다른 기기 단계 판정 내역: 휴대폰 다운로드 → **'회선(통신사) 문제' 21/21**(외부 ping 손실 약 11%,
      공유기 ping 손실 0, 외부 RTT 는 56ms 로 거의 그대로 → 공유기 바깥에서 패킷이 버려짐).
      휴대폰 업로드 → 영향 없음 → 정상
    - **'Wi-Fi 혼잡·간섭'은 한 번도 안 나옴**: 휴대폰 트래픽으로 Wi-Fi 자체가 막히지는 않았다(공유기 RTT p90 12→19ms, 지터 4→5.5ms 정도).
      실측 혼잡 데이터는 여전히 없음 → 지터 방식의 '진짜 혼잡 민감도'는 실측으로 확인 못 함 (보고서 한계)
    - 지터 3방식 재비교(세션 4·6·8·12): 세션 12 는 세 방식 결과 같음. 차이는 세션 8(이상치 하나)뿐 → trim10 유지
    - 한계: other_traffic 재현 조건은 '노트북 트래픽이 낮은지'만 봐서 휴대폰이 실제로 얼마나 받았는지는 모름
  - (계획 기록) 집 혼잡 실험: `experiment --plan plans/home_congestion.json` (정상 3분 / 휴대폰 다운로드 3분 / 정상 2분 /
        휴대폰 업로드 3분 / 정상 2분). 실측 혼잡 데이터가 없어서 동결 전에 모음. 다른 기기 단계: 재현 = 노트북 트래픽이 낮은지,
        허용 판정 [Wi-Fi 혼잡·간섭, 정상, 회선(통신사) 문제] (회선이 빨라서 안 막히면 정상이 맞음).
        '회선(통신사) 문제'도 정답인 이유 (결과를 보기 전에 정함): 이 프로그램은 막힌 구간을 판정한다. 다른 기기가 인터넷 회선을
        채우면 실제로 막히는 곳은 공유기 바깥 구간이고, 노트북에서는 원인이 다른 기기인지 통신사인지 구분할 수 없으므로
        구간 판정으로서 정답으로 본다. 대신 '회선(통신사) 문제' 안내는 다른 기기 확인을 먼저 하게 바꿨다 (기본 문구, LLM 프롬프트 v1.3).
        끝나면 지터 3방식 다시 비교 → `config-v1` 태그
  - [ ] 휴대폰 핫스팟 2~3회 반복 (휴대폰 회선은 통제하지 않은 지연이 잦음)
  - [ ] 학교 도서관: 기준 측정 → `home_basic` 과 같은 실험 (두 번째 장소, 개인 기준 vs 고정 기준)
- [x] 조정 끝 → 동결, `git tag config-v1` (2026-11-14, 커밋 96d1bfc)
- [x] **비정상 종료 정리** (2026-11-15): 파이썬을 강제 종료하면 `ping -t` 자식이 남는 것 확인 → Job Object(`proc_guard.py`)로
      같이 끝나게 함 (강제 종료 실험으로 확인, 이름으로 ping.exe 를 죽이지 않음). 측정 중 꺼져 'running' 으로 남은 세션은
      Engine 시작 때 'aborted' + 메모 '비정상 종료' (마지막 측정이 2분 넘게 지난 것만, 측정값·라벨은 그대로). 세션 28 정리됨
- [ ] **실험 2차 (config-v1, `--phase 2` 로만)** → `python -m netdiag report` 로 최종 표
  - 먼저: 집과 핫스팟
    - [x] 집 `home_basic` — 2026-11-14 저녁, 세션 15·16 (커밋 62024dd 동결 확인 통과, 기준 `집-오후-주말`:
          저녁 기준이 없어 같은 Wi-Fi 의 오후 기준으로 자동 선택). 세션 13(26초, 실험자 중단)·14(31초, 핫스팟 연결 상태로 시작되어 중단)는
          평가 윈도우 없음. **2차 세션은 평가 윈도우가 없어도 삭제하지 않는다** (멈춘 이유는 세션 메모에)
      - 세션 16(5/5): 실시간 55/57 = 96%, 세션 15(4/5, 업로드 단계에서 멈춤): 51/51. 2차 합계 실시간 106/108 = 98%, 정상 오탐 0/67
      - 멀어지기: 두 번 모두 재현됨(신호 중앙값 -75, -76). **오답 2건은 경계값 부근 히스테리시스 지연(10초)**:
        세션 16 오답 2개(19:56:35~40)는 신호가 -74↔-76 으로
        '매우 나쁨' 경계(-75)를 오가는 동안 원판정은 '신호 약함'으로 바뀌었는데 확정 판정은 히스테리시스로 아직 '정상'이라,
        원판정 상세(신호 경고)를 쓰지 않는 평가 규칙상 '경고 없는 정상'으로 셈. 평가 방식은 동결이라 그대로 두고,
        화면만 보완: 원판정이 '신호 약함'이고 확정이 아직 '정상'이면 배너에 "⚠ 신호가 약해지고 있어요 (확인 중)",
        Wi-Fi 칸 '약해지는 중 (확인 중)' → 확정되면 '신호 약함' (ui/ 변경, 동결 규칙상 허용)
      - 업로드: 세션 16 은 48Mbps 에도 RTT 그대로 → 재현 실패 (집 회선은 업로드로 안 참, 1차와 같음). 세션 15 는 업로드 시작 전 멈춤
    - [x] 집 `home_congestion` — 2026-11-14 저녁, 세션 17 (5/5, 커밋 3717889 동결 확인 통과, 기준 `집-오후-주말`)
      - 실시간 79/79 = 100% (재생 81/81, 개인·고정 기준 같음), 정상 오탐 0. 다른 기기 단계 두 번 모두 재현됨(노트북 0.0/0.4Mbps)
      - 휴대폰 다운로드 → '회선(통신사) 문제' 20/20: 외부 ping 손실 27/153(약 18%), 공유기 손실 0, 외부 RTT 57ms(평소 47),
        공유기 RTT 13→20ms. 1차 세션 12 와 같은 양상 (공유기 바깥에서 패킷이 버려짐). 휴대폰 업로드 → 영향 없음 → 정상
      - 이번에도 'Wi-Fi 혼잡·간섭'은 안 나옴 (혼잡 실측 근거 없음, 동결 규칙의 한계 그대로)
      - 2차 합계(세션 13·15·16·17) 실시간 185/187 = 99%
    - [ ] 휴대폰 핫스팟 `hotspot` 2~3회 (핫스팟 기준은 시간대가 바뀌면 새로 측정)
      - [x] 1회차 — 2026-11-14 저녁, 세션 19 (3/3, 커밋 ef832f4 동결 확인 통과). 먼저 저녁 기준 `핫스팟-저녁-주말` 10분 측정(세션 18)
        - 실시간 50/50 = 100%, 재생 개인 기준 51/51, **재생 고정 기준 42/51 = 82%** ← **처음으로 개인 기준 vs 고정 기준 차이가 실측으로 나옴**
        - 대용량 다운로드: 재현됨 → '내 트래픽 포화' 21/21 (노트북 약 426Mbps·1초 최대 531Mbps, 공유기 RTT 30ms·외부 388ms)
        - 마지막 정상 단계: 외부 ping 이 대부분 45~60ms 인데 100~440ms 로 튀는 응답이 섞임(119개 중 16개) → 1분 p90 197ms.
          저녁 기준 측정에서도 같은 성질(100ms 넘는 응답 5.9%, p99 244ms)이라 저녁 기준의 외부 RTT 평소 범위가 넓음
          (p90 137ms, 나쁨 경계 205ms. 오후 기준은 p90 66ms). 개인 기준은 '이 시간대 핫스팟의 평소'로 보고 정상 9/9,
          고정 기준(일반 기준값 p90 70ms)은 '회선 문제' 9/9 로 오판
        - 해석 주의: 개인 기준이 넓은 만큼 이 시간대에는 진짜 지연에도 덜 민감해진다 (나쁨 경계 205ms). 같은 장소라도
          시간대에 따라 평소 상태가 달라서(오후 p90 66 → 저녁 137) 시간대별 기준(설계 결정 2)이 필요하다는 근거도 됨
      - [x] 2회차 — 2026-11-14 저녁, 세션 20 (3/3, 커밋 b627a25 동결 확인 통과, 기준 `핫스팟-저녁-주말`)
        - 실시간 49/49 = 100%, 재생 개인 기준 51/51, **재생 고정 기준 28/51 = 55%**
        - 대용량 다운로드(재현됨, 노트북 약 518Mbps): 공유기 RTT 평소 8 → 24ms(3배), 외부 99ms. **개인 기준**은 공유기 RTT 나쁨 경계가
          18ms 라 '내 트래픽 포화' 21/21. **고정 기준**은 일반 기준값(공유기 p90 15ms → 나쁨 경계 30ms, 외부 경계 105ms)이라
          못 알아채고 '정상(사용 중)' 17·정상 3 → 1/21. 지연이 낮은 회선에서 상대적으로 나빠진 것을 개인 기준만 잡은 사례
        - 마지막 정상 단계: 외부 100ms 넘는 응답이 다시 섞임(119개 중 12개, 1분 p90 최대 114ms) → 고정 기준은 '회선 문제' 3개 오판,
          개인 기준은 정상 9/9 (1회차와 같은 양상)
      - 핫스팟 2차 합계(세션 19·20): 실시간 99/99, 재생 개인 기준 102/102, 재생 고정 기준 70/102 = 69%
      - 2차 합계(세션 13·15·16·17·19·20) 실시간 284/286 = 99%
  - 나중에: 학교 도서관
    - [ ] 같은 방문에서 기준 측정(`baseline --name "도서관 저녁"`, 10분)과
          `experiment --plan plans/home_basic.json --phase 2 --baseline "도서관 저녁"` 을 이어서 1회
    - 도서관이 어려우면 **카페나 강의실처럼 평소 상태가 일반 기준값과 많이 다른 곳**으로 대체 가능.
      목적은 개인 기준 vs 고정 기준의 차이를 실측으로 보이는 것 (집·핫스팟은 평소 상태가 일반 기준값과 비슷해서 차이가 안 났음)
  - 2차 세션은 `sessions.note` 에 "2차(config-v1) @ 커밋" 이 남는다. report 는 이 표시로 1차/2차를 나눈다.
    결과를 보고 규칙·기준값·정답 정의를 바꾸지 않는다 (동결 규칙)
  - **2차는 같은 Wi-Fi 의 기준으로만** (2026-11-15): `experiment --phase 2` 는 시작 전에 지금 Wi-Fi 와 기준을 잰 Wi-Fi 를
    비교해서 다르거나, 기준이 없거나, Wi-Fi 에 연결되어 있지 않으면 시작하지 않는다 (`phase2_condition`, 세션도 안 만듦).
    report 는 2차 세션의 Wi-Fi 가 기준과 다르면 **'다른 Wi-Fi 기준 사용 = 실험 조건 위반'으로 통째로 빼고 이유를 적는다**
    (Wi-Fi 이름은 보고서에 안 씀). 지금까지의 2차 세션(13·15·16·17·19·20)은 모두 같은 Wi-Fi 라 빠진 세션 없음.
    계기: 세션 26·27(집 Wi-Fi 에서 핫스팟 기준으로 진단, 사용자가 화면을 쓰다 생김)은 2차 표시·라벨이 없어 원래 보고서 밖
  - report 는 Wi-Fi 바뀜·시계 점프(절전 복귀)로 실시간 판정이 처음부터 다시 시작된 세션을 표시한다 (정확도에서는 안 뺌).
    **재생은 이 초기화를 따라 하지 않는다**(측정값을 이어서 윈도우를 만듦) → 그 근처에서 실시간과 재생이 다를 수 있음 (보고서 한계).
    지금까지 라벨 있는 세션에는 해당 없음 (세션 14 는 Wi-Fi 바뀜 1번이지만 평가 윈도우·라벨 없음)
- [x] 화면 (PySide6 + pyqtgraph): 첫 실행 / 시작 화면 / 기준 측정 중 / 진단 화면 (목업 `docs/mockups/`, 캡처 `docs/screenshots/`)
  - **구간 그림** (2026-11-19): 예전 4칸(Wi-Fi 신호 → 노트북↔공유기 → 공유기↔인터넷 → DNS)은 화살표 때문에 지나가는 순서처럼
    읽혀서(신호가 별도 구간, DNS 가 인터넷 다음 단계처럼) 실제 구조대로 바꿈: [노트북] ─ Wi-Fi ─ [공유기] ─ 인터넷 회선 ─ [인터넷],
    첫 선 아래 '신호'·'응답', 둘째 선 아래 '응답'·'DNS 응답' (11-22: '주소 찾기 (DNS)' 에서 바꿈) (`widgets/segment_chain.py`, 아이콘 직접 그림).
    (11-22) 이름표의 상태 글자('정상'·'확인 중'·'이상')도 앞 글자와 같은 13px (굵게는 그대로, 15px 에서 줄임)
    (11-20: DNS 를 인터넷 아이콘 밑에 점선으로 매달았더니 혼자 아래·오른쪽으로 삐져나와 보여서 둘째 선 아래 두 번째 줄로.
    DNS 질의도 인터넷 회선을 지남. 좌우 두 줄씩 맞음)
    선 색: 문제 구간(이상·확인 필요)만 굵은 주황, 나머지(정상·앞 구간 영향·내 사용량 많음·신호 경고)는 회색, 모름은 회색 점선
    (11-20: 하늘색은 ping 막대만 씀. 사용량·신호 경고는 아래 이름표가 알려 줌). 상태 4개 계산은 `VM.segments` 그대로
    **ping 막대** (2026-11-19): 선 위 짧은 막대 = 실제 확인 신호(ping) 하나 (`SegmentChain.add_ping`, 진단 화면 tick 의
    PingResult). 장식용 타이머가 아니라 측정 결과에 묶여서 끊기면 막대도 안 옴. 공유기 ping 은 Wi-Fi 선만, 외부 ping 은
    두 선을 이어서. 답 없음 = 주황으로 마지막 선 중간에서 멈춰 흐려짐 (외부 ping 손실은 직전 공유기 ping 이 실패 중이면
    Wi-Fi 선에서 멈춤: 공유기까지 간 것처럼 그리지 않게). 속도 고정(선 하나 1초 = ping 간격, 천천히 출발·도착 ease.
    11-20: 0.5초는 휙 지나가 깜빡여 보여서 바꿈. ms 대로 그리면 오해). 막대가 있을
    때만 약 30fps, 진단 끝·새 진단 때 지움 (`pulse_states`·`pulse_done` 순수 함수 테스트)
    (11-20) '내 사용량 많음' 하늘색 선 위에서 같은 하늘색 막대가 묻혀 안 보였음 → 선을 회색으로(위), 막대는 늘
    하늘색(답 옴)/주황(답 없음) + 어두운 테두리(주황 선 위에서도 구분)
  - 구간 상태(칸 이름표): '이상' 칸은 판정 이름으로만 (신호 약함→Wi-Fi 신호 / 혼잡·내 트래픽·연결 끊김→노트북↔공유기 / 회선→공유기↔인터넷 /
    DNS→DNS). 내 트래픽 포화는 '이상' 대신 **'내 사용량 많음'** (11-20: 하늘색 → 주의 모양(주황 글씨·얇은 주황 테두리).
    배너는 주황 '문제'인데 이름표만 하늘색이라 어긋났음. 고장 '이상'(굵은 테두리)보다 한 단계 약하게).
    앞쪽 칸은 정상(모름), 뒤쪽 칸은 지표가 나쁘면 '앞 구간 영향'.
    복합·불확실은 근거 지표가 있는 칸만 '확인 필요', 정상 + 신호 경고는 Wi-Fi 칸 '약함 (영향 없음)'
  - [조치 후 다시 확인] = 같은 기준으로 새 진단 + 조치 전후 한 줄. 진단 중 기준 변경 = 확인 후 새 진단
    (11-20) 안내 카드 버튼: **[지금 불편해요] 는 화면에서 뺌** (누르면 DB `events` 에 user_mark 한 줄만 남고, 알림은
    '나중에 다시 볼 수 있어요'라 했지만 보여 주는 화면·보고서가 없었음. 쓰인 건 2번. `Engine.mark_discomfort`·콘솔 `mark` 는 그대로).
    [조치 후 다시 확인] 은 **확정 판정이 문제일 때만** 보임 (정상·판정 중이면 숨김, 고칠 게 없어서), 청록 기본 버튼
  - error / network_change / clock_jump / 버튼 확인은 위쪽에 잠깐 뜨는 알림, 시작 준비 중에는 버튼 비활성화 + '준비 중…'
  - offscreen(화면 없이)에서는 시스템 글꼴 목록을 못 읽어서 맑은 고딕·Consolas 파일을 직접 등록 (`theme.pick_font`)
  - **어두운 테마만** (2026-11-18, 사용자 결정): 진한 보라빛 남색 배경(`#0E0A1C`) + 카드(`#1A1330`), 강조·기본 버튼 청록(`#1595C2`),
    정상·현재 값 밝은 하늘색(`#38C6F4`), 문제 밝은 주황(`#FF9B5E`). 파랑/주황 원칙(빨강·초록 안 씀)은 그대로. 밝은 테마 옵션은 없음.
    색은 `ui/theme.py` 상수로만 (화면 코드에 색 코드 직접 쓰지 않기). 드롭다운 화살표는 `ui/assets/chevron_down.svg`.
    `styleHints().setColorScheme(Dark)` 로 Windows 제목 표시줄·기본 대화상자도 어둡게 (Qt 6.8+). `docs/screenshots` 다시 캡처,
    `docs/mockups` 는 밝은 설계 목업 그대로
    (11-21) **'AI 가 만든 화면' 느낌 줄이기** (사용자 결정): 보라빛 남색 → 보라기 없는 짙은 회색(배경 `#111214`, 카드 `#1A1B1F`,
    평소 범위 띠 회청색 `#283541`), 청록 강조는 채도 낮춤(`#2A8CB4`). 모서리 카드 18→10px, 버튼·입력 10→6px, 배너 14→10px.
    시작 화면 '진단 시작' 카드의 청록 테두리 없앰. 배지는 정상·모름이면 바탕 없는 흐린 글씨, 나쁨·많음만 각진 색 배지(4px).
    구간 이름표도 정상 쪽은 상자 없이 글씨만, 문제 쪽만 상자. 하늘색 = 데이터 선·정상, 주황 = 문제 원칙은 그대로
    (11-21) **밝은 테마로 바꿈** (사용자 결정, 위 '어두운 테마만'을 대신함): 카드 흰색 `#FFFFFF`, 바깥(페이지) 카드보다 약간 어두운
    밝은 회색 `#F2F3F5`, 글자 `#1B1D21`. 흰 바탕에서 읽히게 파랑 `#1E88C8`·주황 `#D9661A` 로 진하게, 버튼 `#1F7FB2`, 평소 범위 띠
    `#DCE8F2`, 문제 판정 구간 투명도 0.10. Windows 제목 표시줄·기본 대화상자도 밝게(`ColorScheme.Light`). ping 막대 테두리는 카드색.
    어두운 테마 값은 커밋 712160f 에. 모서리·배지 규칙(위)은 그대로
    (11-21) **상징색 = 남색 `#1F3A68`** (사용자 결정, 와인색은 빨강 계열이라 경고처럼 읽히고 주황과 헷갈려서 안 씀): 앱 아이콘·머리글 로고·
    기본 버튼·알림(`ACCENT`). 정상·그래프 선은 파랑 `#1E88C8`, 문제는 주황 그대로 → 남색 = 프로그램, 파랑 = 정상, 주황 = 문제
    (11-21) **노트북 크기 맞춤**: 창이 1360x920 고정이라 노트북(1920x1080, 125% 배율 → 쓸 수 있는 크기 1536x816)에서 아래가 화면 밖으로
    나갔음 → 처음 크기 = 쓸 수 있는 화면의 92% (최대 1360x920), 가운데 (`MainWindow._fit_screen`). 캡처는 1360x750 고정.
    글자·여백·그래프 높이 약 15% 줄임: 본문 14→13px, 큰 제목 30→24, 카드 제목 22→19, 큰 숫자 34→28, 판정 배너 제목 40→32,
    카드 안쪽 여백 28~48 → 20~34px, 큰 그래프 200~230 → 160~180px, 안내 카드 최소 240 → 224px, 큰 버튼 높이 56 → 44px
  - **그래프 접기 + 숫자 카드 작은 그래프** (2026-11-18): 큰 그래프 4개는 오른쪽 위 ˄/˅ 로 그래프만 접음(제목·배지·숫자·설명 줄은
    남음), 범례 줄 오른쪽 '그래프 모두 접기/펴기'(작은 그래프 포함). 접힌 상태는 `QSettings`(netdiag/netdiag-ui)에 기억
    (실제 실행만. 테스트·`--capture` 는 늘 펼침). 접혀도 측정값은 계속 모으고 그리기만 쉼.
    숫자 카드 아래 `widgets/sparkline.py`: 지터 = 판정마다의 1분 값(카드 숫자와 같음), 배경 트래픽 = 1초 값, TCP = 5초 값,
    점선은 카드 설명 줄과 같은 값(`VM.card_refs`: 지터 평소 p90, TCP 평소 중앙값, 트래픽 '많음 기준'). 판정 경계를 화면에서
    다시 계산하지 않는다. 손실률 2개는 선 대신 최근 ping 60개 칸 띠(응답 하늘색, 손실 주황)
    (2026-11-19) 숫자 카드도 배지 옆 작은 ˄/˅ 로 카드마다 접음 (예전엔 '모두 접기'로만). 작은 그래프 자리는 모든 카드 44px
    고정이라 펼친 카드끼리 높이가 같고 접은 카드만 짧아짐(위로 붙음). 예전 저장값 'small'은 카드 5개로 풀어 읽음
    (11-21) **카드마다 있던 ˄/˅ 9개 + '그래프 모두 접기' 링크 → 범례 줄 오른쪽 그래프 아이콘 버튼 하나** (`common.GraphToggle`,
    꺾은선 + 밑줄 직접 그림. 켜짐 = 옅은 파랑 바탕 + 파랑, 꺼짐 = 회색, 툴팁 '그래프 숨기기/보기'). 숨기면 큰 그래프 4개·작은 그래프 5개와
    범례가 한꺼번에 숨고 숫자·평소값·배지는 남음. `QSettings` 'diagnosis/graphs_hidden' 하나만 기억 (예전 카드별 'diagnosis/collapsed' 는 안 읽음).
    기준 측정 화면 그래프에 연결 안 된 ˄ 가 있던 것도 같이 없어짐. 큰 그래프 숫자 옆 '최근 1분 ·' 도 뺌 (네 그래프 반복) →
    ⓘ 굵은 줄 '지금: 최근 1분 중 느린 편의 응답 시간이에요'(RTT) / '최근 1분의 가운데 값이에요'(신호·DNS) (`VM.graph_detail`)
    (11-20) **큰 그래프 세로축**: 응답 시간 0~80ms·DNS 0~60ms 고정 → 평소 12ms 인 공유기 RTT 가 아래 1/4 에 눌려 보였음.
    위쪽 끝 = max(평소 p90 x 2.5, 보이는 3분 값 최대 x 1.25, 20) 을 10 단위로 올림 (`VM.graph_top`). 집 공유기 0~40ms.
    평소 범위 띠와 같은 기준 p90 만 쓰고 판정 경계는 다시 계산 안 함. 그래프마다 눈금이 다를 수 있음
    **신호 세기**도 (사용자 결정, 고정 -85~-45 안 대신): -90~-30 고정은 위쪽 1/3 이 늘 비었음(판정 신호값은 신호%/2-100 이라 최고 -50).
    위 = max(-45, 최대 + 3), 아래 = min(평소 중앙값 - 20, 최소 - 5) 을 5 단위로 (`VM.signal_range`). 집(-52.5) -75~-45,
    멀어지면 아래로 늘어남. 기준이 없으면 -85~-45. 작은 흔들림(±1~1.5dB)도 전보다 크게 보임
  - **지표 설명 ⓘ** (2026-11-18): 큰 그래프 4개·숫자 카드 5개 제목 옆 ⓘ 에 마우스를 올리거나 누르면 쉬운 설명
    (`text.METRIC_HELP`: 무엇을 재는지 + 나빠지면 무슨 뜻인지, 2문장). 아이콘은 직접 그림(`common.InfoIcon`).
    (2026-11-19) 그래프 제목 아래 회색 줄('노트북 ↔ 공유기 · 1초 간격' 등)은 글씨가 많아 없애고 ⓘ 아래 흐린 글씨
    '재는 방법: …'으로 옮김 (`text.METRIC_HOW`, 숫자 카드·기준 측정 화면 그래프도 같게). 외부 대상이 1.1.1.1 로 바뀌면
    툴팁도 바뀜. 예전 'netsh 신호(%) → dBm 환산'은 v3 부터 netsh 를 안 써서 틀린 설명이었음
    숫자 카드 줄도 '평소 …' 비교 하나로 짧게: 손실률 '60개 중 4개 손실'은 ⓘ 의 굵은 줄 '지금: 최근 1분 동안 …'으로,
    외부 손실률 '기준 +4%p 미만'은 ⓘ 의 "평소보다 4%p 이상 많아지면 '나쁨'이에요"(값은 thresholds.json)로,
    배경 트래픽의 '최근 1분 ·'은 뺌 (`VM.cards` 의 `detail`, `InfoIcon.set_detail`)
    (11-20) 카드 이름 '내 배경 트래픽' → **'내 기기 트래픽'** ('배경'은 뜻이 안 와닿음, '내 트래픽 포화'와 이어짐),
    'TCP 연결 (보조)' → **'TCP 연결'** ('(보조)'는 개발용 표시. 외부 ping 대신 쓰인다는 건 ⓘ 에)
    내 기기 트래픽 배지는 '나쁨/매우 나쁨' 대신 **'많음/매우 많음'** (주황 글씨·회색 바탕 `BADGE['usage']`, `T.USAGE_KO`).
    사용량이 많은 건 그 자체로 나쁜 게 아님 (판정도 맥락 지표). 단계(3 / 10Mbps)는 판정 그대로
  - **확신도 → 근거** (2026-11-20): 배너 아래 줄·판정 기록의 '확신도 높음/보통/낮음' → **'근거 충분/보통/적음'**
    (`T.confidence`). '정확도'는 실험에서 잰 '맞은 비율'(보고서 99%)이라 쓰지 않음. 판정의 확신도 계산은 그대로
  - **판정 화면 이름** (2026-11-20): '회선(통신사) 문제'는 화면에서 **'인터넷 회선 문제'** (`T.verdict_name`, 배너·판정 기록·
    그래프 라벨·조치 전후 줄·시작 화면 최근 진단). 다른 기기가 회선을 채운 경우도 이 판정이라 통신사 탓으로 단정하지 않게.
    판정 이름 자체(analysis, 정답 라벨·허용 목록·보고서·콘솔)는 그대로 '회선(통신사) 문제' → 보고서에 '화면 표시는 인터넷 회선 문제'라고 적을 것
  - **안내 문구 줄임** (2026-11-20): `explain/fallback.py` 판정별 문구를 2~3문장으로 (무슨 일인지 한 문장 + 해 볼 일).
    회선 문제는 다른 기기 먼저 → 없으면 통신사 순서 그대로, NIA 품질측정 안내는 뺌. 복합·불확실의 '아래 비교표' 말은
    화면에 없는 표라 뺌. 테스트가 2~3문장인지 확인
  - **'기준점'** (2026-11-20): '기준'만으로는 '판단 규칙'처럼 읽혀서 제목을 '기준점'으로 ('기준 데이터'로 했다가 딱딱해서 같은 날 바꿈).
    시작 화면 '새 기준점 측정', '저장된 기준점', 오른쪽 위 '기준점 N개'(첫 실행 화면도). 짧은 곳('비교 기준', '기준 측정' 버튼)은
    그대로 (같은 말 줄기). '기준값'은 '일반 기준값'(고정값)과 헷갈려서 안 씀.
  - **새 기준점 측정 화면** (2026-11-20): 단계 표시 '① 기준점 등록 — ② 불편할 때 진단'은 처음 실행에만 (시작 화면에서
    들어오면 숨김, '← 처음 화면으로'는 남음). 입력칸 '기준점 이름'. 장소 버튼(집·도서관·카페·강의실) 삭제 (추천 이름과 겹치고
    네 곳뿐). **같은 이름 안내**: 추천 이름이 이미 있는 이름일 수 있어서(추천은 '장소 + 시간대'뿐) 입력칸 바로 아래 한 줄
    (`VM.name_hint`, 메인 창이 `baseline_overview` 로 이름·실험 여부를 넘김): 있으면 "같은 이름이 있어요. 측정이 끝나면
    예전 기록이 바뀌어요", 실험에 쓰인 기준점이면 주황 "실험에 쓰인 기준점이라 다른 이름을 써 주세요" + 측정 버튼 비활성화.
    '측정하는 동안' → '주의 사항'(두 줄, '다른 일은 해도 괜찮아요' 줄 삭제). 버튼 '기준 측정 시작 10:00' →
    '측정 시작 · 10분'('10:00'은 시각처럼 읽힘, `T.span`), 시작 화면 카드 버튼 '기준 측정 10:00' → '새로 측정하기'
    (누르면 이 화면으로 가기만 함). 같은 날 추천 이름 미리 채우기도 없앰 (설계 결정 2 참고: 빈칸에서 시작, 들어올 때마다 비우고 커서)
    표 열 '측정' → '측정 시각', 칸의 '· 10분'은 늘 같아서 뺌
    (11-20) 시작 화면 '새 기준점 측정' 카드 설명에서 '(실험에 쓰인 기준은 바뀌지 않아요)' 삭제 (개발용 말. 막는 기능·이름 칸 안내는 그대로)
    (11-20) 시작 화면에서 들어온 새 기준점 측정 화면 제목 '이 장소의 평소 상태를 새로 등록해요' → **'새 기준점 측정'** (카드 이름과 같게,
    머리글 작은 글씨 '새 기준점 측정'은 겹쳐서 숨김). 처음 실행 제목('먼저 이 장소의 평소 상태를 등록해 주세요')은 그대로. 설명 '이 기준과' → '이 기준점과'
    DNS 실패율(`dns_fail_pct`)은 판정 지표지만 화면에 숫자로는 없음 (DNS 그래프의 주황 눈금·DNS 칸으로만 보임.
    DNS 그래프 배지는 응답 시간만 봐서 실패율만 나쁠 때 판정과 어긋날 수 있음: 사용자가 나중으로 미룸)
  - **진단 화면 순서** (2026-11-18): 판정 배너(결론) → **안내 + 판정 기록**(할 일) → 그래프·지표(근거).
    설명 카드 제목 '무슨 일이 일어나고 있나요' → **'안내'**, 옆 작은 글씨는 안내를 만든 시각만 (LLM 구분 없앰).
    판정 기록 높이는 안내 카드(최소 240px)에 맞추고 넘치면 카드 안에서 스크롤 (기록이 쌓여도 아래가 안 밀림).
    `docs/mockups/③` 은 예전 순서(설명이 맨 아래) 그대로: 구현하며 바꿈
  - **이름·아이콘** (2026-11-18, 사용자 결정): 프로그램 이름 '기준 비교 네트워크 진단기' → **'기준 비교 네트워크 진단'**
    (화면 제목·창 제목·CLI 도움말·README·이 문서). 앱 아이콘은 심박선 → 청록 둥근 사각형 안 흰 Wi-Fi 부채꼴
    (`common.paint_app_icon`, 직접 그림). 같은 그림을 창·작업 표시줄 아이콘으로도 (`app_icon()`, AppUserModelID 'netdiag.ui').
    `docs/mockups/` 와 `docs/architecture.svg`(사용자 파일)에는 예전 이름·아이콘이 남아 있음
    (11-21) **앱 아이콘 → 사용자가 준 그림**: 남색 둥근 사각형 안 흰 파형(평소 선에서 튀었다 돌아옴) + 아래 기준선 + 가장 튄 곳에서
    기준선까지 점선 ('평소와 비교'). 그림 파일을 넣지 않고 좌표로 직접 그림 (`common.ICON_PULSE`, `paint_app_icon`). 24px 미만은 점선 빼고 선 굵게
    (11-22) 아이콘을 사용자가 준 두 번째 그림으로 (점선 없음, 파형 모양·위치 바뀜). 진단 시작 버튼 아이콘 ▷ → 채운 ▶ (`line_icon('play')`)
    (11-21) **창 바깥을 직사각형으로** (사용자 결정 'A: 기본 창 다듬기', Acrylic 처럼 제목 표시줄을 직접 그리는 B 는 창 끌기·붙이기·크기 조절을
    다시 만들어야 해서 안 함): Windows 11 제목 표시줄 색을 머리글과 같은 흰색 + 각진 모서리(`ui/winframe.py`, DwmSetWindowAttribute,
    Windows 10·다른 OS 는 그대로). 머리글은 둥근 카드 → 창 가로 끝까지 붙은 흰 띠 + 맨 위 3px 남색 줄, 스크롤 영역 위에 고정
    (`Header` = QFrame #appbar, 화면마다 `lay.insertWidget(0, header)`). 캡처는 머리글과 스크롤 내용을 이어 붙여 저장
    (11-21) **제목 표시줄을 앱이 직접 그림** (사용자 결정 'B', 빈 제목 표시줄 줄이 위 여백을 키워서): Windows 에서 FramelessWindowHint +
    `winframe.enable_custom_frame`(캡션·두꺼운 테두리 스타일 되살림 → 그림자·최소화 애니메이션·가장자리 붙이기·Win+방향키, DWM 프레임 1px)
    + `MainWindow.nativeEvent`: WM_NCCALCSIZE=0(창 전체가 앱 화면), WM_NCHITTEST(가장자리 6px = 크기 조절, 머리글 빈 곳 = 끌기·
    더블클릭 최대화, 머리글 안 버튼·드롭다운 = 앱), WM_NCACTIVATE(옛 제목 표시줄 안 그림). 머리글 오른쪽 위 창 버튼
    (`common.CaptionButton` 46x32, 닫기 hover 는 Windows 관례 빨강). 최대화 때 테두리 두께만큼 안쪽으로 띄움(`frame_thickness`).
    없는 것: 최대화 버튼 위 Windows 11 배치 메뉴. 실제 창 확인: 머리글 HTCAPTION·닫기 버튼 HTCLIENT·왼쪽 가장자리 HTLEFT·
    모서리 HTBOTTOMRIGHT, 최대화 -9,-9 + 안쪽 7px, 이전 크기로 복귀. 다른 OS 는 기본 창 그대로. 앞의 A(제목 표시줄 색·hide_caption)는 대신함
    (11-22) 머리글 위 여백 10 → 20px (창 버튼 줄 바로 아래에 붙어 보여서)
    (11-21) 머리글의 남색 줄을 위쪽 → 아래쪽으로 (3px, 아래 회색 경계선 대신. 제목 표시줄과 머리글이 한 덩어리로 이어지게)
    (11-21) 제목 표시줄의 아이콘·제목 글자도 숨김 (바로 아래 머리글과 겹쳐서, `winframe.hide_caption` = SetWindowThemeAttribute
    NODRAWCAPTION·NODRAWICON·NOSYSMENU). 창 제목은 그대로라 작업 표시줄·Alt+Tab 이름은 나옴. 제목 표시줄 아이콘 클릭 창 메뉴는 없어짐
    (11-21) 머리글 오른쪽 '기준점 N개' 삭제 (시작 화면·첫 실행) → 시작 화면 '저장된 기준점' 표 제목 줄 오른쪽 끝 '총 N개' (흐린 글씨, 0개면 숨김)
    (11-21) **시작 화면을 패널 기반으로** (사용자 목업): 카드 대신 흰 바탕 + 얇은 회색 구분선. 위쪽 진단 시작(70%) | 새 기준점 측정(30%)
    (세로선, 창 크기가 바뀌어도 7:3), 가로선 아래 창 가로 전체의 저장된 기준점 표. 일치 안내는 진단 시작 패널 안으로 옮기고
    **초록**(연한 초록 바탕·초록 1px 테두리·채운 체크, `theme.GREEN*`. 파랑/주황 원칙의 예외: 이 안내 하나만, 사용자 결정).
    버튼 아이콘 ▷·+ 직접 그림(`common.line_icon`). 표 제목 줄 오른쪽 'N개' + **기준점 이름 검색**(보이는 줄만 거름, `VM.filter_rows`,
    검색 중 'M / N개', 결과 없음 안내). 표 머리 줄 옅은 회색 바탕, 숫자 칸은 고정폭 글꼴 대신 본문 글꼴. 진단 시작 설명은
    '선택한 기준점과…' (이름은 안내 줄·드롭다운에), 일치 안내 문구 '현재 네트워크와 일치하는 기준점: <이름>' (Wi-Fi 이름은 머리글에) (11-22: 이름도 같은 글씨 크기)
    (11-21) 즐겨찾기 ★ 켜짐 색 하늘색 → 남색(상징색). **표 줄을 누르면 진단 시작 패널의 비교 기준이 그 기준점으로** (`HomeScreen.pick_baseline`,
    별·× 는 각자 동작). 고른 줄은 옅은 남색 바탕(`SELECT_SOFT`, '현재 위치' 줄은 그대로 하늘색), 드롭다운으로 골라도 같이 표시
    (11-22) 줄을 누른 뒤(표에 초점) 또는 검색창에서 **↑/↓ 로 고른 줄 이동** (`HomeScreen.move_selection`, 검색으로 거른 줄 안에서,
    페이지를 넘어가면 그 페이지로). 비교 기준 드롭다운도 같이 바뀜
    (11-22) 표 아래 '최근 진단: … · 판정 …' 줄 삭제 (`Engine.recent_diagnosis` 는 그대로)
    (11-22) 비교 기준으로 **다른 Wi-Fi 에서 잰 기준점**을 고르면(드롭다운·표 클릭·↑/↓) 드롭다운 아래 주황 ⚠ 주의 한 줄
    ('…다른 네트워크에서 측정되었습니다. 비교 결과 해석에 주의하십시오.', `VM.other_wifi`). 지금 Wi-Fi 나 잰 Wi-Fi 를 모르면 안 띄움
    (11-22) **Wi-Fi 정보를 계속 따라감**: 예전엔 앱을 켤 때 한 번만 조회해서 Wi-Fi 를 바꿔도 머리글·일치 안내가 그대로였음 →
    Windows WLAN 알림(`netwatch.WlanWatcher`: 연결 완료·끊김·공유기 이동)이 오면 바로 + 30초마다(신호 세기) `request_network_info`.
    알림을 못 쓰면 5초 주기. 측정·시작 준비 중에는 안 함 (측정 중 Wi-Fi 변경은 Engine 이 감지). 알림 콜백은 깃발만 세우고 화면 스레드
    펌프가 처리(`Controller._check_network`). 표시 내용이 같으면 다시 안 그림(보던 페이지·검색·고른 기준 유지).
    진단 중 Wi-Fi 가 바뀌면 진단 머리글 Wi-Fi 이름도 바꿈. 실제 실행만 켜짐(테스트·캡처 X). probes/ 는 동결이라 따로 모듈.
    실제 전환(012345_5G → 012345)에서 알림은 왔지만 새 연결의 경로가 잡히기 전이라 첫 조회가 'Wi-Fi 없음'으로 남았음 →
    알림 뒤 12초 동안 2초마다 다시 읽음(`NET_SETTLE_SEC`/`STEP`), 그동안의 'Wi-Fi 없음'은 머리글 'Wi-Fi 확인 중…'(안내는 안 바꿈).
    문구 겹침도 고침: 'Wi-Fi · Wi-Fi 연결 확인 실패' → 'Wi-Fi 연결 없음', '현재 네트워크(현재 네트워크)와…' → 'Wi-Fi 에 연결되어 있지 않아…'
  - **진단 화면도 패널 기반** (2026-11-22, 사용자 결정): 위쪽(판정 띠, 안내 | 판정 기록)은 카드 대신 흰 면 + 얇은 구분선,
    아래 지표(큰 그래프 4개·숫자 카드 5개)는 회색 바탕 위 카드 그대로. 판정 배너는 창 가로 전체의 색 띠(아래 경계선만).
    **머리글 오른쪽에 있던 비교 기준·진단 시간·진단 중지(+ 시뮬레이션 상황)를 판정 띠 맨 위 줄 오른쪽으로** (`VerdictBanner.add_control`):
    머리글은 시작 화면과 같이 로고·Wi-Fi·창 버튼만. 안내 | 판정 기록은 7:3 + 세로선 (`#plainpanel`)
    (11-22) 조작 줄을 판정 띠 **맨 아래 줄 오른쪽**으로 (위에 두니 구간 그림과 붙어 보였음). 구간 이름표(신호·응답·응답·주소 찾기)는
    다시 **흰 카드** (흰 바탕·1px 테두리·모서리 8px·여백 크게, 글씨 13/15px). 문제 칸은 지금처럼 주황 카드
    (11-22) 구간 그림(아이콘·선) + 이름표 4개를 **흰 카드 하나**로 묶음 (`#chaincard`). 안쪽 이름표는 테두리 없는 옅은 회색 칸,
    문제 칸만 주황 바탕·테두리. 판정 중 띠 바탕은 흰색 → 옅은 회색(카드가 뜨게)
    (11-22) 안쪽 이름표를 옅은 회색 → **흰 칸 + 옅은 테두리** (사용자 결정). 조작 줄은 구간 카드 바로 아래, **카드와 같은 너비**
    (비교 기준 드롭다운이 남는 너비를 차지, `add_control(stretch=1)`)
    (11-22) 판정 띠 바탕도 **흰색** (예전: 정상 옅은 파랑·문제 옅은 주황·판정 중 옅은 회색). 상태는 제목 색(파랑/주황)과
    구간 카드의 주황 칸으로만 보임. 아래 경계선은 회색
    (11-22) **판정 이름만 상자 안에** (사용자 결정, 패널 전체를 묶지 않음): 가운데 정렬, 상태 색 2px 테두리 + 옅은 바탕
    (정상 파랑·문제 주황·판정 중 회색, `verdict_banner.BOX`), 최소 너비 220px. 근거 문장은 상자 아래 그대로
    (11-22) 조작 줄(비교 기준·진단 시간·진단 중지)을 구간 카드 아래 → **판정 패널 왼쪽 아래**로 (왼쪽이 비어 보였음, 아래 끝이
    구간 카드와 맞음). 드롭다운이 남는 폭 차지(최소 160px). 시뮬레이션 상황은 그 위 따로 한 줄. (안내를 왼쪽으로 옮긴 안은 되돌림)
    (11-22) 구간 카드·이름표 테두리를 한 단계 진하게 (`BORDER` #E3E5E9 → `LINE` #CFD3D9)
    (11-22) 판정 상자·근거 줄을 왼쪽 칸 **가운데**(가로·세로, 조작 줄 위 공간의 중앙)로, 조작 줄 위에 **가로 구분선**
    (11-22) 그래프 범례를 지표 영역 **맨 아래**(숫자 카드 아래)로. 그래프 숨기기 버튼은 위(그래프 바로 위 오른쪽)에 그대로
    (11-22) 큰 그래프 4개를 **가로형 카드**로 (사용자 참고 이미지): 왼쪽 칸(210px)에 이름·ⓘ·배지·큰 숫자·'평소 …'/'보통 … 이하' 두 줄,
    오른쪽에 낮고 넓은 그래프(높이 112px). 카드 높이 약 340 → 140px, 2×2 그대로 (`MetricGraph(horizontal=True)`). 기준 측정 화면은 세로형 그대로
    (11-22) **그래프 숨기기 버튼 삭제** (사용자 결정): 그래프는 늘 보임. 예전 저장값 'diagnosis/graphs_hidden' 은 안 읽음 (`GraphToggle` 삭제)
    (11-22) **지표 상태 배지 삭제 → 큰 숫자 색** (사용자 결정, 9개 카드 모두): 정상 검정, 나쁨·많음 주황, **매우 나쁨·매우 많음 빨강**
    (`theme.RED`, 파랑/주황 원칙의 두 번째 예외), 모름 회색 (`VM.value_color`). 테두리 등 덧붙임 없음. 배지가 빠진 만큼 가로형 카드
    왼쪽 칸 210 → 165px (그래프가 왼쪽으로 넓어짐). 판정 단계(나쁨/매우 나쁨 계산)는 그대로
    (11-22) 그래프 세로축 눈금 칸을 36px 로 고정 (눈금 글자 길이 차이로 카드마다 그래프 시작 위치·너비가 달랐음), 가로형 카드 안쪽 여백 줄임
    (11-22) 가로형 카드 왼쪽 글자 칸 위 여백 +7px (이름·숫자가 카드 위에 붙어 보였음)
    (11-22) 그래프 가로 더 늘림: 왼쪽 글자 칸 165 → 140px (가장 긴 'Wi-Fi 신호 세기 ⓘ' 에 맞춤), 세로축 칸 36 → 32px
    (11-22) 지표 영역 맨 위에 구역 제목 **'측정 지표'** + 오른쪽 작은 회색 '최근 3분' (판정 기록 제목과 같은 크기)
  - **왼쪽 바** (2026-11-22, 사용자 결정): 머리글(창 전체에 하나, 화면마다 있던 것을 합침) 아래 왼쪽에 76px 바
    `widgets/nav_rail.py`: **홈 / 진단 / 기준점** + 맨 아래 **설정 톱니바퀴**(아직 아이콘만, 누르면 '설정은 준비 중입니다.' 알림.
    나중에 라이트/다크 모드·언어를 넣을 생각). 아이콘(집·파형·위치 핀·톱니) 직접 그림 + 아래 글자, 고른 칸 옅은 남색 바탕 + 남색.
    탭 → 화면 (`MainWindow.go`): 홈 = 진단 시작 + 저장된 기준점 표 ('새 기준점 측정' 패널은 뺌, 진단 시작 패널 최대 860px 왼쪽 정렬) /
    진단 = 진단 중이면 진단 화면, 아니면 **대기 화면**(`screens/diagnosis_idle.py`: 그림 + 설명 + 비교 기준 + [진단 시작].
    드롭다운은 홈과 같은 목록·같은 선택) / 기준점 = 이름 입력(①), 측정 중이거나 끝난 결과를 아직 보는 중이면 측정 화면
    (다른 탭으로 가면 결과는 접고 다음엔 이름 입력부터). ①의 '← 처음 화면으로' 는 바가 대신해서 뺌, 측정 결과 버튼 '처음 화면으로' → '홈으로'.
    **측정은 한 번에 하나** (Engine 하나): 진행 중인 칸에 파란 점, 진단 중에는 기준점 측정 시작·'기준점 없이 진단'을 막고 이유 한 줄,
    기준점 측정 중에는 홈·대기 화면 진단 시작을 막음. 진단 중 홈 버튼은 '진단 화면 보기'(새 진단 없이 화면만).
    **측정값(tick)은 보고 있는 탭과 상관없이 진행 중인 화면으로** (예전엔 보이는 화면에만 넘겨서 탭을 오가면 그래프가 비었을 것).
    진단 중지 → 진단 탭 대기 화면 (예전엔 시작 화면). 기준 측정 화면의 머리글 '● 측정 중 mm:ss' 는 빼고(진행 바·바의 점),
    네트워크 줄은 '저장될 이름' 옆으로. 캡처는 머리글 + 바 + 스크롤 내용을 이어 붙임 (`05b_diagnosis_idle` 추가)
    (11-22) '기준점' 칸 아이콘 위치 핀 → **클립보드 + 목록** (사용자 그림). **새 기준점 측정 화면도 패널 기반** (홈과 같은 모양):
    흰 면, 위 = 단계 표시(처음만)·제목·설명·지금 네트워크 / 가로선 / 아래 = 이름 입력·측정 시작(70%) | 주의 사항(30%), 이름 칸 최대 640px.
    **기준점 측정 화면**: 제목 '평소 상태 측정 중' → **'기준점 측정 중'**, 그래프 2개(세로형) → **진단 화면과 같은 '측정 지표' 영역**
    (`widgets/metrics_panel.py` `MetricsPanel` 을 진단 화면과 같이 씀: 가로형 그래프 4개 + 숫자 카드 5개 + 범례).
    아직 기준이 없어 '평소 …'·'보통 …' 줄, 평소 범위 띠, 작은 그래프 점선, 범례의 평소·판정 항목은 없음, 숫자는 검정(판정 안 함).
    숫자는 Engine 이 기준 측정 중에도 5초마다 보내는 **`baseline_window`**(진단과 같은 `window_stats`·60초 윈도우, 표시용:
    저장 안 하고 기준 계산(baseline/, 저장된 측정값으로 따로)과 무관, 실패해도 측정은 계속). engine.py 는 동결 대상 아님
    (11-22) **모든 창 모서리 각지게**: 확인 대화상자('측정 중' 등)·드롭다운 목록·툴팁 같은 작은 창도 Windows 11 둥근 모서리 대신 직각
    (`winframe.square_corners` + 앱 전체 이벤트 필터 `SquareWindows`, `make_app` 이 Windows 에서만 설치). 처음엔 Show 이벤트 순간에
    불러서 실제로는 둥근 모서리 그대로였음 (창이 아직 화면에 안 올라와 DWM 이 무시) → 이벤트 직후(QTimer 0)에, 보일 때마다 적용.
    실제 '측정 중' 대화상자·드롭다운 목록을 화면 캡처로 직각 확인
    (11-22) **판정 이름 상자 없앰 → 아이콘 + 큰 글씨** (사용자 결정, 상자가 'AI 가 만든 화면' 같아서, `verdict_banner.VerdictIcon`):
    판정 중 = 도는 파란 원호 + 검정 '판정 중' + 흐린 한 줄 '평소 상태와 비교할 측정값을 수집하고 있습니다.'(남은 초 표시 삭제),
    정상 = 초록 동그라미 체크(초록은 일치 안내에 이은 예외) + 파랑 '정상', 문제·복합 = 주황 삼각형 + 주황 판정 이름 (사용자가 준 그림은
    판정 중·정상 두 개, 문제도 같은 방식으로 맞춤). '현재 판정' 글씨는 판정과 상관없이 늘 회색(판정 중일 때 색)
    (11-22) **주황 양 줄이기** (사용자 결정, 빨강으로 바꾸는 안 대신: 빨강은 '고장'처럼 읽히고 '매우 나쁨' 숫자색과 겹침):
    판정 이름·아이콘만 굵은 주황. 구간 선은 문제 구간도 2px(굵은 3px 대신) 주황, 선 이름(Wi-Fi·인터넷 회선)은 늘 회색,
    구간 이름표 '이상'·'확인 필요'·'내 사용량 많음'은 흰 칸 + 보통 테두리에 상태 글자만 주황 (주황 바탕·굵은 주황 테두리 없앰, `theme.TONES`)
    (11-22) **홈 '진단 시작' 가운데 정렬** (사용자 결정): 제목·설명·버튼 가운데, 일치 안내 상자와 '비교 기준' 줄은 **같은 너비 620px**
    (열 너비 끝까지 늘어나던 것 대신. 상자를 글 길이에 맞춰 줄였다가 드롭다운과 길이를 맞추기로 바꿈). 상자 안의 아이콘·글은
    왼쪽 정렬 (사용자 결정), 길면(다른 시간대·다른 Wi-Fi) 상자 폭에 맞춰 줄바꿈.
    (11-22) **창 최소 가로 = 내용이 잘리지 않는 가장 좁은 폭** (`MainWindow._fit_min_width`: 화면마다 스크롤 내용의 최소 폭 중 최대 +
    왼쪽 바 + 세로 스크롤바, 지금 약 1,107px). 예전엔 약 510px 까지 줄어서 1,080px 아래부터 진단 화면 오른쪽(구간 그림·그래프)이 잘리고
    가로 스크롤이 생겼음. 진단 화면 비교 기준 드롭다운(긴 이름은 글자 줄임)·'● 진단 중' 시간 칸은 폭을 고정해 실행 중에 최소 폭이 안 늘어남.
    노트북 화면 절반(약 768px)에 붙이면 창이 화면보다 넓어지는 한계 (좁을 때 배치 바꾸기는 안 함)
    (11-22) **처음 켤 때 가로도 최소 폭** (사용자 결정, 화면의 92%·최대 1360 대신), 세로는 그대로 화면의 92%(최대 920), 화면 가운데. 캡처는 1360x750 그대로
    (11-22 저녁) **좁은 창 배치** (q09009 결정 '결과 위주로 보여 주고 근거는 펴서 봄', 위 '좁을 때 배치 바꾸기는 안 함'을 대신함.
    팀원 결정 '그래프는 늘 보임'은 넓은 창에서 그대로): 창 너비가 넓은 배치가 잘리지 않는 폭(`wide_width`, 지금 약 1,056px)보다 좁으면
    좁은 배치, 이상이면 예전 배치 (`MainWindow.resizeEvent` → 화면마다 `set_compact`). 창 최소 폭 = 좁은 배치 최소 폭(약 589px),
    **처음 켤 때는 780px**(`COMPACT_OPEN_W`, 사용자: 최소 폭은 너무 좁고 길쭉해 보임) → 처음엔 좁은 배치. 배치가 바뀌어도 최소 폭이 그대로라
    경계에서 왔다 갔다 하지 않음.
    - 진단 화면: 판정 → 조작 줄 → 구간 카드 → 안내 → 판정 기록(고정 높이 210, 넘치면 스크롤) → 측정 지표를 세로로 (QBoxLayout 방향만 바꿈)
    - 측정 지표(`MetricsPanel.set_compact`): 그래프 1열·카드 2열, **처음엔 접힘** + 머리줄 '펼치기/접기' 버튼 + 한 줄 요약
      (`VM.metrics_summary`: '평소보다 나쁨 N개: 지표 이름…' 주황 / '모든 지표 평소 범위 내' / '내 기기 트래픽 많음'(사용량만 많으면 주황 아님)).
      펼치기는 글자 버튼 대신 꺾쇠 ˅/˄ (`line_icon('down'/'up')`, 사용자 결정), 머리줄 어디를 눌러도 됨
      판정 단계는 Engine 이 준 것 그대로. 접혀 있어도 측정값은 계속 모으고 그림. 넓은 창은 늘 펼침, 버튼·요약 숨김. 기준점 측정 화면도 같은 방식
    - 홈: 일치 안내·비교 기준 줄은 고정 620 대신 최대 620(좁으면 줄어듦), 검색칸 140~320, 저장된 기준점 표는 '평소 RTT'·'Wi-Fi' 칸을 뺌
    - 배치 방향만 바꾸면 레이아웃이 예전 최소 폭을 기억해서 안 좁아졌음 → 바꾼 뒤 화면의 모든 위젯 `updateGeometry()`
    - 캡처에 좁은 창 사진 추가: `03n_…`, `05n_home_narrow`, `08n_…`(접힘), `08n2_…`(펼침)
    (11-22 저녁) **`--capture` 는 실제 DB 대신 빈 임시 DB** (`cmd_ui`, `--db` 를 따로 주지 않았을 때): 캡처가 시뮬레이션 기준점 측정·진단을 실제로
    돌려서 `data/netdiag.db` 에 '도서관 오후'(SIM_WiFi) 기준점과 세션을 남겼고, 다음 캡처는 같은 이름 교체 확인 창에서 멈췄음
    측정 중 막는 이유는 버튼 아래 가운데. 아래 저장된 기준점 표는 그대로 (가운데 열 1200px)
    (11-22) **새 기준점 측정 화면을 진단 대기 화면처럼 가운데 한 줄로** (사용자 결정, 바로 위 패널 2칸 안을 대신함): 흰 바탕 가운데 최대 560px —
    (처음 실행이면 단계 표시) / 클립보드 그림(`nav_rail.GlyphArt`, 진단 대기의 파형 그림과 같은 위젯) / 제목 / 설명 두 줄 /
    Wi-Fi 아이콘 + 지금 네트워크 흐린 글씨(회색 상자 대신) / 기준점 이름 칸·같은 이름 안내·날짜 안내 / [측정 시작] / 막는 이유 /
    주의 사항 흐린 두 줄 / (처음 실행이면) 기준점 없이 진단. 오른쪽 '주의 사항' 칸과 가로 구분선은 없앰. 기능은 그대로
    (11-22) **기준점 측정 중 화면도 패널 기반** (진단 화면과 같은 모양): 위쪽 카드 → 창 가로 전체의 흰 면(제목·저장될 이름·진행 바·
    주의 한 줄·버튼) + 가로선, 아래는 회색 바탕 위 측정 지표 카드 그대로
    (11-22) **홈 전체를 가운데 열로** (사용자 결정): 진단 시작 + 저장된 기준점 표를 최대 1200px 열 하나에 넣고 화면 가운데에
    (진단 시작만 860px 왼쪽 정렬이던 것 대신). 일치 안내·비교 기준 드롭다운은 열 너비 끝까지 → 위아래 왼쪽·오른쪽 끝이 표와 같은 줄
  - **문제 판정 구간** (2026-11-18): 확정 판정이 문제(정상·판정 중 말고)인 기간을 큰 그래프·작은 그래프 배경에 옅은 주황
    (`theme.SPAN_ALPHA` 0.14, 빨강 아님: 파랑/주황 원칙). 문제→다른 문제는 이어지고, 아직 문제면 '지금'까지
    (`LiveSeries.verdict`/`spans_x`). 판정은 전체 하나라 모든 그래프에 같은 구간 (지표별 나쁨 구간이 아님,
    어느 지표가 나빴는지는 배지·선). 범례 '■ 문제 판정 구간'. 손실률 칸 띠는 시간 축이 아니라 안 칠함
    (11-20) 범례 '┃ 패킷 손실 · 판정 변경'을 '■ 패킷 손실 (위쪽 점)'(작은 주황 네모)과 '┃ 판정 변경'으로 나눔 (점이 뭔지 몰랐음)
    판정 변경 라벨은 겹치면 최근 것만 (세로선은 모두 남음, 지난 판정은 '판정 기록'에)
  - **저장된 기준 표 페이지** (2026-11-19, '더 보기'(11-18)를 바꿈): 한 페이지 5개(`VM.HOME_ROWS`), 표 아래 가운데 `< 1 2 3 >`
    (번호는 최대 5개 `VM.page_buttons`, 지금 페이지 = 눌린 모양, 양 끝 < > 비활성화, 한 페이지면 숨김). 순서는
    즐겨찾기 → '현재 위치' → 나머지(최근 순)라 앞 페이지에 옴 (`VM.page_rows`). 마지막 페이지가 짧아도 표 높이는 꽉 찬 페이지에
    고정(버튼이 안 움직임). 다시 그려도 보던 페이지 유지, 줄이 줄면 마지막 페이지로 당김. 비교 기준 드롭다운은 전부
  - **즐겨찾기 ★** (2026-11-18): 표 이름 앞 별(직접 그림, 켜짐 = 채운 하늘색. 노랑은 '문제' 색과 헷갈려서 안 씀).
    `baselines.favorite`(마이그레이션), `Engine.set_favorite`(측정 중에도 됨, 숨긴 기준은 안 됨). 즐겨찾기 먼저(그 안은
    최근 순)라 앞 페이지에 옴. 드롭다운은 같은/다른 Wi-Fi 묶음 안에서만 즐겨찾기 먼저.
    **보이는 순서에만 쓰고 진단 기준 자동 선택(`match_baseline`, 설계 결정 2)에는 안 씀**. 교체 재측정해도 유지
- [x] **측정을 Windows API 로 전환 (config-v3)** — 2026-11-19, 브랜치 `q09009-winapi-probes` → PR #1 로 main 에 합침(eb3a1f3) → `config-v3` 태그
  - `probes/winapi.py`(ctypes): ICMP `IcmpSendEcho`, WLAN `WlanQueryInterface`, IP Helper `GetBestInterface`·`GetAdaptersAddresses`.
    `live.py` 는 셸 명령을 하나도 띄우지 않는다. `analysis/`·`thresholds.json`·`baseline/` 은 그대로
  - 같은 시간 나란히 비교 (`scratch/compare_winapi.py`, 한국어 로캘 PC, 집 5GHz, 외장 어댑터도 연결된 상태, 3분):
    Wi-Fi 36번 SSID·BSSID·신호 %·수신/송신 속도·채널·연결 상태 모두 36/36 같음, RSSI 도 같은 값.
    공유기 ping: 개수 179/179, 간격 1.010/1.010초, 중앙값 1.0/1.0ms. 외부 ping: 개수 174/176, 간격 1.040/1.023초,
    중앙값 32/32ms, p90 87.3/88.6ms, 손실 6/3 (서로 다른 순간에 보낸 ping 이라 손실은 우연 차이. 1차 비교에서는 1/3)
  - 첫 비교에서 간격이 달랐음(외부 1.055 vs 1.015초): ping.exe 는 응답이면 '보낸 시각부터' 1초 간격이었다 → 맞춤 (손실이면 2초는 그대로)
  - 덤으로 고쳐진 것: 예전 파서는 어댑터가 둘이면 '첫 번째 무선 인터페이스'를 읽었고, 한국어 로캘에서는 '이름' 줄을 못 알아봐서
    마지막 인터페이스(외장, 다른 SSID) 값으로 덮어썼다 (2026-11-19 확인: 예전 `get_wifi()` 가 외장 SSID·Rssi 를 돌려줌).
    이제 실제로 인터넷이 나가는 기본 경로 어댑터를 읽는다
  - 측정값이 같아서 기존 기준을 그대로 써도 비교 조건이 깨지지 않는다. 4차 보고에는 v3 로 새로 잰 기준을 권장
- [x] **config-v4** (2026-11-20): '내 트래픽 포화' 조건 넓힘 + 재현 확인 `own_download` + `plans/own_download.json`. 동결 규칙 참고
- [x] **인터넷 회선 정보 (통신사 이름)** (2026-11-21, `netdiag/lineinfo.py`, `tests/test_lineinfo.py`). **표시용, 판정에 안 씀**
      → `analysis/`·`probes/`·`thresholds.json` 그대로 (`git diff config-v4 -- …` 비어 있음, 4차 실험에 영향 없음)
  - 공인 IP = Cloudflare `speed.cloudflare.com/cdn-cgi/trace` 의 `ip=` (요청 1번), 통신사 = 공식 IP 등록 정보 RDAP
    (`rdap.org` → 한국 IP 는 KRNIC). 집: remarks 'SK Broadband Co Ltd' → 'SK브로드밴드' (`lineinfo.ISP_NAMES`: SKB·SKT·KT·LGU+ 등)
  - `Engine(line_lookup=...)`: 실제 측정일 때만 `cli._make_engine` 이 넣음 (시뮬레이션·테스트는 네트워크 요청 없음).
    `Engine.line_info(net)` 같은 Wi-Fi·공유기면 10분 캐시(실패는 1분). `network_info` 이벤트는 **Wi-Fi 정보를 먼저**(캐시가 없으면
    `line=None`) 보내고 통신사 조회가 끝나면 같은 이벤트를 한 번 더 (인터넷이 끊긴 곳에서 시간 초과 몇 초 동안 화면 Wi-Fi 줄이
    '확인하는 중…'으로 남지 않게). 진단 시작 때 뒤에서 조회해 `ctx["line"]`
    (`session_info()["line"]`). 화면 네트워크 줄 끝에 통신사 ('… · 신호 양호 · SK브로드밴드', `T.network_line(info, wifi, line)`)
  - '회선(통신사) 문제' 기본 문구: 통신사를 알면 "통신사에 문의" → "SK브로드밴드 고객센터에 문의" (`fallback_text(isp=)`).
    다른 기기 먼저 확인하는 순서는 그대로. LLM 요청 `상황.인터넷 회선` 에도 이름만
  - **개인정보**: 공인 IP 는 메모리에만. DB·보고서·LLM 요청에는 통신사 이름만 (`events.llm_request` 에 이름이 남음)
  - 같은 회선 판단(`lineinfo.same_line`: 공인 IP 같으면 같은 회선)은 실험 브랜치 갈아타기에서 쓸 예정 (후보끼리 비교)
- [ ] **4차 실험 (config-v4)**: 집 `own_download` + 집 `home_congestion` 각 1회 이상 (`--phase 4 --baseline <같은 Wi-Fi 기준>`),
      가능하면 도서관 `own_download`. (3차(config-v2)는 한국어 로캘 PC 에서는 측정이 깨져서 할 수 없음)
- [ ] **config-v2 → 3차 실험** (2026-11-17 태그): `experiment --plan plans/home_congestion.json --phase 3 --baseline <같은 Wi-Fi 기준>`
      최소 1회. 보고서에는 2차(v1) 주 결과 + '기준값 하나 고친 v2 의 확인 실험'으로 따로
- [x] **기준값 민감도 분석** (2026-11-17, `python -m netdiag sensitivity --watch 30` → `reports/sensitivity.md`):
      변형 48개(한 번에 하나 + 모든 기준 함께 x0.5~1.5, 히스테리시스 1~5). 2차 재생·개인 기준 동결 99.3%, 범위 92.2~100%,
      ±2%p 안 43/48. 민감한 곳: 공유기 RTT 를 느슨하게(x3.0, +20ms) 하면 세션 20 내 트래픽 포화를 놓침(2차 이상 단계 98→82%),
      외부 RTT 를 엄격하게(x1.25) 하면 핫스팟 저녁 정상 단계 오탐(0→5.4%). 지터·DNS·TCP·배경 트래픽·손실률 기준은 라벨 데이터에서
      결과를 안 바꿈(= 이 데이터로는 검증 안 됨). 외부 손실률 +3→+4/5/7%p 는 정확도 그대로, 라벨 없는 세션 30(다운로드)의
      '회선 문제' 경고 41→17→12. **이 결과로 기준값을 바꾸지 않는다** (2차 데이터로 고르면 순환 평가, 바꾸려면 config-v2 + 새 실험)
      → 2026-11-17 사용자 결정으로 외부 손실률 +4%p 를 **config-v2** 로 (동결 규칙 참고). 2차 결과는 그대로, v2 는 3차 실험으로 평가
- [x] 보고서용 표 (`python -m netdiag report` → `reports/`, 커밋함): 1차/2차, 시나리오별, 정상 오탐률, 혼동 행렬.
      **맨 위에 '개인 기준 vs 고정 기준: 결과가 갈린 곳'** (2026-11-15): 재생 결과가 다른 단계(재현 실패 제외), 고정 기준이
      내린 판정, 세션 기준의 평소 범위가 일반 기준값과 1.5배 이상 다른 지표와 '나쁨' 경계(배수 방식 지표만, status 와 같은 식).
      지금: 2차 세션 19 마지막 정상(고정 '회선' 9/9, 외부 경계 205 ↔ 105ms), 세션 20 내 트래픽 포화(고정 1/21, 공유기 경계
      18 ↔ 30ms)·마지막 정상(고정 '회선' 3), 1차 세션 8 정상(1윈도우 차이)
