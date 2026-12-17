"""批量重命名页：规则自由组合 + 实时预览 + 冲突策略 + 可撤销执行。"""

from __future__ import annotations

import os

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ...core import paths, rename
from ...core import scan as scanner
from ...core.journal import JournalBatch
from ...core.models import ConflictPolicy, OpResult
from .. import theme
from ..widgets import (
    FilterPanel,
    PathPicker,
    TaskRunner,
    card,
    combo_policy,
    hint_label,
    policy_combo,
    section_label,
    settings,
)


# ---------------------------------------------------------------- 规则参数描述

def _spec(key, label, wtype, default=None, width=0, choices=None, rng=None):
    return {
        "key": key,
        "label": label,
        "type": wtype,
        "default": default,
        "width": width,
        "choices": choices,
        "range": rng,
    }


PARAM_SPEC = {
    "add_prefix": [_spec("text", "在前面加", "line", "(1)", 130)],
    "add_suffix": [_spec("text", "在后面加", "line", "(1)", 130)],
    "remove_prefix": [
        _spec("text", "删除开头", "line", "", 130),
        _spec("regex", "按正则", "check", False),
    ],
    "remove_suffix": [
        _spec("text", "删除结尾", "line", "(1)", 130),
        _spec("regex", "按正则", "check", False),
    ],
    "replace": [
        _spec("find", "查找", "line", "", 110),
        _spec("repl", "替换为", "line", "", 110),
        _spec("regex", "正则", "check", False),
        _spec("ignore_case", "忽略大小写", "check", False),
    ],
    "numbering": [
        _spec("start", "起始", "int", 1, 72, rng=(1, 999999)),
        _spec("step", "步长", "int", 1, 64, rng=(1, 9999)),
        _spec("digits", "位数", "int", 3, 60, rng=(0, 10)),
        _spec("position", "位置", "combo", "suffix", 82, [("结尾", "suffix"), ("开头", "prefix")]),
        _spec("separator", "分隔符", "line", "_", 60),
    ],
    "case": [
        _spec(
            "mode",
            "方式",
            "combo",
            "lower",
            130,
            [("全部小写", "lower"), ("全部大写", "upper"), ("单词首字母大写", "title"), ("仅首字母大写", "capitalize")],
        )
    ],
    "date": [
        _spec("fmt", "格式", "line", "yyyyMMdd", 108),
        _spec("position", "位置", "combo", "prefix", 82, [("开头", "prefix"), ("结尾", "suffix")]),
        _spec("source", "来源", "combo", "mtime", 118, [("文件修改时间", "mtime"), ("当前时间", "now")]),
        _spec("separator", "分隔符", "line", "_", 56),
    ],
    "ext": [
        _spec("new_ext", "新扩展名", "line", ".txt", 84),
        _spec("mode", "方式", "combo", "replace", 108, [("替换", "replace"), ("删除扩展名", "remove")]),
    ],
    "sanitize": [],
}

DEFAULT_RULE_KIND = "add_suffix"


