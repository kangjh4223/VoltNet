"""앱 아이콘 PNG 로 Windows 아이콘(.ico)을 만든다 (build.ps1 이 부름). 저장소에는 PNG 만 두고 .ico 는 빌드 때 만든다.

    python packaging/make_icon.py netdiag/ui/assets/app_icon_light.png build/VoltNet.ico

.ico 는 크기별 PNG 를 그대로 담을 수 있다 (Windows Vista 이후). 크기 줄이기는 앱이 이미 쓰는 PySide6 로 한다.
"""
import struct
import sys

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QImage

SIZES = (16, 24, 32, 48, 64, 128, 256)


def png_bytes(img, size):
    scaled = img.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    if not scaled.save(buf, "PNG"):
        raise RuntimeError(f"PNG 로 바꾸지 못했습니다 ({size}px)")
    return bytes(buf.data())


def build_ico(pngs):
    """pngs: [(크기, PNG 바이트)] → .ico 바이트. 256 은 칸에 0 으로 적는 것이 규칙."""
    head = struct.pack("<HHH", 0, 1, len(pngs))
    offset = len(head) + 16 * len(pngs)
    entries, blobs = b"", b""
    for size, data in pngs:
        entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset)
        blobs += data
        offset += len(data)
    return head + entries + blobs


def main(src, dst):
    img = QImage(src)
    if img.isNull():
        sys.exit(f"그림을 읽지 못했습니다: {src}")
    with open(dst, "wb") as f:
        f.write(build_ico([(s, png_bytes(img, s)) for s in SIZES]))


if __name__ == "__main__":
    main(*sys.argv[1:3])
