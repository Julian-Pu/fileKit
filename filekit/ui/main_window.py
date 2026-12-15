"""主窗口：左侧导航 + 页面堆栈 + 底部任务进度条。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME, __version__
from .pages.archive_page import ArchivePage
from .pages.dupe_page import DupePage
from .pages.journal_page import JournalPage
from .pages.maint_page import MaintPage
from .pages.rename_page import RenamePage
from .pages.scan_page import ScanPage
from .theme import make_app_icon
from .widgets import TaskRunner


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} FileKit {__version__}")
        self.setWindowIcon(make_app_icon())
        self.resize(1200, 800)
        self.setMinimumSize(1024, 680)
        self.tasks = TaskRunner(self)
        self._centered = False
        self._build()
        self._wire_tasks()
        self._center()

    # ------------------------------------------------------------ 布局
    def _build(self) -> None:
        root = QWidget()
        root.setObjectName("Root")
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # 侧边栏
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(206)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(14, 18, 14, 14)
        side.setSpacing(12)

        brand = QHBoxLayout()
        brand.setSpacing(9)
        icon_label = QLabel()
        icon_label.setPixmap(make_app_icon().pixmap(30, 30))
        brand.addWidget(icon_label)
        text_box = QVBoxLayout()
        text_box.setSpacing(0)
        app_title = QLabel("文件处理工具")
        app_title.setObjectName("AppTitle")
        app_sub = QLabel("FileKit")
        app_sub.setObjectName("AppSub")
        text_box.addWidget(app_title)
        text_box.addWidget(app_sub)
        brand.addLayout(text_box)
        brand.addStretch(1)
        side.addLayout(brand)

        self.nav = QListWidget()
        self.nav.setObjectName("Nav")
        self.nav.setFocusPolicy(Qt.NoFocus)
        for name in ("扫描与筛选", "批量重命名", "时间归档", "重复文件", "空文件夹清理", "操作记录与设置"):
            item = QListWidgetItem(name)
            item.setSizeHint(item.sizeHint())
            self.nav.addItem(item)
        self.nav.setCurrentRow(0)
        side.addWidget(self.nav, 1)

        version = QLabel(f"版本 {__version__}")
        version.setObjectName("AppSub")
        side.addWidget(version)
        layout.addWidget(sidebar)

        # 内容区
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)

        self.stack = QStackedWidget()
        self.pages = [
            ScanPage(self.tasks),
            RenamePage(self.tasks),
            ArchivePage(self.tasks),
            DupePage(self.tasks),
            MaintPage(self.tasks),
            JournalPage(self.tasks),
        ]
        for page in self.pages:
            self.stack.addWidget(page)
        content_layout.addWidget(self.stack, 1)

        footer = QFrame()
        footer.setObjectName("Footer")
        footer.setFixedHeight(40)
        foot = QHBoxLayout(footer)
        foot.setContentsMargins(18, 4, 18, 4)
        foot.setSpacing(12)
        self.status_label = QLabel("就绪")
        self.status_label.setObjectName("Hint")
        foot.addWidget(self.status_label, 1)
        self.progress = QProgressBar()
        self.progress.setFixedWidth(240)
        self.progress.setTextVisible(False)
        self.progress.setVisible(False)
        foot.addWidget(self.progress)
        self.cancel_btn = QPushButton("取消任务")
        self.cancel_btn.setObjectName("Link")
        self.cancel_btn.setVisible(False)
        foot.addWidget(self.cancel_btn)
        content_layout.addWidget(footer)
        layout.addWidget(content, 1)

        self.setCentralWidget(root)

        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.cancel_btn.clicked.connect(self.tasks.cancel)

    def _center(self) -> None:
        """按当前屏幕可用区域居中，并保证窗口不超出屏幕（高 DPI / 小屏友好）。"""
        from PySide6.QtGui import QCursor

        screen = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        width = min(self.width(), max(900, geo.width() - 60))
        height = min(self.height(), max(620, geo.height() - 80))
        self.resize(width, height)
        frame = self.frameGeometry()
        frame.moveCenter(geo.center())
        self.move(max(geo.left(), frame.left()), max(geo.top(), frame.top()))

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._centered:
            self._centered = True
            self._center()

    # ------------------------------------------------------------ 任务状态
    def _wire_tasks(self) -> None:
        self.tasks.started.connect(self._on_started)
        self.tasks.progressed.connect(self._on_progress)
        self.tasks.finished.connect(lambda _payload: self._on_idle())
        self.tasks.failed.connect(lambda _title, _msg: self._on_idle())

    def _on_started(self, title: str) -> None:
        self.status_label.setText(title)
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)  # 不确定进度
        self.cancel_btn.setVisible(True)

    def _on_progress(self, done: int, total: int, text: str) -> None:
        if total and total > 0:
            self.progress.setRange(0, total)
            self.progress.setValue(min(done, total))
            self.status_label.setText(f"{text}（{done}/{total}）" if text else f"{done}/{total}")
        else:
            self.progress.setRange(0, 0)
            if text:
                self.status_label.setText(text)

    def _on_idle(self) -> None:
        if self.tasks.busy():
            return
        self.progress.setVisible(False)
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.cancel_btn.setVisible(False)
        self.status_label.setText("就绪")
        page = self.stack.currentWidget()
        if hasattr(page, "_update_undo_state"):
            page._update_undo_state()
