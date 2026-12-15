"""重复文件检测：先按大小分组，再比对头部摘要，最后全文件哈希。"""

from __future__ import annotations

import hashlib
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Callable

from . import paths
from .models import FileRecord, ScanFilter
from .scan import scan

HEAD_BYTES = 64 * 1024
CHUNK = 1024 * 1024


@dataclass
class DuplicateGroup:
    """一组内容相同的文件。"""

    size: int
    digest: str
    files: list[FileRecord] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.files)

    @property
    def wasted(self) -> int:
        """删掉多余副本可释放的空间。"""
        return self.size * max(0, self.count - 1)

    @property
    def size_text(self) -> str:
        return paths.human_size(self.size)


def _hash(path: str, limit: int | None = None) -> str:
    h = hashlib.blake2b(digest_size=16)
    remaining = limit if limit is not None else -1
    with open(paths.long_path(path), "rb") as fp:
        while True:
            if remaining == 0:
                break
            chunk = fp.read(CHUNK if remaining < 0 else min(CHUNK, remaining))
            if not chunk:
                break
            h.update(chunk)
            if remaining > 0:
                remaining -= len(chunk)
    return h.hexdigest()


def find_duplicates(
    root: str,
    min_size: int = 1,
    filt: ScanFilter | None = None,
    progress: Callable[[int, int, str], None] | None = None,
    cancel=None,
    workers: int = 8,
) -> list[DuplicateGroup]:
    """返回重复文件分组（按可释放空间从大到小）。"""
    filt = filt or ScanFilter()
    records = scan(root, filt, None, cancel)
    if cancel is not None and cancel.is_set():
        return []
    files = [r for r in records if not r.is_dir and r.size >= min_size]
    by_size: dict[int, list[FileRecord]] = {}
    for rec in files:
        by_size.setdefault(rec.size, []).append(rec)
    candidates = [group for group in by_size.values() if len(group) > 1]
    if not candidates:
        return []

    total = sum(len(g) for g in candidates)
    processed = 0
    groups: list[DuplicateGroup] = []

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        # 第二步：头部摘要
        head_results: list[tuple[str, FileRecord]] = []
        for group in candidates:
            futures = [(pool.submit(_hash, r.path, HEAD_BYTES), r) for r in group]
            for future, rec in futures:
                try:
                    head_results.append((future.result(), rec))
                except OSError:
                    continue
                processed += 1
                if progress is not None and processed % 20 == 0:
                    progress(processed, total, f"读取：{rec.name}")
                if cancel is not None and cancel.is_set():
                    return []

        by_head: dict[tuple[int, str], list[FileRecord]] = {}
        for digest, rec in head_results:
            by_head.setdefault((rec.size, digest), []).append(rec)

        # 第三步：全文件哈希
        for (size, _head), group in by_head.items():
            if len(group) < 2:
                continue
            futures = [(pool.submit(_hash, r.path), r) for r in group]
            full: dict[str, list[FileRecord]] = {}
            for future, rec in futures:
                try:
                    full.setdefault(future.result(), []).append(rec)
                except OSError:
                    continue
                if cancel is not None and cancel.is_set():
                    return []
            for digest, same in full.items():
                if len(same) > 1:
                    same.sort(key=lambda r: (r.mtime, r.path.lower()))
                    groups.append(DuplicateGroup(size=size, digest=digest, files=same))

    groups.sort(key=lambda g: g.wasted, reverse=True)
    if progress is not None:
        progress(total, total, "完成")
    return groups


def keep_index(group: DuplicateGroup, strategy: str = "oldest") -> int:
    """按策略选出建议保留的文件下标。"""
    files = group.files
    if not files:
        return 0
    if strategy == "newest":
        return max(range(len(files)), key=lambda i: files[i].mtime)
    if strategy == "shortest":
        return min(range(len(files)), key=lambda i: len(files[i].path))
    if strategy == "first":
        return 0
    return min(range(len(files)), key=lambda i: files[i].mtime)  # oldest
