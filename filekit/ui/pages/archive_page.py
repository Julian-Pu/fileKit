"""时间归档页：按文件修改时间批量整理到 年 / 月 子文件夹。"""

from __future__ import annotations

import os

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...core import archive, paths
from ...core import scan as scanner
from ...core.journal import JournalBatch
from ...core.models import ConflictPolicy, OpResult
from .. import theme
from ..widgets import (
    FilterPanel,
    PathPicker,
    SortStateMixin,
    TaskRunner,
    card,
    combo_policy,
    hint_label,
    make_table,
    open_in_explorer,
    policy_combo,
    section_label,
    settings,
)


class ArchiveModel(QAbstractTableModel, SortStateMixin):
    """归档预览表：勾选、名称、修改时间、大小、现在位置、归档到。"""

    HEADERS = ("", "名称", "修改时间", "大小", "现在位置", "归档到")
    COL_CHECK, COL_NAME, COL_TIME, COL_SIZE, COL_FROM, COL_TO = range(6)

    def __init__(self, granularity: str = archive.DEFAULT_GRANULARITY, parent=None) -> None:
        super().__init__(parent)
        self._items: list[archive.ArchiveItem] = []
        self._checked: set[str] = set()
        self._root = ""
        self._granularity = granularity

    # -------------------------------------------------- 数据
    def set_items(self, items: list[archive.ArchiveItem], root: str) -> None:
        self.beginResetModel()
        self._items = list(items)
        self._root = root
        self._checked = {i.record.path for i in self._items}
        self.endResetModel()

    def set_granularity(self, granularity: str) -> None:
        """切换粒度时重绘“归档到”列（目录重算交给页面，这里只负责刷新显示）。"""
        self._granularity = granularity
        if not self._items:
            return
        self.dataChanged.emit(
            self.index(0, self.COL_TO), self.index(len(self._items) - 1, self.COL_TO), [Qt.DisplayRole]
        )

    def items(self) -> list[archive.ArchiveItem]:
        return self._items

    def checked_records(self):
        return [i.record for i in self._items if i.record.path in self._checked]

    def checked_paths(self) -> list[str]:
        return [i.record.path for i in self._items if i.record.path in self._checked]

    def set_all_checked(self, checked: bool) -> None:
        self._checked = {i.record.path for i in self._items} if checked else set()
        self._touch_check_column()

    def invert_checks(self) -> None:
        all_paths = {i.record.path for i in self._items}
        self._checked = all_paths - self._checked
        self._touch_check_column()

    def remove_paths(self, paths_to_remove: list[str]) -> None:
        drop = set(paths_to_remove)
        items = [i for i in self._items if i.record.path not in drop]
        self.beginResetModel()
        self._items = items
        self._checked &= {i.record.path for i in items}
        self.endResetModel()

    def _touch_check_column(self) -> None:
        if self._items:
            self.dataChanged.emit(
                self.index(0, 0), self.index(len(self._items) - 1, 0), [Qt.CheckStateRole]
            )

    # -------------------------------------------------- 标准接口
    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._items)

    def columnCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):  # noqa: N802
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return self.header_text(section)
        if orientation == Qt.Horizontal and role == Qt.TextAlignmentRole and section == self.COL_SIZE:
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if orientation == Qt.Horizontal and role == Qt.FontRole:
            return self.header_font(section, QApplication.font())
        return None

    def flags(self, index):
        if not index.isValid():
            return Qt.NoItemFlags
        base = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        if index.column() == self.COL_CHECK:
            base |= Qt.ItemIsUserCheckable
        return base

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or index.row() >= len(self._items):
            return None
        item = self._items[index.row()]
        rec = item.record
        col = index.column()

        if role == Qt.CheckStateRole and col == self.COL_CHECK:
            return Qt.Checked if rec.path in self._checked else Qt.Unchecked
        if role == Qt.DisplayRole:
            if col == self.COL_NAME:
                return rec.name
            if col == self.COL_TIME:
                return rec.mtime_text
            if col == self.COL_SIZE:
                return rec.size_text
            if col == self.COL_FROM:
                if not self._root:
                    return rec.parent
                try:
                    rel = os.path.relpath(rec.parent, self._root)
                except ValueError:
                    return rec.parent
                return "根目录" if rel == "." else rel
            if col == self.COL_TO:
                return archive.folder_text(rec.mtime, self._granularity) + "\\"
            return None
        if role == Qt.TextAlignmentRole:
            if col == self.COL_SIZE:
                return int(Qt.AlignRight | Qt.AlignVCenter)
            if col == self.COL_CHECK:
                return int(Qt.AlignCenter)
            return int(Qt.AlignLeft | Qt.AlignVCenter)
        if role == Qt.ToolTipRole:
            return item.target_path
        if role == Qt.ForegroundRole and col in (self.COL_FROM, self.COL_TO):
            return QColor("#7A8093")
        return None

    def setData(self, index, value, role=Qt.EditRole) -> bool:  # noqa: N802
        if role == Qt.CheckStateRole and index.column() == self.COL_CHECK:
            rec = self._items[index.row()].record
            if Qt.CheckState(value) == Qt.Checked:
                self._checked.add(rec.path)
            else:
                self._checked.discard(rec.path)
            self.dataChanged.emit(index, index, [Qt.CheckStateRole])
            return True
        return False

    # -------------------------------------------------- 排序
    def sort(self, column: int, order=Qt.AscendingOrder) -> None:  # noqa: N802
        if column <= 0 or not self._items:
            return
        reverse = order == Qt.DescendingOrder
        if column == self.COL_SIZE:
            key = lambda i: i.record.size  # noqa: E731
        elif column == self.COL_TIME:
            key = lambda i: i.record.mtime  # noqa: E731
        elif column == self.COL_NAME:
            key = lambda i: paths.natural_key(i.record.name)  # noqa: E731
        elif column == self.COL_TO:
            key = lambda i: (archive.folder_text(i.record.mtime, self._granularity), paths.natural_key(i.record.name))  # noqa: E731
        else:
            key = lambda i: (i.record.parent.lower(), paths.natural_key(i.record.name))  # noqa: E731
        self.layoutAboutToBeChanged.emit()
        self._items.sort(key=key, reverse=reverse)
        self.layoutChanged.emit()
        self._set_sort_state(column, order)


