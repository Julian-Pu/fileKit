"""生成界面截图（开发辅助脚本，同时用于 README 配图）。

用法：python scripts/screenshot.py
输出：docs/screenshots/*.png
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

try:  # 英文 Windows 的 stdout 可能是 cp1252
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # pragma: no cover
    pass

from PySide6.QtCore import Qt, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from filekit.core import archive, dupes, rename, scan as scanner  # noqa: E402
from filekit.core.models import FileRecord, ScanFilter  # noqa: E402
from filekit.ui.main_window import MainWindow  # noqa: E402
from filekit.ui.theme import ThemePrefs, apply_theme, make_app_icon, save_prefs  # noqa: E402
from filekit.ui.widgets import FileTableModel  # noqa: E402

OUT_DIR = os.path.join(ROOT, "docs", "screenshots")


def build_demo() -> str:
    """创建一份用于截图的示例目录。"""
    demo = os.path.join(tempfile.gettempdir(), "filekit_demo_showcase")
    if os.path.isdir(demo):
        shutil.rmtree(demo)
    for sub in ("2024 旅行", "待整理", "素材\\图标"):
        os.makedirs(os.path.join(demo, sub), exist_ok=True)
    files = {
        "IMG_20240301_海边日落(1).jpg": 3_400_000,
        "IMG_20240301_海边日落(2).jpg": 3_400_000,
        "IMG_20240302_古镇清晨.jpg": 2_850_000,
        "会议纪要.txt": 12_400,
        "年度预算.xlsx": 486_000,
        "宣传片.mp4": 78_600_000,
        "产品手册.pdf": 6_200_000,
        "2024 旅行\\IMG_20240410_雪山.jpg": 4_100_000,
        "2024 旅行\\IMG_20240411_湖泊.jpg": 3_900_000,
        "2024 旅行\\行程安排.docx": 92_000,
        "待整理\\未命名文档.txt": 3_200,
        "待整理\\未命名文档 - 副本.txt": 3_200,
        "待整理\\安装包.exe": 52_000_000,
        "素材\\图标\\logo.svg": 8_600,
        "素材\\图标\\favicon.ico": 4_200,
    }
    for rel, size in files.items():
        path = os.path.join(demo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fp:
            fp.truncate(size)
    # 给样本文件铺开修改时间，让「时间归档」页有真实的年份分布
    dates = {
        "IMG_20240301_海边日落(1).jpg": (2024, 3, 1),
        "IMG_20240301_海边日落(2).jpg": (2024, 3, 1),
        "IMG_20240302_古镇清晨.jpg": (2024, 3, 2),
        "会议纪要.txt": (2025, 6, 18),
        "年度预算.xlsx": (2025, 1, 9),
        "宣传片.mp4": (2023, 11, 20),
        "产品手册.pdf": (2023, 12, 4),
        "2024 旅行\\IMG_20240410_雪山.jpg": (2024, 4, 10),
        "2024 旅行\\IMG_20240411_湖泊.jpg": (2024, 4, 11),
        "2024 旅行\\行程安排.docx": (2024, 4, 8),
        "待整理\\未命名文档.txt": (2022, 7, 15),
        "待整理\\未命名文档 - 副本.txt": (2022, 7, 15),
        "待整理\\安装包.exe": (2022, 7, 16),
        "素材\\图标\\logo.svg": (2023, 2, 27),
        "素材\\图标\\favicon.ico": (2023, 2, 27),
    }
    import time as _time

    for rel, (y, m, d) in dates.items():
        ts = _time.mktime((y, m, d, 10, 30, 0, 0, 0, -1))
        try:
            os.utime(os.path.join(demo, rel), (ts, ts))
        except OSError:
            pass
    return demo


def main() -> int:
    os.makedirs(OUT_DIR, exist_ok=True)
    demo = build_demo()

    app = QApplication(sys.argv)
    app.setApplicationName("文件处理工具")
    app.setWindowIcon(make_app_icon())
    save_prefs(ThemePrefs())
    apply_theme(app, ThemePrefs())

    window = MainWindow()
    window.resize(1240, 820)
    window.show()

    # ---- 预填扫描结果
    records = scanner.scan(demo, ScanFilter())
    records.sort(key=lambda r: -r.size)
    scan_page = window.pages[0]
    scan_page.picker.set_path(demo)
    scan_page._model.set_root(demo)
    scan_page._model.set_records(records)
    scan_page._update_stats()

    # ---- 预填重命名预览
    rename_page = window.pages[1]
    rename_page.picker.set_path(demo)
    actions = rename.build_plan(records, [rename.AddSuffix("(1)")])
    rename_page._preview_model.set_actions(actions)
    rename_page._preview_model.toggle_skip(1)  # 演示「点状态列切成跳过」
    rename_page._refresh_preview_stats()
    rename_page.apply_btn.setEnabled(True)

    # ---- 预填时间归档预览
    archive_page = window.pages[2]
    archive_dest = os.path.join(tempfile.gettempdir(), "filekit_demo_archive")
    if os.path.isdir(archive_dest):
        shutil.rmtree(archive_dest)
    archive_page.picker.set_path(demo)
    archive_page.dest_picker.set_path(archive_dest)
    archive_page._source = demo
    archive_page._dest = archive_dest
    archive_page._model.set_items(
        archive.build_plan(records, archive_dest, archive_page.granularity.currentData()), demo
    )
    archive_page._update_stats()
    archive_page.apply_btn.setEnabled(True)

    # ---- 预填重复文件
    dupe_page = window.pages[3]
    dupe_page.picker.set_path(demo)
    groups = dupes.find_duplicates(demo, 1, ScanFilter())
    dupe_page._populate(groups)
    dupe_page.mark_extras()

    # ---- 预填空文件夹
    maint_page = window.pages[4]
    maint_page.picker.set_path(demo)
    empties = scanner.find_empty_dirs(demo)
    maint_page._fill(empties)

    journal_page = window.pages[5]
    journal_page.refresh()

    shots = [
        (0, "01-scan"),
        (1, "02-rename"),
        (2, "03-archive"),
        (3, "04-duplicates"),
        (4, "05-empty-dirs"),
        (5, "06-journal"),
        (2, "07-archive-tree"),
        (5, "08-theme-dark"),
    ]

    def _dark_journal() -> None:
        journal_page.night_radio.setChecked(True)
        journal_page.skin_combo.setCurrentIndex(journal_page.skin_combo.findData("ocean"))
        if journal_page.records.count() > 1:
            journal_page.records.setCurrentRow(1)

    # 某些镜头需要先切换一下控件状态（例如归档页切到目录树视图）
    prepare = {
        "01-scan": lambda: scan_page.table.sortByColumn(FileTableModel.COL_SIZE, Qt.DescendingOrder),
        "06-journal": lambda: journal_page.records.setCurrentRow(0),
        "07-archive-tree": lambda: archive_page.tree_btn.click(),
        "08-theme-dark": _dark_journal,
    }
    state = {"i": 0}

    def save_current() -> None:
        index, name = shots[state["i"]]
        window.grab().save(os.path.join(OUT_DIR, f"{name}.png"))
        state["i"] += 1
        if state["i"] >= len(shots):
            print(f"截图已保存到：{OUT_DIR}")
            save_prefs(ThemePrefs())  # 截完图把外观恢复成日间默认，别把深色留在用户设置里
            app.quit()
            return
        next_shot()

    def next_shot() -> None:
        index, name = shots[state["i"]]
        window.nav.setCurrentRow(index)
        if name in prepare:
            prepare[name]()
        QTimer.singleShot(420, save_current)

    QTimer.singleShot(700, next_shot)
    app.exec()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
