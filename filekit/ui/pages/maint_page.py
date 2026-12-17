"""空文件夹清理页：找出完全没有内容的目录并批量删除。"""

from __future__ import annotations

import os

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from ...core import ops, paths
from ...core import scan as scanner
from ...core.journal import JournalBatch
from ...core.models import OpResult
from ..widgets import (
    PathPicker,
    TaskRunner,
    card,
    hint_label,
    open_folder,
    section_label,
    settings,
)


class MaintPage(QWidget):
    def __init__(self, tasks: TaskRunner, parent=None) -> None:
        super().__init__(parent)
        self.tasks = tasks
        self._pending = ""
        self._root = ""
        self._build()
        self.tasks.finished.connect(self._on_task_done)
        self.tasks.failed.connect(self._on_task_failed)

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 18, 22, 14)
        outer.setSpacing(12)

        title = QLabel("空文件夹清理")
        title.setObjectName("PageTitle")
        outer.addWidget(title)
        outer.addWidget(
            hint_label("找出完全没有文件的文件夹（包括只装着空文件夹的目录），按层级从深到浅排列。删除前请确认列表中确实没有需要保留的目录结构。")
        )

        top_card = card((14, 10, 14, 10))
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(section_label("目录"))
        self.picker = PathPicker()
        self.picker.set_path(settings().value("last_dir", "", str))
        row.addWidget(self.picker, 1)
        self.scan_btn = QPushButton("查找空文件夹")
        self.scan_btn.setObjectName("Primary")
        self.scan_btn.setMinimumWidth(110)
        self.stop_btn = QPushButton("停止")
        self.stop_btn.setFixedWidth(64)
        self.stop_btn.setEnabled(False)
        row.addWidget(self.scan_btn)
        row.addWidget(self.stop_btn)
        top_card.body.addLayout(row)
        outer.addWidget(top_card)

        list_card = card()
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.select_all_btn = QPushButton("全选")
        self.clear_btn = QPushButton("清空勾选")
        self.open_btn = QPushButton("打开所选")
        self.open_btn.setObjectName("Link")
        self.open_btn.setToolTip("在资源管理器里打开当前选中的空文件夹（双击某一行效果相同）")
        self.open_btn.setEnabled(False)
        for btn in (self.select_all_btn, self.clear_btn):
            btn.setFixedHeight(30)
            toolbar.addWidget(btn)
        toolbar.addWidget(self.open_btn)
        toolbar.addStretch(1)
        self.recycle_btn = QPushButton("删除到回收站")
        self.recycle_btn.setObjectName("Danger")
        self.purge_btn = QPushButton("永久删除")
        self.purge_btn.setObjectName("Danger")
        for btn in (self.recycle_btn, self.purge_btn):
            btn.setFixedHeight(30)
            btn.setEnabled(False)
            toolbar.addWidget(btn)
        list_card.body.addLayout(toolbar)

        self.list = QListWidget()
        self.list.setObjectName("Records")
        self.list.setAlternatingRowColors(True)
        self.list.setUniformItemSizes(True)
        self.list.setToolTip("双击一行可在资源管理器里打开该空文件夹")
        list_card.body.addWidget(self.list, 1)

        self.stats = QLabel("尚未查找")
        self.stats.setObjectName("Stat")
        list_card.body.addWidget(self.stats)
        outer.addWidget(list_card, 1)

        self.scan_btn.clicked.connect(self.start_scan)
        self.stop_btn.clicked.connect(self.tasks.cancel)
        self.select_all_btn.clicked.connect(lambda: self._set_all(True))
        self.clear_btn.clicked.connect(lambda: self._set_all(False))
        self.recycle_btn.clicked.connect(lambda: self._delete(True))
        self.purge_btn.clicked.connect(lambda: self._delete(False))
        self.list.itemChanged.connect(lambda *_: self._update_stats())
        self.list.itemSelectionChanged.connect(self._update_stats)
        self.list.itemDoubleClicked.connect(self._open_item)
        self.open_btn.clicked.connect(self._open_selected)

    # ------------------------------------------------------------ 打开位置
    def _open_item(self, item: QListWidgetItem) -> None:
        self._open_path(item.data(Qt.UserRole) or "")

    def _open_selected(self) -> None:
        item = self.list.currentItem()
        if item is None:
            QMessageBox.information(self, "提示", "请先在列表里选中一个空文件夹。")
            return
        self._open_path(item.data(Qt.UserRole) or "")

    def _open_path(self, folder: str) -> None:
        """精确打开这一个目录；找不到时明确告知，而不是悄悄打开上级目录。"""
        if not folder:
            return
        if not open_folder(folder):
            QMessageBox.information(
                self,
                "文件夹已不存在",
                f"打不开这个文件夹，可能已被删除或移动：\n{folder}\n\n可以重新点「查找空文件夹」刷新列表。",
            )

    # ------------------------------------------------------------ 查找
    def start_scan(self) -> None:
        root = self.picker.path()
        if not root or not os.path.isdir(paths.long_path(root)):
            QMessageBox.warning(self, "提示", "请先选择一个存在的文件夹。")
            return
        self._root = root
        settings().setValue("last_dir", root)
        self.list.clear()

        def job(worker):
            dirs = scanner.find_empty_dirs(root, cancel=worker)
            return {"dirs": dirs}

        if self.tasks.busy():
            QMessageBox.information(self, "请稍候", "还有任务在执行，请等待完成或点击停止。")
            return
        if self.tasks.run("正在查找空文件夹…", job, "maint:scan"):
            self._pending = "maint:scan"
            self.scan_btn.setEnabled(False)
            self.stop_btn.setEnabled(True)

    def _fill(self, dirs: list[str]) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        for folder in dirs:
            item = QListWidgetItem(folder)
            item.setData(Qt.UserRole, folder)
            item.setSizeHint(QSize(0, 32))
            item.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_DirIcon))
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Unchecked)
            item.setToolTip(folder)
            self.list.addItem(item)
        self.list.blockSignals(False)
        self._update_stats()

    def _set_all(self, checked: bool) -> None:
        self.list.blockSignals(True)
        for i in range(self.list.count()):
            self.list.item(i).setCheckState(Qt.Checked if checked else Qt.Unchecked)
        self.list.blockSignals(False)
        self._update_stats()

    def checked(self) -> list[str]:
        return [
            self.list.item(i).data(Qt.UserRole)
            for i in range(self.list.count())
            if self.list.item(i).checkState() == Qt.Checked
        ]

    # ------------------------------------------------------------ 删除
    def _delete(self, to_recycle: bool) -> None:
        target = self.checked()
        if not target:
            QMessageBox.information(self, "提示", "请先勾选要删除的空文件夹。")
            return
        how = "删除到回收站" if to_recycle else "永久删除"
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("确认删除")
        box.setText(f"即将{how} {len(target)} 个空文件夹。")
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.Cancel)
        box.button(QMessageBox.Yes).setText("确认")
        box.button(QMessageBox.Cancel).setText("取消")
        if box.exec() != QMessageBox.Yes:
            return
        batch = JournalBatch(kind="delete", label=f"空文件夹 {len(target)} 个")

        def job(worker):
            result = ops.delete_items(
                target,
                to_recycle=to_recycle,
                progress=lambda d, t, text: worker.report(d, t, text),
                cancel=worker,
                journal=batch,
            )
            if batch.entries:
                batch.save()
            return {"result": result, "paths": target}

        if self.tasks.busy():
            QMessageBox.information(self, "请稍候", "还有任务在执行，请等待完成或点击停止。")
            return
        if self.tasks.run("正在删除空文件夹…", job, "maint:delete"):
            self._pending = "maint:delete"
            self.recycle_btn.setEnabled(False)
            self.purge_btn.setEnabled(False)

    # ------------------------------------------------------------ 任务
    def _on_task_done(self, payload: dict) -> None:
        tag = payload.get("tag", "")
        if tag != self._pending:
            return
        self._pending = ""
        self.scan_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.recycle_btn.setEnabled(True)
        self.purge_btn.setEnabled(True)
        data = payload.get("result") or {}
        if tag == "maint:scan":
            dirs = data.get("dirs", [])
            self._fill(dirs)
            if not dirs:
                QMessageBox.information(self, "查找完成", "没有发现空文件夹。")
            return
        result: OpResult = data.get("result")
        if result is None:
            return
        failed = {p for p, _ in result.failed}
        removed = set(p for p in data.get("paths", []) if p not in failed)
        self.list.blockSignals(True)
        for i in reversed(range(self.list.count())):
            if self.list.item(i).data(Qt.UserRole) in removed:
                self.list.takeItem(i)
        self.list.blockSignals(False)
        self._update_stats()
        if result.failed:
            QMessageBox.warning(self, "部分删除失败", f"{result.summary()}\n\n{result.error_text()}")
        else:
            QMessageBox.information(self, "删除完成", result.summary())

    def _on_task_failed(self, title: str, message: str) -> None:
        if not self._pending:
            return
        self._pending = ""
        self.scan_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        QMessageBox.critical(self, "执行失败", f"{title}\n{message}")

    def _update_stats(self) -> None:
        total = self.list.count()
        checked = len(self.checked())
        current = self.list.currentItem()
        self.open_btn.setEnabled(current is not None)
        if total == 0:
            self.stats.setText("尚未发现空文件夹" if not self._pending else "正在查找…")
            return
        text = f"共 {total} 个空文件夹"
        text += f" ｜ 已勾选 {checked} 个" if checked else " ｜ 勾选后即可删除"
        if current is not None:
            full = current.data(Qt.UserRole) or ""
            text += f" ｜ 选中：{paths.shorten_path(full)}"
            self.stats.setToolTip(full)
        else:
            self.stats.setToolTip("")
        self.stats.setText(text)