class ArchivePage(QWidget):
    def __init__(self, tasks: TaskRunner, parent=None) -> None:
        super().__init__(parent)
        self.tasks = tasks
        self._pending = ""
        self._source = ""
        self._dest = ""
        self._model = ArchiveModel()
        self._build()
        self.tasks.finished.connect(self._on_task_done)
        self.tasks.failed.connect(self._on_task_failed)

    # ------------------------------------------------------------ 界面
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 18, 22, 14)
        outer.setSpacing(12)

        title = QLabel("时间归档")
        title.setObjectName("PageTitle")
        outer.addWidget(title)
        outer.addWidget(
            hint_label(
                "按文件的修改时间批量整理进「2024」「2024\\07」这类子文件夹，常用于手机相册、相机存储卡、下载目录。"
                "默认只预览，勾选后点「开始归档」才真正移动文件。"
            )
        )

        path_card = card((14, 10, 14, 10))
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(section_label("来源"))
        self.picker = PathPicker()
        self.picker.set_path(settings().value("last_dir", "", str))
        row.addWidget(self.picker, 1)
        self.scan_btn = QPushButton("扫描并预览")
        self.scan_btn.setObjectName("Primary")
        self.scan_btn.setMinimumWidth(110)
        self.stop_btn = QPushButton("停止")
        self.stop_btn.setFixedWidth(64)
        self.stop_btn.setEnabled(False)
        row.addWidget(self.scan_btn)
        row.addWidget(self.stop_btn)
        path_card.body.addLayout(row)
        outer.addWidget(path_card)

        self.filter_panel = FilterPanel(show_dirs=False)
        outer.addWidget(self.filter_panel)

        dest_card = card((14, 10, 14, 10))
        dest_row = QHBoxLayout()
        dest_row.setSpacing(10)
        dest_row.addWidget(section_label("归档到"))
        self.dest_picker = PathPicker("选择归档根目录，例如 E:\\归档…")
        self.dest_picker.set_path(settings().value("archive_dest", "", str))
        dest_row.addWidget(self.dest_picker, 1)
        dest_card.body.addLayout(dest_row)

        opt_row = QHBoxLayout()
        opt_row.setSpacing(10)
        opt_row.addWidget(QLabel("粒度"))
        self.granularity = QComboBox()
        for key, label in archive.GRANULARITIES.items():
            self.granularity.addItem(label, key)
        self.granularity.setCurrentIndex(
            max(0, self.granularity.findData(archive.DEFAULT_GRANULARITY))
        )
        self.granularity.setFixedWidth(196)
        opt_row.addWidget(self.granularity)

        opt_row.addWidget(QLabel("方式"))
        self.mode = QComboBox()
        self.mode.addItem("移动（原件搬走）", "move")
        self.mode.addItem("复制（原件保留）", "copy")
        self.mode.setFixedWidth(140)
        opt_row.addWidget(self.mode)

        opt_row.addWidget(QLabel("同名文件"))
        self.policy = policy_combo()
        opt_row.addWidget(self.policy)

        self.cleanup_box = QCheckBox("归档后清理空文件夹")
        opt_row.addWidget(self.cleanup_box)
        opt_row.addStretch(1)

        self.apply_btn = QPushButton("开始归档")
        self.apply_btn.setObjectName("Primary")
        self.apply_btn.setMinimumWidth(104)
        self.apply_btn.setEnabled(False)
        opt_row.addWidget(self.apply_btn)
        dest_card.body.addLayout(opt_row)
        outer.addWidget(dest_card)

        table_card = card((14, 12, 14, 10))
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.all_btn = QPushButton("全选")
        self.invert_btn = QPushButton("反选")
        self.clear_btn = QPushButton("取消勾选")
        for btn in (self.all_btn, self.invert_btn, self.clear_btn):
            btn.setFixedHeight(30)
            toolbar.addWidget(btn)

        toolbar.addSpacing(10)
        self.list_btn = QPushButton("文件清单")
        self.tree_btn = QPushButton("目录树")
        self.view_group = QButtonGroup(self)
        self.view_group.setExclusive(True)
        for i, btn in enumerate((self.list_btn, self.tree_btn)):
            btn.setCheckable(True)
            btn.setObjectName("Segment")
            btn.setFixedHeight(30)
            self.view_group.addButton(btn, i)
            toolbar.addWidget(btn)
        self.list_btn.setChecked(True)

        toolbar.addStretch(1)
        self.target_btn = QPushButton("打开归档目录")
        self.target_btn.setObjectName("Link")
        toolbar.addWidget(self.target_btn)
        table_card.body.addLayout(toolbar)

        self.view_stack = QStackedWidget()
        self.table = make_table(self._model, widths={2: 130, 3: 80, 4: 180, 5: 150})
        self.table.setColumnWidth(1, 240)
        self.view_stack.addWidget(self.table)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels(["归档目录", "文件数", "大小", "状态"])
        self.tree.setAlternatingRowColors(True)
        self.tree.setRootIsDecorated(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.setColumnWidth(1, 80)
        self.tree.setColumnWidth(2, 96)
        self.tree.setColumnWidth(3, 80)
        self.view_stack.addWidget(self.tree)
        table_card.body.addWidget(self.view_stack, 1)

        self.stats = QLabel("尚未扫描")
        self.stats.setObjectName("Stat")
        table_card.body.addWidget(self.stats)
        outer.addWidget(table_card, 1)

        # 连接
        self.scan_btn.clicked.connect(self.start_scan)
        self.stop_btn.clicked.connect(self.tasks.cancel)
        self.apply_btn.clicked.connect(self.start_archive)
        self.all_btn.clicked.connect(lambda: self._model.set_all_checked(True))
        self.invert_btn.clicked.connect(self._model.invert_checks)
        self.clear_btn.clicked.connect(lambda: self._model.set_all_checked(False))
        self.target_btn.clicked.connect(self._open_target)
        self.table.doubleClicked.connect(self._locate)
        self.picker.edit.returnPressed.connect(self.start_scan)
        self.granularity.currentIndexChanged.connect(self._on_granularity)
        self.view_group.idClicked.connect(self._on_view_changed)
        self.dest_picker.pathChanged.connect(self._on_dest_changed)
        self._model.dataChanged.connect(lambda *_: self._update_stats())
        self._model.modelReset.connect(self._on_model_reset)

    # ------------------------------------------------------------ 目录树预演
    def _on_model_reset(self) -> None:
        self._update_stats()
        self._fill_tree()

    def _on_view_changed(self, index: int) -> None:
        self.view_stack.setCurrentIndex(index)

    def _on_dest_changed(self, text: str) -> None:
        """目标目录改了就重算计划：目录树的“已存在/将新建”依赖它。"""
        self._dest = (text or "").strip().strip('"')
        if self._model.items():
            plan = archive.build_plan(
                [i.record for i in self._model.items()], self._dest or "", self.granularity.currentData()
            )
            self._model.set_items(plan, self._source)
        else:
            self._fill_tree()

    def _fill_tree(self) -> None:
        self.tree.clear()
        items = self._model.items()
        dest = self.dest_picker.path() or self._dest
        if not items or not dest:
            return
        root = archive.build_tree(items, dest, self.granularity.currentData())
        self._add_tree_node(root, None, top=True)
        self.tree.expandToDepth(1)

    def _add_tree_node(self, node, parent, top: bool = False) -> None:
        label = node.name if top else node.name + ("\\" if node.children else "")
        state = "已存在" if node.exists else "将新建"
        row = [label, str(node.files), paths.human_size(node.size), state]
        item = QTreeWidgetItem(self.tree if parent is None else parent, row)
        item.setToolTip(0, node.path)
        palette = theme.current_palette()
        item.setForeground(3, QColor(palette["muted"] if node.exists else palette["accent"]))
        if top:
            font = item.font(0)
            font.setBold(True)
            item.setFont(0, font)
        for child in node.children:
            self._add_tree_node(child, item)

    # ------------------------------------------------------------ 扫描
    def start_scan(self) -> None:
        root = self.picker.path()
        if not root or not os.path.isdir(paths.long_path(root)):
            QMessageBox.warning(self, "提示", "请先选择一个存在的文件夹。")
            return
        problems = self.filter_panel.errors()
        if problems:
            QMessageBox.warning(self, "大小条件有误", "\n".join(problems))
            return
        self._source = root
        settings().setValue("last_dir", root)
        filt = self.filter_panel.value()
        filt.include_dirs = False
        granularity = self.granularity.currentData()
        dest = self.dest_picker.path()
        self._dest = dest

        def job(worker):
            records = scanner.scan(
                root,
                filt,
                progress=lambda n, cur: worker.report(n, 0, f"已找到 {n} 项"),
                cancel=worker,
            )
            plan = archive.build_plan(records, dest, granularity) if dest else []
            return {
                "records": records,
                "plan": plan,
                "summary": archive.summarize_plan(plan) if plan else {},
                "has_dest": bool(dest),
            }

        self._run("正在扫描…", job, "archive:scan")

    def _on_granularity(self) -> None:
        self._model.set_granularity(self.granularity.currentData())
        if not self.dest_picker.path():
            self._update_stats()
            return
        # 目标目录已知时，直接按新粒度重算计划
        self._dest = self.dest_picker.path()
        plan = archive.build_plan([i.record for i in self._model.items()], self._dest, self.granularity.currentData())
        self._model.set_items(plan, self._source)
        self._update_stats()

    # ------------------------------------------------------------ 归档
    def start_archive(self) -> None:
        records = self._model.checked_records()
        if not records:
            QMessageBox.information(self, "提示", "请先勾选要归档的文件。")
            return
        dest = self.dest_picker.path()
        if not dest:
            QMessageBox.warning(self, "提示", "请先选择归档根目录。")
            return
        if os.path.normcase(os.path.abspath(dest)) == os.path.normcase(os.path.abspath(self._source)):
            QMessageBox.warning(self, "提示", "归档目录不能和来源目录相同，请换一个位置。")
            return
        self._dest = dest
        settings().setValue("archive_dest", dest)
        mode = self.mode.currentData()
        policy = combo_policy(self.policy)
        granularity = self.granularity.currentData()
        cleanup = self.cleanup_box.isChecked()
        total_size = sum(r.size for r in records)
        how = "移动" if mode == "move" else "复制"
        batch = JournalBatch(kind=mode, label=f"时间归档 {len(records)} 项 → {dest}")

        def job(worker):
            result = archive.archive_items(
                records,
                dest,
                granularity,
                policy,
                mode=mode,
                cleanup_empty=cleanup,
                source_root=self._source,
                progress=lambda d, t, text: worker.report(d, t, text),
                cancel=worker,
                journal=batch,
            )
            if batch.entries:
                batch.save()
            return {"result": result, "paths": [r.path for r in records], "dest": dest, "mode": how}

        self.apply_btn.setText(f"正在{how}…")
        self._run(f"正在{how} {len(records)} 项（{paths.human_size(total_size)}）…", job, "archive:apply")

    # ------------------------------------------------------------ 任务回调
    def _run(self, title: str, job, tag: str) -> None:
        if self.tasks.busy():
            QMessageBox.information(self, "请稍候", "还有任务在执行，请等待完成或点击停止。")
            return
        if self.tasks.run(title, job, tag):
            self._pending = tag
            self.set_busy(True)

    def set_busy(self, busy: bool) -> None:
        self.scan_btn.setEnabled(not busy)
        self.stop_btn.setEnabled(busy)
        self.apply_btn.setEnabled(not busy and bool(self._model.items()))
        if not busy:
            self.apply_btn.setText("开始归档")

    def _on_task_done(self, payload: dict) -> None:
        tag = payload.get("tag", "")
        if tag != self._pending:
            return
        self._pending = ""
        self.set_busy(False)
        data = payload.get("result") or {}

        if tag == "archive:scan":
            plan = data.get("plan") or []
            self._model.set_items(plan, self._source)
            self.apply_btn.setEnabled(bool(plan))
            self._update_stats()
            records = data.get("records") or []
            if not records:
                QMessageBox.information(self, "扫描完成", "没有找到符合条件的文件，试试放宽筛选条件。")
            elif not data.get("has_dest"):
                QMessageBox.information(
                    self, "还差一步", "已列出符合条件的文件，请在上方选择「归档到」的根目录，然后点「开始归档」。"
                )
            return

        result: OpResult | None = data.get("result")
        if result is None:
            return
        if tag == "archive:apply":
            failed_paths = {p for p, _ in result.failed}
            kept = [p for p in data.get("paths", []) if p not in failed_paths]
            self._model.remove_paths(kept)
            self._update_stats()
            text = result.summary() + f"\n目标：{data.get('dest', '')}"
            if result.failed:
                QMessageBox.warning(self, "部分文件归档失败", f"{text}\n\n{result.error_text()}")
            else:
                QMessageBox.information(self, "归档完成", text)

    def _on_task_failed(self, title: str, message: str) -> None:
        if not self._pending:
            return
        self._pending = ""
        self.set_busy(False)
        QMessageBox.critical(self, "执行失败", f"{title}\n{message}")

    # ------------------------------------------------------------ 杂项
    def _locate(self) -> None:
        rows = sorted({i.row() for i in self.table.selectionModel().selectedRows()})
        items = self._model.items()
        if rows and rows[0] < len(items):
            open_in_explorer(items[rows[0]].record.path, select=True)

    def _open_target(self) -> None:
        target = self.dest_picker.path() or self._dest
        if target and os.path.isdir(paths.long_path(target)):
            open_in_explorer(target)
        else:
            QMessageBox.information(self, "提示", "归档目录还不存在，归档后会自动创建。")

    def _update_stats(self) -> None:
        items = self._model.items()
        if not items:
            self.stats.setText("尚未扫描")
            return
        info = archive.summarize_plan(items)
        checked = self._model.checked_paths()
        text = (
            f"共 {info['files']} 个文件，合计 {paths.human_size(info['total_size'])}"
            f"｜将归入 {info['folders']} 个文件夹（需新建 {info['new_folders']} 个）"
            f"｜年份 {info['year_span']}"
        )
        if checked:
            chosen = sum(i.record.size for i in items if i.record.path in set(checked))
            text += f" ｜ 已勾选 {len(checked)} 项，{paths.human_size(chosen)}"
        self.stats.setText(text)
