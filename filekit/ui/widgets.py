"""可复用控件：目录选择器、文件表格模型、后台任务调度、筛选面板。"""

from __future__ import annotations

import os
import subprocess
import threading

from PySide6.QtCore import (
    QAbstractTableModel,
    QEvent,
    QFileInfo,
    QModelIndex,
    QObject,
    QPointF,
    QRect,
    QSettings,
    Qt,
    QThread,
    Signal,
)
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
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
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ..core import paths
from ..core.models import ConflictPolicy, FileRecord, ScanFilter
from . import theme

SETTINGS_ORG = "FileKit"
SETTINGS_APP = "文件处理工具"


def settings() -> QSettings:
    return QSettings(SETTINGS_ORG, SETTINGS_APP)


SORT_ARROWS = {Qt.AscendingOrder: "↑", Qt.DescendingOrder: "↓"}


def sort_order_value(order) -> int:
    """把 Qt.SortOrder（枚举）转成信号里能传的 int。"""
    return int(getattr(order, "value", order))


class SortStateMixin:
    """记录「当前排序列 + 方向」，让表头文字后面自动挂 ↑ / ↓，一眼看出排序依据。"""

    _sort_column = -1
    _sort_order = Qt.AscendingOrder

    def header_text(self, section: int) -> str:
        base = self.HEADERS[section]
        if section == self._sort_column:
            return f"{base} {SORT_ARROWS[self._sort_order]}"
        return base

    def sort_state(self) -> tuple[int, Qt.SortOrder]:
        return self._sort_column, self._sort_order

    def _set_sort_state(self, column: int, order: Qt.SortOrder) -> None:
        self._sort_column = int(column)
        self._sort_order = order
        self.headerDataChanged.emit(Qt.Horizontal, 0, len(self.HEADERS) - 1)

    def header_font(self, section: int, base_font):
        """排序中的列头加粗，配合箭头更容易扫到。"""
        if section != self._sort_column:
            return None
        font = type(base_font)(base_font)
        font.setBold(True)
        return font


def open_folder(path: str) -> bool:
    """用 ShellExecute 精确打开一个目录，成功返回 True。

    不走 ``explorer 路径`` 的命令行形式：explorer 会把未加引号路径里的逗号当成参数分隔符，
    例如 ``D:\\视频,2024`` 会被拆开，最终落到「文档」目录——这正是空文件夹页“打开的不是这个目录”的原因。
    """
    path = os.path.abspath(path or "")
    if not path or not os.path.isdir(paths.long_path(path)):
        return False
    starter = getattr(os, "startfile", None)
    if starter is None:  # 非 Windows 兜底
        try:
            subprocess.Popen(["explorer", path])
            return True
        except OSError:
            return False
    try:
        starter(path)
    except OSError:
        return False
    return True


def open_in_explorer(path: str, select: bool = False) -> bool:
    """在资源管理器中打开目录（或定位到文件）。返回是否真的发出了打开动作。"""
    path = os.path.abspath(path or "")
    if not path:
        return False
    exists = os.path.exists(paths.long_path(path))
    if select and exists:
        try:
            # 自己拼引号，避免路径里的逗号被 explorer 当成参数分隔
            subprocess.Popen(f'explorer /select,"{path}"')
        except OSError:
            return False
        return True
    if os.path.isdir(paths.long_path(path)):
        return open_folder(path)
    return open_folder(os.path.dirname(path))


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


class FileTableModel(QAbstractTableModel, SortStateMixin):
    """扫描结果表格模型：勾选、排序、图标、右对齐大小列。"""

    HEADERS = ("", "名称", "类型", "大小", "修改时间", "位置")
    COL_CHECK, COL_NAME, COL_TYPE, COL_SIZE, COL_TIME, COL_DIR = range(6)
    sortChanged = Signal(int, int)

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
        self._set_sort_state(column, order)
        self.sortChanged.emit(int(column), sort_order_value(order))


def make_table(model, stretch_column: int = 1, widths: dict[int, int] | None = None, sortable: bool | None = None) -> QTableView:
    table = QTableView()
    table.setModel(model)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.ExtendedSelection)
    table.setAlternatingRowColors(True)
    table.setShowGrid(False)
    # 只有实现了 sort() 的模型才开排序，避免点了表头没反应却亮着箭头
    if sortable is None:
        sortable = hasattr(model, "sort_state")
    table.setSortingEnabled(bool(sortable))
    table.setWordWrap(False)
    table.verticalHeader().setVisible(False)
    table.verticalHeader().setDefaultSectionSize(28)
    table.horizontalHeader().setHighlightSections(False)
    table.horizontalHeader().setSortIndicatorShown(False)  # 用表头文字里的 ↑↓，不叠系统箭头
    table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
    table.horizontalHeader().setStretchLastSection(True)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
    table.setColumnWidth(0, 30)
    if getattr(model, "COL_CHECK", None) == 0:
        table.setItemDelegateForColumn(0, CheckBoxDelegate(table))
    table.setColumnWidth(model.COL_NAME if hasattr(model, "COL_NAME") else 1, 240)
    for col, width in (widths or {}).items():
        table.setColumnWidth(col, width)
    return table