class RuleRow(QFrame):
    """一条重命名规则：类型下拉 + 动态参数 + 删除按钮。"""

    removed = Signal(object)
    changed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("RuleRow")
        self._widgets: dict[str, QWidget] = {}

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 6, 8, 6)
        layout.setSpacing(8)

        self.combo = QComboBox()
        for kind, title in rename.RULE_TITLES:
            self.combo.addItem(title, kind)
        self.combo.setFixedWidth(104)
        layout.addWidget(self.combo)

        self.params_host = QWidget()
        self.params_layout = QHBoxLayout(self.params_host)
        self.params_layout.setContentsMargins(0, 0, 0, 0)
        self.params_layout.setSpacing(6)
        layout.addWidget(self.params_host, 1)

        self.del_btn = QPushButton("✕")
        self.del_btn.setFixedSize(26, 26)
        self.del_btn.setObjectName("Link")
        self.del_btn.setToolTip("删除这条规则")
        layout.addWidget(self.del_btn)

        self.combo.currentIndexChanged.connect(self._rebuild)
        self.del_btn.clicked.connect(lambda: self.removed.emit(self))
        self._rebuild()

    # -------------------------------------------------- 参数区
    def _clear(self) -> None:
        while self.params_layout.count():
            item = self.params_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._widgets.clear()

    def _rebuild(self) -> None:
        self._clear()
        kind = self.combo.currentData()
        for spec in PARAM_SPEC.get(kind, []):
            if spec["type"] == "check":
                widget = QCheckBox(spec["label"])
            else:
                label = QLabel(spec["label"])
                label.setObjectName("Hint")
                self.params_layout.addWidget(label)
                if spec["type"] == "line":
                    widget = QLineEdit(str(spec["default"] or ""))
                elif spec["type"] == "int":
                    widget = QSpinBox()
                    low, high = spec["range"] or (0, 999999)
                    widget.setRange(low, high)
                    widget.setValue(int(spec["default"] or 0))
                else:  # combo
                    widget = QComboBox()
                    for text, value in spec["choices"] or []:
                        widget.addItem(text, value)
                    idx = widget.findData(spec["default"])
                    widget.setCurrentIndex(max(0, idx))
            if spec["width"]:
                widget.setFixedWidth(spec["width"])
            if spec["type"] == "check":
                widget.setChecked(bool(spec["default"]))
                self.params_layout.addWidget(widget)
            else:
                self.params_layout.addWidget(widget)
            self._widgets[spec["key"]] = widget
            self._connect_widget(widget)
        self.params_layout.addStretch(1)
        self.changed.emit()

    def _connect_widget(self, widget: QWidget) -> None:
        if isinstance(widget, QLineEdit):
            widget.textChanged.connect(lambda *_: self.changed.emit())
        elif isinstance(widget, QSpinBox):
            widget.valueChanged.connect(lambda *_: self.changed.emit())
        elif isinstance(widget, QComboBox):
            widget.currentIndexChanged.connect(lambda *_: self.changed.emit())
        elif isinstance(widget, QCheckBox):
            widget.toggled.connect(lambda *_: self.changed.emit())

    # -------------------------------------------------- 数据
    def rule(self) -> rename.Rule:
        kind = self.combo.currentData()
        params: dict = {}
        for key, widget in self._widgets.items():
            if isinstance(widget, QLineEdit):
                params[key] = widget.text()
            elif isinstance(widget, QSpinBox):
                params[key] = widget.value()
            elif isinstance(widget, QComboBox):
                params[key] = widget.currentData()
            elif isinstance(widget, QCheckBox):
                params[key] = widget.isChecked()
        return rename.make_rule(kind, **params)

    def set_rule(self, rule: rename.Rule) -> None:
        idx = self.combo.findData(rule.kind)
        if idx >= 0:
            self.combo.setCurrentIndex(idx)
        self._rebuild()
        for key, widget in self._widgets.items():
            value = getattr(rule, key, None)
            if value is None:
                continue
            if isinstance(widget, QLineEdit):
                widget.setText(str(value))
            elif isinstance(widget, QSpinBox):
                widget.setValue(int(value))
            elif isinstance(widget, QComboBox):
                pos = widget.findData(value)
                if pos >= 0:
                    widget.setCurrentIndex(pos)
            elif isinstance(widget, QCheckBox):
                widget.setChecked(bool(value))


# ---------------------------------------------------------------- 预览模型


