# 기준 비교 네트워크 진단기 (컴퓨터공학부 캡스톤디자인)

## 한 줄 요약
노트북 한 대로 장소별 **평소 네트워크 상태(기준)**를 10분 측정해 저장해 두고, 사용자가 불편할 때 **진단**을 켜면 최근 60초를 기준과 비교해 **어느 구간이 문제인지 규칙으로 판정**하고, **LLM은 그 판정을 쉬운 말로 설명**만 한다.

- 대상: 네트워크 지식이 없는 일반 사용자, **Windows 노트북**, Wi-Fi
- 언어: Python 3.10+, 표준 라이브러리 위주 (psutil 선택), DB는 SQLite
- 마감: 약 3주. **범위를 늘리지 말 것.** 완성도와 실험 결과가 우선.

## 확정된 설계 결정 (임의로 바꾸지 말 것. 바꾸려면 먼저 사용자에게 물어보기)
1. **판정은 규칙 기반, LLM은 설명만.** LLM 출력으로 판정을 바꾸지 않는다. LLM이 실패하면 `explain/fallback.py` 기본 문구.
2. **기준 측정 10분, 기준 이름은 사용자가 자유롭게** (예: `도서관 저녁`, `집`). 앞뒤 공백만 정리. (2026-11-15 변경, 사용자 결정)
   - 입력칸에 추천 이름을 미리 채움: 같은 Wi-Fi 기준의 장소 + 지금 시간대 → `집 오후` (모르면 `새 장소 오후`).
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
15. **판정용 신호 세기(rssi_med)는 netsh 신호 % 환산값**(signal_pct/2 - 100)으로 계산한다. netsh `Rssi` 줄은 저장만 하고 판정에 안 쓴다.
    이 PC 드라이버는 Rssi 를 가끔만 갱신해서 멀어져도 -39 에 멈춰 있었고(WLAN API 로 읽어도 같은 값), 신호 % 는 95→50~60% 로 따라왔다.
    `thresholds.json` 의 `rssi_source`(기본 `signal_pct`, 예전 방식 `netsh_rssi`). 신호 % 가 없는 측정값(시뮬레이션)은 rssi_dbm.
    실시간·기준·재생·재현 확인 모두 `stats.window_stats(w, rssi_source(cfg))` 를 거친다. 소스를 바꾸면 `recompute-baselines`.

## 판정: 원인 8가지 (위에서부터 처음 맞는 것)
| 순서 | 판정 | 조건 요약 |
|---|---|---|
| 1 | 공유기 연결 끊김 | Wi-Fi 연결 안 됨, 또는 공유기 ping 손실 ≥ 80% |
| 2 | 신호 약함 | RSSI 매우 나쁨(단독으로도), 또는 RSSI 나쁨 + 공유기(또는 외부) 지표 나쁨 ※ |
| 3 | 내 트래픽 포화 | 배경 트래픽(1초 값 p90) ≥ 3Mbps + (공유기 또는 외부 RTT 나쁨) |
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
  - `other_traffic`(다른 기기 트래픽 단계): 노트북 트래픽 < `bg_mbps.bad.value` (내 트래픽이 아닌지)만 확인
  - `none`(그 밖 기본): '확인 안 함'(정확도에 포함)
- 단계 시작 직후 75초(윈도우 + 히스테리시스)는 평가에서 뺀다 (`--settle`, 실험 모드는 기본).
- **2차 실험은 동결된 버전으로만 하고, 결과를 보고 다시 고치지 않는다.** 1차(조정용) 데이터로 규칙·기준값 조정이 끝나면
  `thresholds.json` 과 코드를 동결하고 `git tag config-v1` 을 단다. 2차 실험은 이 태그의 코드로만 돌리고, 2차 결과를 보고
  규칙·기준값·정답 정의를 바꾸지 않는다 (바꾸면 그 결과는 다시 조정용 데이터가 되고, 새 실험이 필요하다).
- 통제하지 않은 실제 사건(예: 정상 단계 중 휴대폰 회선 지연)이 생긴 구간도 라벨을 고치거나 빼지 않는다. 그대로 두고 기록에 남긴다.

