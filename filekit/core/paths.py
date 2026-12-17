"""路径、大小、时间等基础工具函数（纯标准库）。"""

from __future__ import annotations

import os
import re
from datetime import datetime

# ---------------------------------------------------------------- 长路径支持

def long_path(path: str) -> str:
    """转换为 Windows 扩展长度路径（``\\\\?\\`` 前缀），突破 260 字符限制。

    非 Windows 平台原样返回。所有真实文件操作都应经过本函数。
    """
    if not path:
        return path
    if os.name != "nt":
        return path
    p = path
    if p.startswith("\\\\?\\"):
        return p
    p = os.path.abspath(p)
    if p.startswith("\\\\"):
        return "\\\\?\\UNC\\" + p[2:]
    return "\\\\?\\" + p


def display_path(path: str) -> str:
    """去掉扩展长度前缀，得到给用户看的普通路径。"""
    if path.startswith("\\\\?\\UNC\\"):
        return "\\\\" + path[8:]
    if path.startswith("\\\\?\\"):
        return path[4:]
    return path


def shorten_path(path: str, limit: int = 64) -> str:
    """长路径折成「盘符\\…\\末两级」，避免撑破界面；完整路径放 tooltip。"""
    if not path or len(path) <= limit:
        return path
    drive, rest = os.path.splitdrive(path)
    parts = [p for p in rest.split(os.sep) if p]
    if len(parts) < 3:
        return path
    return drive + os.sep + "…" + os.sep + os.sep.join(parts[-2:])


def is_symlink_or_reparse(st: os.stat_result | None) -> bool:
    """判断是否为符号链接 / 目录联接（递归时需要跳过，避免环路）。"""
    if st is None:
        return False
    if getattr(st, "st_reparse_tag", 0):
        return True
    return bool(getattr(st, "st_file_attributes", 0) & 0x400)  # FILE_ATTRIBUTE_REPARSE_POINT


# ---------------------------------------------------------------- 大小

_UNITS = ["B", "KB", "MB", "GB", "TB", "PB"]


def human_size(size: float | None) -> str:
    """把字节数格式化为易读字符串，例如 ``1.24 MB``。"""
    if size is None:
        return "-"
    value = float(size)
    idx = 0
    while value >= 1024 and idx < len(_UNITS) - 1:
        value /= 1024.0
        idx += 1
    if idx == 0:
        return f"{int(value)} B"
    return f"{value:.2f} {_UNITS[idx]}"


_SIZE_RE = re.compile(r"^([\d.]+)\s*([kmgtp]?)(?:i?b)?$", re.IGNORECASE)
_MULTIPLIER = {"": 1, "k": 1024, "m": 1024 ** 2, "g": 1024 ** 3, "t": 1024 ** 4, "p": 1024 ** 5}
# 用户习惯连比较符一起敲（"≥5GB"、"<=1G"、"=100MB"），解析时先把符号剥掉
_SIZE_PREFIX_RE = re.compile(r"^(?:>=|<=|=>|=<|≥|≤|>|<|＞|＜|＝|=)\s*")


def parse_size(text: str | None) -> int | None:
    """解析 ``10MB`` / ``1.5g`` / ``≥5GB`` / ``500`` 这类大小文本，返回字节数。

    比较符（``≥ ≤ > < =`` 及其 ASCII 写法）会被忽略——大小上下限由调用方决定。
    空字符串或非法输入返回 ``None``（表示不限制）。
    """
    if text is None:
        return None
    t = str(text).strip().replace(" ", "").replace("字节", "")
    if not t:
        return None
    for cn, en in (("千字节", "k"), ("兆字节", "m"), ("吉字节", "g"), ("兆", "m"), ("吉", "g")):
        t = t.replace(cn, en)
    t = _SIZE_PREFIX_RE.sub("", t)
    if not t:
        return None
    m = _SIZE_RE.match(t)
    if not m:
        return None
    try:
        return int(float(m.group(1)) * _MULTIPLIER[m.group(2).lower()])
    except (ValueError, KeyError):
        return None


# ---------------------------------------------------------------- 时间

def format_time(ts: float | None, fmt: str = "%Y-%m-%d %H:%M") -> str:
    if not ts:
        return "-"
    try:
        return datetime.fromtimestamp(ts).strftime(fmt)
    except (OSError, OverflowError, ValueError):
        return "-"


def to_strftime(fmt: str) -> str:
    """把 ``yyyyMMdd_HHmmss`` 这类友好格式转换为 strftime 格式。"""
    if not fmt:
        return "%Y%m%d"
    if "%" in fmt:  # 已经是 strftime 格式
        return fmt
    pairs = [
        ("yyyy", "%Y"), ("YYYY", "%Y"), ("yy", "%y"),
        ("MM", "%m"), ("dd", "%d"), ("DD", "%d"),
        ("HH", "%H"), ("hh", "%H"), ("mm", "%M"), ("ss", "%S"),
    ]
    out = fmt
    for token, repl in pairs:
        out = out.replace(token, repl)
    return out


# ---------------------------------------------------------------- 名称

_INVALID_CHARS = set('<>:"/\\|?*')
_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}


def is_hidden(name: str, st: os.stat_result | None = None) -> bool:
    """Windows 隐藏属性或点开头视为隐藏。"""
    if name.startswith("."):
        return True
    attr = getattr(st, "st_file_attributes", 0) if st is not None else 0
    return bool(attr & 0x2)  # FILE_ATTRIBUTE_HIDDEN


def sanitize_name(name: str) -> str:
    """清理 Windows 非法字符、结尾空格/点，并规避保留设备名。"""
    cleaned = "".join("_" if ch in _INVALID_CHARS or ord(ch) < 32 else ch for ch in name)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip().rstrip(". ")
    if not cleaned:
        cleaned = "_"
    stem = cleaned.split(".")[0].upper()
    if stem in _RESERVED:
        cleaned = "_" + cleaned
    return cleaned


def unique_path(path: str) -> str:
    """若路径已存在，则追加 `` (2)``、`` (3)`` … 直到不冲突。"""
    if not os.path.exists(long_path(path)):
        return path
    folder, name = os.path.split(path)
    stem, ext = os.path.splitext(name)
    i = 2
    while True:
        candidate = os.path.join(folder, f"{stem} ({i}){ext}")
        if not os.path.exists(long_path(candidate)):
            return candidate
        i += 1


def natural_key(text: str) -> list:
    """自然排序键：``img2 < img10``。"""
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", text)]


def ext_of(name: str) -> str:
    """返回小写扩展名（不带点），无扩展名返回空串。"""
    i = name.rfind(".")
    if i <= 0:
        return ""
    return name[i + 1:].lower()


def split_ext(name: str) -> tuple[str, str]:
    """拆成 ``(主名, 扩展名带点)``，``.gitignore`` 这类以点开头的视为无扩展名。"""
    stem, ext = os.path.splitext(name)
    if not stem:
        return name, ""
    return stem, ext


def parse_ext_text(text: str) -> set[str]:
    """把 ``jpg, png .mp4`` 解析成 ``{'jpg','png','mp4'}``。

    支持 ``*`` 或留空表示全部；``无`` / ``none`` 表示没有扩展名的文件。
    """
    result: set[str] = set()
    if not text:
        return result
    for token in re.split(r"[,;，；\s]+", text.strip()):
        token = token.strip().lstrip("*").lstrip(".").lower()
        if not token:
            continue
        if token in ("无", "none", "noext"):
            result.add("")
        else:
            result.add(token)
    return result


def ensure_dir(path: str) -> None:
    os.makedirs(long_path(path), exist_ok=True)
