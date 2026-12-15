"""批量重命名规则引擎（预览 + 冲突处理 + 两阶段执行）。

规则作用于「主名 + 扩展名」，按顺序逐条应用，可任意组合：
    加前缀 → 加后缀 → 删前缀 → 删后缀 → 正则替换 → 自动编号 → 大小写 → 插入日期 → 改扩展名 → 清理字符
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import datetime

from . import paths
from .journal import JournalBatch
from .models import ConflictPolicy, FileRecord, OpResult

MAX_NAME_LEN = 255


@dataclass
class RenameContext:
    """单条规则需要的上下文（编号、序号、修改时间）。"""

    index: int = 1
    total: int = 1
    mtime: float = 0.0


# ---------------------------------------------------------------- 规则基类


class Rule:
    kind = "base"
    title = "规则"

    def apply(self, stem: str, ext: str, ctx: RenameContext) -> tuple[str, str]:
        raise NotImplementedError

    def describe(self) -> str:
        return self.title

    def to_dict(self) -> dict:
        data = {"kind": self.kind}
        for key, value in vars(self).items():
            data[key] = value
        return data

    def __repr__(self) -> str:  # 便于调试
        return f"<{self.__class__.__name__} {self.describe()}>"


class AddPrefix(Rule):
    kind = "add_prefix"
    title = "添加前缀"

    def __init__(self, text: str = "") -> None:
        self.text = text

    def apply(self, stem, ext, ctx):
        return self.text + stem, ext

    def describe(self) -> str:
        return f"文件名前加“{self.text}”"


class AddSuffix(Rule):
    kind = "add_suffix"
    title = "添加后缀"

    def __init__(self, text: str = "") -> None:
        self.text = text

    def apply(self, stem, ext, ctx):
        return stem + self.text, ext

    def describe(self) -> str:
        return f"主文件名后加“{self.text}”（扩展名前）"


class RemovePrefix(Rule):
    kind = "remove_prefix"
    title = "删除前缀"

    def __init__(self, text: str = "", regex: bool = False) -> None:
        self.text = text
        self.regex = regex

    def apply(self, stem, ext, ctx):
        if not self.text:
            return stem, ext
        if self.regex:
            return re.sub("^" + self.text, "", stem, count=1, flags=re.IGNORECASE), ext
        if stem.lower().startswith(self.text.lower()):
            return stem[len(self.text):], ext
        return stem, ext

    def describe(self) -> str:
        kind = "正则" if self.regex else "文本"
        return f"删除开头{kind}“{self.text}”"


class RemoveSuffix(Rule):
    kind = "remove_suffix"
    title = "删除后缀"

    def __init__(self, text: str = "", regex: bool = False) -> None:
        self.text = text
        self.regex = regex

    def apply(self, stem, ext, ctx):
        if not self.text:
            return stem, ext
        if self.regex:
            return re.sub(self.text + "$", "", stem, count=1, flags=re.IGNORECASE), ext
        if stem.lower().endswith(self.text.lower()):
            return stem[: len(stem) - len(self.text)], ext
        return stem, ext

    def describe(self) -> str:
        kind = "正则" if self.regex else "文本"
        return f"删除结尾{kind}“{self.text}”"


class Replace(Rule):
    kind = "replace"
    title = "替换文本"

    def __init__(self, find: str = "", repl: str = "", regex: bool = False, ignore_case: bool = False) -> None:
        self.find = find
        self.repl = repl
        self.regex = regex
        self.ignore_case = ignore_case

    def apply(self, stem, ext, ctx):
        if not self.find:
            return stem, ext
        flags = re.IGNORECASE if self.ignore_case else 0
        if self.regex:
            return re.sub(self.find, self.repl, stem, flags=flags), ext
        if self.ignore_case:
            pattern = re.escape(self.find)
            return re.sub(pattern, lambda _m: self.repl, stem, flags=re.IGNORECASE), ext
        return stem.replace(self.find, self.repl), ext

    def describe(self) -> str:
        mode = "正则" if self.regex else "文本"
        tail = "，忽略大小写" if self.ignore_case else ""
        return f"{mode}替换“{self.find}”→“{self.repl}”{tail}"


class Numbering(Rule):
    kind = "numbering"
    title = "自动编号"

    def __init__(
        self,
        start: int = 1,
        step: int = 1,
        digits: int = 2,
        position: str = "suffix",
        separator: str = "_",
    ) -> None:
        self.start = start
        self.step = step
        self.digits = digits
        self.position = position  # suffix / prefix
        self.separator = separator

    def apply(self, stem, ext, ctx):
        number = self.start + (ctx.index - 1) * self.step
        token = str(number).zfill(max(0, self.digits))
        if self.position == "prefix":
            return f"{token}{self.separator}{stem}", ext
        return f"{stem}{self.separator}{token}", ext

    def describe(self) -> str:
        where = "开头" if self.position == "prefix" else "结尾"
        return f"{where}加编号（从 {self.start} 起，步长 {self.step}，{self.digits} 位）"


class CaseRule(Rule):
    kind = "case"
    title = "大小写"

    MODES = {"lower": "全部小写", "upper": "全部大写", "title": "单词首字母大写", "capitalize": "首字母大写"}

    def __init__(self, mode: str = "lower") -> None:
        self.mode = mode

    def apply(self, stem, ext, ctx):
        if self.mode == "lower":
            stem = stem.lower()
        elif self.mode == "upper":
            stem = stem.upper()
        elif self.mode == "title":
            stem = stem.title()
        elif self.mode == "capitalize":
            stem = stem[:1].upper() + stem[1:]
        return stem, ext

    def describe(self) -> str:
        return f"主名改为{self.MODES.get(self.mode, self.mode)}"


class DateRule(Rule):
    kind = "date"
    title = "插入日期"

    def __init__(self, fmt: str = "yyyyMMdd", position: str = "prefix", separator: str = "_", source: str = "mtime") -> None:
        self.fmt = fmt
        self.position = position
        self.separator = separator
        self.source = source  # mtime / now

    def apply(self, stem, ext, ctx):
        try:
            stamp = datetime.now() if self.source == "now" else datetime.fromtimestamp(ctx.mtime or os.path.getmtime(__file__))
        except (OSError, OverflowError, ValueError):
            stamp = datetime.now()
        text = stamp.strftime(paths.to_strftime(self.fmt))
        if self.position == "prefix":
            return f"{text}{self.separator}{stem}", ext
        return f"{stem}{self.separator}{text}", ext

    def describe(self) -> str:
        where = "开头" if self.position == "prefix" else "结尾"
        src = "当前时间" if self.source == "now" else "修改时间"
        return f"{where}插入{src}（{self.fmt}）"


class ExtRule(Rule):
    kind = "ext"
    title = "修改扩展名"

    def __init__(self, new_ext: str = "", mode: str = "replace") -> None:
        self.new_ext = new_ext
        self.mode = mode  # replace / remove

    def apply(self, stem, ext, ctx):
        if self.mode == "remove":
            return stem, ""
        value = self.new_ext.strip()
        if not value:
            return stem, ext
        if not value.startswith("."):
            value = "." + value
        return stem, value

    def describe(self) -> str:
        if self.mode == "remove":
            return "删除扩展名"
        return f"扩展名改为“{self.new_ext}”"


class SanitizeRule(Rule):
    kind = "sanitize"
    title = "清理非法字符"

    def apply(self, stem, ext, ctx):
        return paths.sanitize_name(stem), ext

    def describe(self) -> str:
        return "去掉非法字符、首尾空格与结尾的点"


RULE_CLASSES: dict[str, type[Rule]] = {
    cls.kind: cls
    for cls in (
        AddPrefix,
        AddSuffix,
        RemovePrefix,
        RemoveSuffix,
        Replace,
        Numbering,
        CaseRule,
        DateRule,
        ExtRule,
        SanitizeRule,
    )
}

RULE_TITLES = [(cls.kind, cls.title) for cls in RULE_CLASSES.values()]


def make_rule(kind: str, **params) -> Rule:
    cls = RULE_CLASSES[kind]
    allowed = cls.__init__.__code__.co_varnames[1: cls.__init__.__code__.co_argcount]
    return cls(**{k: v for k, v in params.items() if k in allowed})


def rules_from_dicts(items: list[dict]) -> list[Rule]:
    rules: list[Rule] = []
    for item in items:
        data = dict(item)
        kind = data.pop("kind", "")
        if kind in RULE_CLASSES:
            rules.append(make_rule(kind, **data))
    return rules


# ---------------------------------------------------------------- 方案与执行


@dataclass
class RenameAction:
    src: str
    dst: str
    status: str = "ok"      # ok / skip / conflict / error
    note: str = ""

    @property
    def old_name(self) -> str:
        return os.path.basename(self.src)

    @property
    def new_name(self) -> str:
        return os.path.basename(self.dst)


def apply_rules(name: str, rules: list[Rule], ctx: RenameContext) -> str:
    stem, ext = paths.split_ext(name)
    for rule in rules:
        stem, ext = rule.apply(stem, ext, ctx)
    return stem + ext


def build_plan(
    records: list[FileRecord],
    rules: list[Rule],
    policy: ConflictPolicy = ConflictPolicy.AUTONUMBER,
    progress=None,
) -> list[RenameAction]:
    """生成重命名方案（不落盘）。"""
    files = [r for r in records if not r.is_dir]
    files.sort(key=lambda r: (paths.natural_key(r.name), r.path.lower()))
    total = len(files)
    sources = {os.path.normcase(os.path.abspath(r.path)) for r in files}
    used: set[str] = set()
    actions: list[RenameAction] = []

    for idx, rec in enumerate(files, 1):
        if progress is not None and idx % 200 == 0:
            progress(idx, total, f"计算：{rec.name}")
        ctx = RenameContext(index=idx, total=total, mtime=rec.mtime)
        try:
            new_name = apply_rules(rec.name, rules, ctx)
        except re.error as exc:
            actions.append(RenameAction(rec.path, rec.path, "error", f"正则表达式错误：{exc}"))
            continue
        except Exception as exc:  # 规则异常不应中断整个方案
            actions.append(RenameAction(rec.path, rec.path, "error", f"规则执行失败：{exc}"))
            continue

        if not new_name or new_name in (".", ".."):
            actions.append(RenameAction(rec.path, rec.path, "error", "新名称为空"))
            continue
        if new_name == rec.name:
            actions.append(RenameAction(rec.path, rec.path, "skip", "名称未变化"))
            continue
        if any(ch in new_name for ch in '<>:"/\\|?*') or len(new_name) > MAX_NAME_LEN:
            actions.append(RenameAction(rec.path, rec.path, "error", "新名称含非法字符或过长"))
            continue

        dst = os.path.join(rec.parent, new_name)
        dst_key = os.path.normcase(os.path.abspath(dst))
        exists = os.path.exists(paths.long_path(dst)) and dst_key not in sources
        if dst_key in used or exists:
            if policy is ConflictPolicy.SKIP:
                actions.append(RenameAction(rec.path, dst, "conflict", "目标名称已存在，已跳过"))
                continue
            if policy is ConflictPolicy.AUTONUMBER:
                base_stem, base_ext = paths.split_ext(new_name)
                i = 2
                candidate = dst
                while True:
                    candidate = os.path.join(rec.parent, f"{base_stem} ({i}){base_ext}")
                    key = os.path.normcase(os.path.abspath(candidate))
                    if key not in used and not (
                        os.path.exists(paths.long_path(candidate)) and key not in sources
                    ):
                        break
                    i += 1
                    if i > 10000:
                        break
                dst = candidate
                dst_key = os.path.normcase(os.path.abspath(dst))
        used.add(dst_key)
        actions.append(RenameAction(rec.path, dst, "ok", ""))

    return actions


def apply_plan(
    actions: list[RenameAction],
    journal: JournalBatch | None = None,
    progress=None,
    cancel=None,
) -> OpResult:
    """执行重命名方案；目标与源互相占用时自动走两阶段改名。"""
    result = OpResult()
    todo = [a for a in actions if a.status == "ok"]
    if not todo:
        return result

    src_set = {os.path.normcase(os.path.abspath(a.src)) for a in todo}
    needs_stage = [a for a in todo if os.path.normcase(os.path.abspath(a.dst)) in src_set]
    staged: dict[str, str] = {}
    performed: list[tuple[str, str]] = []

    def do_rename(src: str, dst: str) -> None:
        os.replace(paths.long_path(src), paths.long_path(dst))
        performed.append((src, dst))

    total = len(todo)
    done = 0
    try:
        for i, action in enumerate(needs_stage):
            tmp = action.src + f".__fk_stage{i}"
            if os.path.exists(paths.long_path(tmp)):
                tmp = paths.unique_path(tmp)
            do_rename(action.src, tmp)
            staged[action.src] = tmp
    except OSError as exc:
        for src, dst in reversed(performed):
            try:
                os.replace(paths.long_path(dst), paths.long_path(src))
            except OSError:
                pass
        result.add_failure("两阶段改名", str(exc))
        return result

    for idx, action in enumerate(todo, 1):
        if cancel is not None and cancel.is_set():
            result.cancelled = True
            break
        done = idx
        if progress is not None:
            progress(idx, total, f"重命名：{action.new_name}")
        src = staged.get(action.src, action.src)
        try:
            if os.path.abspath(src).lower() == os.path.abspath(action.dst).lower():
                continue
            do_rename(src, action.dst)
            result.done += 1
            if journal is not None:
                journal.add(action.src, action.dst)
        except OSError as exc:
            result.add_failure(action.src, str(exc))

    if result.cancelled:
        # 撤销尚未执行的暂存改名
        for original, tmp in staged.items():
            if os.path.exists(paths.long_path(tmp)):
                try:
                    os.replace(paths.long_path(tmp), paths.long_path(original))
                except OSError:
                    pass
    return result
