"""操作日志与撤销。

每次批量操作生成一个 JSON 批次文件，保存在 ``%APPDATA%/FileKit/journal``。
重命名 / 移动 / 复制支持撤销；删除到回收站由系统回收站接管，无法通过本工具撤销。
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import time
from dataclasses import dataclass, field
from datetime import datetime

from . import paths
from .models import OpResult

APP_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "FileKit")
JOURNAL_DIR = os.path.join(APP_DIR, "journal")

KIND_LABELS = {
    "rename": "批量重命名",
    "move": "移动",
    "copy": "复制",
    "delete": "删除",
    "mkdir": "新建目录",
}

UNDOABLE = {"rename", "move", "copy"}


def app_dir() -> str:
    os.makedirs(paths.long_path(APP_DIR), exist_ok=True)
    return APP_DIR


@dataclass
class JournalBatch:
    """一次批量操作的记录。"""

    kind: str
    label: str = ""
    id: str = ""
    created: float = field(default_factory=time.time)
    entries: list[dict] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.id:
            stamp = datetime.fromtimestamp(self.created).strftime("%Y%m%d-%H%M%S")
            self.id = f"{stamp}-{secrets.token_hex(2)}"

    def add(self, src: str, dst: str | None = None, **extra) -> None:
        entry = {"src": paths.display_path(os.path.abspath(src))}
        if dst:
            entry["dst"] = paths.display_path(os.path.abspath(dst))
        entry.update(extra)
        self.entries.append(entry)

    @property
    def undoable(self) -> bool:
        return self.kind in UNDOABLE and bool(self.entries)

    @property
    def kind_label(self) -> str:
        return KIND_LABELS.get(self.kind, self.kind)

    @property
    def time_text(self) -> str:
        return paths.format_time(self.created, "%Y-%m-%d %H:%M:%S")

    def save(self) -> str:
        os.makedirs(paths.long_path(JOURNAL_DIR), exist_ok=True)
        path = os.path.join(JOURNAL_DIR, f"{self.id}.json")
        payload = {
            "id": self.id,
            "kind": self.kind,
            "label": self.label,
            "created": self.created,
            "entries": self.entries,
        }
        tmp = path + ".tmp"
        with open(paths.long_path(tmp), "w", encoding="utf-8") as fp:
            json.dump(payload, fp, ensure_ascii=False, indent=1)
        os.replace(paths.long_path(tmp), paths.long_path(path))
        prune()
        return path

    # ---------------------------------------------------------- 读取

    @staticmethod
    def load(batch_id: str) -> "JournalBatch":
        path = os.path.join(JOURNAL_DIR, f"{batch_id}.json")
        with open(paths.long_path(path), "r", encoding="utf-8") as fp:
            data = json.load(fp)
        return JournalBatch(
            kind=data.get("kind", ""),
            label=data.get("label", ""),
            id=data.get("id", batch_id),
            created=data.get("created", 0.0),
            entries=data.get("entries", []),
        )


def list_batches(limit: int = 50) -> list[JournalBatch]:
    """按时间倒序列出历史批次。"""
    if not os.path.isdir(paths.long_path(JOURNAL_DIR)):
        return []
    batches: list[JournalBatch] = []
    for name in os.listdir(paths.long_path(JOURNAL_DIR)):
        if not name.endswith(".json"):
            continue
        batch_id = name[:-5]
        try:
            batches.append(JournalBatch.load(batch_id))
        except (OSError, ValueError, KeyError):
            continue
    batches.sort(key=lambda b: b.created, reverse=True)
    return batches[:limit]


def prune(keep: int = 300) -> None:
    """只保留最近 300 个批次文件。"""
    if not os.path.isdir(paths.long_path(JOURNAL_DIR)):
        return
    files = [
        os.path.join(JOURNAL_DIR, n)
        for n in os.listdir(paths.long_path(JOURNAL_DIR))
        if n.endswith(".json")
    ]
    if len(files) <= keep:
        return
    files.sort(key=lambda p: os.path.getmtime(paths.long_path(p)))
    for old in files[: len(files) - keep]:
        try:
            os.remove(paths.long_path(old))
        except OSError:
            pass


def undo(batch: JournalBatch, progress=None, cancel=None) -> OpResult:
    """撤销一个批次（逆序执行）。"""
    result = OpResult()
    if not batch.undoable:
        reason = "该操作类型不支持撤销" if batch.kind not in UNDOABLE else "该批次没有可撤销的记录"
        if batch.kind == "delete":
            reason = "删除操作请到系统回收站还原"
        result.add_failure(batch.id, reason)
        return result

    entries = list(reversed(batch.entries))
    total = len(entries)
    for idx, entry in enumerate(entries, 1):
        if cancel is not None and cancel.is_set():
            result.cancelled = True
            break
        src = entry.get("src", "")
        dst = entry.get("dst", "")
        if progress is not None:
            progress(idx, total, f"撤销：{os.path.basename(dst or src)}")
        try:
            if batch.kind == "rename":
                if dst and os.path.exists(paths.long_path(dst)):
                    if os.path.exists(paths.long_path(src)):
                        raise FileExistsError("原名称已被占用")
                    os.makedirs(paths.long_path(os.path.dirname(src)), exist_ok=True)
                    os.replace(paths.long_path(dst), paths.long_path(src))
                    result.done += 1
                else:
                    result.skipped.append(dst)
            elif batch.kind == "move":
                if dst and os.path.exists(paths.long_path(dst)):
                    if os.path.exists(paths.long_path(src)):
                        raise FileExistsError("原位置已存在同名文件")
                    os.makedirs(paths.long_path(os.path.dirname(src)), exist_ok=True)
                    shutil.move(paths.long_path(dst), paths.long_path(src))
                    result.done += 1
                else:
                    result.skipped.append(dst)
            elif batch.kind == "copy":
                if dst and os.path.exists(paths.long_path(dst)):
                    if os.path.isdir(paths.long_path(dst)):
                        shutil.rmtree(paths.long_path(dst))
                    else:
                        os.remove(paths.long_path(dst))
                    result.done += 1
                else:
                    result.skipped.append(dst)
        except (OSError, shutil.Error) as exc:
            result.add_failure(dst or src, str(exc))
    return result
