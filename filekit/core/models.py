"""领域模型：文件记录、筛选条件、执行结果。"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from enum import Enum

from . import paths


@dataclass(slots=True)
class FileRecord:
    """一条扫描结果。"""

    path: str
    size: int
    mtime: float
    is_dir: bool = False

    @property
    def name(self) -> str:
        return os.path.basename(self.path)

    @property
    def parent(self) -> str:
        return os.path.dirname(self.path)

    @property
    def ext(self) -> str:
        return paths.ext_of(self.name)

    @property
    def size_text(self) -> str:
        return "-" if self.is_dir else paths.human_size(self.size)

    @property
    def mtime_text(self) -> str:
        return paths.format_time(self.mtime)


class ConflictPolicy(str, Enum):
    """目标已存在时的处理策略。"""

    SKIP = "skip"          # 跳过
    OVERWRITE = "overwrite"  # 覆盖
    AUTONUMBER = "autonumber"  # 自动改名（追加 (2)、(3)…）

    @property
    def label(self) -> str:
        return {"skip": "跳过", "overwrite": "覆盖", "autonumber": "自动改名"}[self.value]


# 默认跳过的系统/工程目录，避免误扫 node_modules、.git 这类海量目录
DEFAULT_EXCLUDE_DIRS = (
    "$RECYCLE.BIN",
    "System Volume Information",
    ".git",
    ".svn",
    ".idea",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
)


@dataclass
class ScanFilter:
    """扫描筛选条件。所有条件为“与”关系，空值表示不限制。"""

    recursive: bool = True
    include_files: bool = True
    include_dirs: bool = False
    include_hidden: bool = False
    extensions: set[str] = field(default_factory=set)        # 不带点小写；空 = 不限
    exclude_extensions: set[str] = field(default_factory=set)
    name_contains: str = ""
    name_glob: str = ""
    path_contains: str = ""
    min_size: int | None = None
    max_size: int | None = None
    min_mtime: float | None = None
    max_mtime: float | None = None
    exclude_dirs: tuple[str, ...] = DEFAULT_EXCLUDE_DIRS

    def describe(self) -> str:
        """生成人类可读的条件描述，用于界面状态栏与命令行输出。"""
        parts: list[str] = []
        if self.extensions:
            parts.append("格式 " + "/".join(sorted(e or "(无)" for e in self.extensions)))
        if self.exclude_extensions:
            parts.append("排除 " + "/".join(sorted(self.exclude_extensions)))
        if self.name_contains:
            parts.append(f"名称含“{self.name_contains}”")
        if self.name_glob:
            parts.append(f"通配符 {self.name_glob}")
        if self.path_contains:
            parts.append(f"路径含“{self.path_contains}”")
        if self.min_size is not None:
            parts.append(f"≥ {paths.human_size(self.min_size)}")
        if self.max_size is not None:
            parts.append(f"≤ {paths.human_size(self.max_size)}")
        if self.include_dirs:
            parts.append("含文件夹")
        if not self.recursive:
            parts.append("不递归")
        if self.include_hidden:
            parts.append("含隐藏")
        return "，".join(parts) if parts else "全部文件"

    def match(self, rec: FileRecord) -> bool:
        return self.match_parts(rec.name, rec.ext, rec.size, rec.mtime, rec.is_dir, rec.path)

    def match_parts(
        self,
        name: str,
        ext: str,
        size: int,
        mtime: float,
        is_dir: bool,
        path: str,
    ) -> bool:
        if is_dir and not self.include_dirs:
            return False
        if not is_dir and not self.include_files:
            return False
        if self.extensions and ext not in self.extensions:
            return False
        if self.exclude_extensions and ext in self.exclude_extensions:
            return False
        if self.name_contains and self.name_contains.lower() not in name.lower():
            return False
        if self.name_glob:
            import fnmatch

            if not fnmatch.fnmatch(name.lower(), self.name_glob.lower()):
                return False
        if self.path_contains and self.path_contains.lower() not in path.lower():
            return False
        if not is_dir:
            if self.min_size is not None and size < self.min_size:
                return False
            if self.max_size is not None and size > self.max_size:
                return False
        if self.min_mtime is not None and mtime < self.min_mtime:
            return False
        if self.max_mtime is not None and mtime > self.max_mtime:
            return False
        return True


@dataclass
class OpResult:
    """批量操作的执行结果。"""

    done: int = 0
    skipped: list[str] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)
    total_bytes: int = 0
    cancelled: bool = False
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.failed and not self.cancelled

    def add_failure(self, path: str, reason: str) -> None:
        self.failed.append((path, reason))

    def summary(self) -> str:
        text = f"成功 {self.done} 项"
        if self.skipped:
            text += f"，跳过 {len(self.skipped)} 项"
        if self.failed:
            text += f"，失败 {len(self.failed)} 项"
        if self.cancelled:
            text += "，已取消"
        if self.notes:
            text += "；" + "；".join(self.notes)
        return text

    def error_text(self, limit: int = 8) -> str:
        lines = [f"{paths.display_path(p)}：{reason}" for p, reason in self.failed[:limit]]
        if len(self.failed) > limit:
            lines.append(f"… 另有 {len(self.failed) - limit} 项失败")
        return "\n".join(lines)
