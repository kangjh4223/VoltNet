"""실험 기능 (CLI 전용, 화면에는 붙이지 않음).

wifi_switch: 주변의 연결 가능한 Wi-Fi 를 짧게 재서 가장 좋은 곳으로 갈아타기.
  ① scan     연결 전 평가 (WLAN API 의 BSS 목록 + 비콘 정보) → 후보 순위   ← 지금
  ② probe    후보 하나에 연결 → 짧은 측정 → 원래 Wi-Fi 로 복구
  ③ switch   지금 Wi-Fi 와 후보들을 비교해 갈아타기
  ④ 측정 시간 실험 (짧은 측정 순위가 긴 측정과 얼마나 같은지)

동결 대상(analysis/, probes/, baseline/, thresholds.json)은 읽기만 한다.
"""
