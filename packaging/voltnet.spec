# -*- mode: python ; coding: utf-8 -*-
# VoltNet.exe (폴더 방식, 콘솔 없음). build.ps1 이 부른다: 결과는 build/dist/VoltNet/
# 프로그램이 파일 위치 기준으로 읽는 것들을 소스와 같은 상대 위치에 넣는다 (config.ROOT = 묶음 폴더가 됨).
import glob
import os

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))


def src(*parts):
    return os.path.join(ROOT, *parts)


datas = [(p, "config") for p in glob.glob(src("config", "*.json"))]            # 판정 기준값, kNN 사례, 실험 기능 설정
datas += [(src("netdiag", "storage", "schema.sql"), "netdiag/storage"),
          (src("netdiag", "ui", "assets"), "netdiag/ui/assets")]

a = Analysis(
    [os.path.join(SPECPATH, "voltnet_entry.py")],
    pathex=[ROOT],
    datas=datas,
    excludes=["pytest", "tkinter", "OpenGL"],          # OpenGL: pyqtgraph 의 3D 그래프용 (안 씀)
)

# PyInstaller 는 PySide6 의 Qt 플러그인을 전부 넣고, 그 플러그인이 끌어오는 Qt 모듈도 따라 들어온다. 앱은 QtCore·QtGui·
# QtWidgets 만 쓰므로 아래는 뺀다 (THIRD_PARTY_NOTICES.md). 빼는 이유는 라이선스다:
# - Qt Virtual Keyboard: 오픈소스로는 GPL-3.0 뿐 (LGPL 아님). 이것 때문에 Qt Quick·Qml 도 들어옴
# - Qt PDF: PDFium 등 따로 표기할 서드파티가 들어 있음 (qpdf 그림 형식 플러그인이 끌어옴)
# - opengl32sw.dll: 소프트웨어 OpenGL (Mesa). PySide6 휠에 라이선스 원문이 없고, 앱은 OpenGL 을 안 씀
# 빠졌는지는 collect_licenses.py 가 빌드 결과에서 다시 확인한다 (GPL 전용 모듈이 있으면 빌드 실패).
DROP = ("qt6virtualkeyboard", "qtvirtualkeyboardplugin", "qt6quick", "qt6qml", "qt6pdf", "qpdf.", "opengl32sw")


def dropped(dest):
    return os.path.basename(dest).lower().startswith(DROP)


a.binaries = [b for b in a.binaries if not dropped(b[0])]
a.datas = [d for d in a.datas if not dropped(d[0])]

pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="VoltNet",
    console=False,
    icon=src("build", "VoltNet.ico"),
)
coll = COLLECT(exe, a.binaries, a.datas, name="VoltNet")
