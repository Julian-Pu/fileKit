"""操作日志与撤销。

每次批量操作生成一个 JSON 批次文件，保存在「数据目录/journal」下。
数据目录默认 ``%APPDATA%/FileKit``，可以在界面里换到别的盘；换的时候已有记录会一起迁移。
数据目录的指针写在固定的 ``%APPDATA%/FileKit/config.json``，所以记录搬走后程序仍找得到。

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
CONFIG_PATH = os.path.join(APP_DIR, "config.json")

# 测试用：直接把记录目录钉到临时目录，跳过配置文件
_DIR_OVERRIDE: str | None = None

KIND_LABELS = {
    "rename": "批量重命名",
    "move": "移动",
    "copy": "复制",
    "delete": "删除",
    "mkdir": "新建目录",
}

UNDOABLE = {"rename", "move", "copy"}


def app_dir() -> str:
    """固定配置目录（存 config.json），不随数据目录变化。"""
    os.makedirs(paths.long_path(APP_DIR), exist_ok=True)
    return APP_DIR


def _read_config() -> dict:
    try:
        with open(paths.long_path(CONFIG_PATH), "r", encoding="utf-8") as fp:
            data = json.load(fp)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_config(cfg: dict) -> None:
    os.makedirs(paths.long_path(APP_DIR), exist_ok=True)
    tmp = CONFIG_PATH + ".tmp"
    with open(paths.long_path(tmp), "w", encoding="utf-8") as fp:
        json.dump(cfg, fp, ensure_ascii=False, indent=1)
    os.replace(paths.long_path(tmp), paths.long_path(CONFIG_PATH))


def data_dir() -> str:
    """数据目录：操作记录等文件的落脚点。"""
    if _DIR_OVERRIDE:
        return os.path.dirname(_DIR_OVERRIDE)
    raw = str(_read_config().get("data_dir", "") or "")
    return os.path.abspath(raw) if raw else APP_DIR


def set_data_dir(directory: str) -> None:
    """只改指针，不搬文件；要连数据一起搬请用 :func:`migrate_data`。"""
    if _DIR_OVERRIDE:  # 测试模式：目录由 set_journal_dir 钉死，不去动真实配置
        return
    cfg = _read_config()
    cfg["data_dir"] = os.path.abspath(directory)
    _write_config(cfg)


def journal_dir() -> str:
    """批次 JSON 所在目录。"""
    if _DIR_OVERRIDE:
        return _DIR_OVERRIDE
    return os.path.join(data_dir(), "journal")


def set_journal_dir(path: str | None) -> None:
    """把记录目录直接钉住（供测试使用，不写配置文件）。"""
    global _DIR_OVERRIDE
    _DIR_OVERRIDE = os.path.abspath(path) if path else None


@dataclass
class MigrationReport:
    """数据目录迁移结果。"""

    from_dir: str
    to_dir: str
    moved: int = 0
    skipped: int = 0
    failed: list[tuple[str, str]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.failed

    def summary(self) -> str:
        text = f"已迁移 {self.moved} 个记录文件"
        if self.skipped:
            text += f"，跳过 {self.skipped} 个（目标已有同名文件）"
        if self.failed:
            text += f"，失败 {len(self.failed)} 个"
        return text

    def error_text(self, limit: int = 5) -> str:
        lines = [f"{paths.display_path(p)}：{reason}" for p, reason in self.failed[:limit]]
        if len(self.failed) > limit:
            lines.append(f"… 另有 {len(self.failed) - limit} 个失败")
        return "\n".join(lines)


def migrate_data(new_data_dir: str, progress=None) -> MigrationReport:
    """把旧数据目录的操作记录搬到新目录，并把配置指向新目录。

    同名冲突策略是「跳过」：新目录里已有同名批次文件时两边都保留，不覆盖。
    """
    old_data = os.path.abspath(data_dir())
    new_data = os.path.abspath(new_data_dir)
    report = MigrationReport(old_data, new_data)
    if os.path.normcase(old_data) == os.path.normcase(new_data):
        set_data_dir(new_data)
        return report

    old_journal = os.path.join(old_data, "journal")
    new_journal = os.path.join(new_data, "journal")
    low_old, low_new = os.path.normcase(old_journal), os.path.normcase(new_journal)
    if low_old.startswith(low_new + os.sep) or low_new.startswith(low_old + os.sep):
        raise ValueError("新数据目录不能和旧数据目录互相嵌套")

    os.makedirs(paths.long_path(new_journal), exist_ok=True)
    names: list[str] = []
    if os.path.isdir(paths.long_path(old_journal)):
        names = sorted(n for n in os.listdir(paths.long_path(old_journal)) if n.endswith(".json"))
    total = len(names)
    for idx, name in enumerate(names, 1):
        if progress is not None:
            progress(idx, total, f"迁移记录：{name}")
        src = os.path.join(old_journal, name)
        dst = os.path.join(new_journal, name)
        try:
            if os.path.exists(paths.long_path(dst)):
                report.skipped += 1
                continue
            shutil.move(paths.long_path(src), paths.long_path(dst))
            report.moved += 1
        except (OSError, shutil.Error) as exc:
            report.failed.append((src, str(exc)))

    # 个别文件失败也照样切过去，避免记录一半在这边一半在那边；失败明细会展示给用户。
    set_data_dir(new_data)
    try:
        if os.path.isdir(paths.long_path(old_journal)) and not os.listdir(paths.long_path(old_journal)):
            os.rmdir(paths.long_path(old_journal))
    except OSError:
        pass
    return report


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
        folder = journal_dir()
        os.makedirs(paths.long_path(folder), exist_ok=True)
        path = os.path.join(folder, f"{self.id}.json")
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
        path = os.path.join(journal_dir(), f"{batch_id}.json")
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
    folder = journal_dir()
    if not os.path.isdir(paths.long_path(folder)):
        return []
    batches: list[JournalBatch] = []
    for name in os.listdir(paths.long_path(folder)):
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
    folder = journal_dir()
    if not os.path.isdir(paths.long_path(folder)):
        return
    files = [
        os.path.join(folder, n)
        for n in os.listdir(paths.long_path(folder))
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


def clear_batches() -> tuple[int, list[tuple[str, str]]]:
    """清空全部操作记录，返回 (删除数量, 失败明细)。记录里的文件本身不受影响。"""
    folder = journal_dir()
    if not os.path.isdir(paths.long_path(folder)):
        return 0, []
    removed = 0
    failed: list[tuple[str, str]] = []
    for name in os.listdir(paths.long_path(folder)):
        if not name.endswith(".json"):
            continue
        path = os.path.join(folder, name)
        try:
            os.remove(paths.long_path(path))
            removed += 1
        except OSError as exc:
            failed.append((path, str(exc)))
    return removed, failed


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
