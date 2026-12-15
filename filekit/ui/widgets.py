"""可复用控件：目录选择器、文件表格模型、后台任务调度、筛选面板。"""

from __future__ import annotations

import os
import subprocess
import threading

from PySide6.QtCore import QAbstractTableModel, QFileInfo, QModelIndex, QObject, QSettings, Qt, QThread, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFileIconProvider,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ..core import paths
from ..core.models import ConflictPolicy, FileRecord, ScanFilter

SETTINGS_ORG = "FileKit"
SETTINGS_APP = "文件处理工具"


def settings() -> QSettings:
    return QSettings(SETTINGS_ORG, SETTINGS_APP)


def open_in_explorer(path: str, select: bool = False) -> None:
    """在资源管理器中打开目录（或定位到文件）。"""
    path = os.path.abspath(path)
    try:
        if select and os.path.exists(paths.long_path(path)):
            subprocess.Popen(["explorer", "/select,", path])
        else:
            folder = path if os.path.isdir(paths.long_path(path)) else os.path.dirname(path)
            subprocess.Popen(["explorer", folder])
    except OSError:
        pass


# ---------------------------------------------------------------- 目录选择


class PathPicker(QWidget):
    """目录输入框 + 浏览按钮，支持拖拽文件夹。"""

    pathChanged = Signal(str)

    def __init__(self, placeholder: str = "选择或拖入要处理的文件夹…", parent=None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.edit = QLineEdit()
        self.edit.setObjectName("PathEdit")
        self.edit.setPlaceholderText(placeholder)
        self.edit.setClearButtonEnabled(True)
        self.edit.setAcceptDrops(False)

        self.browse_btn = QPushButton("浏览…")
        self.browse_btn.setFixedWidth(78)
        self.browse_btn.setAcceptDrops(False)
        self.open_btn = QPushButton("打开")
        self.open_btn.setFixedWidth(58)
        self.open_btn.setAcceptDrops(False)

        layout.addWidget(self.edit, 1)
        layout.addWidget(self.browse_btn)
        layout.addWidget(self.open_btn)

        self.browse_btn.clicked.connect(self._browse)
        self.open_btn.clicked.connect(lambda: self.path() and open_in_explorer(self.path()))
        self.edit.textChanged.connect(self.pathChanged)

    def path(self) -> str:
        return self.edit.text().strip().strip('"')

    def set_path(self, value: str) -> None:
        self.edit.setText(value or "")

    def _browse(self) -> None:
        start = self.path()
        if not os.path.isdir(paths.long_path(start or "")):
            start = settings().value("last_dir", os.path.expanduser("~"))
        folder = QFileDialog.getExistingDirectory(self, "选择文件夹", start)
        if folder:
            self.set_path(folder)
            settings().setValue("last_dir", folder)

    # 拖拽支持
    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        for url in event.mimeData().urls():
            local = url.toLocalFile()
            if local:
                self.set_path(local if os.path.isdir(paths.long_path(local)) else os.path.dirname(local))
                break


# ---------------------------------------------------------------- 文件表格


class FileTableModel(QAbstractTableModel):
    """扫描结果表格模型：勾选、排序、图标、右对齐大小列。"""

    HEADERS = ("", "名称", "类型", "大小", "修改时间", "位置")
    COL_CHECK, COL_NAME, COL_TYPE, COL_SIZE, COL_TIME, COL_DIR = range(6)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._records: list[FileRecord] = []
        self._checked: set[str] = set()
        self._icons: dict[str, object] = {}
        self._provider = None
        self._root = ""

    # -------------------------------------------------- 数据
    def set_root(self, root: str) -> None:
        """设置基准目录，位置列显示相对路径，便于阅读。"""
        self._root = root or ""
        if self._records:
            self.dataChanged.emit(
                self.index(0, self.COL_DIR),
                self.index(len(self._records) - 1, self.COL_DIR),
                [Qt.DisplayRole],
            )

    def set_records(self, records: list[FileRecord]) -> None:
        self.beginResetModel()
        self._records = list(records)
        known = {r.path for r in self._records}
        self._checked &= known
        self.endResetModel()

    def records(self) -> list[FileRecord]:
        return self._records

    def checked_paths(self) -> list[str]:
        return [r.path for r in self._records if r.path in self._checked]

    def checked_records(self) -> list[FileRecord]:
        return [r for r in self._records if r.path in self._checked]

    def set_all_checked(self, checked: bool) -> None:
        self._checked = {r.path for r in self._records} if checked else set()
        if self._records:
            top = self.index(0, 0)
            bottom = self.index(len(self._records) - 1, 0)
            self.dataChanged.emit(top, bottom, [Qt.CheckStateRole])

    def invert_checks(self) -> None:
        all_paths = {r.path for r in self._records}
        self._checked = all_paths - self._checked
        if self._records:
            self.dataChanged.emit(
                self.index(0, 0), self.index(len(self._records) - 1, 0), [Qt.CheckStateRole]
            )

    def remove_paths(self, paths_to_remove: list[str]) -> None:
        drop = set(paths_to_remove)
        self.set_records([r for r in self._records if r.path not in drop])

    # -------------------------------------------------- 标准接口
    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._records)

    def columnCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):  # noqa: N802
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return self.HEADERS[section]
        if orientation == Qt.Horizontal and role == Qt.TextAlignmentRole and section == self.COL_SIZE:
            return int(Qt.AlignRight | Qt.AlignVCenter)
        return None

    def flags(self, index):
        if not index.isValid():
            return Qt.NoItemFlags
        base = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        if index.column() == self.COL_CHECK:
            base |= Qt.ItemIsUserCheckable
        return base

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or index.row() >= len(self._records):
            return None
        rec = self._records[index.row()]
        col = index.column()

        if role == Qt.CheckStateRole and col == self.COL_CHECK:
            return Qt.Checked if rec.path in self._checked else Qt.Unchecked
        if role == Qt.DisplayRole:
            if col == self.COL_NAME:
                return rec.name
            if col == self.COL_TYPE:
                return "文件夹" if rec.is_dir else (rec.ext.upper() if rec.ext else "文件")
            if col == self.COL_SIZE:
                return rec.size_text
            if col == self.COL_TIME:
                return rec.mtime_text
            if col == self.COL_DIR:
                if not self._root:
                    return rec.parent
                try:
                    rel = os.path.relpath(rec.parent, self._root)
                except ValueError:
                    return rec.parent
                return "根目录" if rel == "." else rel
            return None
        if role == Qt.DecorationRole and col == self.COL_NAME:
            return self._icon(rec)
        if role == Qt.TextAlignmentRole:
            if col == self.COL_SIZE:
                return int(Qt.AlignRight | Qt.AlignVCenter)
            if col == self.COL_CHECK:
                return int(Qt.AlignCenter)
            return int(Qt.AlignLeft | Qt.AlignVCenter)
        if role == Qt.ToolTipRole:
            return rec.path
        if role == Qt.ForegroundRole and col == self.COL_DIR:
            return QColor("#7A8093")
        return None

    def setData(self, index, value, role=Qt.EditRole) -> bool:  # noqa: N802
        if role == Qt.CheckStateRole and index.column() == self.COL_CHECK:
            rec = self._records[index.row()]
            if Qt.CheckState(value) == Qt.Checked:
                self._checked.add(rec.path)
            else:
                self._checked.discard(rec.path)
            self.dataChanged.emit(index, index, [Qt.CheckStateRole])
            return True
        return False

    def _icon(self, rec: FileRecord):
        key = "dir" if rec.is_dir else (rec.ext or "file")
        if key in self._icons:
            return self._icons[key]
        icon = None
        try:
            if self._provider is None:
                self._provider = QFileIconProvider()
            if rec.is_dir:
                icon = self._provider.icon(QFileIconProvider.IconType.Folder)
            else:
                icon = self._provider.icon(QFileInfo("placeholder." + (rec.ext or "txt")))
        except Exception:
            icon = None
        self._icons[key] = icon
        return icon

    # -------------------------------------------------- 排序
    def sort(self, column: int, order=Qt.AscendingOrder) -> None:
        if column <= 0 or not self._records:
            return
        reverse = order == Qt.DescendingOrder
        if column == self.COL_SIZE:
            key = lambda r: (r.is_dir, r.size)  # noqa: E731
        elif column == self.COL_TIME:
            key = lambda r: r.mtime  # noqa: E731
        elif column == self.COL_NAME:
            key = lambda r: paths.natural_key(r.name)  # noqa: E731
        elif column == self.COL_TYPE:
            key = lambda r: (r.ext, paths.natural_key(r.name))  # noqa: E731
        else:
            key = lambda r: (r.parent.lower(), paths.natural_key(r.name))  # noqa: E731
        self.layoutAboutToBeChanged.emit()
        self._records.sort(key=key, reverse=reverse)
        self.layoutChanged.emit()


