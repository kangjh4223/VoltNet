# 서드파티 라이선스 고지 (Third-Party Notices)

VoltNet 자체 코드는 [MIT 라이선스](LICENSE)예요. 이 문서는 VoltNet 이 쓰거나 설치 파일에 함께 들어가는 **다른 사람의 소프트웨어**와
그 라이선스를 적어요. 각 소프트웨어는 VoltNet 의 라이선스가 아니라 자기 라이선스를 따라요.

버전은 설치 파일을 만들 때마다 달라질 수 있어요 (`requirements.txt` 는 최소 버전만 정해요). 설치판에 실제로 들어간 버전은
설치 폴더의 `licenses/VERSIONS.txt` 에, 라이선스 원문은 `licenses/` 에 있어요.

## 1. 소스 저장소

- 다른 프로젝트의 코드를 복사해 넣은 것은 없어요. 화면의 아이콘은 코드로 그린 것이고, 글꼴은 PC 에 설치된 것을 써요.
- 아래 패키지는 `pip` 으로 받아서 쓰고, 저장소에 사본을 두지 않아요.

| 패키지 | 쓰는 곳 | 라이선스 |
|---|---|---|
| [PySide6](https://pypi.org/project/PySide6/) (Qt for Python) | 화면 | LGPL-3.0-only (또는 GPL-2.0-only, GPL-3.0-only, 상용) |
| [pyqtgraph](https://pypi.org/project/pyqtgraph/) | 그래프 | MIT |
| [NumPy](https://pypi.org/project/numpy/) | pyqtgraph 가 씀 | BSD-3-Clause 외 (아래 2절) |
| [psutil](https://pypi.org/project/psutil/) | 배경 트래픽 측정 | BSD-3-Clause |
| [pytest](https://pypi.org/project/pytest/) | 테스트 (설치 파일에는 안 들어감) | MIT |
| [PyInstaller](https://pypi.org/project/pyinstaller/) | 설치 파일 만들기 | GPL-2.0-or-later + 부트로더 예외 |
| [Inno Setup](https://jrsoftware.org/isinfo.php) | 설치 파일 만들기 | [Inno Setup License](https://jrsoftware.org/files/is/license.txt) |

- `packaging/licenses/` 의 LGPL-3.0, GPL-3.0, Apache-2.0 원문은 설치 파일에 넣으려고 둔 사본이에요 (받은 패키지에 원문이 없어서).

## 2. 설치 파일에 함께 들어가는 것

| 구성 요소 | 라이선스 | 원문 (설치 폴더 기준) |
|---|---|---|
| Python 런타임과 표준 라이브러리 | PSF-2.0 | `licenses/Python/LICENSE.txt` |
| Qt 6 (Core, Gui, Widgets, Network, Svg, OpenGL, Test 와 플러그인·번역 파일) | LGPL-3.0-only | `licenses/Qt-PySide6/` |
| PySide6, Shiboken6 (Qt 의 파이썬 연결) | LGPL-3.0-only | `licenses/Qt-PySide6/` |
| pyqtgraph | MIT. 함께 든 색 지도 데이터는 CC-BY-4.0 (CET), CC0 (viridis 등) | `licenses/pyqtgraph/` |
| NumPy | BSD-3-Clause, 0BSD, MIT, Zlib, CC0-1.0 | `licenses/numpy/` |
| OpenBLAS, LAPACK (NumPy 에 포함) | BSD-3-Clause, BSD-3-Clause-Open-MPI | `licenses/numpy/LICENSE.txt` |
| GCC 런타임 (OpenBLAS 에 포함) | GPL-3.0-or-later + GCC 런타임 예외 | `licenses/numpy/LICENSE.txt` |
| psutil | BSD-3-Clause | `licenses/psutil/` |
| OpenSSL 3 (Python 과 Qt 가 각각 가져온 DLL) | Apache-2.0 | `licenses/OpenSSL/Apache-2.0.txt` |
| SQLite | 퍼블릭 도메인 | - |
| libffi, zlib, bzip2, liblzma, Expat, mpdecimal, Zstandard (Python 런타임에 포함) | MIT, Zlib, bzip2, 0BSD, MIT, BSD-2-Clause, BSD-3-Clause | [Python 문서](https://docs.python.org/3/license.html#licenses-and-acknowledgements-for-incorporated-software) |
| Microsoft Visual C++ 런타임 (`VCRUNTIME140*.dll`, `MSVCP140*.dll`) | Microsoft 재배포 조건 | `licenses/Python/LICENSE.txt` 의 'Windows binary build' 절 |
| PyInstaller 부트로더 (`VoltNet.exe` 안의 시작 코드) | GPL-2.0-or-later + 부트로더 예외, 또는 Apache-2.0 | `licenses/pyinstaller/COPYING.txt` |
| 설치·제거 프로그램 (Inno Setup 이 만든 `unins000.exe` 등) | Inno Setup License | <https://jrsoftware.org/files/is/license.txt> |

Qt 안에는 FreeType, HarfBuzz, libpng, libjpeg-turbo, PCRE2, zlib 같은 서드파티 코드가 더 들어 있어요. 목록과 라이선스는
[Qt 문서의 'Third-Party Code Used in Qt'](https://doc.qt.io/qt-6/licenses-used-in-qt.html)에 있어요 (이 원문들은 설치 폴더에 따로 넣지 못했어요).

## 3. Qt 와 PySide6 (LGPL-3.0)

- VoltNet 은 Qt 와 PySide6 를 **고치지 않고** 그대로, 따로 떨어진 파일(DLL)로 불러 써요. 설치 폴더의 `_internal\PySide6\`·
  `_internal\shiboken6\` 에 있는 파일을 같은 버전 계열의 다른 빌드로 바꿔 넣을 수 있어요.
- 소스 코드: PySide6 는 <https://download.qt.io/official_releases/QtForPython/pyside6/>, Qt 는
  <https://download.qt.io/official_releases/qt/> 에서 `licenses/VERSIONS.txt` 에 적힌 버전으로 받을 수 있어요.
- LGPL-3.0 과 그것이 바탕으로 하는 GPL-3.0 의 원문은 `licenses/Qt-PySide6/` 에 있어요.
- Qt 모듈 가운데 오픈소스로는 GPL 로만 받을 수 있는 것(Qt Virtual Keyboard 등)은 설치 파일에 넣지 않아요.

## 4. 저장소의 그림·문서·데이터

- `assets/`, `docs/` 의 발표 자료와 그림에는 비교·설명을 위해 다른 프로그램의 화면(Windows 네트워크 진단, Speedtest by Ookla 등)과
  이름·로고가 들어 있어요. 그 화면과 상표는 각 권리자의 것이고 MIT 라이선스의 대상이 아니에요.
- `experiments/` 의 원자료에는 다른 도구(Speedtest CLI 등)가 출력한 결과가 들어 있어요.
- Windows, Qt, Tailscale, Speedtest 등은 각 회사의 상표예요. VoltNet 은 이 회사들과 관계가 없어요.