class CheckBoxDelegate(QStyledItemDelegate):
    """自己画勾选框：原生指示器在深色主题下会画成一块死白方块，跟不上主题。"""

    BOX = 15

    @classmethod
    def box_rect(cls, cell: QRect) -> QRect:
        return QRect(
            cell.center().x() - cls.BOX // 2,
            cell.center().y() - cls.BOX // 2,
            cls.BOX,
            cls.BOX,
        )

    def paint(self, painter, option, index) -> None:  # noqa: D102
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        opt.features &= ~QStyleOptionViewItem.HasCheckIndicator
        style = opt.widget.style() if opt.widget else QApplication.style()
        style.drawControl(QStyle.CE_ItemViewItem, opt, painter, opt.widget)

        checked = index.data(Qt.CheckStateRole) == Qt.Checked
        palette = theme.current_palette()
        box = self.box_rect(opt.rect)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        if checked:
            painter.setPen(QPen(QColor(palette["accent"]), 1))
            painter.setBrush(QColor(palette["accent"]))
        else:
            painter.setPen(QPen(QColor(palette["field_border"]), 1))
            painter.setBrush(QColor(palette["field_bg"]))
        painter.drawRoundedRect(box, 3.5, 3.5)
        if checked:
            pen = QPen(QColor(palette["accent_text"]), 1.8)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            left = box.left() + 3.5
            mid_x = box.left() + 6.5
            right = box.right() - 3.0
            mid_y = box.center().y() + 0.5
            painter.drawLine(
                QPointF(left, mid_y), QPointF(mid_x, box.bottom() - 4.0)
            )
            painter.drawLine(
                QPointF(mid_x, box.bottom() - 4.0), QPointF(right, box.top() + 4.5)
            )
        painter.restore()

    def editorEvent(self, event, model, option, index) -> bool:  # noqa: N802
        if event.type() == QEvent.MouseButtonRelease and option.rect.contains(event.pos()):
            state = index.data(Qt.CheckStateRole)
            model.setData(
                index,
                Qt.Unchecked if state == Qt.Checked else Qt.Checked,
                Qt.CheckStateRole,
            )
            return True
        return False


class LocateButtonDelegate(QStyledItemDelegate):
    """在「位置」列右侧画一个「打开位置」小按钮，点它直接在资源管理器定位该文件。"""

    locateRequested = Signal(QModelIndex)

    CHIP_TEXT = "打开位置"
    CHIP_WIDTH = 68
    CHIP_HEIGHT = 20

    @classmethod
    def chip_rect(cls, cell: QRect) -> QRect:
        return QRect(
            cell.right() - cls.CHIP_WIDTH - 4,
            cell.center().y() - cls.CHIP_HEIGHT // 2,
            cls.CHIP_WIDTH,
            cls.CHIP_HEIGHT,
        )

    def paint(self, painter, option, index) -> None:  # noqa: D102
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        text = opt.text
        opt.text = ""
        style = opt.widget.style() if opt.widget else QApplication.style()
        style.drawControl(QStyle.CE_ItemViewItem, opt, painter, opt.widget)

        chip = self.chip_rect(opt.rect)
        text_rect = QRect(opt.rect.left() + 6, opt.rect.top(), max(0, chip.left() - opt.rect.left() - 12), opt.rect.height())
        palette = theme.current_palette()
        painter.save()
        painter.setPen(QColor(palette["muted"]))
        elided = painter.fontMetrics().elidedText(text, Qt.ElideMiddle, text_rect.width())
        painter.drawText(text_rect, int(Qt.AlignLeft | Qt.AlignVCenter), elided)

        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(QPen(QColor(palette["accent_border"]), 1))
        painter.setBrush(QColor(palette["accent_soft"]))
        painter.drawRoundedRect(chip, 9, 9)
        font = painter.font()
        font.setPointSizeF(max(8.0, font.pointSizeF() - 1.0))
        painter.setFont(font)
        painter.setPen(QColor(palette["accent"]))
        painter.drawText(chip, int(Qt.AlignCenter), self.CHIP_TEXT)
        painter.restore()

    def editorEvent(self, event, model, option, index) -> bool:  # noqa: N802
        if event.type() == QEvent.MouseButtonRelease and self.chip_rect(option.rect).contains(event.pos()):
            self.locateRequested.emit(index)
            return True
        return False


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


SIZE_UNITS = ("B", "KB", "MB", "GB", "TB")
SIZE_UNIT_FACTOR = {"B": 1, "KB": 1024, "MB": 1024 ** 2, "GB": 1024 ** 3, "TB": 1024 ** 4}
SIZE_OPERATORS = (("≥", ">="), ("≤", "<="), ("＝", "="))