class PreviewModel(QAbstractTableModel):
    """重命名预览：双击「新名称」可手改，点「状态」可在将改名/跳过之间切换。"""

    HEADERS = ("原名", "新名称", "状态")
    STATUS_TEXT = {"ok": "将改名", "skip": "跳过", "conflict": "名称冲突", "error": "错误"}

    edited = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._actions: list[rename.RenameAction] = []
        self.policy = ConflictPolicy.AUTONUMBER

    def set_actions(self, actions: list[rename.RenameAction]) -> None:
        self.beginResetModel()
        self._actions = list(actions)
        self.endResetModel()

    def actions(self) -> list[rename.RenameAction]:
        return self._actions

    def counts(self) -> dict[str, int]:
        result = {"ok": 0, "skip": 0, "conflict": 0, "error": 0}
        for action in self._actions:
            result[action.status] = result.get(action.status, 0) + 1
        return result

    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._actions)

    def columnCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else 3

    def headerData(self, section, orientation, role=Qt.DisplayRole):  # noqa: N802
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return self.HEADERS[section]
        return None

    def flags(self, index):
        base = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        if index.isValid() and index.column() == 1:
            base |= Qt.ItemIsEditable
        return base

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or index.row() >= len(self._actions):
            return None
        action = self._actions[index.row()]
        if role in (Qt.DisplayRole, Qt.EditRole):
            if index.column() == 0:
                return action.old_name
            if index.column() == 1:
                return action.new_name
            return self.STATUS_TEXT.get(action.status, action.status)
        if role == Qt.ToolTipRole:
            if index.column() == 2:
                hint = "点一下这一格可切换「将改名 / 跳过」"
                return f"{action.note or '点击切换'}\n{hint}"
            if index.column() == 1:
                return "双击可直接输入想要的新文件名（含扩展名）"
            return f"{action.src}\n{action.note or '→ ' + action.dst}"
        if role == Qt.ForegroundRole:
            palette = theme.current_palette()
            if index.column() == 2:
                colors = {
                    "ok": palette["accent"],
                    "skip": palette["muted"],
                    "conflict": "#E08A00",
                    "error": palette["danger"],
                }
                return QColor(colors.get(action.status, palette["text"]))
            if index.column() == 1 and action.status != "ok":
                return QColor(palette["muted"])
        return None

    # -------------------------------------------------- 编辑与跳过
    def setData(self, index, value, role=Qt.EditRole) -> bool:  # noqa: N802
        if role != Qt.EditRole or not index.isValid() or index.column() != 1:
            return False
        row = index.row()
        if row >= len(self._actions):
            return False
        self.rename_row(row, str(value))
        return True

    def toggle_skip(self, row: int) -> None:
        """点状态列：将改名 → 跳过；跳过 → 按当前新名称重新校验。"""
        if not 0 <= row < len(self._actions):
            return
        action = self._actions[row]
        if action.status == "skip":
            self._validate(row, action.new_name)
        else:
            action.status = "skip"
            action.note = "手动跳过"
            self._touch_row(row)
        self.edited.emit()

    def rename_row(self, row: int, new_name: str) -> None:
        if not 0 <= row < len(self._actions):
            return
        self._validate(row, new_name)
        self.edited.emit()

    # -------------------------------------------------- 校验
    def _touch_row(self, row: int) -> None:
        self.dataChanged.emit(self.index(row, 0), self.index(row, 2))

    def _mark(self, action: rename.RenameAction, status: str, note: str) -> None:
        action.status = status
        action.note = note

    def _validate(self, row: int, new_name: str) -> None:
        action = self._actions[row]
        name = (new_name or "").strip()
        if not name or name in (".", ".."):
            self._mark(action, "error", "新名称为空")
            self._touch_row(row)
            return
        if any(ch in name for ch in '<>:"/\\|?*') or len(name) > rename.MAX_NAME_LEN:
            self._mark(action, "error", "新名称含非法字符或过长")
            self._touch_row(row)
            return
        if name == action.old_name:
            self._mark(action, "skip", "名称未变化")
            self._touch_row(row)
            return

        folder = os.path.dirname(action.src)
        dst = os.path.join(folder, name)
        key = os.path.normcase(os.path.abspath(dst))
        sources = {os.path.normcase(os.path.abspath(a.src)) for a in self._actions}
        taken = {
            os.path.normcase(os.path.abspath(a.dst))
            for i, a in enumerate(self._actions)
            if i != row and a.status == "ok"
        }
        occupied = os.path.exists(paths.long_path(dst)) and key not in sources
        if taken and key in taken or occupied:
            if self.policy is ConflictPolicy.SKIP:
                action.dst = dst
                self._mark(action, "conflict", "目标名称已被占用，按当前策略跳过")
                self._touch_row(row)
                return
            if self.policy is ConflictPolicy.AUTONUMBER:
                stem, ext = paths.split_ext(name)
                index = 2
                candidate = dst
                while index < 5000:
                    candidate = os.path.join(folder, f"{stem} ({index}){ext}")
                    cand_key = os.path.normcase(os.path.abspath(candidate))
                    if cand_key not in taken and cand_key != key and not (
                        os.path.exists(paths.long_path(candidate)) and cand_key not in sources
                    ):
                        break
                    index += 1
                action.dst = candidate
                self._mark(action, "ok", "与已有名称重复，已按策略自动加序号")
                self._touch_row(row)
                return
            action.dst = dst
            self._mark(action, "ok", "执行时会覆盖同名文件")
            self._touch_row(row)
            return

        action.dst = dst
        self._mark(action, "ok", "")
        self._touch_row(row)


