"""按修改时间归档：把文件批量搬进 年 / 年-月 / 年-月-日 子文件夹。

典型场景：手机相册、相机 SD 卡、下载目录越堆越乱，按时间分桶后一目了然。
归档只读取文件的最后修改时间，不改名、不改内容，冲突策略与移动/复制一致。
"""

from __future__ import annotations

import os
import shutil
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import Iterable, Sequence

from . import ops, paths, scan as scanner
from .journal import JournalBatch
from .models import ConflictPolicy, FileRecord, OpResult

# 归档粒度：值同时用作界面文案与命令行参数
GRANULARITIES: dict[str, str] = {
    "year": "按年份（2024）",
    "year-month": "按年 / 月（2024\\07）",
    "year-month-day": "按年 / 月 / 日（2024\\07\\15）",
}

DEFAULT_GRANULARITY = "year-month"


def folder_parts(mtime: float, granularity: str = DEFAULT_GRANULARITY) -> list[str]:
    """返回某个时间点应归档到的子文件夹层级，例如 ``["2024", "07"]``。"""
    dt = datetime.fromtimestamp(mtime if mtime else 0)
    if granularity == "year":
        return [f"{dt.year:04d}"]
    if granularity == "year-month-day":
        return [f"{dt.year:04d}", f"{dt.month:02d}", f"{dt.day:02d}"]
    return [f"{dt.year:04d}", f"{dt.month:02d}"]


def folder_for(mtime: float, granularity: str = DEFAULT_GRANULARITY) -> str:
    """返回相对路径形式的归档子目录（已按当前系统分隔符拼接）。"""
    return os.path.join(*folder_parts(mtime, granularity))


def folder_text(mtime: float, granularity: str = DEFAULT_GRANULARITY) -> str:
    """界面展示用的归档目录文案，统一用反斜杠风格。"""
    return "\\".join(folder_parts(mtime, granularity))


@dataclass(slots=True)
class ArchiveItem:
    """一条归档计划：文件 + 它将被放进的目录。"""

    record: FileRecord
    target_dir: str
    exists: bool = False

    @property
    def target_path(self) -> str:
        return os.path.join(self.target_dir, self.record.name)

    @property
    def folder_text(self) -> str:
        """相对于目标根目录的子路径，用于预览表。"""
        return self.target_dir

    @property
    def same_place(self) -> bool:
        """文件已经在它该待的文件夹里，无需移动。"""
        return os.path.normcase(os.path.abspath(self.record.parent)) == os.path.normcase(
            os.path.abspath(self.target_dir)
        )


def build_plan(
    records: Iterable[FileRecord],
    dest_root: str,
    granularity: str = DEFAULT_GRANULARITY,
) -> list[ArchiveItem]:
    """按修改时间生成归档计划（只含文件，文件夹不参与归档）。"""
    root = os.path.abspath(dest_root) if dest_root else ""
    plan: list[ArchiveItem] = []
    for rec in records:
        if rec.is_dir:
            continue
        target = os.path.join(root, folder_for(rec.mtime, granularity)) if root else ""
        plan.append(ArchiveItem(rec, target))
    return plan


def summarize_plan(plan: Sequence[ArchiveItem]) -> dict:
    """汇总计划：文件数、总大小、涉及的年份、需要新建的文件夹数。"""
    years: Counter[str] = Counter()
    folders: set[str] = set()
    total_size = 0
    for item in plan:
        parts = folder_parts(item.record.mtime, DEFAULT_GRANULARITY)
        years[parts[0]] += 1
        folders.add(os.path.normcase(item.target_dir))
        total_size += item.record.size
    existing = {f for f in folders if os.path.isdir(paths.long_path(f))}
    ordered_years = sorted(years)
    return {
        "files": len(plan),
        "total_size": total_size,
        "folders": len(folders),
        "new_folders": len(folders) - len(existing),
        "years": ordered_years,
        "year_span": f"{ordered_years[0]} ~ {ordered_years[-1]}" if len(ordered_years) > 1 else (ordered_years[0] if ordered_years else "-"),
        "by_year": [(y, years[y]) for y in ordered_years],
    }


@dataclass
class FolderNode:
    """归档目录树的一个节点：目录名、含多少个文件、多大、是否已存在。"""

    name: str
    path: str
    files: int = 0
    size: int = 0
    exists: bool = False
    children: list["FolderNode"] = field(default_factory=list)

    @property
    def is_new(self) -> bool:
        return not self.exists