## 동결 규칙 (config-v1 2026-11-14 → **config-v2 2026-11-17**, 지금은 v2)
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
- 차수 ↔ 태그: `tools/experiment.py` 의 `FREEZE_TAGS = {2: config-v1, 3: config-v2}`, `CURRENT_PHASE = 3`.
  세션 메모 'N차(태그) @ 커밋' → report 가 1차/2차/3차로 나눔. report 의 재생은 동결 실험 세션이면 그 세션이 실제로 쓴
  설정(`sessions.config_json`)으로 해서, v2 로 바꿔도 2차(v1) 재생 결과가 안 바뀐다 (바꾼 뒤 report 숫자 같음 확인).
  `reports/sensitivity.md` 는 v1 기준으로 만든 스냅샷(v2 의 근거)이라 다시 만들지 않았다.
- 확인: `git diff config-v2 -- netdiag/analysis config/thresholds.json netdiag/probes netdiag/baseline netdiag/tools/replay.py`
  가 비어 있어야 한다. `experiment --phase 3` 은 시작할 때 이걸 확인해서 다르면 경고하고 세션 메모에 남긴다.
  (`--phase 2` 는 config-v1 과 비교하므로 지금 코드로는 경고가 뜬다. 새 실험은 --phase 3)
- **혼잡은 실측 근거 없이 동결했다.** 집에서는 다른 기기(휴대폰) 트래픽으로도 공유기 RTT 가 14→19ms 수준만 올라서
  'Wi-Fi 혼잡·간섭' 판정이 한 번도 나오지 않았다. 혼잡 규칙과 지터(trim10)의 실제 혼잡 민감도는 시뮬레이션·테스트로만 확인 (보고서 한계).

## 측정 항목
| 측정 | 간격 | 방법 (Windows) | 지표 |
|---|---|---|---|
| 공유기 ping | 응답마다(약 1초) | `ping -t <gateway>` 를 계속 켜 두고 한 줄씩 읽기 | p90, 손실률, 지터(연속 RTT 차이의 절댓값, **trim10** = 큰 쪽 10% 빼고 평균) |
| 외부 ping | 응답마다 | `ping -t 8.8.8.8` | p90, 손실률 |
| Wi-Fi | 5초 | `netsh wlan show interfaces`. 판정용 신호 = 신호 % 환산값(신호%/2-100, 설계 결정 15). Rssi 줄은 저장만 | 신호 중앙값(dBm), 연결 상태 |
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
  proc_guard.py        Windows Job Object: 강제 종료돼도 이 프로그램이 만든 ping -t 자식이 같이 끝남 (실제 측정 전에 한 번)
  probes/
    parsers.py         ping 줄 / netsh 출력 파서 (순수 함수, 한·영 Windows)
    live.py            실제 측정 (Windows). PingStream, 느린 프로브, 트래픽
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
    theme.py / text.py 색·글꼴 / 화면 문구 (개발 용어 없음: '최근 1분', '보통 6ms 이하', '10분 측정 · 11/14 15:20')
    viewmodel.py       ★ Qt 없는 표시 로직 (테스트): 구간 4칸, 배너, 카드, 조치 전후 비교, 그래프 버퍼
    controller.py      Engine.events 를 0.2초마다 비워 Qt 신호로, 느린 명령은 백그라운드, 알림(toast)
    main_window.py     화면 전환, 확인 대화상자, 측정 중 닫기(확인 → stop → stopped 기다린 뒤 닫기)
    screens/           first_run(①) home(②) baseline_run(기준 측정 중) diagnosis(③)
    widgets/           카드·배지·아이콘, 판정 배너, 구간 4칸, 그래프(pyqtgraph), 숫자 카드, 설명, 판정 기록
    capture.py         --capture: 정해진 흐름을 자동으로 돌리며 화면 저장 (docs/screenshots)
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
baselines(ext_target) · sessions(kind=baseline|diagnosis, config_json, gw_ping_ok, ext_ping_ok, ext_target, note) · ping_results(응답 하나하나) · slow_samples(5초) · traffic_samples(1초) · baseline_stats · window_results(5초 판정, 비교표 JSON) · events(type=verdict_change|user_mark|network_change|clock_jump + LLM 요청/응답, llm_error=실패 이유) · ground_truth(실험 정답 라벨, accept_json=허용 판정 목록, repro=상황 재현 여부·repro_note=근거). window_results.detail_json=원판정 상세.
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
python -m netdiag experiment --plan plans/home_congestion.json --phase 3 --baseline "집1115"  # 3차(config-v2): 기준 지정 필수,
                                                          # config-v2 동결 확인 + 같은 Wi-Fi 기준 확인, 메모 "3차(config-v2) @ 커밋"
                                                          # (2차 = --phase 2 = config-v1, 끝남)
