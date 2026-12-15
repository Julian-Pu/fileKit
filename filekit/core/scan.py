"""目录扫描与统计。"""

from __future__ import annotations

import os
from collections import Counter
from typing import Callable, Iterable

from . import paths
from .models import FileRecord, ScanFilter

ProgressFn = Callable[[int, str], None]


def scan(
    root: str,
    filt: ScanFilter | None = None,
    progress: ProgressFn | None = None,
    cancel=None,
) -> list[FileRecord]:
    """扫描目录，返回符合条件的文件记录。

    ``progress(found, current_dir)`` 每 200 条回调一次；``cancel`` 传入
    ``threading.Event`` 可在扫描中途取消（取消后返回已扫描到的部分结果）。
    """
    filt = filt or ScanFilter()
    root = os.path.abspath(root)
    if not os.path.isdir(paths.long_path(root)):
        raise NotADirectoryError(f"目录不存在：{root}")

    records: list[FileRecord] = []
    stack: list[tuple[str, int]] = [(root, 0)]
    exclude = {name.lower() for name in filt.exclude_dirs}
    last_report = 0

    while stack:
        if cancel is not None and cancel.is_set():
            break
        current, depth = stack.pop()
        try:
            with os.scandir(paths.long_path(current)) as entries:
                for entry in entries:
                    if cancel is not None and cancel.is_set():
                        break
                    try:
                        st = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    name = entry.name
                    if not filt.include_hidden and paths.is_hidden(name, st):
                        continue
                    is_dir = entry.is_dir(follow_symlinks=False)
                    rec_path = paths.display_path(entry.path)
                    if is_dir:
                        # 文件夹是否收录按筛选条件决定，但递归与否只看是否跳过该目录
                        if filt.match_parts(name, "", 0, st.st_mtime, True, rec_path):
                            records.append(FileRecord(rec_path, 0, st.st_mtime, True))
                        if filt.recursive and name.lower() not in exclude and not paths.is_symlink_or_reparse(st):
                            stack.append((rec_path, depth + 1))
                        continue
                    # 文件
                    if filt.match_parts(name, paths.ext_of(name), st.st_size, st.st_mtime, False, rec_path):
                        records.append(FileRecord(rec_path, st.st_size, st.st_mtime, False))
                    if len(records) - last_report >= 200:
                        last_report = len(records)
                        if progress is not None:
                            progress(len(records), current)
        except (PermissionError, OSError):
            continue

    if progress is not None:
        progress(len(records), root)
    return records


def summarize(records: Iterable[FileRecord]) -> dict:
    """汇总记录：数量、总大小、按扩展名分布（前 10 类）。"""
    records = list(records)
    total = sum(r.size for r in records if not r.is_dir)
    counter: Counter[str] = Counter()
    sizes: Counter[str] = Counter()
    for r in records:
        if r.is_dir:
            continue
        key = r.ext or "(无扩展名)"
        counter[key] += 1
        sizes[key] += r.size
    top = counter.most_common(10)
    return {
        "count": len(records),
        "files": sum(1 for r in records if not r.is_dir),
        "dirs": sum(1 for r in records if r.is_dir),
        "total_size": total,
        "by_ext": [(ext, cnt, sizes[ext]) for ext, cnt in top],
    }


def find_empty_dirs(root: str, cancel=None, progress: ProgressFn | None = None) -> list[str]:
    """找出空文件夹（含“只包含空文件夹”的文件夹），按深度倒序返回，便于自底向上删除。

    判定规则：目录内没有文件，且它的所有子目录也都是空的。
    """
    root = os.path.abspath(root)
    if not os.path.isdir(paths.long_path(root)):
        raise NotADirectoryError(f"目录不存在：{root}")

    has_file: dict[str, bool] = {}
    children: dict[str, list[str]] = {}
    depth: dict[str, int] = {}
    stack: list[tuple[str, int]] = [(root, 0)]

    while stack:
        if cancel is not None and cancel.is_set():
            break
        current, level = stack.pop()
        depth[current] = level
        children.setdefault(current, [])
        try:
            with os.scandir(paths.long_path(current)) as entries:
                for entry in entries:
                    if entry.is_dir(follow_symlinks=False):
                        try:
                            st = entry.stat(follow_symlinks=False)
                        except OSError:
                            has_file[current] = True
                            continue
                        if paths.is_symlink_or_reparse(st):
                            has_file[current] = True  # 联接/链接不当空目录处理
                            continue
                        child = paths.display_path(entry.path)
                        children[current].append(child)
                        stack.append((child, level + 1))
                    else:
                        has_file[current] = True
        except (PermissionError, OSError):
            has_file[current] = True  # 读不到就不判定为空，避免误删

    empty: dict[str, bool] = {}
    for folder in sorted(depth, key=lambda p: depth[p], reverse=True):
        if has_file.get(folder):
            empty[folder] = False
        else:
            empty[folder] = all(empty.get(child, False) for child in children.get(folder, []))

    result = [folder for folder, is_empty in empty.items() if is_empty and folder != root]
    result.sort(key=lambda p: depth[p], reverse=True)
    if progress is not None:
        progress(len(result), root)
    return result
