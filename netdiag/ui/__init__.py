"""데스크톱 화면 (PySide6 + pyqtgraph). 실행: python -m netdiag ui [--sim]

Engine 의 메서드와 Engine.events 큐만 쓴다 (설계 결정 11). analysis/ 는 import 해서 읽기만 한다.
- theme.py / text.py / viewmodel.py : Qt 없이도 쓰는 부분 (viewmodel 은 테스트 대상)
- controller.py : Engine 이벤트를 0.2초마다 비워 Qt 신호로 넘김, 느린 명령은 백그라운드
- screens/, widgets/, main_window.py : 화면
"""
