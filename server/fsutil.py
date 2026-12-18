"""文件遍历工具（跳过重解析点/系统目录，处理无权限）。"""
from __future__ import annotations

import os
import stat

REPARSE_POINT = 0x400

SKIP_DIRS = {
    "$recycle.bin",
    "system volume information",
    "recovery",
    "config.msi",
    "$windows.~bt",
    "$windows.~ws",
    "windowsapps",
    "$winreagent",
    "onedrivetemp",
}

SYSTEM_FILES = {
    "pagefile.sys",
    "hiberfil.sys",
    "swapfile.sys",
    "dumpstack.log",
    "dumpstack.log.tmp",
}


def is_reparse(st) -> bool:
    return bool(getattr(st, "st_file_attributes", 0) & REPARSE_POINT)


# --------------------------------------------------------------------------
# 删除保护 / 重复文件判定辅助
# --------------------------------------------------------------------------
# 绝对不允许通过「大文件 / 重复文件 / 长期未用」删除的目录（系统与程序安装目录）。
# 垃圾清理走规则引擎，不受这里限制（Windows 临时目录等仍可正常清理）。
_CRITICAL_TOP = {
    "windows",
    "program files",
    "program files (x86)",
    "programdata",
    "$recycle.bin",
    "system volume information",
    "recovery",
    "perflogs",
    "boot",
}

# 看起来像程序/系统文件（重复文件扫描时默认不勾选，用户可以手动选）
_PROGRAM_DIRS = {
    "windows",
    "program files",
    "program files (x86)",
    "programdata",
    "$recycle.bin",
    "system volume information",
    "recovery",
    "perflogs",
    "winsxs",
    "node_modules",
    ".git",
    "site-packages",
    "dist-packages",
    "venv",
    ".venv",
    "__pycache__",
    "windowsapps",
    "$windows.~bt",
    "$windows.~ws",
}

_PROGRAM_EXTS = {".dll", ".exe", ".sys", ".ocx", ".drv", ".cpl", ".scr"}


def is_critical_delete_path(path: str) -> bool:
    """系统/程序安装目录里的文件一律拒绝删除（大文件、重复文件、长期未用共用）。"""
    try:
        p = os.path.normcase(os.path.abspath(path))
    except Exception:
        return True
    _, rest = os.path.splitdrive(p)
    parts = [x for x in rest.split(os.sep) if x]
    if not parts:
        return True
    if parts[0] in _CRITICAL_TOP:
        return True
    return False


def is_system_or_program_file(path: str) -> bool:
    """判断是否程序/系统文件：重复文件扫描里默认不勾选，避免删掉程序依赖。"""
    try:
        p = os.path.abspath(path)
    except Exception:
        return True
    if os.path.splitext(p)[1].lower() in _PROGRAM_EXTS:
        return True
    _, rest = os.path.splitdrive(os.path.normcase(p))
    parts = [x for x in rest.split(os.sep) if x]
    if not parts:
        return True
    for i, seg in enumerate(parts[:-1]):
        if seg in _PROGRAM_DIRS:
            return True
        # %LOCALAPPDATA%\Programs 下安装的程序
        if seg == "programs" and i > 0 and parts[i - 1] == "local":
            return True
    return False


def file_identity(path: str):
    """返回 (卷, 文件索引)；硬链接/同一文件的多个路径会得到相同值。取不到时返回 None。"""
    try:
        st = os.stat(path)
    except OSError:
        return None
    ino = getattr(st, "st_ino", 0)
    if not ino:
        return None
    return (getattr(st, "st_dev", 0), ino)


def normalize_roots(roots) -> list[str]:
    out = []
    for r in roots or []:
        r = os.path.abspath(os.path.expandvars(str(r)))
        if os.path.exists(r) and r not in out:
            out.append(r)
    return out


def walk_files(roots, progress=None, cancel=None, progress_every: int = 400, extra_skip=None):
    """深度优先遍历，产出 (path, stat)。跳过系统目录和符号链接/junction。

    extra_skip: 额外跳过的目录名集合（小写）。
    """
    skip = SKIP_DIRS | {x.lower() for x in (extra_skip or ())}
    scanned = 0
    for root in normalize_roots(roots):
        if os.path.isfile(root):
            try:
                st = os.stat(root)
            except OSError:
                continue
            scanned += 1
            yield root, st
            continue
        stack = [root]
        while stack:
            if cancel is not None and cancel.is_set():
                return
            d = stack.pop()
            try:
                with os.scandir(d) as it:
                    entries = list(it)
            except OSError:
                continue
            for e in entries:
                try:
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    continue
                if is_reparse(st):
                    continue
                if stat.S_ISDIR(st.st_mode):
                    if e.name.lower() in skip:
                        continue
                    stack.append(e.path)
                elif stat.S_ISREG(st.st_mode):
                    scanned += 1
                    if e.name.lower() in SYSTEM_FILES:
                        continue
                    if progress and scanned % progress_every == 0:
                        progress(f"正在扫描 {d}", scanned, None)
                    yield e.path, st


def dir_size(path: str) -> int:
    total = 0
    stack = [path]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                entries = list(it)
        except OSError:
            continue
        for e in entries:
            try:
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            if is_reparse(st):
                continue
            if stat.S_ISDIR(st.st_mode):
                if e.name.lower() in SKIP_DIRS:
                    continue
                stack.append(e.path)
            elif stat.S_ISREG(st.st_mode):
                total += st.st_size
    return total
