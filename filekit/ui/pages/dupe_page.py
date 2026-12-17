"""重复文件页：内容级去重（大小 → 头部摘要 → 全文件哈希）。"""

from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...core import dupes, ops, paths
from ...core import scan as scanner
from ...core.journal import JournalBatch
from ...core.models import ConflictPolicy, OpResult, ScanFilter
from ..widgets import (
    PathPicker,
    TaskRunner,
    card,
    combo_policy,
    hint_label,
    open_in_explorer,
    policy_combo,
    section_label,
    settings,
)


class DupePage(QWidget):
    def __init__(self, tasks: TaskRunner, parent=None) -> None:
        super().__init__(parent)
        self.tasks = tasks
        self._pending = ""
        self._root = ""
        self._groups: list[dupes.DuplicateGroup] = []
        self._build()
        self.tasks.finished.connect(self._on_task_done)
        self.tasks.failed.connect(self._on_task_failed)

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 18, 22, 14)
        outer.setSpacing(12)

        title = QLabel("重复文件")
        title.setObjectName("PageTitle")
        outer.addWidget(title)
        outer.addWidget(
            hint_label("按文件内容（而不是文件名）比对，找出完全相同的副本。扫描只读不写；清理前请确认勾选项，建议先移入回收站。")
        )

        top_card = card((14, 10, 14, 10))
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(section_label("目录"))
        self.picker = PathPicker()
        self.picker.set_path(settings().value("last_dir", "", str))
        row.addWidget(self.picker, 1)
        row.addWidget(QLabel("最小大小"))
        self.min_size = QLineEdit("1MB")
        self.min_size.setFixedWidth(84)
        self.min_size.setToolTip("小于该大小的文件不参与比对，避免大量空文件干扰")
        row.addWidget(self.min_size)
        self.scan_btn = QPushButton("开始查找")
        self.scan_btn.setObjectName("Primary")
        self.scan_btn.setMinimumWidth(96)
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
        toolbar.addWidget(QLabel("保留"))
        self.keep_combo = QComboBox()
        for text, value in (("修改时间最早", "oldest"), ("修改时间最新", "newest"), ("路径最短", "shortest"), ("第一个", "first")):
            self.keep_combo.addItem(text, value)
        self.keep_combo.setFixedWidth(120)
        toolbar.addWidget(self.keep_combo)
        self.mark_btn = QPushButton("勾选多余副本")
        self.mark_btn.setFixedHeight(30)
        self.mark_btn.setToolTip("每组保留一个，其余全部勾选为待清理")
        toolbar.addWidget(self.mark_btn)
        self.clear_btn = QPushButton("清空勾选")
        self.clear_btn.setFixedHeight(30)
        toolbar.addWidget(self.clear_btn)
        toolbar.addStretch(1)
        toolbar.addWidget(QLabel("同名文件"))
        self.policy = policy_combo()
        toolbar.addWidget(self.policy)
        self.recycle_btn = QPushButton("移入回收站")
        self.recycle_btn.setObjectName("Danger")
        self.purge_btn = QPushButton("永久删除")
        self.purge_btn.setObjectName("Danger")
        self.move_btn = QPushButton("移动到…")
        for btn in (self.recycle_btn, self.purge_btn, self.move_btn):
            btn.setFixedHeight(30)
            btn.setEnabled(False)
            btn.setToolTip("先在下方勾选要清理的副本（「勾选多余副本」可一键标记）")
            toolbar.addWidget(btn)
        list_card.body.addLayout(toolbar)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["文件", "大小", "修改时间"])
        self.tree.setAlternatingRowColors(True)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tree.setTextElideMode(Qt.ElideMiddle)
        self.tree.setUniformRowHeights(True)
        self.tree.header().setStretchLastSection(False)
        self.tree.setColumnWidth(1, 100)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.setColumnWidth(2, 140)
        self.tree.itemChanged.connect(lambda *_: self._update_stats())
        list_card.body.addWidget(self.tree, 1)

        stats_row = QHBoxLayout()
        self.stats = QLabel("尚未查找")
        self.stats.setObjectName("Stat")
        stats_row.addWidget(self.stats, 1)
        list_card.body.addLayout(stats_row)
        outer.addWidget(list_card, 1)

        self.scan_btn.clicked.connect(self.start_scan)
        self.stop_btn.clicked.connect(self.tasks.cancel)
        self.mark_btn.clicked.connect(self.mark_extras)
        self.clear_btn.clicked.connect(self.clear_marks)
        self.recycle_btn.clicked.connect(lambda: self._delete(True))
        self.purge_btn.clicked.connect(lambda: self._delete(False))
        self.move_btn.clicked.connect(self._move)
        self.tree.itemDoubleClicked.connect(lambda item, _c: self._locate(item))

    # ------------------------------------------------------------ 扫描
    def start_scan(self) -> None:
        root = self.picker.path()
        if not root or not os.path.isdir(paths.long_path(root)):
            QMessageBox.warning(self, "提示", "请先选择一个存在的文件夹。")
            return
        min_size = paths.parse_size(self.min_size.text()) or 1
        self._root = root
        settings().setValue("last_dir", root)
        self.tree.clear()
        self._groups = []
        self._update_stats()

        def job(worker):
            groups = dupes.find_duplicates(
                root,
                min_size,
                ScanFilter(),
                progress=lambda d, t, text: worker.report(d, t, text),
                cancel=worker,
            )
            return {"groups": groups}

        self._run("正在比对文件内容…", job, "dupe:scan")

    # ------------------------------------------------------------ 结果
    def _populate(self, groups: list[dupes.DuplicateGroup]) -> None:
        self._groups = groups
        self.tree.blockSignals(True)
        self.tree.clear()
        for idx, group in enumerate(groups, 1):
            top = QTreeWidgetItem(
                [
                    f"第 {idx} 组 · {group.count} 个相同文件 · 每个 {group.size_text} · 可释放 {paths.human_size(group.wasted)}",
                    "",
                    "",
                ]
            )
            font = top.font(0)
            font.setBold(True)
            top.setFont(0, font)
            self.tree.addTopLevelItem(top)
            top.setFirstColumnSpanned(True)
            for rec in group.files:
                child = QTreeWidgetItem([rec.path, rec.size_text, rec.mtime_text])
                child.setData(0, Qt.UserRole, rec.path)
                child.setToolTip(0, rec.path)
                child.setFlags(child.flags() | Qt.ItemIsUserCheckable)
                child.setCheckState(0, Qt.Unchecked)
                top.addChild(child)
            top.setExpanded(True)
        self.tree.blockSignals(False)
        self._update_stats()

    def _iter_children(self):
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            for j in range(top.childCount()):
                yield top, top.child(j)

    def mark_extras(self) -> None:
        if not self._groups:
            QMessageBox.information(self, "提示", "请先查找重复文件。")
            return
        strategy = self.keep_combo.currentData()
        self.tree.blockSignals(True)
        keep_paths: set[str] = set()
        for group in self._groups:
            keep_paths.add(group.files[dupes.keep_index(group, strategy)].path)
        for _top, child in self._iter_children():
            child.setCheckState(0, Qt.Unchecked if child.data(0, Qt.UserRole) in keep_paths else Qt.Checked)
        self.tree.blockSignals(False)
        self._update_stats()

    def clear_marks(self) -> None:
        self.tree.blockSignals(True)
        for _top, child in self._iter_children():
            child.setCheckState(0, Qt.Unchecked)
        self.tree.blockSignals(False)
        self._update_stats()

    def checked_paths(self) -> list[str]:
        result = []
        for _top, child in self._iter_children():
            if child.checkState(0) == Qt.Checked:
                path = child.data(0, Qt.UserRole)
                if path:
                    result.append(path)
        return result

    def _locate(self, item: QTreeWidgetItem) -> None:
        path = item.data(0, Qt.UserRole)
        if path:
            open_in_explorer(path, select=True)

    # ------------------------------------------------------------ 清理
    def _delete(self, to_recycle: bool) -> None:
        target = self.checked_paths()
        if not target:
            QMessageBox.information(self, "提示", "请先勾选要清理的重复文件，可点击「勾选多余副本」自动标记。")
            return
        how = "移入回收站" if to_recycle else "永久删除"
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("确认清理")
        box.setText(f"即将{how} {len(target)} 个文件。")
        box.setInformativeText("每组都会保留一个未被勾选的文件。" if to_recycle else "永久删除无法恢复，请确认勾选正确。")
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.Cancel)
        box.button(QMessageBox.Yes).setText("确认")
        box.button(QMessageBox.Cancel).setText("取消")
        if box.exec() != QMessageBox.Yes:
            return
        batch = JournalBatch(kind="delete", label=f"重复文件清理 {len(target)} 项")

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
            return {"result": result, "paths": target, "label": how}

        self._run("正在清理…", job, "dupe:delete")

    def _move(self) -> None:
        target = self.checked_paths()
        if not target:
            QMessageBox.information(self, "提示", "请先勾选要移动的重复文件。")
            return
        dest = QFileDialog.getExistingDirectory(self, "选择目标文件夹", settings().value("last_dest", self._root, str))
        if not dest:
            return
        settings().setValue("last_dest", dest)
        policy = combo_policy(self.policy)
        batch = JournalBatch(kind="move", label=f"重复文件移出 {len(target)} 项")

        def job(worker):
            result = ops.move_items(
                target,
                dest,
                policy,
                progress=lambda d, t, text: worker.report(d, t, text),
                cancel=worker,
                journal=batch,
            )
            if batch.entries:
                batch.save()
            return {"result": result, "paths": target, "label": "移动"}

        self._run("正在移动…", job, "dupe:move")

    def _remove_items(self, removed: list[str]) -> None:
        drop = set(removed)
        self.tree.blockSignals(True)
        for i in reversed(range(self.tree.topLevelItemCount())):
            top = self.tree.topLevelItem(i)
            for j in reversed(range(top.childCount())):
                if top.child(j).data(0, Qt.UserRole) in drop:
                    top.removeChild(top.child(j))
            if top.childCount() <= 1:
                self.tree.takeTopLevelItem(i)
        self.tree.blockSignals(False)
        self._groups = [g for g in self._groups if any(os.path.exists(paths.long_path(f.path)) for f in g.files)]
        self._update_stats()

    # ------------------------------------------------------------ 任务
    def _run(self, title: str, job, tag: str) -> None:
        if self.tasks.busy():
            QMessageBox.information(self, "请稍候", "还有任务在执行，请等待完成或点击停止。")
            return
        if self.tasks.run(title, job, tag):
            self._pending = tag
            self.scan_btn.setEnabled(False)
            self.stop_btn.setEnabled(True)
            self._enable_actions(False)

    def _finish(self) -> None:
        self._pending = ""
        self.scan_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        # 三个清理按钮的可用状态由「已勾选多少」决定，统一在 _update_stats 里刷新
        self._update_stats()

    def _enable_actions(self, enabled: bool) -> None:
        for btn in (self.recycle_btn, self.purge_btn, self.move_btn):
            btn.setEnabled(enabled)

    def _on_task_done(self, payload: dict) -> None:
        tag = payload.get("tag", "")
        if tag != self._pending:
            return
        self._finish()
        data = payload.get("result") or {}
        if tag == "dupe:scan":
            groups = data.get("groups", [])
            self._populate(groups)
            if not groups:
                QMessageBox.information(self, "查找完成", "没有发现重复文件。")
            return
        result: OpResult = data.get("result")
        if result is None:
            return
        failed = {p for p, _ in result.failed}
        kept = [p for p in data.get("paths", []) if p not in failed]
        self._remove_items(kept)
        if result.failed:
            QMessageBox.warning(self, "部分操作失败", f"{result.summary()}\n\n{result.error_text()}")
        else:
            QMessageBox.information(self, "操作完成", f"{data.get('label', '操作')}：{result.summary()}")

    def _on_task_failed(self, title: str, message: str) -> None:
        if not self._pending:
            return
        self._finish()
        QMessageBox.critical(self, "执行失败", f"{title}\n{message}")

    def _update_stats(self) -> None:
        groups = self.tree.topLevelItemCount()
        files = sum(1 for _t, _c in self._iter_children())
        checked = self.checked_paths()
        size = 0
        for _top, child in self._iter_children():
            if child.checkState(0) == Qt.Checked:
                try:
                    size += os.path.getsize(paths.long_path(child.data(0, Qt.UserRole)))
                except OSError:
                    pass
        text = f"{groups} 组重复，{files} 个文件"
        if groups == 0:
            text = "尚未发现重复文件" if not self._pending else "正在比对…"
        elif checked:
            text += f" ｜ 已勾选 {len(checked)} 项，{paths.human_size(size)}"
        else:
            text += " ｜ 勾选要清理的副本（每组保留一个）"
        self.stats.setText(text)
        self._enable_actions(bool(checked) and not self._pending)
