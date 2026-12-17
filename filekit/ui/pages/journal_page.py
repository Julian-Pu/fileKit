"""操作记录页：查看历史批次、撤销重命名/移动/复制，以及基础设置。"""

from __future__ import annotations

import os

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QColorDialog,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from ... import __version__
from ...core import journal, paths
from ...core.models import ConflictPolicy, OpResult
from .. import theme
from ..widgets import TaskRunner, card, combo_policy, hint_label, open_in_explorer, policy_combo, section_label, settings


class JournalPage(QWidget):
    def __init__(self, tasks: TaskRunner, parent=None) -> None:
        super().__init__(parent)
        self.tasks = tasks
        self._pending = ""
        self._build()
        self.tasks.finished.connect(self._on_task_done)
        self.tasks.failed.connect(self._on_task_failed)
        self.refresh()

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 18, 22, 14)
        outer.setSpacing(12)

        title = QLabel("操作记录与设置")
        title.setObjectName("PageTitle")
        outer.addWidget(title)
        outer.addWidget(hint_label("重命名、移动、复制都可以撤销；删除到回收站的文件请在系统回收站里还原。"))

        # ---------------- 设置
        set_card = card()
        set_card.body.addWidget(section_label("默认设置"))
        row = QHBoxLayout()
        row.setSpacing(14)
        row.addWidget(QLabel("删除方式"))
        self.recycle_radio = QRadioButton("移入回收站")
        self.purge_radio = QRadioButton("永久删除")
        group = QButtonGroup(self)
        group.addButton(self.recycle_radio)
        group.addButton(self.purge_radio)
        row.addWidget(self.recycle_radio)
        row.addWidget(self.purge_radio)
        row.addSpacing(24)
        row.addWidget(QLabel("同名文件"))
        self.policy = policy_combo(self._saved_policy())
        row.addWidget(self.policy)
        row.addStretch(1)
        set_card.body.addLayout(row)

        data_row = QHBoxLayout()
        data_row.setSpacing(8)
        data_row.addWidget(QLabel("数据目录"))
        self.data_label = QLabel(paths.shorten_path(journal.data_dir()))
        self.data_label.setObjectName("Hint")
        self.data_label.setToolTip(journal.data_dir())
        self.data_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        data_row.addWidget(self.data_label, 1)
        change_btn = QPushButton("更改…")
        change_btn.setToolTip("选择新的数据目录，并把现有操作记录一起迁移过去")
        change_btn.clicked.connect(self._change_data_dir)
        data_row.addWidget(change_btn)
        open_btn = QPushButton("打开数据目录")
        open_btn.clicked.connect(lambda: open_in_explorer(journal.data_dir()))
        data_row.addWidget(open_btn)
        set_card.body.addLayout(data_row)
        outer.addWidget(set_card)

        # ---------------- 外观
        app_card = card()
        app_card.body.addWidget(section_label("外观"))
        look_row = QHBoxLayout()
        look_row.setSpacing(10)
        look_row.addWidget(QLabel("主题"))
        self.day_radio = QRadioButton("日间")
        self.night_radio = QRadioButton("夜间")
        mode_group = QButtonGroup(self)
        mode_group.addButton(self.day_radio)
        mode_group.addButton(self.night_radio)
        look_row.addWidget(self.day_radio)
        look_row.addWidget(self.night_radio)
        look_row.addSpacing(20)
        look_row.addWidget(QLabel("皮肤"))
        self.skin_combo = QComboBox()
        for skin_id, (name, _color) in theme.SKINS.items():
            self.skin_combo.addItem(name, skin_id)
        self.skin_combo.setMinimumWidth(110)
        look_row.addWidget(self.skin_combo)
        self.swatch = QLabel()
        self.swatch.setFixedSize(18, 18)
        self.swatch.setToolTip("当前主色")
        look_row.addWidget(self.swatch)
        self.accent_btn = QPushButton("主色…")
        self.accent_btn.setToolTip("自定义主色（自动切到「自定义」皮肤）")
        self.bg_btn = QPushButton("背景…")
        self.bg_btn.setToolTip("自定义界面背景色（仅「自定义」皮肤可用）")
        reset_theme_btn = QPushButton("恢复默认")
        reset_theme_btn.setObjectName("Ghost")
        reset_theme_btn.clicked.connect(self._reset_appearance)
        for btn in (self.accent_btn, self.bg_btn, reset_theme_btn):
            btn.setFixedHeight(30)
            look_row.addWidget(btn)
        look_row.addStretch(1)
        app_card.body.addLayout(look_row)
        app_card.body.addWidget(
            hint_label("主题和皮肤改完立即生效，并自动记住；「自定义」皮肤可单独挑主色与背景色。")
        )
        outer.addWidget(app_card)

        # ---------------- 记录
        rec_card = card()
        head = QHBoxLayout()
        head.addWidget(section_label("操作记录"))
        self.rec_stats = QLabel("")
        self.rec_stats.setObjectName("Hint")
        head.addWidget(self.rec_stats, 1)
        refresh_btn = QPushButton("刷新")
        refresh_btn.setFixedHeight(30)
        refresh_btn.clicked.connect(self.refresh)
        self.clear_btn = QPushButton("清除记录")
        self.clear_btn.setObjectName("Danger")
        self.clear_btn.setFixedHeight(30)
        self.clear_btn.setToolTip("删除所有操作记录文件（只清记录，不动已处理的文件）")
        self.clear_btn.setEnabled(False)
        self.undo_btn = QPushButton("撤销选中操作")
        self.undo_btn.setObjectName("Primary")
        self.undo_btn.setFixedHeight(30)
        self.undo_btn.setEnabled(False)
        head.addWidget(self.clear_btn)
        head.addWidget(refresh_btn)
        head.addWidget(self.undo_btn)
        rec_card.body.addLayout(head)

        self.records = QListWidget()
        self.records.setObjectName("Records")
        self.records.setAlternatingRowColors(True)
        self.records.itemSelectionChanged.connect(self._update_undo_state)
        rec_card.body.addWidget(self.records, 1)
        outer.addWidget(rec_card, 1)

        # ---------------- 关于
        about = card((16, 12, 16, 12))
        about.body.addWidget(section_label(f"关于 文件处理工具 FileKit {__version__}"))
        about.body.addWidget(
            hint_label(
                "纯本地运行的 Windows 文件批量管理工具：扫描筛选、批量重命名、重复文件清理、空文件夹清理，"
                "支持长路径（>260 字符）与操作撤销。源码采用 MIT 协议，可自行编译或二次开发。"
            )
        )
        outer.addWidget(about)

        self.undo_btn.clicked.connect(self._undo)
        self.clear_btn.clicked.connect(self._clear_records)
        self.day_radio.toggled.connect(self._on_appearance_changed)
        self.skin_combo.currentIndexChanged.connect(self._on_appearance_changed)
        self.accent_btn.clicked.connect(self._pick_accent)
        self.bg_btn.clicked.connect(self._pick_bg)
        self._loading_appearance = False
        self._accent = "#2F6BFF"
        self._bg = ""
        self._load_appearance()

    # ------------------------------------------------------------ 外观
    def _load_appearance(self) -> None:
        prefs = theme.load_prefs()
        self._loading_appearance = True
        try:
            (self.night_radio if prefs.is_dark else self.day_radio).setChecked(True)
            index = self.skin_combo.findData(prefs.skin)
            self.skin_combo.setCurrentIndex(max(0, index))
            self._accent = prefs.accent or theme.SKINS["default"][1]
            self._bg = prefs.bg
        finally:
            self._loading_appearance = False
        self._sync_appearance(prefs)

    def _current_prefs(self) -> theme.ThemePrefs:
        skin = self.skin_combo.currentData() or "default"
        return theme.ThemePrefs(
            mode="dark" if self.night_radio.isChecked() else "light",
            skin=skin,
            accent=self._accent,
            bg=self._bg,
        )

    def _sync_appearance(self, prefs: theme.ThemePrefs) -> None:
        custom = prefs.skin == "custom"
        self.accent_btn.setEnabled(custom)
        self.bg_btn.setEnabled(custom)
        self.accent_btn.setToolTip(
            "自定义主色" if custom else "先选「自定义」皮肤，才能单独挑主色"
        )
        self.bg_btn.setToolTip(
            "自定义界面背景色" if custom else "先选「自定义」皮肤，才能单独挑背景色"
        )
        accent = prefs.resolved_accent()
        ring = theme.mix(accent, "#FFFFFF", 0.55)
        self.swatch.setStyleSheet(
            f"background: {accent}; border: 1px solid {ring}; border-radius: 4px;"
        )
        self.swatch.setToolTip(f"当前主色 {accent}")

    def _on_appearance_changed(self, *_args) -> None:
        if self._loading_appearance:
            return
        prefs = self._current_prefs()
        theme.save_prefs(prefs)
        theme.apply_theme(QApplication.instance(), prefs)
        self._sync_appearance(prefs)

    def _pick_accent(self) -> None:
        prefs = self._current_prefs()
        chosen = QColorDialog.getColor(
            QColor(prefs.resolved_accent()), self, "选择主色"
        )
        if not chosen.isValid():
            return
        self._accent = chosen.name().upper()
        self._select_custom_skin()
        self._on_appearance_changed()

    def _pick_bg(self) -> None:
        prefs = self._current_prefs()
        current = prefs.bg if theme.is_hex_color(prefs.bg) else theme.build_palette(prefs)["root_bg"]
        chosen = QColorDialog.getColor(QColor(current), self, "选择背景色")
        if not chosen.isValid():
            return
        self._bg = chosen.name().upper()
        self._select_custom_skin()
        self._on_appearance_changed()

    def _select_custom_skin(self) -> None:
        index = self.skin_combo.findData("custom")
        if index >= 0 and self.skin_combo.currentIndex() != index:
            self._loading_appearance = True
            self.skin_combo.setCurrentIndex(index)
            self._loading_appearance = False

    def _reset_appearance(self) -> None:
        self._accent = "#2F6BFF"
        self._bg = ""
        self._loading_appearance = True
        try:
            self.day_radio.setChecked(True)
            index = self.skin_combo.findData("default")
            self.skin_combo.setCurrentIndex(max(0, index))
        finally:
            self._loading_appearance = False
        self._on_appearance_changed()
        self.recycle_radio.toggled.connect(self._save_settings)
        self.policy.currentIndexChanged.connect(self._save_settings)

    # ------------------------------------------------------------ 设置读写
    @staticmethod
    def _saved_policy() -> ConflictPolicy:
        value = settings().value("conflict_policy", "autonumber", str)
        try:
            return ConflictPolicy(value)
        except ValueError:
            return ConflictPolicy.AUTONUMBER

    def _save_settings(self) -> None:
        settings().setValue("delete_to_recycle", self.recycle_radio.isChecked())
        settings().setValue("conflict_policy", combo_policy(self.policy).value)

    def _change_data_dir(self) -> None:
        if self.tasks.busy():
            QMessageBox.information(self, "请稍候", "还有任务在执行，完成后再改数据目录。")
            return
        current = journal.data_dir()
        chosen = QFileDialog.getExistingDirectory(
            self,
            "选择新的数据目录",
            current,
            QFileDialog.ShowDirsOnly | QFileDialog.DontResolveSymlinks,
        )
        if not chosen:
            return
        chosen = os.path.abspath(chosen)
        if os.path.normcase(chosen) == os.path.normcase(current):
            QMessageBox.information(self, "无需更改", "选择的就是当前数据目录。")
            return

        count = len(journal.list_batches(10_000))
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle("更改数据目录")
        box.setText(f"把数据目录改到\n{chosen} ？")
        if count:
            detail = f"现有 {count} 个操作记录文件会一起迁移过去，之后新记录也写到这里。"
        else:
            detail = "当前还没有操作记录，改完只会改变之后记录的存放位置。"
        box.setInformativeText(detail + "\n目标目录里若有同名记录文件会跳过，不覆盖。")
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.Cancel)
        box.button(QMessageBox.Yes).setText("迁移并更改")
        box.button(QMessageBox.Cancel).setText("取消")
        if box.exec() != QMessageBox.Yes:
            return

        error = ""
        report = None
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            report = journal.migrate_data(chosen)
        except (OSError, ValueError) as exc:
            error = str(exc)
        finally:
            QApplication.restoreOverrideCursor()

        self.data_label.setText(paths.shorten_path(journal.data_dir()))
        self.data_label.setToolTip(journal.data_dir())
        self.refresh()
        if report is None:
            QMessageBox.critical(self, "更改失败", error or "无法写入数据目录配置。")
            return
        if report.ok:
            QMessageBox.information(
                self, "已更改数据目录", f"{report.summary()}。\n当前数据目录：{report.to_dir}"
            )
        else:
            QMessageBox.warning(
                self,
                "数据目录已切换，部分文件未迁移",
                f"{report.summary()}。\n\n{report.error_text()}\n\n未迁移的文件仍在：{report.from_dir}",
            )

    def load_settings(self) -> None:
        recycle = settings().value("delete_to_recycle", True, bool)
        self.recycle_radio.setChecked(recycle)
        self.purge_radio.setChecked(not recycle)
        idx = self.policy.findData(self._saved_policy())
        if idx >= 0:
            self.policy.setCurrentIndex(idx)

    # ------------------------------------------------------------ 记录
    def refresh(self) -> None:
        self.load_settings()
        self.records.clear()
        batches = journal.list_batches(60)
        for batch in batches:
            text = f"{batch.time_text}    {batch.kind_label}    {len(batch.entries)} 条"
            if batch.label:
                text += f"    {batch.label}"
            text += "    ✓ 可撤销" if batch.undoable else "    — 不可撤销"
            item = QListWidgetItem(text)
            item.setSizeHint(QSize(0, 30))
            item.setData(Qt.UserRole, batch.id)
            item.setToolTip(f"{batch.kind_label}\n{batch.label}\n批次：{batch.id}")
            self.records.addItem(item)
        self.rec_stats.setText(f"共 {len(batches)} 条记录" if batches else "暂无记录")
        self.clear_btn.setEnabled(bool(batches) and not self.tasks.busy())
        self._update_undo_state()

    def _clear_records(self) -> None:
        total = len(journal.list_batches(10_000))
        if not total:
            QMessageBox.information(self, "没有记录", "当前没有可清除的操作记录。")
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("清除操作记录")
        box.setText(f"清除全部 {total} 条操作记录？")
        box.setInformativeText(
            "只会删除记录文件，已经重命名、移动、复制过的文件保持不变。\n"
            "清除后这些操作将无法再撤销，且不可恢复。"
        )
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.Cancel)
        box.setDefaultButton(QMessageBox.Cancel)
        box.button(QMessageBox.Yes).setText("确认清除")
        box.button(QMessageBox.Cancel).setText("取消")
        if box.exec() != QMessageBox.Yes:
            return
        removed, failed = journal.clear_batches()
        self.refresh()
        if failed:
            detail = "\n".join(f"{paths.display_path(p)}：{r}" for p, r in failed[:5])
            QMessageBox.warning(
                self, "部分记录未能删除", f"已删除 {removed} 条，{len(failed)} 条删除失败：\n\n{detail}"
            )
        else:
            QMessageBox.information(self, "已清除", f"已删除 {removed} 条操作记录。")

    def _selected_batch_id(self) -> str:
        item = self.records.currentItem()
        return item.data(Qt.UserRole) if item else ""

    def _update_undo_state(self) -> None:
        batch_id = self._selected_batch_id()
        enabled = False
        if batch_id:
            try:
                enabled = journal.JournalBatch.load(batch_id).undoable
            except (OSError, ValueError):
                enabled = False
        self.undo_btn.setEnabled(enabled and not self.tasks.busy())

    def _undo(self) -> None:
        batch_id = self._selected_batch_id()
        if not batch_id:
            return
        try:
            batch = journal.JournalBatch.load(batch_id)
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "读取失败", str(exc))
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle("确认撤销")
        box.setText(f"撤销「{batch.kind_label}」（{len(batch.entries)} 条记录）？")
        box.setInformativeText("将按相反顺序还原文件名 / 位置。")
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.Cancel)
        box.button(QMessageBox.Yes).setText("撤销")
        box.button(QMessageBox.Cancel).setText("取消")
        if box.exec() != QMessageBox.Yes:
            return

        def job(worker):
            result = journal.undo(
                batch,
                progress=lambda d, t, text: worker.report(d, t, text),
                cancel=worker,
            )
            return {"result": result}

        if self.tasks.busy():
            QMessageBox.information(self, "请稍候", "还有任务在执行。")
            return
        if self.tasks.run("正在撤销…", job, "journal:undo"):
            self._pending = "journal:undo"

    def _on_task_done(self, payload: dict) -> None:
        if payload.get("tag") != self._pending:
            return
        self._pending = ""
        data = payload.get("result") or {}
        result: OpResult = data.get("result")
        self.refresh()
        if result is None:
            return
        if result.failed:
            QMessageBox.warning(self, "撤销未完全成功", f"{result.summary()}\n\n{result.error_text()}")
        else:
            QMessageBox.information(self, "撤销完成", result.summary())

    def _on_task_failed(self, title: str, message: str) -> None:
        if not self._pending:
            return
        self._pending = ""
        QMessageBox.critical(self, "撤销失败", f"{title}\n{message}")

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if not self.tasks.busy():
            self.refresh()
