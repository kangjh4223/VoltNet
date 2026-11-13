# 기준 비교 네트워크 진단기

노트북 한 대로 장소별 평소 네트워크 상태를 10분 측정해 두고, 불편할 때 진단을 켜면 평소와 비교해 어느 구간(신호, Wi-Fi 혼잡, 내 트래픽, 통신사 회선, DNS)이 문제인지 알려 주는 프로그램입니다.

## 빠르게 확인하기 (어느 OS 든)
```bash
pip install pytest psutil
python -m netdiag demo
python -m pytest -m "not slow"
```

## Windows 에서 실제 측정
```bash
python -m netdiag baseline --place 도서관   # 기준 측정 10분
python -m netdiag diagnose                 # 진단 (q 로 중지)
python -m netdiag list
```
Wi-Fi 정보가 비어 있으면: 설정 > 개인 정보 및 보안 > 위치 > 위치 서비스, 데스크톱 앱 위치 접근 허용.

자세한 설계와 개발 규칙은 `CLAUDE.md`, 단계별 작업 프롬프트는 `PROMPTS.md` 를 보세요.