class RenamePage(QWidget):
    def __init__(self, tasks: TaskRunner, parent=None) -> None:
        super().__init__(parent)
        self.tasks = tasks
        self._pending = ""
        self._root = ""
        self._rules: list[RuleRow] = []
        self._preview_model = PreviewModel()
        self._build()
        self.tasks.finished.connect(self._on_task_done)
        self.tasks.failed.connect(self._on_task_failed)

    # ------------------------------------------------------------ 界面
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 18, 22, 14)
        outer.setSpacing(12)

        title = QLabel("批量重命名")
        title.setObjectName("PageTitle")
        outer.addWidget(title)
        outer.addWidget(hint_label("规则从上到下依次执行，可自由组合。先预览确认，再执行；执行后可在「操作记录」中一键撤销。"))

        path_card = card((14, 10, 14, 10))
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(section_label("目录"))
        self.picker = PathPicker()
        self.picker.set_path(settings().value("last_dir", "", str))
        row.addWidget(self.picker, 1)
        path_card.body.addLayout(row)
        outer.addWidget(path_card)

        self.filter_panel = FilterPanel(show_dirs=False, show_size=False)
        outer.addWidget(self.filter_panel)

        rules_card = card()
        head = QHBoxLayout()
        head.addWidget(section_label("重命名规则"))
        head.addStretch(1)
        self.add_btn = QPushButton("＋ 添加规则")
        self.add_btn.setObjectName("Primary")
        self.add_btn.setFixedHeight(28)
        head.addWidget(self.add_btn)
        rules_card.body.addLayout(head)

        templates = QHBoxLayout()
        templates.setSpacing(6)
        templates.addWidget(QLabel("快捷模板："))
        for text, factory in (
            ("加 (1) 后缀", lambda: rename.AddSuffix("(1)")),
            ("去掉 (1)", lambda: rename.RemoveSuffix("(1)")),
            ("加日期前缀", lambda: rename.DateRule("yyyyMMdd", "prefix", "_", "mtime")),
            ("序号编号", lambda: rename.Numbering(1, 1, 3, "suffix", "_")),
            ("扩展名改小写", lambda: rename.ExtRule(".txt")),
            ("清理非法字符", lambda: rename.SanitizeRule()),
        ):
            btn = QPushButton(text)
            btn.setObjectName("Ghost")
            btn.setFixedHeight(26)
            btn.clicked.connect(lambda _=False, f=factory: self._add_row(f()))
            templates.addWidget(btn)
        templates.addStretch(1)
        rules_card.body.addLayout(templates)

        self.rules_host = QWidget()
        self.rules_layout = QVBoxLayout(self.rules_host)
        self.rules_layout.setContentsMargins(0, 0, 0, 0)
        self.rules_layout.setSpacing(6)
        self.rules_layout.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.rules_host)
        scroll.setMinimumHeight(58)
        scroll.setMaximumHeight(214)
        self.rules_scroll = scroll
        rules_card.body.addWidget(scroll)
        outer.addWidget(rules_card)

        preview_card = card()
        head2 = QHBoxLayout()
        head2.addWidget(section_label("重命名预览"))
        self.preview_stats = QLabel("尚未预览")
        self.preview_stats.setObjectName("Hint")
        head2.addWidget(self.preview_stats, 1)
        head2.addWidget(QLabel("同名文件"))
        self.policy = policy_combo(ConflictPolicy.AUTONUMBER)
        head2.addWidget(self.policy)
        self.preview_btn = QPushButton("预览")
        self.preview_btn.setFixedHeight(30)
        self.apply_btn = QPushButton("执行重命名")
        self.apply_btn.setObjectName("Primary")
        self.apply_btn.setFixedHeight(30)
        self.apply_btn.setEnabled(False)
        head2.addWidget(self.preview_btn)
        head2.addWidget(self.apply_btn)
        preview_card.body.addLayout(head2)
        preview_card.body.addWidget(
            hint_label("预览可改：双击「新名称」单元格输入想要的名称；点「状态」列的「将改名」可切成「跳过」。")
        )

        self.table = QTableView()
        self.table.setModel(self._preview_model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(26)
        self.table.setEditTriggers(
            QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed
        )
        self.table.setToolTip(
            "双击「新名称」单元格可直接输入想要的名称；点「状态」列的「将改名」可改成「跳过」"
        )
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        header.setSectionResizeMode(2, QHeaderView.Fixed)
        self.table.setColumnWidth(2, 100)
        header.setHighlightSections(False)
        preview_card.body.addWidget(self.table, 1)
        outer.addWidget(preview_card, 1)

        self.add_btn.clicked.connect(lambda: self._add_row(None))
        self.preview_btn.clicked.connect(self.preview)
        self.apply_btn.clicked.connect(self.apply)
        self.table.clicked.connect(self._on_preview_clicked)
        self._preview_model.edited.connect(self._refresh_preview_stats)
        self.policy.currentIndexChanged.connect(
            lambda *_: setattr(self._preview_model, "policy", combo_policy(self.policy))
        )
        self._add_row(rename.AddSuffix("(1)"))

    # ------------------------------------------------------------ 预览交互
    def _on_preview_clicked(self, index) -> None:
        """点状态列即切换：将改名 ⇄ 跳过。"""
        if index.isValid() and index.column() == 2:
            self._preview_model.toggle_skip(index.row())

    def _refresh_preview_stats(self) -> None:
        counts = self._preview_model.counts()
        total = len(self._preview_model.actions())
        if not total:
            self.preview_stats.setText("规则已修改，请重新预览")
            self.apply_btn.setEnabled(False)
            return
        self.preview_stats.setText(
            f"匹配 {total} 个 ｜ 将改名 {counts['ok']} ｜ 跳过 {counts['skip']} "
            f"｜ 冲突 {counts['conflict']} ｜ 错误 {counts['error']}"
        )
        self.apply_btn.setEnabled(bool(counts["ok"]))

    # ------------------------------------------------------------ 规则操作
    def _add_row(self, rule: rename.Rule | None) -> None:
        row = RuleRow()
        if rule is not None:
            row.set_rule(rule)
        row.removed.connect(self._remove_row)
        row.changed.connect(self._invalidate_preview)
        self.rules_layout.insertWidget(self.rules_layout.count() - 1, row)
        self._rules.append(row)
        if rule is None:
            row.combo.setCurrentIndex(max(0, row.combo.findData(DEFAULT_RULE_KIND)))
        self._adjust_rules_height()

    def _adjust_rules_height(self) -> None:
        """规则区高度跟随规则条数，避免出现大片空白。"""
        height = 0
        for i in range(self.rules_layout.count()):
            widget = self.rules_layout.itemAt(i).widget()
            if widget is not None:
                height += widget.sizeHint().height() + self.rules_layout.spacing()
        self.rules_scroll.setFixedHeight(min(214, max(58, height + 4)))

    def _remove_row(self, row: RuleRow) -> None:
        if len(self._rules) <= 1:
            QMessageBox.information(self, "提示", "至少需要保留一条规则。")
            return
        self._rules.remove(row)
        self.rules_layout.removeWidget(row)
        row.deleteLater()
        self._adjust_rules_height()
        self._invalidate_preview()

    def _invalidate_preview(self) -> None:
        self._preview_model.set_actions([])
        self.preview_stats.setText("规则已修改，请重新预览")
        self.apply_btn.setEnabled(False)

    def current_rules(self) -> list[rename.Rule]:
        return [row.rule() for row in self._rules]

    # ------------------------------------------------------------ 预览
    def preview(self) -> None:
        root = self.picker.path()
        if not root or not os.path.isdir(paths.long_path(root)):
            QMessageBox.warning(self, "提示", "请先选择一个存在的文件夹。")
            return
        rules = self.current_rules()
        if not rules:
            QMessageBox.warning(self, "提示", "请至少添加一条重命名规则。")
            return
        filt = self.filter_panel.value()
        filt.include_dirs = False
        policy = combo_policy(self.policy)
        self._root = root
        settings().setValue("last_dir", root)

        def job(worker):
            records = scanner.scan(root, filt, None, worker)
            actions = rename.build_plan(records, rules, policy)
            return {"records": len(records), "actions": actions, "rules": [r.describe() for r in rules]}

        self._run("正在生成预览…", job, "rename:preview")

    def apply(self) -> None:
        actions = self._preview_model.actions()
        todo = [a for a in actions if a.status == "ok"]
        if not todo:
            QMessageBox.information(self, "提示", "没有需要改名的文件，请先预览或调整规则。")
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle("确认重命名")
        box.setText(f"即将重命名 {len(todo)} 个文件。")
        box.setInformativeText("执行后可在「操作记录」页一键撤销。")
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.Cancel)
        box.button(QMessageBox.Yes).setText("开始执行")
        box.button(QMessageBox.Cancel).setText("取消")
        if box.exec() != QMessageBox.Yes:
            return

        batch = JournalBatch(kind="rename", label=f"{self._root} 共 {len(todo)} 个文件")

        def job(worker):
            result = rename.apply_plan(
                actions,
                journal=batch,
                progress=lambda d, t, text: worker.report(d, t, text),
                cancel=worker,
            )
            if batch.entries:
                batch.save()
            return {"result": result, "count": len(todo)}

        self._run("正在重命名…", job, "rename:apply")

    # ------------------------------------------------------------ 任务
    def _run(self, title: str, job, tag: str) -> None:
        if self.tasks.busy():
            QMessageBox.information(self, "请稍候", "还有任务在执行，请等待完成或点击停止。")
            return
        if self.tasks.run(title, job, tag):
            self._pending = tag
            self.preview_btn.setEnabled(False)
            self.apply_btn.setEnabled(False)

    def _on_task_done(self, payload: dict) -> None:
        tag = payload.get("tag", "")
        if tag != self._pending:
            return
        self._pending = ""
        self.preview_btn.setEnabled(True)
        data = payload.get("result") or {}

        if tag == "rename:preview":
            actions = data.get("actions", [])
            self._preview_model.policy = combo_policy(self.policy)
            self._preview_model.set_actions(actions)
            self._refresh_preview_stats()
            if not actions:
                QMessageBox.information(self, "预览结果", "没有匹配到文件，请检查目录和筛选条件。")
            return

        if tag == "rename:apply":
            result: OpResult = data.get("result")
            if result is None:
                return
            self._preview_model.set_actions([])
            self.apply_btn.setEnabled(False)
            if result.failed:
                QMessageBox.warning(
                    self,
                    "部分文件重命名失败",
                    f"{result.summary()}\n\n{result.error_text()}\n\n可到「操作记录」页撤销已成功的部分。",
                )
            else:
                QMessageBox.information(
                    self,
                    "重命名完成",
                    f"{result.summary()}\n\n如结果不符合预期，可到「操作记录」页一键撤销。",
                )
            self.preview_stats.setText(result.summary())
            return

    def _on_task_failed(self, title: str, message: str) -> None:
        if not self._pending:
            return
        self._pending = ""
        self.preview_btn.setEnabled(True)
        QMessageBox.critical(self, "执行失败", f"{title}\n{message}")
