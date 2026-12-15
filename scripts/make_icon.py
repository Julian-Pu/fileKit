"""生成程序图标（build/app.ico 与 docs/logo.png），不依赖 Pillow。

用法：python scripts/make_icon.py
"""

from __future__ import annotations

import os
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

try:  # 英文 Windows / CI 的 stdout 可能是 cp1252
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # pragma: no cover
    pass

from PySide6.QtCore import QBuffer, QIODevice  # noqa: E402
from PySide6.QtGui import QGuiApplication, QPixmap  # noqa: E402

from filekit.ui.icon import draw_icon  # noqa: E402


def png_bytes(pix: QPixmap) -> bytes:
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    pix.save(buffer, "PNG")
    return bytes(buffer.data())


def write_ico(png: bytes, path: str, size: int = 256) -> None:
    """手工写出 ICO 容器（内嵌 PNG，Windows Vista 及以上支持）。"""
    header = struct.pack("<HHH", 0, 1, 1)          # 保留位、类型=图标、数量=1
    dim = 0 if size >= 256 else size               # 0 表示 256
    entry = struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(png), 22)
    with open(path, "wb") as fp:
        fp.write(header + entry + png)


def main() -> int:
    app = QGuiApplication(sys.argv)  # noqa: F841  QPixmap 需要 GUI 应用实例
    build_dir = os.path.join(ROOT, "build")
    docs_dir = os.path.join(ROOT, "docs")
    os.makedirs(build_dir, exist_ok=True)
    os.makedirs(docs_dir, exist_ok=True)

    ico_path = os.path.join(build_dir, "app.ico")
    write_ico(png_bytes(draw_icon(256)), ico_path, 256)
    logo_path = os.path.join(docs_dir, "logo.png")
    draw_icon(256).save(logo_path, "PNG")
    print(f"已生成：{ico_path}")
    print(f"已生成：{logo_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
