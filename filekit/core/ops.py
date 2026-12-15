"""批量文件操作：移动、复制、删除。全部基于扩展长度路径，规避 260 字符限制。"""

from __future__ import annotations

import os
import shutil
from typing import Iterable, Sequence

from . import paths
from .journal import JournalBatch
from .models import ConflictPolicy, OpResult

try:  # 可选依赖：删除到回收站
    from send2trash import send2trash as _send2trash
except Exception:  # pragma: no cover - 未安装时降级为永久删除
    _send2trash = None


def recycle_available() -> bool:
    return _send2trash is not None


def _is_protected(path: str) -> bool:
    """拒绝直接操作盘符根目录，防止误删整个磁盘。"""
    p = os.path.abspath(path).rstrip("\\/")
    return len(p) <= 2 or (len(p) == 3 and p[1] == ":")


def resolve_destination(
    dest_dir: str,
    name: str,
    policy: ConflictPolicy,
    reserved: set[str] | None = None,
) -> str | None:
    """按冲突策略计算目标路径；返回 ``None`` 表示跳过。"""
    reserved = reserved or set()
    candidate = os.path.join(dest_dir, name)
    key = candidate.lower()

    def free(p: str) -> bool:
        return not os.path.exists(paths.long_path(p)) and p.lower() not in reserved

    if free(candidate):
        return candidate
    if policy is ConflictPolicy.SKIP:
        return None
    if policy is ConflictPolicy.OVERWRITE:
        return candidate
    stem, ext = paths.split_ext(name)
    i = 2
    while i < 10000:
        cand = os.path.join(dest_dir, f"{stem} ({i}){ext}")
        if free(cand):
            return cand
        i += 1
    return None


def move_items(
    items: Sequence[str],
    dest_dir: str,
    policy: ConflictPolicy = ConflictPolicy.AUTONUMBER,
    progress=None,
    cancel=None,
    journal: JournalBatch | None = None,
) -> OpResult:
    """把文件/文件夹移动到目标目录。"""
    result = OpResult()
    dest_dir = os.path.abspath(dest_dir)
    paths.ensure_dir(dest_dir)
    reserved: set[str] = set()
    total = len(items)
    for idx, src in enumerate(items, 1):
        if cancel is not None and cancel.is_set():
            result.cancelled = True
            break
        if progress is not None:
            progress(idx, total, f"移动：{os.path.basename(src)}")
        src = os.path.abspath(src)
        if _is_protected(src):
            result.add_failure(src, "不允许操作磁盘根目录")
            continue
        if not os.path.exists(paths.long_path(src)):
            result.add_failure(src, "源文件不存在")
            continue
        src_norm = src.rstrip("\\/").lower()
        if dest_dir.lower().startswith(src_norm + os.sep) and os.path.isdir(paths.long_path(src)):
            result.add_failure(src, "不能把文件夹移动到它自己的子目录")
            continue
        if os.path.dirname(src).lower() == dest_dir.lower():
            result.skipped.append(src)
            continue
        dst = resolve_destination(dest_dir, os.path.basename(src), policy, reserved)
        if dst is None:
            result.skipped.append(src)
            continue
        reserved.add(dst.lower())
        try:
            if policy is ConflictPolicy.OVERWRITE and os.path.exists(paths.long_path(dst)):
                if os.path.isdir(paths.long_path(dst)) and not os.path.islink(paths.long_path(dst)):
                    shutil.rmtree(paths.long_path(dst))
                else:
                    os.remove(paths.long_path(dst))
            shutil.move(paths.long_path(src), paths.long_path(dst))
            result.done += 1
            if journal is not None:
                journal.add(src, dst)
        except (OSError, shutil.Error) as exc:
            result.add_failure(src, str(exc))
    return result


def copy_items(
    items: Sequence[str],
    dest_dir: str,
    policy: ConflictPolicy = ConflictPolicy.AUTONUMBER,
    progress=None,
    cancel=None,
    journal: JournalBatch | None = None,
) -> OpResult:
    """复制文件/文件夹到目标目录。"""
    result = OpResult()
    dest_dir = os.path.abspath(dest_dir)
    paths.ensure_dir(dest_dir)
    reserved: set[str] = set()
    total = len(items)
    for idx, src in enumerate(items, 1):
        if cancel is not None and cancel.is_set():
            result.cancelled = True
            break
        if progress is not None:
            progress(idx, total, f"复制：{os.path.basename(src)}")
        src = os.path.abspath(src)
        if not os.path.exists(paths.long_path(src)):
            result.add_failure(src, "源文件不存在")
            continue
        dst = resolve_destination(dest_dir, os.path.basename(src), policy, reserved)
        if dst is None:
            result.skipped.append(src)
            continue
        reserved.add(dst.lower())
        try:
            if os.path.exists(paths.long_path(dst)):
                if os.path.isdir(paths.long_path(dst)):
                    shutil.rmtree(paths.long_path(dst))
                else:
                    os.remove(paths.long_path(dst))
            if os.path.isdir(paths.long_path(src)):
                shutil.copytree(paths.long_path(src), paths.long_path(dst))
            else:
                shutil.copy2(paths.long_path(src), paths.long_path(dst))
                result.total_bytes += os.path.getsize(paths.long_path(dst))
            result.done += 1
            if journal is not None:
                journal.add(src, dst)
        except (OSError, shutil.Error) as exc:
            result.add_failure(src, str(exc))
    return result


def delete_items(
    items: Iterable[str],
    to_recycle: bool = True,
    progress=None,
    cancel=None,
    journal: JournalBatch | None = None,
) -> OpResult:
    """删除文件/文件夹；``to_recycle=True`` 时送入回收站。"""
    result = OpResult()
    items = list(items)
    total = len(items)
    for idx, path in enumerate(items, 1):
        if cancel is not None and cancel.is_set():
            result.cancelled = True
            break
        if progress is not None:
            progress(idx, total, f"删除：{os.path.basename(path)}")
        path = os.path.abspath(path)
        if _is_protected(path):
            result.add_failure(path, "不允许操作磁盘根目录")
            continue
        if not os.path.exists(paths.long_path(path)):
            result.skipped.append(path)
            continue
        try:
            size = 0
            if os.path.isfile(paths.long_path(path)):
                size = os.path.getsize(paths.long_path(path))
            if to_recycle:
                if _send2trash is None:
                    raise RuntimeError("未安装 send2trash，无法送入回收站")
                _send2trash(paths.display_path(path))
            else:
                if os.path.isdir(paths.long_path(path)) and not os.path.islink(paths.long_path(path)):
                    shutil.rmtree(paths.long_path(path))
                else:
                    os.remove(paths.long_path(path))
            result.done += 1
            result.total_bytes += size
            if journal is not None:
                journal.add(path, None, recycled=to_recycle)
        except (OSError, shutil.Error, RuntimeError) as exc:
            result.add_failure(path, str(exc))
    return result


def move_to_folder(items: Sequence[str], dest_dir: str, **kwargs) -> OpResult:
    """把若干文件按同名文件夹归档（额外工具：按扩展名分文件夹）。"""
    result = OpResult()
    buckets: dict[str, list[str]] = {}
    for item in items:
        ext = paths.ext_of(os.path.basename(item)) or "无扩展名"
        buckets.setdefault(ext, []).append(item)
    for ext, group in buckets.items():
        sub = os.path.join(dest_dir, ext.upper())
        sub_result = move_items(group, sub, **kwargs)
        result.done += sub_result.done
        result.skipped.extend(sub_result.skipped)
        result.failed.extend(sub_result.failed)
        result.total_bytes += sub_result.total_bytes
    return result
