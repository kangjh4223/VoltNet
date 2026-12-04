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