python -m netdiag sensitivity --watch 30                  # 기준값 민감도 분석 (reports/sensitivity.md). 기준값을 고르는 용도 아님
python -m netdiag report                                  # reports/ 에 report.md, steps.csv, summary.csv, confusion.csv (1차/2차 나눔)

# 화면 (PySide6 + pyqtgraph)
python -m netdiag ui                       # 실제 측정
python -m netdiag ui --sim                 # 시뮬레이션 (진단 화면 위쪽에서 상황 바꾸기)
python -m netdiag --config config/demo_fast.json ui --sim --baseline-sec 60 --capture docs/screenshots  # 흐름 확인 + 캡처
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

# 시뮬레이션 (어느 OS 든)
python -m netdiag baseline --name 테스트 --sim
python -m netdiag diagnose --sim   # 진단 중 'sim congestion' 입력하면 상황 변경 + 정답 라벨 자동
python -m netdiag experiment --plan plans/home_basic.json --sim --step-sec 60   # 실험 순서 연습
```
LLM: 환경변수 `ANTHROPIC_API_KEY` 가 있으면 사용, 없으면 기본 문구. 키를 코드나 깃에 넣지 말 것.

## 코딩 규칙
- 사용자에게 보이는 문자열은 한국어, 존댓말 '~해요' 체.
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
- **나중에 할 일 (맨 마지막)**: 사용자용 기준 삭제 기능 (화면·CLI). 실험에 쓰인 기준은 삭제도 막을 것 (교체 보호와 같은 이유)
- **실험 브랜치(wifi-switch) 아이디어 메모** (2026-11-19, 아직 안 함)
  - 하고 싶음
    - [x] **끊김 없이 갈아타기** (2026-11-19 만듦, `cli._seamless_switch`, `tests/test_experimental_seamless.py`).
      도우미 스크립트는 가짜 어댑터 이름으로 set → set_ok → 정지 흐름만 확인. **실기(외장 어댑터로 실제 갈아타기)는 아직**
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
  - 안 함: 측정 기록 쌓기 (SSID·시간대별 과거 점수)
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
  - 구간 4칸: '이상' 칸은 판정 이름으로만 (신호 약함→Wi-Fi 신호 / 혼잡·내 트래픽·연결 끊김→노트북↔공유기 / 회선→공유기↔인터넷 /
    DNS→DNS). 내 트래픽 포화는 '이상' 대신 **'내 사용량 많음'**. 앞쪽 칸은 정상(모름), 뒤쪽 칸은 지표가 나쁘면 '앞 구간 영향'.
    복합·불확실은 근거 지표가 있는 칸만 '확인 필요', 정상 + 신호 경고는 Wi-Fi 칸 '약함 (영향 없음)'
  - [조치 후 다시 확인] = 같은 기준으로 새 진단 + 조치 전후 한 줄. 진단 중 기준 변경 = 확인 후 새 진단
  - error / network_change / clock_jump / 버튼 확인은 위쪽에 잠깐 뜨는 알림, 시작 준비 중에는 버튼 비활성화 + '준비 중…'
  - offscreen(화면 없이)에서는 시스템 글꼴 목록을 못 읽어서 맑은 고딕·Consolas 파일을 직접 등록 (`theme.pick_font`)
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
