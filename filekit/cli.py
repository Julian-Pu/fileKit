"""命令行界面：与桌面版共用 core 引擎，适合脚本化与定时任务。

默认全部为“预演模式”，必须显式加 ``--apply`` 才会真正改动磁盘。
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
import time
import unicodedata

from . import __version__
from .core import archive, dupes, journal, ops, paths, rename, scan as scanner
from .core.models import ConflictPolicy, FileRecord, ScanFilter


# ---------------------------------------------------------------- 输出辅助


def _char_width(ch: str) -> int:
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def _width(text: str) -> int:
    return sum(_char_width(ch) for ch in text)


def _pad(text: str, width: int) -> str:
    return text + " " * max(0, width - _width(text))


def print_table(headers: list[str], rows: list[list[str]], limit: int = 0) -> None:
    if limit:
        rows = rows[:limit]
    widths = [_width(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], _width(str(cell)))
    print("  ".join(_pad(h, widths[i]) for i, h in enumerate(headers)))
    print("  ".join("-" * widths[i] for i in range(len(headers))))
    for row in rows:
        print("  ".join(_pad(str(c), widths[i]) for i, c in enumerate(row)))


def _fmt_record(rec: FileRecord) -> list[str]:
    return [rec.name, rec.size_text, rec.mtime_text, rec.parent]


def add_filter_args(p: argparse.ArgumentParser) -> None:
    g = p.add_argument_group("筛选条件")
    g.add_argument("--ext", default="", help="扩展名，逗号分隔，如 jpg,png,mp4")
    g.add_argument("--exclude-ext", default="", help="排除的扩展名")
    g.add_argument("--name", default="", help="文件名包含的关键字")
    g.add_argument("--glob", default="", help="文件名通配符，如 IMG_*.jpg")
    g.add_argument("--path-contains", default="", help="路径包含的关键字")
    g.add_argument("--min-size", default="", help="最小大小，如 10MB")
    g.add_argument("--max-size", default="", help="最大大小，如 1G")
    g.add_argument("--older-than", type=int, default=0, help="只处理 N 天以前的文件")
    g.add_argument("--newer-than", type=int, default=0, help="只处理 N 天以内的文件")
    g.add_argument("--no-recursive", action="store_true", help="不递归子文件夹")
    g.add_argument("--hidden", action="store_true", help="包含隐藏文件")
    g.add_argument("--dirs", action="store_true", help="结果包含文件夹")


def filter_from_args(args) -> ScanFilter:
    now = time.time()
    return ScanFilter(
        recursive=not getattr(args, "no_recursive", False),
        include_hidden=getattr(args, "hidden", False),
        include_dirs=getattr(args, "dirs", False),
        extensions=paths.parse_ext_text(getattr(args, "ext", "")),
        exclude_extensions=paths.parse_ext_text(getattr(args, "exclude_ext", "")),
        name_contains=getattr(args, "name", "") or "",
        name_glob=getattr(args, "glob", "") or "",
        path_contains=getattr(args, "path_contains", "") or "",
        min_size=paths.parse_size(getattr(args, "min_size", "")),
        max_size=paths.parse_size(getattr(args, "max_size", "")),
        max_mtime=(now - args.older_than * 86400) if getattr(args, "older_than", 0) else None,
        min_mtime=(now - args.newer_than * 86400) if getattr(args, "newer_than", 0) else None,
    )


def _require_dir(path: str) -> str:
    full = os.path.abspath(path)
    if not os.path.isdir(paths.long_path(full)):
        raise SystemExit(f"[错误] 目录不存在：{full}")
    return full


def _print_result(result, dry_run: bool, preview_lines: list[str] | None = None) -> None:
    if preview_lines:
        for line in preview_lines:
            print(line)
        print()
    print(result.summary())
    if result.failed:
        print("\n失败明细：")
        print(result.error_text())
    if dry_run and result.done == 0:
        print("\n（预演模式，未改动任何文件。确认无误后追加 --apply 执行）")


# ---------------------------------------------------------------- 子命令


def cmd_scan(args) -> int:
    root = _require_dir(args.dir)
    filt = filter_from_args(args)
    records = scanner.scan(root, filt)
    summary = scanner.summarize(records)
    records.sort(key={"size": lambda r: -r.size, "mtime": lambda r: -r.mtime}.get(args.sort, lambda r: r.name.lower()))
    print(f"目录：{root}")
    print(f"条件：{filt.describe()}")
    print(f"结果：{summary['count']} 项（文件 {summary['files']}，文件夹 {summary['dirs']}），合计 {paths.human_size(summary['total_size'])}")
    print()
    print_table(["名称", "大小", "修改时间", "所在目录"], [_fmt_record(r) for r in records], args.limit)
    if args.csv:
        with open(args.csv, "w", encoding="utf-8-sig", newline="") as fp:
            writer = csv.writer(fp)
            writer.writerow(["名称", "大小(字节)", "修改时间", "完整路径"])
            for rec in records:
                writer.writerow([rec.name, rec.size, rec.mtime_text, rec.path])
        print(f"\n已导出 CSV：{os.path.abspath(args.csv)}")
    return 0


def _rules_from_args(args) -> list[rename.Rule]:
    rules: list[rename.Rule] = []
    if args.add_prefix:
        rules.append(rename.AddPrefix(args.add_prefix))
    if args.add_suffix:
        rules.append(rename.AddSuffix(args.add_suffix))
    if args.remove_prefix:
        rules.append(rename.RemovePrefix(args.remove_prefix, args.regex))
    if args.remove_suffix:
        rules.append(rename.RemoveSuffix(args.remove_suffix, args.regex))
    for item in args.replace or []:
        if "=>" in item:
            find, repl = item.split("=>", 1)
        elif "=" in item:
            find, repl = item.split("=", 1)
        else:
            raise SystemExit("[错误] --replace 需要写成 旧=新 或 旧=>新")
        rules.append(rename.Replace(find, repl, args.regex, args.ignore_case))
    if args.number:
        rules.append(rename.Numbering(args.start, args.step, args.digits, args.number_pos, args.separator))
    if args.case:
        rules.append(rename.CaseRule(args.case))
    if args.date:
        rules.append(rename.DateRule(args.date, args.date_pos, args.separator, args.date_source))
    if args.new_ext is not None:
        rules.append(rename.ExtRule(args.new_ext, "remove" if args.new_ext == "" else "replace"))
    if args.sanitize:
        rules.append(rename.SanitizeRule())
    return rules


def cmd_rename(args) -> int:
    root = _require_dir(args.dir)
    rules = _rules_from_args(args)
    if not rules:
        raise SystemExit("[错误] 至少要指定一条规则，例如 --add-suffix \"(1)\" 或 --remove-suffix \"(1)\"")
    filt = filter_from_args(args)
    filt.include_dirs = False
    records = scanner.scan(root, filt)
    actions = rename.build_plan(records, rules, ConflictPolicy(args.policy))
    todo = [a for a in actions if a.status == "ok"]
    print(f"目录：{root}")
    print("规则：" + " → ".join(r.describe() for r in rules))
    print(f"匹配 {len(records)} 个文件，需要改名 {len(todo)} 个，跳过 {sum(1 for a in actions if a.status != 'ok')} 个")
    print()
    preview = []
    for action in actions[: args.limit or 60]:
        flag = "" if action.status == "ok" else f"  [{action.status}: {action.note}]"
        preview.append(f"  {action.old_name}  →  {action.new_name}{flag}")
    if len(actions) > len(preview):
        preview.append(f"  … 另有 {len(actions) - len(preview)} 条")
    if not args.apply:
        _print_result(type("R", (), {"summary": lambda s: "预演完成", "failed": [], "error_text": lambda s: "", "done": 0})(), True, preview)
        return 0
    for line in preview:
        print(line)
    batch = journal.JournalBatch(kind="rename", label=f"{root} 共 {len(todo)} 个文件")
    result = rename.apply_plan(actions, journal=batch, progress=_cli_progress)
    if batch.entries:
        batch.save()
    _print_result(result, False)
    return 0 if not result.failed else 1


def _cli_progress(done: int, total: int, text: str = "") -> None:
    if total and (done == total or done % 50 == 0):
        print(f"  [{done}/{total}] {text}".rstrip())


def cmd_delete(args) -> int:
    root = _require_dir(args.dir)
    filt = filter_from_args(args)
    records = scanner.scan(root, filt)
    target = [r.path for r in records]
    total_size = sum(r.size for r in records)
    print(f"目录：{root}")
    print(f"条件：{filt.describe()}")
    print(f"将删除 {len(target)} 项，合计 {paths.human_size(total_size)}")
    for p in target[:20]:
        print("  " + p)
    if len(target) > 20:
        print(f"  … 另有 {len(target) - 20} 项")
    if not args.apply:
        _print_result(type("R", (), {"summary": lambda s: "预演完成", "failed": [], "error_text": lambda s: "", "done": 0})(), True)
        return 0
    to_recycle = not args.permanent
    batch = journal.JournalBatch(kind="delete", label=f"{root} 共 {len(target)} 项")
    result = ops.delete_items(target, to_recycle=to_recycle, journal=batch, progress=_cli_progress)
    if batch.entries:
        batch.save()
    _print_result(result, False)
    return 0 if not result.failed else 1


def cmd_move(args) -> int:
    root = _require_dir(args.dir)
    dest = os.path.abspath(args.dest)
    filt = filter_from_args(args)
    records = scanner.scan(root, filt)
    target = [r.path for r in records if r.path != dest]
    print(f"来源：{root}")
    print(f"目标：{dest}（{'复制' if args.copy else '移动'}）")
    print(f"条件：{filt.describe()}")
    print(f"命中 {len(target)} 项")
    for p in target[:20]:
        print("  " + p)
    if len(target) > 20:
        print(f"  … 另有 {len(target) - 20} 项")
    if not args.apply:
        _print_result(type("R", (), {"summary": lambda s: "预演完成", "failed": [], "error_text": lambda s: "", "done": 0})(), True)
        return 0
    batch = journal.JournalBatch(kind="copy" if args.copy else "move", label=f"{root} → {dest}")
    func = ops.copy_items if args.copy else ops.move_items
    result = func(target, dest, ConflictPolicy(args.policy), journal=batch, progress=_cli_progress)
    if batch.entries:
        batch.save()
    _print_result(result, False)
    return 0 if not result.failed else 1


def cmd_archive(args) -> int:
    root = _require_dir(args.dir)
    dest = os.path.abspath(args.dest)
    if os.path.normcase(dest) == os.path.normcase(root):
        raise SystemExit("[错误] 归档目标不能与来源目录相同")
    filt = filter_from_args(args)
    filt.include_dirs = False
    records = scanner.scan(root, filt)
    plan = archive.build_plan(records, dest, args.by)
    info = archive.summarize_plan(plan)
    print(f"来源：{root}")
    print(f"目标：{dest}")
    print(f"粒度：{archive.GRANULARITIES[args.by]}    方式：{'复制' if args.copy else '移动'}")
    print(f"条件：{filt.describe()}")
    tree = archive.build_tree(plan, dest, args.by)
    folders_total, folders_new = archive.count_nodes(tree)
    print(
        f"命中 {info['files']} 个文件，合计 {paths.human_size(info['total_size'])}，"
        f"将归入 {folders_total} 个文件夹（新建 {folders_new} 个），年份 {info['year_span']}"
    )

    if args.tree:
        print()
        for line in archive.tree_lines(tree):
            print(line)
        if not args.apply:
            print()
            _print_result(
                type("R", (), {"summary": lambda s: "预演完成，未改动任何文件（确认无误后追加 --apply）", "failed": [], "error_text": lambda s: "", "done": 0})(),
                True,
            )
            return 0
    else:
        preview: list[str] = []
        for year, count in info["by_year"]:
            preview.append(f"  {year}\\  {count} 个")
        shown = 0
        for item in plan[: args.limit or 15]:
            if item.same_place:
                continue
            preview.append(f"  {item.record.mtime_text}  {item.record.name}  →  {archive.folder_text(item.record.mtime, args.by)}")
            shown += 1
        if len(plan) > shown:
            preview.append(f"  … 另有 {len(plan) - shown} 个文件")
        for line in preview:
            print(line)

        if not args.apply:
            _print_result(
                type("R", (), {"summary": lambda s: "预演完成，未改动任何文件（确认无误后追加 --apply）", "failed": [], "error_text": lambda s: "", "done": 0})(),
                True,
            )
            return 0

    batch = journal.JournalBatch(kind="copy" if args.copy else "move", label=f"时间归档 {root} → {dest}")
    result = archive.archive_items(
        records,
        dest,
        args.by,
        ConflictPolicy(args.policy),
        mode="copy" if args.copy else "move",
        cleanup_empty=args.cleanup_empty,
        source_root=root,
        journal=batch,
        progress=_cli_progress,
    )
    if batch.entries:
        batch.save()
    _print_result(result, False)
    return 0 if not result.failed else 1


def cmd_dupes(args) -> int:
    root = _require_dir(args.dir)
    groups = dupes.find_duplicates(root, paths.parse_size(args.min_size) or 1, filter_from_args(args))
    wasted = sum(g.wasted for g in groups)
    print(f"目录：{root}")
    print(f"发现 {len(groups)} 组重复，可释放 {paths.human_size(wasted)}")
    for i, group in enumerate(groups, 1):
        print(f"\n[{i}] {group.count} 个相同文件，每个 {group.size_text}")
        for idx, rec in enumerate(group.files):
            mark = "*保留*" if idx == 0 else "      "
            print(f"  {mark} {rec.mtime_text}  {rec.path}")
    if args.apply and groups:
        victims: list[str] = []
        for group in groups:
            keep = dupes.keep_index(group, args.keep)
            victims.extend(rec.path for i, rec in enumerate(group.files) if i != keep)
        batch = journal.JournalBatch(kind="delete", label=f"重复文件清理 {len(victims)} 项")
        result = ops.delete_items(victims, to_recycle=not args.permanent, journal=batch, progress=_cli_progress)
        if batch.entries:
            batch.save()
        _print_result(result, False)
    return 0


def cmd_empty(args) -> int:
    root = _require_dir(args.dir)
    dirs = scanner.find_empty_dirs(root)
    print(f"目录：{root}")
    print(f"找到 {len(dirs)} 个空文件夹")
    for d in dirs:
        print("  " + d)
    if args.apply and dirs:
        result = ops.delete_items(dirs, to_recycle=not args.permanent, journal=None, progress=_cli_progress)
        _print_result(result, False)
    return 0


def cmd_undo(args) -> int:
    if args.list or not (args.last or args.id):
        batches = journal.list_batches(30)
        if not batches:
            print("暂无操作记录")
            return 0
        rows = [
            [b.id, b.kind_label, str(len(b.entries)), "可撤销" if b.undoable else "不可撤销", b.time_text, b.label]
            for b in batches
        ]
        print_table(["批次", "类型", "条目", "撤销", "时间", "说明"], rows)
        return 0
    batch = journal.list_batches(1)[0] if args.last else journal.JournalBatch.load(args.id)
    print(f"撤销：{batch.kind_label}（{len(batch.entries)} 条，{batch.time_text}）")
    result = journal.undo(batch, progress=_cli_progress)
    _print_result(result, False)
    return 0


# ---------------------------------------------------------------- 入口


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="filekit",
        description="文件处理工具 命令行版 —— 批量重命名 / 筛选 / 移动 / 删除 / 去重",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例：\n"
            "  filekit scan D:\\照片 --ext jpg,png --min-size 5MB\n"
            "  filekit rename D:\\照片 --add-suffix \"(1)\"\n"
            "  filekit rename D:\\照片 --remove-suffix \"(1)\" --apply\n"
            "  filekit delete D:\\临时 --ext tmp --apply\n"
            "  filekit move D:\\下载 --ext mp4 --dest E:\\视频 --apply\n"
            "  filekit archive D:\\下载 --dest E:\\归档 --by year-month\n"
            "  filekit dupes D:\\照片 --min-size 1MB\n"
            "  filekit undo --list\n"
        ),
    )
    parser.add_argument("-v", "--version", action="version", version=f"FileKit {__version__}")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("scan", help="扫描并筛选文件")
    p.add_argument("dir")
    add_filter_args(p)
    p.add_argument("--sort", choices=["name", "size", "mtime"], default="name")
    p.add_argument("--limit", type=int, default=0, help="只显示前 N 条")
    p.add_argument("--csv", default="", help="导出为 CSV 文件")
    p.set_defaults(func=cmd_scan)

    p = sub.add_parser("rename", help="批量重命名")
    p.add_argument("dir")
    add_filter_args(p)
    g = p.add_argument_group("重命名规则（可组合，按顺序执行）")
    g.add_argument("--add-prefix", default="", help="文件名前加内容")
    g.add_argument("--add-suffix", default="", help="主名后加内容（扩展名前）")
    g.add_argument("--remove-prefix", default="", help="删除开头内容")
    g.add_argument("--remove-suffix", default="", help="删除结尾内容")
    g.add_argument("--replace", action="append", help="替换文本，写法 旧=新，可重复")
    g.add_argument("--regex", action="store_true", help="上面三项按正则表达式处理")
    g.add_argument("--ignore-case", action="store_true", help="替换时忽略大小写")
    g.add_argument("--number", action="store_true", help="追加自动编号")
    g.add_argument("--start", type=int, default=1, help="编号起始值")
    g.add_argument("--step", type=int, default=1, help="编号步长")
    g.add_argument("--digits", type=int, default=2, help="编号位数（补零）")
    g.add_argument("--number-pos", choices=["prefix", "suffix"], default="suffix")
    g.add_argument("--separator", default="_", help="编号/日期与主名之间的分隔符")
    g.add_argument("--case", choices=["lower", "upper", "title", "capitalize"], help="大小写转换")
    g.add_argument("--date", default="", help="插入日期，如 yyyyMMdd")
    g.add_argument("--date-pos", choices=["prefix", "suffix"], default="prefix")
    g.add_argument("--date-source", choices=["mtime", "now"], default="mtime")
    g.add_argument("--new-ext", default=None, help="修改扩展名，如 .txt；传空字符串表示删除扩展名")
    g.add_argument("--sanitize", action="store_true", help="清理非法字符")
    p.add_argument("--policy", choices=[p.value for p in ConflictPolicy], default="autonumber")
    p.add_argument("--apply", action="store_true", help="真正执行（默认仅预演）")
    p.add_argument("--limit", type=int, default=0, help="预览显示条数")
    p.set_defaults(func=cmd_rename)

    p = sub.add_parser("delete", help="按条件删除文件")
    p.add_argument("dir")
    add_filter_args(p)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--to-recycle", action="store_true", default=True, help="删除到回收站（默认）")
    g.add_argument("--permanent", action="store_true", help="永久删除，不进回收站")
    p.add_argument("--apply", action="store_true")
    p.set_defaults(func=cmd_delete)

    p = sub.add_parser("move", help="按条件移动/复制文件")
    p.add_argument("dir")
    p.add_argument("--dest", required=True, help="目标目录")
    add_filter_args(p)
    p.add_argument("--copy", action="store_true", help="改为复制而不是移动")
    p.add_argument("--policy", choices=[x.value for x in ConflictPolicy], default="autonumber")
    p.add_argument("--apply", action="store_true")
    p.set_defaults(func=cmd_move)

    p = sub.add_parser("archive", help="按修改时间归档到 年 / 月 子文件夹")
    p.add_argument("dir")
    p.add_argument("--dest", required=True, help="归档到哪个根目录，例如 E:\\归档")
    p.add_argument("--by", choices=list(archive.GRANULARITIES), default=archive.DEFAULT_GRANULARITY, help="归档粒度")
    add_filter_args(p)
    p.add_argument("--copy", action="store_true", help="改为复制而不是移动")
    p.add_argument("--policy", choices=[x.value for x in ConflictPolicy], default="autonumber")
    p.add_argument("--cleanup-empty", action="store_true", help="归档后清理已变空的源文件夹")
    p.add_argument("--tree", action="store_true", help="用目录树展示归档结构，而不是逐个文件")
    p.add_argument("--limit", type=int, default=0, help="预览显示条数")
    p.add_argument("--apply", action="store_true")
    p.set_defaults(func=cmd_archive)

    p = sub.add_parser("dupes", help="查找重复文件")
    p.add_argument("dir")
    add_filter_args(p)
    p.add_argument("--keep", choices=["oldest", "newest", "shortest", "first"], default="oldest")
    p.add_argument("--permanent", action="store_true", help="永久删除而非回收站")
    p.add_argument("--apply", action="store_true", help="执行清理（每组保留一个）")
    p.set_defaults(func=cmd_dupes)

    p = sub.add_parser("empty", help="清理空文件夹")
    p.add_argument("dir")
    p.add_argument("--permanent", action="store_true")
    p.add_argument("--apply", action="store_true")
    p.set_defaults(func=cmd_empty)

    p = sub.add_parser("undo", help="查看记录 / 撤销操作")
    p.add_argument("id", nargs="?", default="", help="批次 ID")
    p.add_argument("--list", action="store_true", help="列出最近的操作记录")
    p.add_argument("--last", action="store_true", help="撤销最近一次操作")
    p.set_defaults(func=cmd_undo)
    return parser


def main(argv: list[str] | None = None) -> int:
    try:  # 让中文在 Windows 控制台正常显示
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        parser.print_help()
        return 1
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
