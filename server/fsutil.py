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
