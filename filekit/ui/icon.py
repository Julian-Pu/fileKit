"""程序图标绘制（纯代码生成，无需外部图片资源）。"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap


def draw_icon(size: int) -> QPixmap:
    """画一个蓝色文件夹 + 文件行的图标。"""
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.Antialiasing)
    s = size / 64.0

    # 先画标签，再画主体覆盖其下缘，得到干净的文件夹轮廓
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("#1F5BEF"))
    painter.drawRoundedRect(QRectF(6 * s, 8 * s, 27 * s, 14 * s), 4 * s, 4 * s)
    painter.setBrush(QColor("#2F6BFF"))
    painter.drawRoundedRect(QRectF(6 * s, 14 * s, 52 * s, 36 * s), 6 * s, 6 * s)

    # 文件行
    painter.setBrush(QColor(255, 255, 255, 240))
    for index, width in enumerate((36, 24, 30)):
        painter.drawRoundedRect(
            QRectF(13 * s, (23 + index * 7.5) * s, width * s, 3.2 * s), 1.6 * s, 1.6 * s
        )
    painter.end()
    return pix


def make_app_icon() -> QIcon:
    """生成多尺寸 QIcon，用于窗口与任务栏。"""
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(draw_icon(size))
    return icon
