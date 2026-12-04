# 실험 보고서 · 원자료

VoltNet 에서 한 실험의 결과 보고서(`reports/`)와 원자료·채점 스크립트(`experiments/`)를 한곳에 모은 안내예요.
보고서는 결과를 요약한 문서이고, 원자료는 그 숫자를 다시 계산해 볼 수 있는 기록이에요.

## 메인 진단 (기준점 비교 판정)

| 실험 | 보고서 | 원자료 |
| --- | --- | --- |
| 기존 도구 6가지와 비교, 회선(통신사) 문제 실험, 기준점 시간대 실험 | [tool-comparison.md](../reports/tool-comparison.md) | [experiments/tool_comparison/](../experiments/tool_comparison/) (사전 규칙 `PROTOCOL.md`) |
| 차수별 판정 정확도 (집·핫스팟, 시나리오별, 혼동 행렬) | [report.md](../reports/report.md) | [steps.csv](../reports/steps.csv) · [summary.csv](../reports/summary.csv) · [confusion.csv](../reports/confusion.csv) |
| 판정 기준값을 하나씩 바꿨을 때 정확도 변화 | [sensitivity.md](../reports/sensitivity.md) | [sensitivity.csv](../reports/sensitivity.csv) |
| 규칙 판정이 애매한 경우에 kNN 을 써 본 비교 | – | [experiments/knn_ambiguous/](../experiments/knn_ambiguous/) |
| 같은 자리에 LLM 판정을 써 본 비교 | – | [experiments/llm_ambiguous/](../experiments/llm_ambiguous/) |

## 실험 기능 (Wi-Fi 갈아타기 · 예비 연결 · VPN)

| 실험 | 보고서 |
| --- | --- |
| 짧은 측정(3+2초)을 얼마나 믿을 수 있는지 | [short-measure-reliability.md](../reports/short-measure-reliability.md) |
| 장애 상황에서 갈아타기 방식 비교 | [switch-policy-20261129.md](../reports/switch-policy-20261129.md) |
| 외장 어댑터 효과, 예비 연결, VPN 으로 열린 연결 유지·VPN 감시 | [external-adapter-20261201.md](../reports/external-adapter-20261201.md) |
| 그대로 · 갈아타기 · 예비 · VPN 연결 유지 한눈에 비교 | [connection-keep-comparison.md](../reports/connection-keep-comparison.md) |
| VPN 갈아탈 때 열린 연결이 살아남는지 (실행별 기록) | [vpn-roam/summary.md](../reports/vpn-roam/summary.md) |

기능 설명과 명령은 [experimental.md](experimental.md) 에 있어요.

## 알아 둘 점
- 기존 도구 비교 · kNN · LLM 실험의 '우리 프로그램'은 kNN(config-v6) 이전의 **규칙 판정 버전**(config-v4 · v5)이에요.
- 실험 기능 실험은 판정과 관계없는 기능 평가예요.
- 개인정보: Wi-Fi 이름은 '본가'·'자취방' 등 이름표로, 공유기 MAC 주소와 사설·통신사 구간 IP 는 `(가림)` 으로 바꿨어요. 주변 Wi-Fi 가 찍힌 화면 캡처와 원본 JSON(주변 Wi-Fi 이름·BSSID 포함)은 올리지 않았어요.
