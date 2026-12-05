# 설치 파일 만들기

Python 이 없는 PC 에서도 쓸 수 있게 `VoltNet-Setup-<버전>.exe` 를 만드는 방법이에요.
PyInstaller 로 실행 파일 폴더를 만들고, Inno Setup 으로 설치 파일 하나로 묶어요.

## 필요한 것
- Windows 10/11 64비트
- Python 3.10 이상 (`python` 명령으로 실행돼야 해요)
- Inno Setup 6: `winget install JRSoftware.InnoSetup`

PyInstaller 와 앱이 쓰는 패키지는 빌드 스크립트가 `build/venv` 에 따로 설치해요.

## 만들기
```powershell
powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -Version 1.0.0
```
- `build\dist\VoltNet\VoltNet.exe`: 실행 파일 폴더 (약 127MB). `-SkipInstaller` 를 붙이면 여기까지만 해요.
- `dist\VoltNet-Setup-1.0.0.exe`: 설치 파일 (약 37MB)

`build/` 와 `dist/` 는 깃에 올리지 않아요. 설치 파일은 GitHub Release 에 올려요:
```powershell
gh release create v1.0.0 dist\VoltNet-Setup-1.0.0.exe --title "VoltNet 1.0.0"
```

## 파일
| 파일 | 하는 일 |
|---|---|
| `build.ps1` | 아래를 순서대로 실행 |
| `make_icon.py` | 앱 아이콘 PNG 로 `build/VoltNet.ico` 를 만듦 |
| `voltnet.spec` | PyInstaller 설정 (폴더 방식, 콘솔 없음). 설정 파일·DB 스키마·화면 그림을 같이 넣고, 안 쓰는 Qt 모듈을 뺌 |
| `voltnet_entry.py` | 실행 파일의 시작 스크립트 (하는 일은 `netdiag/installed.py`) |
| `collect_licenses.py` | 라이선스 표기를 실행 파일 폴더에 넣고, GPL 전용 Qt 모듈이 들어갔으면 빌드를 멈춤 |
| `licenses/` | 받은 패키지에 원문이 없는 라이선스 (LGPL-3.0, GPL-3.0, Apache-2.0) |
| `voltnet.iss` | Inno Setup 설정 |

## 라이선스 표기
설치 파일에는 Python, Qt, NumPy 같은 다른 사람의 소프트웨어가 함께 들어가요. 목록과 라이선스는
[`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md) 에 있어요.
- 설치 폴더에 `LICENSE.txt`, `THIRD_PARTY_NOTICES.md`, `licenses\` (구성 요소별 원문, 이번 빌드의 버전 `VERSIONS.txt`)가 들어가요.
  원문은 빌드에 쓴 가상환경(`build/venv`)에서 복사해서, 실제로 들어간 버전의 것이에요.
- **Qt 는 LGPL-3.0 이라 폴더 방식(Qt 가 따로 떨어진 DLL)을 유지해야 해요.** 실행 파일 하나로 합치는 방식으로 바꾸지 마세요.
- PyInstaller 는 PySide6 의 플러그인을 전부 넣는데, 그중 Qt Virtual Keyboard 는 오픈소스로는 GPL-3.0 뿐이에요.
  `voltnet.spec` 의 `DROP` 이 이것과 Qt Quick·Qml·PDF, 소프트웨어 OpenGL(`opengl32sw.dll`)을 빼요. 앱은 QtCore·QtGui·QtWidgets 만 써요.
- PySide6 버전을 올린 뒤 빌드가 'GPL 전용 Qt 모듈' 오류로 멈추면 그 파일 이름을 `DROP` 에 더하세요.

## 설치판이 소스 실행과 다른 점
- 인자 없이 실행하면 화면을 띄워요 (`python -m netdiag ui` 와 같음). `VoltNet.exe ui --sim` 처럼 명령을 줄 수도 있어요.
- 기록을 `%LOCALAPPDATA%\netdiag` 에 둬요 (`netdiag.db`, 실험 기능 측정 기록 `reports\`). 설치 폴더에는 쓸 수 없어서예요.
- 콘솔이 없어서 출력은 `%LOCALAPPDATA%\netdiag\voltnet.log` 에 남아요 (마지막 실행분만).

## 설치 파일이 하는 일
- 기본은 관리자 권한으로 `Program Files\VoltNet` 에 설치하고 시작 메뉴 바로 가기를 만들어요.
  관리자 권한 없이 내 계정에만 설치하려면 `VoltNet-Setup-1.0.0.exe /CURRENTUSER`.
- **실험 기능의 관리자 도우미(작업 스케줄러)는 등록하지 않아요.** 허용할 외장 어댑터가 PC 마다 달라서, 앱의 설정에서
  '권한 창 없이 사용'을 켤 때 등록해요 (UAC 1번). 켜지 않으면 외장 어댑터로 잴 때마다 권한 창이 떠요.
- 제거할 때 그 도우미를 지워요 (`VoltNet.exe --uninstall-cleanup`). 관리자 권한으로 제거할 때만 지워요.
- 제거해도 기록(`%LOCALAPPDATA%\netdiag`)과 화면 설정은 남아요.

## 한계
- 코드 서명이 없어서 설치할 때 Windows 가 '알 수 없는 게시자' 경고를 보여 줘요.
- VPN 기능을 쓰려면 Tailscale 을 따로 설치해야 해요.
- 자동 업데이트는 없어요. 새 버전은 설치 파일을 다시 실행하면 덮어써요. 앱이 바뀌어 도우미 내용이 달라지면 설정에서
  다시 등록할 때까지 권한 창이 떠요.

## 확인한 것 (2026-12-05)
Python 3.14.7, PyInstaller 6.22.3, PySide6 6.12.1, Inno Setup 6.7.3 으로 빌드했어요.
- 실행 파일: `list` 명령, 인자 없이 화면 띄우기, 시뮬레이션으로 기준점 측정·진단 화면(정상·혼잡·내 트래픽)이 정상으로 그려지는 것
- 설치 파일: `/CURRENTUSER` 로 임시 폴더에 설치 → 실행 → 제거. 폴더·바로 가기·제거 항목이 없어지고 설치 폴더에는 아무것도 안 씀
- 라이선스: 설치 폴더에 `licenses\` 가 들어가고, 뺀 Qt 모듈을 남은 파일이 찾지 않는 것

해 보지 않은 것: 관리자 설치(`Program Files`), 관리자 권한으로 제거할 때 도우미가 지워지는 것, Python 이 없는 다른 PC 에서의 설치.
