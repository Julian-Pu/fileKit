"""界面冒烟测试：真实启动窗口，跑一遍扫描 / 预览 / 查重 / 空目录（只读，不改文件）。

用法：python scripts/ui_smoke_test.py
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

try:  # 英文 Windows / CI 的 stdout 可能是 cp1252，中文与符号会报 UnicodeEncodeError
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # pragma: no cover
    pass

from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox, QStyleOptionViewItem  # noqa: E402

from filekit.ui.main_window import MainWindow  # noqa: E402
from filekit.ui.theme import ThemePrefs, apply_theme, save_prefs  # noqa: E402
from filekit.ui.widgets import FileTableModel, LocateButtonDelegate  # noqa: E402
from filekit.core import journal  # noqa: E402

# 冒烟测试的批次别写进用户真实数据目录
journal.set_journal_dir(os.path.join(tempfile.gettempdir(), "filekit_ui_smoke_journal"))


def build_demo() -> str:
    demo = os.path.join(tempfile.gettempdir(), "filekit_ui_smoke")
    if os.path.isdir(demo):
        shutil.rmtree(demo)
    os.makedirs(os.path.join(demo, "子目录", "空目录"), exist_ok=True)
    os.makedirs(os.path.join(demo, "全空"), exist_ok=True)
    payloads = {
        "a.txt": b"hello",
        "b.jpg": b"x" * 100_000,
        "c.mp4": b"y" * 300_000,
        "子目录\\d.txt": b"world",
        "子目录\\copy_a.txt": b"hello",
    }
    for rel, data in payloads.items():
        with open(os.path.join(demo, rel), "wb") as fp:
            fp.write(data)
    return demo


def run_action(app: QApplication, window: MainWindow, action, timeout: float = 90.0) -> bool:
    """点击一个按钮并等待后台任务真正结束（靠信号，而不是忙等 busy 状态）。"""
    state = {"done": False}

    def on_done(*_args) -> None:
        state["done"] = True

    window.tasks.finished.connect(on_done)
    window.tasks.failed.connect(on_done)
    action()
    deadline = time.time() + timeout
    while not state["done"] and time.time() < deadline:
        app.processEvents()
        time.sleep(0.02)
    app.processEvents()
    window.tasks.finished.disconnect(on_done)
    window.tasks.failed.disconnect(on_done)
    return state["done"]


def main() -> int:
    demo = build_demo()
    app = QApplication(sys.argv)
    save_prefs(ThemePrefs())  # 每次从日间默认外观开始，测试结果与上次遗留设置无关
    apply_theme(app, ThemePrefs())
    window = MainWindow()
    window.show()
    app.processEvents()

    failures: list[str] = []

    # 1) 扫描
    scan_page = window.pages[0]
    scan_page.picker.set_path(demo)
    if not run_action(app, window, scan_page.scan_btn.click):
        failures.append("扫描超时")
    rows = scan_page._model.rowCount()
    print(f"扫描结果：{rows} 行")
    if rows != 5:
        failures.append(f"扫描行数应为 5，实际 {rows}")

    # 勾选两个再统计
    scan_page._model.set_all_checked(True)
    stats = scan_page.stats.text()
    print("统计栏：", stats)
    if "已勾选 5 项" not in stats:
        failures.append("勾选统计不正确")

    # 1b) 大小条件：下拉框 ≥ / 单位 KB，必须真的过滤掉小文件
    scan_page.filter_panel.min_size.value.setText("5")
    scan_page.filter_panel.min_size.unit.setCurrentText("KB")
    if not run_action(app, window, scan_page.scan_btn.click):
        failures.append("按大小扫描超时")
    big_rows = scan_page._model.rowCount()
    print(f"大小筛选 ≥ 5KB：{big_rows} 行")
    if big_rows != 2:
        failures.append(f"≥ 5KB 应剩 2 个文件，实际 {big_rows}")

    # 反过来 ≤ 1KB 应该只剩 3 个小文件
    scan_page.filter_panel.min_size.op.setCurrentIndex(1)  # ≤
    scan_page.filter_panel.min_size.value.setText("1")
    if not run_action(app, window, scan_page.scan_btn.click):
        failures.append("按大小扫描超时（≤）")
    small_rows = scan_page._model.rowCount()
    print(f"大小筛选 ≤ 1KB：{small_rows} 行")
    if small_rows != 3:
        failures.append(f"≤ 1KB 应剩 3 个文件，实际 {small_rows}")

    # 非法输入要给出提示而不是静默忽略
    scan_page.filter_panel.min_size.value.setText("abc")
    problems = scan_page.filter_panel.errors()
    if not problems:
        failures.append("非法大小输入未被识别")
    scan_page.filter_panel.reset()

    if not run_action(app, window, scan_page.scan_btn.click):
        failures.append("恢复全量扫描超时")
    if scan_page._model.rowCount() != 5:
        failures.append("清空条件后应恢复 5 行")

    # 1c) 排序：表头要出现 ↑/↓，状态栏要写明排序依据
    scan_page.table.sortByColumn(FileTableModel.COL_SIZE, Qt.DescendingOrder)
    app.processEvents()
    header = scan_page._model.headerData(FileTableModel.COL_SIZE, Qt.Horizontal, Qt.DisplayRole)
    print("大小列头：", header, "｜", scan_page.sort_label.text())
    if "↓" not in str(header):
        failures.append(f"排序列头没有方向标识：{header}")
    if "大小" not in scan_page.sort_label.text():
        failures.append("排序状态提示不正确")
    top = scan_page._model.records()[0].name
    if top != "c.mp4":
        failures.append(f"按大小降序首行应为 c.mp4，实际 {top}")
    scan_page.table.sortByColumn(FileTableModel.COL_SIZE, Qt.AscendingOrder)
    app.processEvents()
    if "↑" not in str(scan_page._model.headerData(FileTableModel.COL_SIZE, Qt.Horizontal, Qt.DisplayRole)):
        failures.append("正序时列头没有 ↑")

    # 1d) 位置列每行都有「打开位置」按钮，点击能命中
    idx = scan_page._model.index(0, FileTableModel.COL_DIR)
    rect = scan_page.table.visualRect(idx)
    delegate = scan_page.table.itemDelegateForColumn(FileTableModel.COL_DIR)
    if not isinstance(delegate, LocateButtonDelegate):
        failures.append("位置列没有绑定「打开位置」按钮代理")
    else:
        option = QStyleOptionViewItem()
        option.rect = rect
        hits: list[int] = []
        delegate.locateRequested.connect(lambda i: hits.append(i.row()))
        chip = LocateButtonDelegate.chip_rect(rect)
        event = QMouseEvent(
            QEvent.MouseButtonRelease,
            QPointF(chip.center()),
            Qt.LeftButton,
            Qt.LeftButton,
            Qt.NoModifier,
        )
        if not delegate.editorEvent(event, scan_page._model, option, idx) or hits != [0]:
            failures.append("点击位置列按钮没有触发定位")
        print("位置列按钮命中：", hits)

    # 2) 重命名预览
    rename_page = window.pages[1]
    rename_page.picker.set_path(demo)
    if not run_action(app, window, rename_page.preview_btn.click):
        failures.append("重命名预览超时")
    plan_rows = rename_page._preview_model.rowCount()
    print(f"重命名预览：{plan_rows} 行，", rename_page.preview_stats.text())
    if plan_rows != 5:
        failures.append(f"预览行数应为 5，实际 {plan_rows}")

    # 2b) 预览可交互：点状态列切「跳过」，双击新名称改成自己想要的
    model = rename_page._preview_model
    model.toggle_skip(0)
    app.processEvents()
    if model.actions()[0].status != "skip":
        failures.append(f"点状态列没有切到跳过：{model.actions()[0].status}")
    rename_page._on_preview_clicked(model.index(1, 2))
    app.processEvents()
    if model.actions()[1].status != "skip":
        failures.append(f"点击第 2 行状态列未生效：{model.actions()[1].status}")
    print("跳过统计：", rename_page.preview_stats.text())
    if "跳过 2" not in rename_page.preview_stats.text():
        failures.append(f"跳过计数不正确：{rename_page.preview_stats.text()}")
    model.setData(model.index(2, 1), "手工名字.mp4")
    app.processEvents()
    if model.actions()[2].new_name != "手工名字.mp4":
        failures.append(f"键入新名称未生效：{model.actions()[2].new_name}")
    if not rename_page.apply_btn.isEnabled():
        failures.append("仍有可执行项时执行按钮被禁用")
    # 改回将改名，确保后面照常执行
    model.toggle_skip(1)
    app.processEvents()
    if model.actions()[1].status == "skip":
        failures.append("再次点击跳过项没有恢复为将改名")
    print("恢复后首行状态：", model.actions()[0].status, "｜", model.actions()[1].status)
    if not run_action(app, window, rename_page.preview_btn.click):
        failures.append("重命名重新预览超时")

    # 3) 时间归档预览
    archive_page = window.pages[2]
    archive_page.picker.set_path(demo)
    archive_dest = os.path.join(tempfile.gettempdir(), "filekit_ui_archive")
    if os.path.isdir(archive_dest):
        shutil.rmtree(archive_dest)
    archive_page.dest_picker.set_path(archive_dest)
    if not run_action(app, window, archive_page.scan_btn.click):
        failures.append("归档预览超时")
    plan_rows = archive_page._model.rowCount()
    print(f"归档预览：{plan_rows} 行，", archive_page.stats.text())
    if plan_rows != 5:
        failures.append(f"归档预览行数应为 5，实际 {plan_rows}")
    if "文件夹" not in archive_page.stats.text():
        failures.append("归档统计缺少文件夹信息")

    # 切到目录树视图，确认结构预演可用
    archive_page.tree_btn.click()
    app.processEvents()
    top = archive_page.tree.topLevelItemCount()
    years = archive_page.tree.topLevelItem(0).childCount() if top else 0
    print(f"目录树：顶层 {top} 个节点，年份分支 {years} 个，", archive_page.tree.topLevelItem(0).text(3) if top else "")
    if top != 1 or years != 1:
        failures.append(f"目录树结构不对：顶层 {top}，年份 {years}")
    archive_page.list_btn.click()
    app.processEvents()

    # 4) 重复文件
    dupe_page = window.pages[3]
    dupe_page.picker.set_path(demo)
    dupe_page.min_size.setText("1B")
    if not run_action(app, window, dupe_page.scan_btn.click):
        failures.append("查重超时")
    groups = dupe_page.tree.topLevelItemCount()
    print(f"重复分组：{groups} 组")
    if groups != 1:
        failures.append(f"应有 1 组重复，实际 {groups}")
    dupe_page.mark_extras()
    print("待清理勾选：", len(dupe_page.checked_paths()))
    if not dupe_page.checked_paths():
        failures.append("勾选多余副本没有勾上任何文件")
    # 勾选后三个清理按钮必须可用（此前只在任务结束时按旧状态刷新，一直是灰的）
    if not all(b.isEnabled() for b in (dupe_page.recycle_btn, dupe_page.purge_btn, dupe_page.move_btn)):
        failures.append("勾选重复文件后 回收站/永久删除/移动到 仍不可点")
    dupe_page.clear_marks()
    app.processEvents()
    if any(b.isEnabled() for b in (dupe_page.recycle_btn, dupe_page.purge_btn, dupe_page.move_btn)):
        failures.append("清空勾选后清理按钮应重新禁用")

    # 5) 空文件夹
    maint_page = window.pages[4]
    maint_page.picker.set_path(demo)
    if not run_action(app, window, maint_page.scan_btn.click):
        failures.append("空目录扫描超时")
    empties = [maint_page.list.item(i).text() for i in range(maint_page.list.count())]
    print("空文件夹：", [os.path.basename(p) for p in empties])
    if len(empties) != 2:
        failures.append(f"应有 2 个空文件夹，实际 {len(empties)}")
    maint_page.list.setCurrentRow(0)
    app.processEvents()
    print("空目录选中提示：", maint_page.stats.text())
    if "选中：" not in maint_page.stats.text() or not maint_page.open_btn.isEnabled():
        failures.append("空目录页没有显示选中路径或「打开所选」未启用")
    # 缺失目录必须明确失败（以前会悄悄打开上级目录，看着像“打开不准”）
    from filekit.ui.widgets import open_folder as _open_folder

    ghost = os.path.join(demo, "不存在的目录")
    if _open_folder(ghost):
        failures.append("目录不存在却返回打开成功")

    # 6) 通过界面真正执行重命名，再从操作记录页撤销
    QMessageBox.exec = lambda self: QMessageBox.StandardButton.Yes
    QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)
    QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)
    QMessageBox.critical = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)

    if not run_action(app, window, rename_page.apply_btn.click):
        failures.append("执行重命名超时")
    renamed = sorted(os.listdir(demo))
    print("重命名后：", renamed)
    if "a(1).txt" not in renamed:
        failures.append("界面重命名未生效")

    journal_page = window.pages[5]
    journal_page.refresh()
    journal_page.records.setCurrentRow(0)
    app.processEvents()
    if not journal_page.undo_btn.isEnabled():
        failures.append("撤销按钮未启用")
    if not run_action(app, window, journal_page.undo_btn.click):
        failures.append("撤销超时")
    restored = sorted(os.listdir(demo))
    print("撤销后：  ", restored)
    if "a.txt" not in restored or "a(1).txt" in restored:
        failures.append("撤销后文件名未恢复")

    # 7) 通过界面真正执行时间归档，再从操作记录撤销回来
    if not run_action(app, window, archive_page.scan_btn.click):
        failures.append("归档重扫超时")
    if not run_action(app, window, archive_page.apply_btn.click):
        failures.append("执行归档超时")
    archived = [os.path.join(d, f) for d, _, fs in os.walk(archive_dest) for f in fs]
    years = {os.path.relpath(p, archive_dest).split(os.sep)[0] for p in archived}
    print("归档后：", len(archived), "个文件，年份目录", sorted(years))
    if len(archived) != 5:
        failures.append(f"归档后应有 5 个文件，实际 {len(archived)}")
    if not years or not all(y.isdigit() and len(y) == 4 for y in years):
        failures.append(f"归档目录不是年份结构：{sorted(years)}")

    journal_page.refresh()
    journal_page.records.setCurrentRow(0)
    app.processEvents()
    if not run_action(app, window, journal_page.undo_btn.click):
        failures.append("归档撤销超时")
    restored_files = [f for _, _, fs in os.walk(demo) for f in fs]
    print("归档撤销后文件数：", len(restored_files))
    if len(restored_files) != 5:
        failures.append(f"归档撤销后应恢复 5 个文件，实际 {len(restored_files)}")

    print("操作记录条数：", journal_page.records.count())

    # 4) 数据目录可改：标签要跟随配置，且必须有「更改…」入口
    window.nav.setCurrentRow(5)
    journal_page.refresh()
    app.processEvents()
    if os.path.normcase(journal_page.data_label.toolTip()) != os.path.normcase(journal.data_dir()):
        failures.append(f"数据目录标签不正确：{journal_page.data_label.toolTip()}")
    change_btns = [b for b in journal_page.findChildren(type(journal_page.undo_btn)) if b.text() == "更改…"]
    if not change_btns:
        failures.append("缺少更改数据目录的按钮")

    # 5) 记录选中要有视觉变化（截图对比同一行像素）
    records = journal_page.records
    if records.count() > 0:
        records.setCurrentRow(-1)
        records.clearSelection()
        app.processEvents()
        probe = (160, 18)
        idle = records.grab().toImage().pixelColor(*probe)
        records.setCurrentRow(0)
        app.processEvents()
        selected = records.grab().toImage().pixelColor(*probe)
        print("选中前后行背景：", idle.name(), "→", selected.name())
        if idle == selected:
            failures.append("操作记录选中后没有视觉变化")
    else:
        failures.append("没有操作记录，无法验证选中效果")

    # 6) 主题：切夜间要真的换掉样式表，自定义主色要落到调色板，最后恢复日间
    before_qss = app.styleSheet()
    journal_page.night_radio.setChecked(True)
    app.processEvents()
    dark_qss = app.styleSheet()
    print("夜间样式长度：", len(dark_qss), "｜ 主色：", journal_page.swatch.toolTip())
    if "#12141A" not in dark_qss or dark_qss == before_qss:
        failures.append("切到夜间主题后样式表没有变化")
    index = journal_page.skin_combo.findData("custom")
    journal_page.skin_combo.setCurrentIndex(index)
    journal_page._accent = "#12A594"
    journal_page._bg = "#101E1C"
    journal_page._on_appearance_changed()
    app.processEvents()
    custom_qss = app.styleSheet()
    print("自定义皮肤：", journal_page.swatch.toolTip(), "｜ 背景生效：", "#101E1C" in custom_qss)
    if "#12A594" not in custom_qss or "#101E1C" not in custom_qss:
        failures.append("自定义主色/背景没有应用")
    if journal_page.accent_btn.isEnabled() is False:
        failures.append("自定义皮肤下取色按钮应可用")
    journal_page._reset_appearance()
    app.processEvents()
    print("恢复默认后主色：", journal_page.swatch.toolTip())
    if "#2F6BFF" not in journal_page.swatch.toolTip():
        failures.append("恢复默认外观没有回到经典蓝")

    # 7) 清除操作记录
    journal_page.refresh()
    app.processEvents()
    before_count = records.count()
    if not journal_page.clear_btn.isEnabled():
        failures.append("有记录时清除按钮未启用")
    journal_page.clear_btn.click()
    app.processEvents()
    remaining = sorted(os.listdir(journal.journal_dir()))
    print(f"清除记录：{before_count} 条 → 列表 {records.count()} 条，磁盘剩余 {len([n for n in remaining if n.endswith('.json')])} 个")
    if records.count() != 0 or [n for n in remaining if n.endswith(".json")]:
        failures.append("清除操作记录后仍有残留")
    if journal_page.clear_btn.isEnabled():
        failures.append("记录清空后清除按钮应禁用")

    window.close()
    shutil.rmtree(demo, ignore_errors=True)
    shutil.rmtree(archive_dest, ignore_errors=True)
    shutil.rmtree(journal.journal_dir(), ignore_errors=True)

    if failures:
        print("\n✗ 冒烟测试失败：")
        for item in failures:
            print("  -", item)
        return 1
    print("\n✓ 界面冒烟测试全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