def make_table(model, stretch_column: int = 1, widths: dict[int, int] | None = None) -> QTableView:
    table = QTableView()
    table.setModel(model)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.ExtendedSelection)
    table.setAlternatingRowColors(True)
    table.setShowGrid(False)
    table.setSortingEnabled(True)
    table.setWordWrap(False)
    table.verticalHeader().setVisible(False)
    table.verticalHeader().setDefaultSectionSize(28)
    table.horizontalHeader().setHighlightSections(False)
    table.horizontalHeader().setSortIndicatorShown(False)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
    table.horizontalHeader().setStretchLastSection(True)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
    table.setColumnWidth(0, 30)
    table.setColumnWidth(model.COL_NAME if hasattr(model, "COL_NAME") else 1, 240)
    for col, width in (widths or {}).items():
        table.setColumnWidth(col, width)
    return table


# ---------------------------------------------------------------- 后台任务


class TaskWorker(QThread):
    """在子线程里执行一个可取消的函数。"""

    progressed = Signal(int, int, str)
    succeeded = Signal(object)
    failure = Signal(str)

    def __init__(self, func) -> None:
        super().__init__()
        self._func = func
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def is_cancelled(self) -> bool:
        return self._cancel.is_set()

    # 与 threading.Event 接口保持一致，方便直接传给 core 层当取消信号
    def is_set(self) -> bool:
        return self._cancel.is_set()

    def report(self, done: int, total: int = 0, text: str = "") -> None:
        self.progressed.emit(int(done), int(total), text)

    def run(self) -> None:  # noqa: D401
        try:
            result = self._func(self)
        except Exception as exc:  # 后台异常统一转成信号，避免线程崩溃
            self.failure.emit(f"{type(exc).__name__}: {exc}")
        else:
            self.succeeded.emit(result)


