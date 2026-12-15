"""扫描与筛选页：查找任意大小 / 格式 / 名称的文件，并对勾选项执行移动、复制、删除。"""

from __future__ import annotations

import csv
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...core import ops, paths
from ...core import scan as scanner
from ...core.journal import JournalBatch
from ...core.models import ConflictPolicy, OpResult
from ..widgets import (
    FileTableModel,
    FilterPanel,
    LocateButtonDelegate,
    PathPicker,
    TaskRunner,
    card,
    combo_policy,
    hint_label,
    make_table,
    open_in_explorer,
    policy_combo,
    section_label,
    settings,
    sort_order_value,
)


class ScanPage(QWidget):
    def __init__(self, tasks: TaskRunner, parent=None) -> None:
        super().__init__(parent)
        self.tasks = tasks
        self._pending = ""
        self._root = ""
        self._model = FileTableModel()
        self._build()
        self.tasks.finished.connect(self._on_task_done)
        self.tasks.failed.connect(self._on_task_failed)

    # ------------------------------------------------------------ 界面
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 18, 22, 14)
        outer.setSpacing(12)

        title = QLabel("扫描与筛选")
        title.setObjectName("PageTitle")
        outer.addWidget(title)
        outer.addWidget(
            hint_label("按格式、名称、大小等条件查找文件，勾选后可直接移动、复制或删除。默认不会改动任何文件，只有点击操作按钮才执行。")
        )

        path_card = card((14, 10, 14, 10))
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(section_label("目录"))
        self.picker = PathPicker()
        self.picker.set_path(settings().value("last_dir", "", str))
        row.addWidget(self.picker, 1)
        self.scan_btn = QPushButton("开始扫描")
        self.scan_btn.setObjectName("Primary")
        self.scan_btn.setMinimumWidth(96)
        self.stop_btn = QPushButton("停止")
        self.stop_btn.setEnabled(False)
        self.stop_btn.setFixedWidth(64)
        row.addWidget(self.scan_btn)
        row.addWidget(self.stop_btn)
        path_card.body.addLayout(row)
        outer.addWidget(path_card)

        self.filter_panel = FilterPanel()
        outer.addWidget(self.filter_panel)

        table_card = card((14, 12, 14, 10))
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.all_btn = QPushButton("全选")
        self.invert_btn = QPushButton("反选")
        self.clear_btn = QPushButton("取消勾选")
        for btn in (self.all_btn, self.invert_btn, self.clear_btn):
            btn.setFixedHeight(30)
            toolbar.addWidget(btn)
        toolbar.addStretch(1)
        toolbar.addWidget(QLabel("同名文件"))
        self.policy = policy_combo()
        toolbar.addWidget(self.policy)
        self.move_btn = QPushButton("移动到…")
        self.copy_btn = QPushButton("复制到…")
        self.recycle_btn = QPushButton("删除到回收站")
        self.recycle_btn.setObjectName("Danger")
        self.purge_btn = QPushButton("永久删除")
        self.purge_btn.setObjectName("Danger")
        for btn in (self.move_btn, self.copy_btn, self.recycle_btn, self.purge_btn):
            btn.setFixedHeight(30)
            btn.setEnabled(False)
            toolbar.addWidget(btn)
        table_card.body.addLayout(toolbar)

        self.table = make_table(self._model, widths={2: 70, 3: 96, 4: 140, 5: 220}, sortable=True)
        self.table.setColumnWidth(1, 250)
        self._locate_delegate = LocateButtonDelegate(self.table)
        self.table.setItemDelegateForColumn(FileTableModel.COL_DIR, self._locate_delegate)
        self._locate_delegate.locateRequested.connect(self._open_row_location)
        table_card.body.addWidget(self.table, 1)

        stats_row = QHBoxLayout()
        self.stats = QLabel("尚未扫描")
        self.stats.setObjectName("Stat")
        stats_row.addWidget(self.stats, 1)
        self.sort_label = QLabel("未排序（点列头排序）")
        self.sort_label.setObjectName("Hint")
        self.sort_label.setToolTip("点一次列头按正序，再点一次切反序；当前排序列的列头会显示 ↑ / ↓")
        stats_row.addWidget(self.sort_label)
        self.export_btn = QPushButton("导出 CSV")
        self.export_btn.setObjectName("Link")
        stats_row.addWidget(self.export_btn)
        table_card.body.addLayout(stats_row)
        outer.addWidget(table_card, 1)

        # 连接
        self.scan_btn.clicked.connect(self.start_scan)
        self.stop_btn.clicked.connect(self.tasks.cancel)
        self.all_btn.clicked.connect(lambda: self._model.set_all_checked(True))
        self.invert_btn.clicked.connect(self._model.invert_checks)
        self.clear_btn.clicked.connect(lambda: self._model.set_all_checked(False))
        self.move_btn.clicked.connect(lambda: self._transfer("move"))
        self.copy_btn.clicked.connect(lambda: self._transfer("copy"))
        self.recycle_btn.clicked.connect(lambda: self._delete(True))
        self.purge_btn.clicked.connect(lambda: self._delete(False))
        self.export_btn.clicked.connect(self.export_csv)
        self.table.doubleClicked.connect(self._locate)
        self._model.sortChanged.connect(self._on_sort_changed)
        self.table.selectionModel().selectionChanged.connect(lambda *_: self._update_stats())
        self._model.dataChanged.connect(lambda *_: self._update_stats())
        self._model.modelReset.connect(lambda *_: self._update_stats())
        self.picker.edit.returnPressed.connect(self.start_scan)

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
        filt = self.filter_panel.value()
        self._root = root
        settings().setValue("last_dir", root)
        self._model.set_root(root)
        self._model.set_records([])
        self._update_stats()

        def job(worker):
            records = scanner.scan(
                root,
                filt,
                progress=lambda n, cur: worker.report(n, 0, f"已找到 {n} 项"),
                cancel=worker,
            )
            summary = scanner.summarize(records)
            return {"records": records, "summary": summary, "filter": filt.describe()}

        self._run("正在扫描…", job, "scan:scan")

    # ------------------------------------------------------------ 操作
    def _targets(self) -> tuple[list[str], str]:
        checked = self._model.checked_paths()
        if checked:
            return checked, "已勾选"
        rows = sorted({i.row() for i in self.table.selectionModel().selectedRows()})
        records = self._model.records()
        return [records[r].path for r in rows if r < len(records)], "已选中"

    def _size_of(self, target: list[str]) -> int:
        wanted = set(target)
        return sum(r.size for r in self._model.records() if r.path in wanted and not r.is_dir)

    def _transfer(self, mode: str) -> None:
        target, _ = self._targets()
        if not target:
            QMessageBox.information(self, "提示", "请先勾选或选中要处理的文件。")
            return
        start = settings().value("last_dest", self._root, str)
        dest = QFileDialog.getExistingDirectory(self, "选择目标文件夹", start)
        if not dest:
            return
        settings().setValue("last_dest", dest)
        policy = combo_policy(self.policy)
        label = "移动" if mode == "move" else "复制"
        batch = JournalBatch(kind=mode, label=f"{len(target)} 项 → {dest}")

        def job(worker):
            func = ops.move_items if mode == "move" else ops.copy_items
            result = func(
                target,
                dest,
                policy,
                progress=lambda d, t, text: worker.report(d, t, text),
                cancel=worker,
                journal=batch,
            )
            if batch.entries:
                batch.save()
            return {"result": result, "paths": target, "dest": dest}

        self._run(f"正在{label}…", job, f"scan:{mode}")

    def _delete(self, to_recycle: bool) -> None:
        target, _ = self._targets()
        if not target:
            QMessageBox.information(self, "提示", "请先勾选或选中要删除的文件。")
            return
        size = self._size_of(target)
        how = "移入回收站" if to_recycle else "永久删除"
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("确认删除")
        box.setText(f"即将{how} {len(target)} 项，合计 {paths.human_size(size)}。")
        box.setInformativeText(
            "删除到回收站可以从系统回收站还原；永久删除不可恢复。" if to_recycle else "永久删除后无法恢复，请确认无误。"
        )
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.Cancel)
        box.button(QMessageBox.Yes).setText("确认删除")
        box.button(QMessageBox.Cancel).setText("取消")
        if box.exec() != QMessageBox.Yes:
            return

        batch = JournalBatch(kind="delete", label=f"{len(target)} 项")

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

        self._run("正在删除…", job, "scan:delete")

    def export_csv(self) -> None:
        records = self._model.records()
        if not records:
            QMessageBox.information(self, "提示", "当前没有可导出的结果。")
            return
        default = os.path.join(self._root or ".", "文件清单.csv")
        path, _ = QFileDialog.getSaveFileName(self, "导出为 CSV", default, "CSV 文件 (*.csv)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as fp:
                writer = csv.writer(fp)
                writer.writerow(["名称", "类型", "大小(字节)", "修改时间", "所在目录", "完整路径"])
                for rec in records:
                    writer.writerow(
                        [
                            rec.name,
                            "文件夹" if rec.is_dir else (rec.ext.upper() or "文件"),
                            rec.size,
                            rec.mtime_text,
                            rec.parent,
                            rec.path,
                        ]
                    )
        except OSError as exc:
            QMessageBox.critical(self, "导出失败", str(exc))
            return
        QMessageBox.information(self, "导出完成", f"已导出 {len(records)} 条记录到：\n{path}")

    def _locate(self) -> None:
        target, _ = self._targets()
        if target:
            open_in_explorer(target[0], select=True)

    def _open_row_location(self, index) -> None:
        """点「位置」列里的小按钮：直接在资源管理器里定位这一行的文件。"""
        rows = self._model.records()
        if 0 <= index.row() < len(rows):
            open_in_explorer(rows[index.row()].path, select=True)

    def _on_sort_changed(self, column: int, order: int) -> None:
        names = {1: "名称", 2: "类型", 3: "大小", 4: "修改时间", 5: "位置"}
        arrow = "↑ 正序" if order == sort_order_value(Qt.AscendingOrder) else "↓ 反序"
        self.sort_label.setText(f"排序：{names.get(column, '')} {arrow}")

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
        for btn in (self.move_btn, self.copy_btn, self.recycle_btn, self.purge_btn):
            btn.setEnabled(not busy and bool(self._model.records()))

    def _on_task_done(self, payload: dict) -> None:
        tag = payload.get("tag", "")
        if tag != self._pending:
            return
        self._pending = ""
        self.set_busy(False)
        data = payload.get("result") or {}
        if tag == "scan:scan":
            records = data.get("records", [])
            self._model.set_root(self._root)
            self._model.set_records(records)
            self._update_stats()
            if not records:
                QMessageBox.information(self, "扫描完成", "没有找到符合条件的文件，试试放宽筛选条件。")
            return

        result: OpResult = data.get("result")
        attempted = data.get("paths", [])
        if result is None:
            return
        failed_paths = {p for p, _ in result.failed}
        kept = [p for p in attempted if p not in failed_paths]
        if tag in ("scan:move", "scan:copy", "scan:delete"):
            self._model.remove_paths(kept)
            self._update_stats()
        text = result.summary()
        if tag == "scan:move":
            text += f"\n目标：{data.get('dest', '')}"
        if result.failed:
            QMessageBox.warning(self, "部分操作失败", f"{text}\n\n{result.error_text()}")
        else:
            QMessageBox.information(self, "操作完成", text)

    def _on_task_failed(self, title: str, message: str) -> None:
        if not self._pending:
            return
        self._pending = ""
        self.set_busy(False)
        QMessageBox.critical(self, "执行失败", f"{title}\n{message}")

    def _update_stats(self) -> None:
        records = self._model.records()
        total_size = sum(r.size for r in records if not r.is_dir)
        files = sum(1 for r in records if not r.is_dir)
        dirs = len(records) - files
        target, kind = self._targets()
        text = f"共 {files} 个文件"
        if dirs:
            text += f"、{dirs} 个文件夹"
        text += f"，合计 {paths.human_size(total_size)}"
        if target:
            text += f" ｜ {kind} {len(target)} 项，{paths.human_size(self._size_of(target))}"
        elif records:
            text += " ｜ 勾选或选中行后可执行操作"
        self.stats.setText(text)
