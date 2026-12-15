"""核心引擎单元测试（不依赖 GUI，直接 python tests/test_core.py 运行）。"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# CI 上（英文 Windows）stdout 可能是 cp1252，打不出 ✓ 和中文，这里统一切到 UTF-8
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # pragma: no cover
    pass

from filekit.core import archive, dupes, journal, ops, paths, rename, scan as scanner  # noqa: E402
from filekit.core.models import ConflictPolicy, FileRecord, ScanFilter  # noqa: E402

TMP_ROOT = tempfile.mkdtemp(prefix="filekit_test_")
journal.set_journal_dir(os.path.join(TMP_ROOT, "_journal"))


def make_tree() -> str:
    root = os.path.join(TMP_ROOT, "tree")
    if os.path.isdir(root):
        shutil.rmtree(root)
    os.makedirs(os.path.join(root, "sub", "deep"))
    files = {
        "a.txt": 10,
        "b.jpg": 2048,
        "c.mp4": 50000,
        "photo(1).jpg": 100,
        "IMG_001.JPG": 300,
        "sub/d.txt": 5000,
        "sub/e.jpg": 1,
        "sub/deep/f.log": 20000,
        "sub/deep/photo(2).jpg": 120,
    }
    for rel, size in files.items():
        full = os.path.join(root, rel)
        with open(full, "wb") as fp:
            fp.write(b"x" * size)
    return root


def test_paths() -> None:
    assert paths.parse_size("10MB") == 10 * 1024 * 1024
    assert paths.parse_size("1.5g") == int(1.5 * 1024 ** 3)
    assert paths.parse_size("500") == 500
    # 界面上常把比较符一起敲进去，不能被当成非法输入而静默忽略
    assert paths.parse_size("≥5GB") == 5 * 1024 ** 3
    assert paths.parse_size("≤ 1G") == 1024 ** 3
    assert paths.parse_size(">=2MB") == 2 * 1024 * 1024
    assert paths.parse_size("=100KB") == 100 * 1024
    assert paths.parse_size("＞3吉") == 3 * 1024 ** 3
    assert paths.parse_size("") is None
    assert paths.parse_size("abc") is None
    assert paths.parse_size("≥") is None
    assert paths.human_size(2048) == "2.00 KB"
    assert paths.human_size(0) == "0 B"
    assert paths.sanitize_name('a?b*c.txt') == "a_b_c.txt"
    assert paths.sanitize_name("CON.txt") == "_CON.txt"
    assert paths.sanitize_name("  x.  ") == "x"
    assert paths.ext_of("A.JPG") == "jpg"
    assert paths.split_ext(".gitignore") == (".gitignore", "")
    assert paths.split_ext("photo.name.jpg") == ("photo.name", ".jpg")
    assert paths.to_strftime("yyyyMMdd_HHmmss") == "%Y%m%d_%H%M%S"
    assert paths.parse_ext_text("jpg, .PNG，mp4 无") == {"jpg", "png", "mp4", ""}
    assert paths.natural_key("img10") > paths.natural_key("img2")
    assert paths.unique_path(os.path.join(TMP_ROOT, "不存在的文件.bin")).endswith("不存在的文件.bin")
    print("✓ 路径与格式工具")


def test_scan() -> None:
    root = make_tree()
    all_files = scanner.scan(root, ScanFilter())
    assert len(all_files) == 9, len(all_files)

    only_jpg = scanner.scan(root, ScanFilter(extensions={"jpg"}))
    assert len(only_jpg) == 5, [r.name for r in only_jpg]

    big = scanner.scan(root, ScanFilter(min_size=5000))
    assert {r.name for r in big} == {"c.mp4", "d.txt", "f.log"}, [r.name for r in big]

    small = scanner.scan(root, ScanFilter(max_size=200))
    assert {r.name for r in small} == {"a.txt", "photo(1).jpg", "e.jpg", "photo(2).jpg"}, [r.name for r in small]

    no_recurse = scanner.scan(root, ScanFilter(recursive=False))
    assert len(no_recurse) == 5, len(no_recurse)

    named = scanner.scan(root, ScanFilter(name_contains="photo"))
    assert len(named) == 2

    summary = scanner.summarize(all_files)
    assert summary["count"] == 9 and summary["total_size"] == 77579, summary

    empty_root = os.path.join(TMP_ROOT, "emptytree")
    os.makedirs(os.path.join(empty_root, "x", "y"), exist_ok=True)
    empties = scanner.find_empty_dirs(empty_root)
    assert len(empties) == 2, empties
    assert empties[0].endswith("y")  # 深层在前
    print("✓ 扫描与筛选")


def test_rules() -> None:
    ctx = rename.RenameContext(index=3, total=10, mtime=time.time())
    add = rename.AddSuffix("(1)")
    assert add.apply("photo", ".jpg", ctx) == ("photo(1)", ".jpg")
    remove = rename.RemoveSuffix("(1)")
    assert remove.apply("photo(1)", ".jpg", ctx) == ("photo", ".jpg")
    remove_re = rename.RemoveSuffix(r"\(\d+\)", regex=True)
    assert remove_re.apply("photo(12)", ".jpg", ctx) == ("photo", ".jpg")
    prefix = rename.AddPrefix("2024_")
    assert prefix.apply("a", ".txt", ctx) == ("2024_a", ".txt")
    num = rename.Numbering(start=5, step=2, digits=3, position="suffix", separator="-")
    assert num.apply("a", ".txt", ctx) == ("a-009", ".txt")
    num_pre = rename.Numbering(start=1, step=1, digits=2, position="prefix")
    assert num_pre.apply("a", ".txt", ctx) == ("03_a", ".txt")  # index=3
    rep = rename.Replace("-", "_")
    assert rep.apply("a-b-c", ".txt", ctx) == ("a_b_c", ".txt")
    rep_re = rename.Replace(r"\s+", "", regex=True)
    assert rep_re.apply("a b  c", ".txt", ctx) == ("abc", ".txt")
    rep_ic = rename.Replace("abc", "X", ignore_case=True)
    assert rep_ic.apply("ABcabc", ".txt", ctx) == ("XX", ".txt")
    ext = rename.ExtRule(".mp4")
    assert ext.apply("a", ".jpg", ctx) == ("a", ".mp4")
    ext_add = rename.ExtRule("txt")
    assert ext_add.apply("a", "", ctx) == ("a", ".txt")
    case = rename.CaseRule("upper")
    assert case.apply("abc", ".txt", ctx) == ("ABC", ".txt")
    assert rename.SanitizeRule().apply("a?b", ".txt", ctx) == ("a_b", ".txt")

    rules = [rename.AddPrefix("P_"), rename.Numbering(start=1, digits=2)]
    assert rename.apply_rules("x.jpg", rules, ctx) == "P_x_03.jpg"

    # 序列化往返
    items = [r.to_dict() for r in rules]
    rebuilt = rename.rules_from_dicts(items)
    assert [r.kind for r in rebuilt] == ["add_prefix", "numbering"]
    assert rebuilt[0].text == "P_"
    print("✓ 重命名规则")


def test_plan_and_apply() -> None:
    root = make_tree()
    records = scanner.scan(root, ScanFilter(extensions={"jpg"}))
    actions = rename.build_plan(records, [rename.AddSuffix("(1)")])
    ok = [a for a in actions if a.status == "ok"]
    assert len(ok) == 5, [(a.old_name, a.status, a.note) for a in actions]
    # 已有 photo(1).jpg，加后缀后变成 photo(1)(1).jpg，不应冲突
    assert all(a.new_name.lower().endswith("(1).jpg") for a in ok)

    batch = journal.JournalBatch(kind="rename", label="test")
    result = rename.apply_plan(actions, journal=batch)
    assert result.done == 5 and not result.failed, result.failed
    names = sorted(os.listdir(root))
    assert "a.txt" in names
    assert "photo(1)(1).jpg" in names, names
    assert len(batch.entries) == 5

    # 撤销
    batch.save()
    loaded = journal.JournalBatch.load(batch.id)
    undo_result = journal.undo(loaded)
    assert undo_result.done == 5, undo_result.failed
    names = sorted(os.listdir(root))
    assert "photo(1).jpg" in names and "photo(1)(1).jpg" not in names, names
    print("✓ 重命名方案 + 执行 + 撤销")


def test_two_phase_swap() -> None:
    folder = os.path.join(TMP_ROOT, "swap")
    os.makedirs(folder, exist_ok=True)
    a = os.path.join(folder, "a.txt")
    b = os.path.join(folder, "b.txt")
    with open(a, "w", encoding="utf-8") as fp:
        fp.write("AAA")
    with open(b, "w", encoding="utf-8") as fp:
        fp.write("BBB")
    actions = [
        rename.RenameAction(a, b),
        rename.RenameAction(b, a),
    ]
    result = rename.apply_plan(actions)
    assert result.done == 2, result.failed
    with open(a, encoding="utf-8") as fp:
        assert fp.read() == "BBB"
    with open(b, encoding="utf-8") as fp:
        assert fp.read() == "AAA"
    print("✓ 两阶段互换改名")


def test_move_copy_delete() -> None:
    root = make_tree()
    dest = os.path.join(TMP_ROOT, "dest")
    jpgs = [r.path for r in scanner.scan(root, ScanFilter(extensions={"jpg"}))]
    batch = journal.JournalBatch(kind="move", label="test move")
    result = ops.move_items(jpgs, dest, ConflictPolicy.AUTONUMBER, journal=batch)
    assert result.done == 5, result.failed
    moved = os.listdir(dest)
    assert len(moved) == 5, moved

    # 撤销移动
    undo = journal.undo(batch)
    assert undo.done == 5, undo.failed
    assert len(os.listdir(dest)) == 0

    # 复制 + 冲突自动改名
    src_file = os.path.join(root, "a.txt")
    r1 = ops.copy_items([src_file], dest, ConflictPolicy.AUTONUMBER)
    r2 = ops.copy_items([src_file], dest, ConflictPolicy.AUTONUMBER)
    assert r1.done == 1 and r2.done == 1
    assert sorted(os.listdir(dest)) == ["a (2).txt", "a.txt"], os.listdir(dest)

    # 跳过策略
    r3 = ops.copy_items([src_file], dest, ConflictPolicy.SKIP)
    assert r3.done == 0 and len(r3.skipped) == 1

    # 覆盖策略
    with open(src_file, "w", encoding="utf-8") as fp:
        fp.write("new")
    r4 = ops.move_items([src_file], dest, ConflictPolicy.OVERWRITE)
    assert r4.done == 1
    with open(os.path.join(dest, "a.txt"), encoding="utf-8") as fp:
        assert fp.read() == "new"

    # 删除
    r5 = ops.delete_items([os.path.join(dest, "a (2).txt")], to_recycle=False)
    assert r5.done == 1 and not os.path.exists(os.path.join(dest, "a (2).txt"))

    # 目录移动进入自身子目录应被拒绝
    sub = os.path.join(root, "sub")
    r6 = ops.move_items([sub], os.path.join(sub, "deep"))
    assert r6.failed, "应当拒绝把文件夹移动到自身子目录"
    print("✓ 移动 / 复制 / 删除 / 冲突策略")


def test_dupes() -> None:
    root = os.path.join(TMP_ROOT, "dupes")
    if os.path.isdir(root):
        shutil.rmtree(root)
    os.makedirs(os.path.join(root, "x"))
    payload = b"same-content" * 1000
    for rel in ("1.bin", "2.bin", "x/3.bin"):
        with open(os.path.join(root, rel), "wb") as fp:
            fp.write(payload)
    with open(os.path.join(root, "other.bin"), "wb") as fp:
        fp.write(b"different" * 1000)
    groups = dupes.find_duplicates(root, min_size=10)
    assert len(groups) == 1, groups
    assert groups[0].count == 3
    assert groups[0].wasted == groups[0].size * 2
    assert dupes.keep_index(groups[0], "oldest") in (0, 1, 2)
    print("✓ 重复文件检测")


def test_guards() -> None:
    assert ops._is_protected("C:\\") is True
    assert ops._is_protected("C:\\Windows") is False
    result = ops.delete_items(["C:\\"])
    assert result.failed, "不允许删除磁盘根目录"
    result = ops.move_items([os.path.join(TMP_ROOT, "不存在.txt")], TMP_ROOT)
    assert result.failed
    print("✓ 危险操作防护")


def test_archive() -> None:
    root = os.path.join(TMP_ROOT, "archive_src")
    if os.path.isdir(root):
        shutil.rmtree(root)
    os.makedirs(os.path.join(root, "sub"), exist_ok=True)
    files = {"2021.txt": 10, "2023.txt": 20, "sub/2024.txt": 30}
    for rel, size in files.items():
        full = os.path.join(root, rel)
        with open(full, "wb") as fp:
            fp.write(b"x" * size)
    # 造出跨年份的修改时间：2021-03-05 / 2023-11-20 / 2024-01-09
    stamps = {
        "2021.txt": time.mktime((2021, 3, 5, 10, 0, 0, 0, 0, -1)),
        "2023.txt": time.mktime((2023, 11, 20, 10, 0, 0, 0, 0, -1)),
        "sub/2024.txt": time.mktime((2024, 1, 9, 10, 0, 0, 0, 0, -1)),
    }
    for rel, ts in stamps.items():
        os.utime(os.path.join(root, rel), (ts, ts))

    assert archive.folder_parts(stamps["2023.txt"], "year") == ["2023"]
    assert archive.folder_parts(stamps["2023.txt"], "year-month") == ["2023", "11"]
    assert archive.folder_parts(stamps["2023.txt"], "year-month-day") == ["2023", "11", "20"]
    assert archive.folder_text(stamps["2023.txt"], "year-month") == "2023\\11"

    records = scanner.scan(root, ScanFilter(recursive=True))
    dest = os.path.join(TMP_ROOT, "archive_dst")
    plan = archive.build_plan(records, dest, "year-month")
    assert len(plan) == 3, plan
    info = archive.summarize_plan(plan)
    assert info["files"] == 3
    assert info["folders"] == 3
    assert info["year_span"] == "2021 ~ 2024"

    batch = journal.JournalBatch(kind="move", label="归档测试")
    result = archive.archive_items(records, dest, "year-month", journal=batch)
    assert result.done == 3, result.summary()
    assert os.path.isfile(os.path.join(dest, "2021", "03", "2021.txt"))
    assert os.path.isfile(os.path.join(dest, "2023", "11", "2023.txt"))
    assert os.path.isfile(os.path.join(dest, "2024", "01", "2024.txt"))
    assert not os.path.exists(os.path.join(root, "2021.txt"))
    assert len(batch.entries) == 3

    # 撤销后应回到原位
    undo = journal.undo(batch)
    assert undo.done == 3, undo.summary()
    assert os.path.isfile(os.path.join(root, "2021.txt"))
    assert os.path.isfile(os.path.join(root, "sub", "2024.txt"))

    # 再归档一次：移动 + 清理已变空的源文件夹
    batch2 = journal.JournalBatch(kind="move", label="归档+清理")
    result = archive.archive_items(
        records, dest, "year-month", cleanup_empty=True, source_root=root, journal=batch2
    )
    assert result.done == 3, result.summary()
    assert "空文件夹" in result.summary(), result.summary()
    assert not os.path.isdir(os.path.join(root, "sub")), "空掉的子目录应被清理"
    assert os.path.isdir(root), "根目录不能删"

    # 撤销后复原，再用复制模式验证原件保留
    undo = journal.undo(batch2)
    assert undo.done == 3, undo.summary()
    result = archive.archive_items(records, dest, "year-month", mode="copy")
    assert result.done == 3, result.summary()
    assert os.path.isfile(os.path.join(root, "2021.txt")), "复制模式应保留原件"

    same_record = FileRecord(os.path.join(dest, "2021", "03", "2021.txt"), 10, stamps["2021.txt"])
    same = archive.build_plan([same_record], dest, "year-month")
    assert same[0].same_place is True
    result = archive.archive_items([same_record], dest, "year-month")
    assert result.done == 0 and result.skipped

    # 目录树预演：结构、计数、是否新建、树形文本
    tree = archive.build_tree(plan, dest, "year")
    assert [c.name for c in tree.children] == ["2021", "2023", "2024"], [c.name for c in tree.children]
    assert tree.files == 3
    assert tree.exists is True, "目标根目录已被前面的用例创建过"
    assert all(child.files == 1 for child in tree.children)
    total, new = archive.count_nodes(tree)
    assert (total, new) == (3, 0), (total, new)

    fresh = archive.build_tree(plan, os.path.join(TMP_ROOT, "brand_new_dir"), "year-month")
    assert fresh.exists is False
    total2, new2 = archive.count_nodes(fresh)
    assert total2 == 6 and new2 == 6, (total2, new2)

    text = "\n".join(archive.tree_lines(fresh))
    assert "2021" in text and "2024" in text
    assert "├─" in text or "└─" in text
    print("✓ 按修改时间归档（年/月/日、复制、撤销、清理空目录、目录树预演）")


def test_data_dir_migration() -> None:
    src = os.path.join(TMP_ROOT, "data_src")
    dst = os.path.join(TMP_ROOT, "data_dst")
    for d in (src, dst):
        shutil.rmtree(d, ignore_errors=True)
    os.makedirs(os.path.join(src, "journal"), exist_ok=True)
    journal.set_journal_dir(os.path.join(src, "journal"))
    assert journal.data_dir() == os.path.abspath(src)

    batch = journal.JournalBatch(kind="rename", label="迁移测试")
    batch.add(os.path.join(TMP_ROOT, "x.txt"), os.path.join(TMP_ROOT, "x(1).txt"))
    saved = batch.save()
    assert os.path.isfile(saved)

    # 目标目录预先放一个同名文件，应被跳过而不是覆盖
    os.makedirs(os.path.join(dst, "journal"), exist_ok=True)
    clash = os.path.join(dst, "journal", os.path.basename(saved))
    with open(clash, "w", encoding="utf-8") as fp:
        fp.write('{"kind": "delete"}')

    report = journal.migrate_data(dst)
    assert report.ok and report.moved == 0 and report.skipped == 1, report
    with open(clash, encoding="utf-8") as fp:
        assert "delete" in fp.read(), "同名文件必须保留原内容"

    # 清掉同名文件再来一次，这次应该真的搬过去（上次被跳过的那条也一起搬）
    os.remove(clash)
    os.makedirs(os.path.join(src, "journal"), exist_ok=True)
    batch2 = journal.JournalBatch(kind="move", label="迁移测试2")
    batch2.add(os.path.join(TMP_ROOT, "y.txt"), os.path.join(dst, "y.txt"))
    saved2 = batch2.save()
    report = journal.migrate_data(dst)
    assert report.ok and report.moved == 2, report
    moved_names = set(os.listdir(os.path.join(dst, "journal")))
    assert {os.path.basename(saved), os.path.basename(saved2)} <= moved_names
    assert not os.path.isfile(saved2)
    journal.set_journal_dir(os.path.join(dst, "journal"))
    assert journal.data_dir() == os.path.abspath(dst)
    ids = {b.id for b in journal.list_batches()}
    assert ids == {batch.id, batch2.id}, ids
    assert not os.path.isdir(os.path.join(src, "journal")), "空掉的旧记录目录应被清理"

    # 同一个目录不算迁移
    report = journal.migrate_data(dst)
    assert report.ok and report.moved == 0 and report.skipped == 0

    # 互相嵌套要拒绝
    try:
        journal.migrate_data(os.path.join(dst, "journal", "inner"))
    except ValueError:
        pass
    else:
        raise AssertionError("嵌套目录应被拒绝")

    journal.set_journal_dir(os.path.join(TMP_ROOT, "_journal"))
    print("✓ 数据目录可修改并迁移记录")


def main() -> int:
    tests = [
        test_paths,
        test_scan,
        test_rules,
        test_plan_and_apply,
        test_two_phase_swap,
        test_move_copy_delete,
        test_dupes,
        test_archive,
        test_data_dir_migration,
        test_guards,
    ]
    failed = 0
    for test in tests:
        try:
            test()
        except Exception:
            failed += 1
            print(f"✗ {test.__name__}")
            traceback.print_exc()
    print()
    print(f"通过 {len(tests) - failed}/{len(tests)}")
    shutil.rmtree(TMP_ROOT, ignore_errors=True)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
