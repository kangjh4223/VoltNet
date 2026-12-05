"""설치판에 넣을 라이선스 표기를 모으고, 넣으면 안 되는 것이 들어갔는지 확인한다 (build.ps1 이 PyInstaller 뒤에 부름).

    python packaging/collect_licenses.py build/dist/VoltNet

빌드에 쓴 가상환경의 파이썬으로 실행해야 한다: 실제로 묶인 버전의 라이선스 파일을 그 환경에서 복사한다.
결과: <앱 폴더>/LICENSE.txt, THIRD_PARTY_NOTICES.md, licenses/ (구성 요소별 원문 + VERSIONS.txt).
무엇이 왜 들어가는지는 저장소의 THIRD_PARTY_NOTICES.md.
"""
import glob
import importlib.metadata as md
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

# 설치판에 들어가는 파이썬 패키지 (requirements.txt 의 실행 의존성 + 그것들이 끌어오는 것).
# QT: 휠에 LGPL 원문이 없어서(상용 라이선스 안내문만 있음) 버전만 적고 원문은 STATIC 의 것을 넣는다
QT = ("PySide6", "PySide6_Essentials", "PySide6_Addons", "shiboken6")
BUNDLED = ("pyqtgraph", "numpy", "psutil")
# 실행 파일에 부트로더가 들어가는 빌드 도구
BUILD_TOOLS = ("pyinstaller",)
# 파이썬 패키지에 원문이 안 들어 있어서 저장소에 둔 것 (packaging/licenses/)
STATIC = {"LGPL-3.0.txt": "Qt-PySide6", "GPL-3.0.txt": "Qt-PySide6", "Apache-2.0.txt": "OpenSSL"}

# 오픈소스로는 GPL 로만 받을 수 있는 Qt 모듈 (https://doc.qt.io/qt-6/licensing.html, 2026-12-05 확인 + 예전 모듈 Charts·
# DataVisualization). 앱 코드를 MIT 로 내려면 설치판에 넣으면 안 된다.
GPL_ONLY_QT = ("canvaspainter", "coap", "graphs", "grpc", "httpserver", "lottie", "bodymovin", "mqtt", "networkauth",
               "qmlcompiler", "quick3d", "quicktimeline", "virtualkeyboard", "waylandcompositor", "charts",
               "datavisualization")


def is_license_file(path):
    low = path.replace("\\", "/").lower()
    name = low.rsplit("/", 1)[-1]
    return "licen" in name or name.startswith(("copying", "notice")) or "/licenses/" in low


def gpl_only_files(app_dir):
    """앱 폴더에서 GPL 전용 Qt 모듈로 보이는 파일들 (순수: 파일 이름만 봄)."""
    found = []
    for path in glob.glob(os.path.join(app_dir, "**", "*"), recursive=True):
        name = os.path.basename(path).lower()
        if name.endswith((".dll", ".pyd")) and name.startswith(("qt6", "qt")) and any(m in name for m in GPL_ONLY_QT):
            found.append(os.path.relpath(path, app_dir))
    return sorted(found)


def license_expr(dist):
    meta = dist.metadata
    return meta.get("License-Expression") or ((meta.get("License") or "").strip().splitlines() or [""])[0]


def copy_dist_licenses(name, out_dir):
    """설치된 패키지의 라이선스 파일을 out_dir/<패키지>/ 로. 반환: 복사한 파일 수."""
    dist = md.distribution(name)
    dest = os.path.join(out_dir, dist.metadata["Name"])
    n = 0
    for f in dist.files or []:
        rel = str(f).replace("\\", "/")
        if ".dist-info/" in rel and "/sboms/" not in rel and is_license_file(rel):
            target = os.path.join(dest, rel.split(".dist-info/", 1)[1].replace("licenses/", "", 1))
        elif name == "pyqtgraph" and rel.startswith("pyqtgraph/colors/maps/") and rel.endswith(".txt"):
            target = os.path.join(dest, "colormaps", os.path.basename(rel))       # 색 지도 데이터의 CC-BY·CC0 표기
        else:
            continue
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(dist.locate_file(f), target)
        n += 1
    return n


def main(app_dir):
    bad = gpl_only_files(app_dir)
    if bad:
        sys.exit("GPL 전용 Qt 모듈이 설치판에 들어갔습니다 (voltnet.spec 의 DROP 에 추가하세요):\n  " + "\n  ".join(bad))

    out = os.path.join(app_dir, "licenses")
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    shutil.copyfile(os.path.join(ROOT, "LICENSE"), os.path.join(app_dir, "LICENSE.txt"))
    shutil.copyfile(os.path.join(ROOT, "THIRD_PARTY_NOTICES.md"), os.path.join(app_dir, "THIRD_PARTY_NOTICES.md"))

    lines = [f"Python {sys.version.split()[0]} | PSF-2.0 | licenses/Python/LICENSE.txt"]
    os.makedirs(os.path.join(out, "Python"))
    shutil.copyfile(os.path.join(sys.base_prefix, "LICENSE.txt"), os.path.join(out, "Python", "LICENSE.txt"))
    for name in QT + BUNDLED + BUILD_TOOLS:
        dist = md.distribution(name)
        if name not in QT and copy_dist_licenses(name, out) == 0:
            sys.exit(f"{name} {dist.version} 에서 라이선스 파일을 찾지 못했습니다")
        lines.append(f"{name} {dist.version} | {license_expr(dist)}")
    for fname, folder in STATIC.items():
        os.makedirs(os.path.join(out, folder), exist_ok=True)
        shutil.copyfile(os.path.join(HERE, "licenses", fname), os.path.join(out, folder, fname))
    with open(os.path.join(out, "VERSIONS.txt"), "w", encoding="utf-8", newline="\r\n") as f:
        f.write("Versions bundled in this build (name version | license)\n" + "\n".join(lines) + "\n")
    print(f"licenses: {sum(len(fs) for _, _, fs in os.walk(out))} files -> {out}")


if __name__ == "__main__":
    main(sys.argv[1])