def build_tree(
    plan: Sequence[ArchiveItem],
    dest_root: str,
    granularity: str = DEFAULT_GRANULARITY,
) -> FolderNode:
    """把归档计划折叠成目录树，用于执行前的结构预演。

    根节点是归档根目录，只统计计划内的文件；``files`` / ``size`` 是含子目录的合计。
    """
    root_path = os.path.abspath(dest_root) if dest_root else ""
    root = FolderNode(
        name=paths.display_path(root_path),
        path=root_path,
        exists=bool(root_path) and os.path.isdir(paths.long_path(root_path)),
    )
    index: dict[str, FolderNode] = {}
    for item in plan:
        node = root
        node.files += 1
        node.size += item.record.size
        current = root_path
        for part in folder_parts(item.record.mtime, granularity):
            current = os.path.join(current, part)
            key = os.path.normcase(current)
            child = index.get(key)
            if child is None:
                child = FolderNode(part, current, exists=os.path.isdir(paths.long_path(current)))
                index[key] = child
                node.children.append(child)
            child.files += 1
            child.size += item.record.size
            node = child
    _sort_tree(root)
    return root


def _sort_tree(node: FolderNode) -> None:
    node.children.sort(key=lambda n: paths.natural_key(n.name))
    for child in node.children:
        _sort_tree(child)


def count_nodes(root: FolderNode) -> tuple[int, int]:
    """返回（目录总数, 需要新建的目录数），不含根目录。"""
    total = new = 0
    stack = list(root.children)
    while stack:
        node = stack.pop()
        total += 1
        if node.is_new:
            new += 1
        stack.extend(node.children)
    return total, new


def tree_lines(root: FolderNode, mark_new: bool = True) -> list[str]:
    """把目录树渲染成命令行友好的文本行（用 ├─ / └─ 画层级）。"""
    head = f"{root.name}  （{root.files} 个文件，{paths.human_size(root.size)}）"
    if root.is_new:
        head += "  [将新建]"
    lines = [head]

    def walk(node: FolderNode, prefix: str) -> None:
        for i, child in enumerate(node.children):
            last = i == len(node.children) - 1
            branch = "└─ " if last else "├─ "
            label = child.name + "\\" if child.children else child.name
            text = f"{prefix}{branch}{label}  （{child.files} 个，{paths.human_size(child.size)}）"
            if mark_new and child.is_new:
                text += "  新建"
            lines.append(text)
            walk(child, prefix + ("   " if last else "│  "))

    walk(root, "")
    return lines


def archive_items(
    records: Sequence[FileRecord],
    dest_root: str,
    granularity: str = DEFAULT_GRANULARITY,
    policy: ConflictPolicy = ConflictPolicy.AUTONUMBER,
    mode: str = "move",
    cleanup_empty: bool = False,
    source_root: str = "",
    progress=None,
    cancel=None,
    journal: JournalBatch | None = None,
) -> OpResult:
    """执行归档。``mode`` 为 ``move``（默认）或 ``copy``。

    ``cleanup_empty`` 为真时，归档结束后把 ``source_root`` 下已变空的文件夹删掉
    （只删真空目录，判定逻辑复用 :func:`filekit.core.scan.find_empty_dirs`）。
    """
    result = OpResult()
    dest_root = os.path.abspath(dest_root)
    if not dest_root:
        result.add_failure("", "未指定归档目标目录")
        return result

    plan = build_plan(records, dest_root, granularity)
    total = len(plan)
    reserved: dict[str, set[str]] = {}

    for idx, item in enumerate(plan, 1):
        if cancel is not None and cancel.is_set():
            result.cancelled = True
            break
        src = item.record.path
        if progress is not None:
            progress(idx, total, f"归档：{item.record.name} → {folder_text(item.record.mtime, granularity)}")
        if not os.path.exists(paths.long_path(src)):
            result.add_failure(src, "源文件不存在")
            continue
        if item.same_place:
            result.skipped.append(src)
            continue
        bucket = reserved.setdefault(os.path.normcase(item.target_dir), set())
        try:
            paths.ensure_dir(item.target_dir)
        except OSError as exc:
            result.add_failure(src, f"无法创建目录：{exc}")
            continue
        dst = ops.resolve_destination(item.target_dir, item.record.name, policy, bucket)
        if dst is None:
            result.skipped.append(src)
            continue
        bucket.add(dst.lower())
        try:
            if policy is ConflictPolicy.OVERWRITE and os.path.exists(paths.long_path(dst)):
                if os.path.isdir(paths.long_path(dst)):
                    shutil.rmtree(paths.long_path(dst))
                else:
                    os.remove(paths.long_path(dst))
            if mode == "copy":
                shutil.copy2(paths.long_path(src), paths.long_path(dst))
            else:
                shutil.move(paths.long_path(src), paths.long_path(dst))
            result.done += 1
            result.total_bytes += item.record.size
            if journal is not None:
                journal.add(src, dst)
        except (OSError, shutil.Error) as exc:
            result.add_failure(src, str(exc))

    if cleanup_empty and source_root and not result.cancelled:
        removed = 0
        try:
            for folder in scanner.find_empty_dirs(source_root, cancel=cancel):
                try:
                    os.rmdir(paths.long_path(folder))
                    removed += 1
                except OSError:
                    continue
        except (OSError, NotADirectoryError):
            removed = 0
        if removed:
            result.notes.append(f"已清理 {removed} 个空文件夹")
    return result
