# 文件处理工具 FileKit

> 面向 Windows 的本地文件批量管理工具：扫描筛选、批量重命名、**按修改时间归档**、重复文件清理、空文件夹整理，**操作可撤销、路径无长度限制**。

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![PySide6](https://img.shields.io/badge/GUI-PySide6%20Qt6-41CD52?logo=qt&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%20%2F%2011-0078D4?logo=windows&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-green)

## 设计目标

- **不做黑盒**：任何批量操作先出预览清单，确认后才落盘；所有结果都能在界面里看到。
- **可回滚**：重命名、移动、复制都有操作日志，一键撤销；删除默认进回收站。
- **大目录可用**：扫描走子线程 + 进度条 + 可中断，列名可排序，10 万级文件不卡界面。
- **能自动化**：核心引擎与界面完全解耦，同一套逻辑带命令行前端，方便任务计划、批处理。

## 功能清单

| 分类 | 功能 | 说明 |
| --- | --- | --- |
| 重命名 | 加 / 删前缀后缀 | 支持 `(1)`、`_备份`、`[高清]` 这类任意文本，作用在扩展名之前 |
| 重命名 | 文本 / 正则替换 | 可用 `\d+`、`\(\d+\)` 等正则批量清洗文件名，支持忽略大小写 |
| 重命名 | 自动编号 | 起始值、步长、位数、放开头还是结尾、分隔符全部可调 |
| 重命名 | 插入日期 | 取文件修改时间或当前时间，格式 `yyyyMMdd_HHmmss` 可自定义 |
| 重命名 | 大小写 / 改扩展名 / 清理非法字符 | 批量改 `jpg → jpeg`、去掉 `?*:` 等 Windows 非法字符 |
| 重命名 | 规则自由组合 | 多条规则从上到下依次执行，实时预览「原名 → 新名 → 状态」 |
| 查找 | 按大小查找 | 比较符 `≥ / ≤ / ＝` 与单位 `B~TB` 都是下拉框，下限～上限可组合；输入非法会提示而不是静默忽略 |
| 查找 | 结果排序 | 点列头按名称 / 类型 / 大小 / 修改时间 / 位置排序，列头显示 `↑ ↓`，状态栏同步显示当前排序依据 |
| 查找 | 按格式查找 | `jpg,png,mp4` 或通配符 `IMG_*.jpg`，也可排除某类格式 |
| 查找 | 按名称 / 路径查找 | 关键字包含匹配，可只看某个子目录 |
| 查找 | 隐藏文件、子目录开关 | 默认跳过 `.git`、`node_modules`、`$RECYCLE.BIN` 等目录 |
| 清理 | 批量删除 | 按格式/大小/名称筛完后删除，回收站或永久删除二选一 |
| 清理 | 跨目录移动 / 复制 | 勾选扫描结果，移动到另一个文件夹，同名文件「自动改名 / 覆盖 / 跳过」三档策略 |
| 清理 | 重复文件清理 | 大小分组 → 64KB 头部摘要 → 全文件 BLAKE2b，三级比对避免误判 |
| 清理 | 空文件夹清理 | 自底向上判定，只删「完全没有文件」的目录，不会误删有内容的父目录 |
| 归档 | 按修改时间归档 | 批量搬进 `2024`、`2024\07`、`2024\07\15` 三种粒度，移动或复制可选，可顺带清理空出来的源目录 |
| 归档 | 目录树预演 | 执行前先看整棵目标目录树（每个目录多少个文件、多大、将新建还是已存在），确认分布无误再落盘 |
| 通用 | 操作撤销 | 重命名 / 移动 / 复制可撤销，记录存于 `%APPDATA%\FileKit\journal` |
| 通用 | 数据目录可改 | 设置页「更改…」换到任意盘，已有记录自动迁移，指针存 `%APPDATA%\FileKit\config.json` |
| 通用 | 导出清单 | 扫描结果导出 CSV（UTF-8 BOM，Excel 直接打开） |
| 通用 | 长路径支持 | 内部统一使用 `\\?\` 扩展路径，超过 260 字符的路径也能处理 |
| 通用 | 拖拽 / 双击定位 | 文件夹可拖进窗口；每行「位置」列自带「打开位置」小按钮，双击行也能定位 |
| 通用 | 命令行 | `scan / rename / archive / delete / move / dupes / empty / undo` 八个子命令 |

## 界面预览

**扫描与筛选**：条件在顶部，结果表格支持勾选、排序、右键定位。

![扫描与筛选](docs/screenshots/01-scan.png)

**批量重命名**：规则可叠加，预览区直接显示每条文件的改名结果与冲突状态。

![批量重命名](docs/screenshots/02-rename.png)

**时间归档**：按修改时间分桶，右侧「归档到」列直接告诉你每个文件会进哪个年份目录。

![时间归档](docs/screenshots/03-archive.png)

**目录树预演**：执行前先看整棵树——每个目录多少个文件、多大、哪些是新建的，摊子铺得对不对一眼就知道。

![目录树预演](docs/screenshots/07-archive-tree.png)

**重复文件**：按组展开，默认每组保留一个，其余一键勾选为待清理。

![重复文件](docs/screenshots/04-duplicates.png)

更多截图见 `docs/screenshots/`。

## 快速开始

### 方式一：直接用打包好的 exe

仓库不提供 Release 附件。三种拿法任选：自己跑 `scripts\build.ps1` 打包、从 GitHub Actions 的 `FileKit-windows-x64` 构建产物里下载、或用下面第二种源码方式直接运行。

双击 `FileKit.exe` 运行，免安装、不写注册表（配置存在 `%APPDATA%\FileKit`）。

### 方式二：源码运行

```powershell
git clone https://github.com/Julian-Pu/fileKit.git
cd fileKit

python -m venv .venv
.\.venv\Scripts\Activate.ps1

pip install -r requirements.txt
python run.py            # 图形界面
```

要求 Python 3.11 及以上（开发环境为 3.13 + PySide6 6.12）。

## 使用指南

### 1. 扫描与筛选

1. 顶部选择或拖入目录；
2. 填写条件：`格式` 写 `jpg,png`；`大小` 用两组下拉框组合——左边默认 `≥`、右边默认 `≤`，中间填数字、右边选单位（`B / KB / MB / GB / TB`），留空表示该侧不限；
3. 点「开始扫描」，点列头按名称 / 类型 / 大小 / 修改时间 / 位置排序，当前排序列的列头会带上 `↑` 或 `↓`，再点一次切换正序反序；
4. 勾选目标后执行：移动到…、复制到…、删除到回收站、永久删除、导出 CSV；每行「位置」列右侧的「打开位置」按钮可直接在资源管理器里定位该文件。

> 未勾选任何行时，操作作用于表格里选中的行，省去逐个打勾。

### 2. 批量重命名

典型需求都能用「规则组合」表达：

| 需求 | 规则配置 |
| --- | --- |
| 所有文件加 `(1)` 后缀 | 添加后缀 → `(1)` |
| 去掉文件名里的 `(1)` | 删除后缀 → `(1)` |
| 统一加日期前缀 | 插入日期 → `yyyyMMdd` → 开头 → 来源「文件修改时间」 |
| 按顺序重命名成 `_001`、`_002` | 自动编号 → 起始 1、位数 3、结尾 |
| `IMG_2024 (1).JPG` → `img_2024.jpg` | 删除后缀 `(1)` → 正则替换 `\s+` → `_` → 小写 → 扩展名 `.jpg` |
| 批量把 `.jpeg` 改 `.jpg` | 修改扩展名 → `.jpg` |

改完先点「预览」，确认预览表的 `状态` 列没有「名称冲突」再执行。执行后可到「操作记录」页撤销。

### 3. 时间归档

把一堆散落文件按「修改时间」整理成 `2023\11`、`2024\03` 这样的目录树，手机相册、相机存储卡、下载目录最常用。

1. 「来源」选目录，点「扫描并预览」；
2. 「归档到」选一个根目录（不能与来源相同），页面会自动算出每个文件的归属；
3. 选粒度：按年份 / 按年-月 / 按年-月-日；
4. 选方式：移动（原件搬走）或复制（原件保留）；同名文件默认自动改名；
5. 表格右上角可以切到「目录树」，看整棵树的行数、体积和「将新建 / 已存在」标记；
6. 想顺手把腾空的源目录删掉，勾上「归档后清理空文件夹」；
7. 勾选要处理的文件 → 「开始归档」。执行后可在「操作记录」页一键撤销。

### 4. 重复文件

选择目录 → 设置最小大小（默认 1MB，避免空文件刷屏）→ 开始查找。结果按「可释放空间」排序，点「勾选多余副本」按保留策略自动打勾，然后移入回收站或移到别的盘。

### 5. 空文件夹清理

找出完全没有文件的目录（包括只装着空目录的父目录），列表按深度从深到浅排列，勾选后删除。

### 6. 操作记录与设置

- 查看最近 60 次操作，选中批次「撤销选中操作」（选中行会高亮并带蓝色左侧标记，避免看错行）；
- 设置默认删除方式（回收站 / 永久删除）与默认同名策略；
- **数据目录可改**：「更改…」选个新目录，已有的操作记录会一起迁移过去，之后的新记录也写在新目录；目标目录已有同名记录文件时跳过不覆盖。指针存 `%APPDATA%\FileKit\config.json`，所以记录搬到 D 盘也不丢；
- 「打开数据目录」可直接查看 `journal` 里的操作记录 JSON。

## 命令行

```powershell
python run.py --help                          # 或安装后直接 filekit --help

# 找出 5MB 以上的 jpg
python run.py scan D:\照片 --ext jpg --min-size 5MB

# 命令行里带不带比较符都一样（≥ / ≤ 会被忽略，方向由 --min-size / --max-size 决定）
python run.py scan D:\视频 --ext mp4 --min-size "≥5GB" --max-size "≤20GB"

# 预览：给所有文件加 (1) 后缀（默认不落盘）
python run.py rename D:\照片 --add-suffix "(1)"

# 真正执行
python run.py rename D:\照片 --add-suffix "(1)" --apply

# 去掉 (1) 后缀，并统一转小写
python run.py rename D:\下载 --remove-suffix "(1)" --case lower --apply

# 删除所有 tmp 文件（进回收站）
python run.py delete D:\临时 --ext tmp --apply

# 把 mp4 移到另一个盘
python run.py move D:\下载 --ext mp4 --dest E:\视频 --apply

# 按修改时间归档到 E:\归档\2024\07
python run.py archive D:\下载 --dest E:\归档 --by year-month

# 先用目录树看清归档后的结构，再决定是否执行
python run.py archive D:\下载 --dest E:\归档 --by year-month --tree

# 归档并清理腾空的源目录（真正执行）
python run.py archive D:\相机 --dest E:\归档 --by year --cleanup-empty --apply

# 找重复文件（只报告）
python run.py dupes D:\照片 --min-size 1MB

# 清理空文件夹
python run.py empty D:\素材

# 查看 / 撤销操作记录
python run.py undo --list
python run.py undo --last
```

| 子命令 | 作用 |
| --- | --- |
| `scan` | 按条件扫描并输出清单，可 `--csv` 导出 |
| `rename` | 批量重命名，规则参数化，默认预演 |
| `delete` | 按条件删除（默认回收站） |
| `move` | 按条件移动或复制（`--copy`） |
| `dupes` | 重复文件检测，可选自动清理 |
| `archive` | 按修改时间归档到 年 / 月 / 日 子目录，`--tree` 看目录树预演 |
| `empty` | 空文件夹清理 |
| `undo` | 列出 / 执行撤销 |

所有写操作默认都是**预演**，必须显式 `--apply` 才执行，适合先看清单再决定。

## 技术架构

```
filekit/
├── __init__.py          版本与应用元信息
├── __main__.py          统一入口（有参数走 CLI，无参数开界面）
├── cli.py               argparse 命令行前端
├── core/                纯标准库，零 GUI 依赖，可单独测试 / 复用
│   ├── models.py        FileRecord、ScanFilter、OpResult、冲突策略
│   ├── paths.py         长路径、大小解析、名称清洗、自然排序
│   ├── scan.py          目录遍历、条件筛选、空目录判定、统计
│   ├── rename.py        规则引擎 + 方案生成 + 两阶段执行
│   ├── ops.py           移动 / 复制 / 删除 / 冲突处理 / 危险路径防护
│   ├── archive.py       按修改时间归档（年 / 月 / 日 分桶）
│   ├── journal.py       操作日志与撤销
│   └── dupes.py         三级哈希去重
└── ui/                  PySide6 界面
    ├── app.py           应用启动（高分屏、主题、图标）
    ├── main_window.py   侧边导航 + 页面栈 + 底部任务进度
    ├── theme.py         QSS 主题
    ├── icon.py          纯代码绘制图标
    ├── widgets.py       目录选择器、表格模型、TaskRunner、筛选面板
    └── pages/           扫描 / 重命名 / 时间归档 / 重复文件 / 空目录 / 操作记录
```

**分层原则**：`core` 只依赖标准库，被 GUI、CLI 和单元测试三方复用；界面只负责收集参数与展示结果，不写文件操作逻辑。

**线程模型**：所有扫描、哈希、批量操作都在 `TaskWorker(QThread)` 中执行，通过信号回传进度；取消用 `threading.Event` 语义（`is_set()`），UI 主线程始终不被阻塞。

**重命名为什么要两阶段**：`a→b`、`b→a` 这类互换改名如果顺序执行会互相覆盖。方案生成时若发现目标名与某个源文件名冲突，先把这些文件改成临时名，再统一落到目标名，失败时回滚。

**撤销怎么做的**：每次批量操作写一个 JSON 批次（`id / kind / created / entries[]`），撤销时逆序回放并做存在性校验（原位置被占用就跳过并报告），不会盲目覆盖。

## 安全设计

1. **预演优先**：CLI 默认 dry-run；GUI 所有破坏性按钮都有二次确认，重命名必须先生成预览。
2. **删除可控**：默认走系统回收站（`send2trash`），永久删除单独一个按钮。
3. **危险路径防护**：拒绝操作磁盘根目录（`C:\`），拒绝把文件夹移动到它自己的子目录。
4. **不误删父目录**：空目录判定要求「自身无文件 + 所有子目录也为空」，读不到权限的目录一律视为非空。
5. **长路径**：所有文件系统调用统一经 `long_path()` 转换，避免 260 字符报错。
6. **可追溯**：操作记录保留最近 300 个批次，带时间戳与条目明细。

## 开发与测试

```powershell
# 核心引擎单元测试（10 组：路径/扫描/规则/方案/两阶段/移动删除/去重/归档/数据目录迁移/防护）
python tests\test_core.py

# 界面冒烟测试：真实启动窗口，跑扫描、预览、归档、查重、空目录，并验证界面重命名 / 归档 + 撤销
python scripts\ui_smoke_test.py

# 重新生成 README 用的界面截图
python scripts\screenshot.py
```

## 打包

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build.ps1
# 额外产出命令行版 filekit.exe
powershell -ExecutionPolicy Bypass -File scripts\build.ps1 -Cli
```

产物在 `dist\FileKit.exe`（PyInstaller 单文件）。详细步骤、体积优化与常见报错见 [docs/部署与发版指南.md](docs/部署与发版指南.md)。

## 上传到 GitHub / Gitee

```powershell
git init -b main
git add .
git commit -m "feat: FileKit 1.3.0 文件批量管理工具"

# GitHub
git remote add github https://github.com/Julian-Pu/fileKit.git
git push -u github main

# Gitee（两个远端可以共存）
git remote add gitee https://gitee.com/zihengpu/file-kit.git
git push -u gitee main

# 打标签（只作为版本标记，不自动发 Release、不上传 exe）
git tag v1.3.0
git push github v1.3.0
git push gitee v1.3.0
```

> 国内网络直连 `github.com:443` 常被阻断。可行做法是走 SSH 的 443 端口（`ssh.github.com:443`）+ 仓库部署密钥，具体配置见 [docs/部署与发版指南.md](docs/部署与发版指南.md) 第 8 节。

## 路线图

- [ ] 常用规则组合保存为预设，一键复用
- [ ] 扫描结果内置按修改时间区间筛选
- [ ] 文件内容搜索（文本类文件）
- [ ] 批量重命名的冲突解决对话框（逐条询问）
- [ ] 便携模式（配置随 exe 走，不写 `%APPDATA%`）
- [ ] 深色主题

## 协议

[MIT](LICENSE)