class SizeInput(QWidget):
    """大小条件：比较符下拉 + 数值 + 单位下拉。

    数值留空表示这一侧不限制；也可以直接写 ``5GB``，此时以写死的单位为准。
    """

    def __init__(self, operator: str = ">=", unit: str = "MB", placeholder: str = "如 5", parent=None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        self.op = QComboBox()
        for text, value in SIZE_OPERATORS:
            self.op.addItem(text, value)
        self.op.setCurrentIndex(max(0, self.op.findData(operator)))
        self.op.setFixedWidth(46)
        self.op.setToolTip("比较符：≥ 不小于 ／ ≤ 不大于 ／ ＝ 等于")

        self.value = QLineEdit()
        self.value.setPlaceholderText(placeholder)
        self.value.setClearButtonEnabled(True)
        self.value.setFixedWidth(64)
        self.value.setToolTip("只填数字就按右侧单位换算；也可以直接写 5GB。留空表示不限。")

        self.unit = QComboBox()
        for text in SIZE_UNITS:
            self.unit.addItem(text, text)
        self.unit.setCurrentIndex(max(0, self.unit.findData(unit)))
        self.unit.setFixedWidth(60)

        layout.addWidget(self.op)
        layout.addWidget(self.value)
        layout.addWidget(self.unit)
        layout.addStretch(0)

    def operator(self) -> str:
        return str(self.op.currentData() or ">=")

    def raw(self) -> str:
        return self.value.text().strip()

    def clear(self) -> None:
        self.value.clear()

    def valid(self) -> bool:
        raw = self.raw()
        return not raw or paths.parse_size(raw) is not None

    def bytes(self) -> int | None:
        raw = self.raw()
        if not raw:
            return None
        parsed = paths.parse_size(raw)
        if parsed is None:
            return None
        if any(ch.isalpha() or ch in "兆吉千字" for ch in raw):
            return parsed  # 自带单位，按字面值
        return int(parsed * SIZE_UNIT_FACTOR.get(str(self.unit.currentData()), 1))

    def constraint(self) -> tuple[str, int | None]:
        return self.operator(), self.bytes()

    def text(self) -> str:
        if not self.raw():
            return ""
        unit = self.unit.currentData() or ""
        return f"{self.op.currentText()}{self.raw()}"


def merge_size_constraints(constraints) -> tuple[int | None, int | None]:
    """把多条 (op, bytes) 收拢成一个 [下限, 上限] 区间；'=' 同时当下限和上限。"""
    lower: int | None = None
    upper: int | None = None
    for op, value in constraints:
        if value is None:
            continue
        if op == "=":
            lower = value if lower is None else max(lower, value)
            upper = value if upper is None else min(upper, value)
        elif op == ">=":
            lower = value if lower is None else max(lower, value)
        else:
            upper = value if upper is None else min(upper, value)
    return lower, upper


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
        self.min_size = SizeInput(">=", "MB", "如 5")
        self.max_size = SizeInput("<=", "GB", "如 2")

        grid.addWidget(QLabel("格式"), 0, 0)
        grid.addWidget(self.ext_edit, 0, 1)
        grid.addWidget(QLabel("名称"), 0, 2)
        grid.addWidget(self.name_edit, 0, 3)
        if show_size:
            grid.addWidget(QLabel("大小"), 0, 4)
            size_box = QHBoxLayout()
            size_box.setSpacing(6)
            size_box.addWidget(self.min_size)
            dash = QLabel("～")
            dash.setObjectName("Hint")
            size_box.addWidget(dash)
            size_box.addWidget(self.max_size)
            size_box.addStretch(1)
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
        self.min_size.op.setCurrentIndex(0)
        self.max_size.op.setCurrentIndex(1)
        self.recursive_box.setChecked(True)
        self.hidden_box.setChecked(False)
        self.dirs_box.setChecked(False)

    def errors(self) -> list[str]:
        """返回大小条件的填写问题（用于执行前提醒，而不是静默忽略）。"""
        problems: list[str] = []
        for widget, side in ((self.min_size, "下限"), (self.max_size, "上限")):
            if not widget.valid():
                problems.append(f"大小{side}「{widget.text()}」无法识别，请填数字，例如 5 或 5GB。")
        lo, hi = merge_size_constraints([self.min_size.constraint(), self.max_size.constraint()])
        if lo is not None and hi is not None and lo > hi:
            problems.append(
                f"大小区间不成立：下限 {paths.human_size(lo)} 大于上限 {paths.human_size(hi)}。"
            )
        return problems

    def value(self) -> ScanFilter:
        lo, hi = merge_size_constraints([self.min_size.constraint(), self.max_size.constraint()])
        return ScanFilter(
            recursive=self.recursive_box.isChecked(),
            include_hidden=self.hidden_box.isChecked(),
            include_dirs=self.dirs_box.isChecked(),
            extensions=paths.parse_ext_text(self.ext_edit.text()),
            name_contains=self.name_edit.text().strip(),
            min_size=lo,
            max_size=hi,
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