class TaskRunner(QObject):
    """串行任务调度：同一时刻只跑一个任务，界面据此显示进度与取消按钮。"""

    started = Signal(str)
    progressed = Signal(int, int, str)
    finished = Signal(dict)
    failed = Signal(str, str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._worker: TaskWorker | None = None
        self._title = ""

    def busy(self) -> bool:
        return self._worker is not None and self._worker.isRunning()

    def run(self, title: str, func, tag: str = "") -> bool:
        if self.busy():
            return False
        worker = TaskWorker(func)
        worker.progressed.connect(self.progressed)
        worker.succeeded.connect(lambda result: self._on_done(tag, title, result))
        worker.failure.connect(lambda msg: self._on_error(title, msg))
        worker.finished.connect(self._on_finish)
        self._worker = worker
        self._title = title
        self.started.emit(title)
        worker.start()
        return True

    def cancel(self) -> None:
        if self._worker is not None:
            self._worker.cancel()

    def _on_done(self, tag: str, title: str, result) -> None:
        self.finished.emit({"tag": tag, "title": title, "result": result})

    def _on_error(self, title: str, message: str) -> None:
        self.failed.emit(title, message)

    def _on_finish(self) -> None:
        if self._worker is not None:
            self._worker.deleteLater()
            self._worker = None


# ---------------------------------------------------------------- 筛选面板


class FilterPanel(QFrame):
    """通用的扩展名 / 名称 / 大小 / 递归等筛选控件。"""

    def __init__(self, show_dirs: bool = True, show_size: bool = True, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 10, 14, 10)
        outer.setSpacing(8)

        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)

        self.ext_edit = QLineEdit()
        self.ext_edit.setPlaceholderText("jpg,png,mp4（留空表示全部）")
        self.ext_edit.setClearButtonEnabled(True)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("文件名包含…")
        self.name_edit.setClearButtonEnabled(True)
        self.min_size = QLineEdit()
        self.min_size.setPlaceholderText("≥ 如 10MB")
        self.min_size.setFixedWidth(96)
        self.max_size = QLineEdit()
        self.max_size.setPlaceholderText("≤ 如 1G")
        self.max_size.setFixedWidth(96)

        grid.addWidget(QLabel("格式"), 0, 0)
        grid.addWidget(self.ext_edit, 0, 1)
        grid.addWidget(QLabel("名称"), 0, 2)
        grid.addWidget(self.name_edit, 0, 3)
        if show_size:
            grid.addWidget(QLabel("大小"), 0, 4)
            size_box = QHBoxLayout()
            size_box.setSpacing(6)
            size_box.addWidget(self.min_size)
            size_box.addWidget(self.max_size)
            grid.addLayout(size_box, 0, 5)
        grid.setColumnStretch(1, 3)
        grid.setColumnStretch(3, 3)
        grid.setColumnStretch(5, 2)
        outer.addLayout(grid)

        opts = QHBoxLayout()
        opts.setSpacing(16)
        self.recursive_box = QCheckBox("包含子文件夹")
        self.recursive_box.setChecked(True)
        self.hidden_box = QCheckBox("包含隐藏文件")
        self.dirs_box = QCheckBox("包含文件夹")
        opts.addWidget(self.recursive_box)
        opts.addWidget(self.hidden_box)
        if show_dirs:
            opts.addWidget(self.dirs_box)
        opts.addStretch(1)
        self.reset_btn = QPushButton("清除条件")
        self.reset_btn.setObjectName("Link")
        opts.addWidget(self.reset_btn)
        outer.addLayout(opts)

        self.reset_btn.clicked.connect(self.reset)

    def reset(self) -> None:
        self.ext_edit.clear()
        self.name_edit.clear()
        self.min_size.clear()
        self.max_size.clear()
        self.recursive_box.setChecked(True)
        self.hidden_box.setChecked(False)
        self.dirs_box.setChecked(False)

    def value(self) -> ScanFilter:
        return ScanFilter(
            recursive=self.recursive_box.isChecked(),
            include_hidden=self.hidden_box.isChecked(),
            include_dirs=self.dirs_box.isChecked(),
            extensions=paths.parse_ext_text(self.ext_edit.text()),
            name_contains=self.name_edit.text().strip(),
            min_size=paths.parse_size(self.min_size.text()),
            max_size=paths.parse_size(self.max_size.text()),
        )

    def extensions(self) -> set[str]:
        return paths.parse_ext_text(self.ext_edit.text())


# ---------------------------------------------------------------- 小工具


def card(layout_margins=(16, 14, 16, 14)) -> QFrame:
    frame = QFrame()
    frame.setObjectName("Card")
    box = QVBoxLayout(frame)
    box.setContentsMargins(*layout_margins)
    box.setSpacing(10)
    frame.body = box  # type: ignore[attr-defined]
    return frame


def section_label(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("SectionTitle")
    return label


def hint_label(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("Hint")
    label.setWordWrap(True)
    return label


def policy_combo(default: ConflictPolicy = ConflictPolicy.AUTONUMBER) -> QComboBox:
    """同名文件处理策略下拉框。"""
    combo = QComboBox()
    for policy in (ConflictPolicy.AUTONUMBER, ConflictPolicy.OVERWRITE, ConflictPolicy.SKIP):
        combo.addItem(policy.label, policy)
    combo.setToolTip("目标文件夹已存在同名文件时的处理方式")
    idx = combo.findData(default)
    combo.setCurrentIndex(max(0, idx))
    combo.setFixedWidth(104)
    return combo


def combo_policy(combo: QComboBox) -> ConflictPolicy:
    data = combo.currentData()
    return data if isinstance(data, ConflictPolicy) else ConflictPolicy(data)
