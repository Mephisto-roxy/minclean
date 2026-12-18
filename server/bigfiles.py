"""大文件查找与删除。"""
from __future__ import annotations

import os
import stat

from . import core, fsutil, winapi
from .fsutil import walk_files


def scan(roots, min_size: int, limit: int = 300, progress=None, cancel=None) -> dict:
    items = []
    scanned = 0
    total = 0
    for path, st in walk_files(roots, progress=progress, cancel=cancel):
        if cancel is not None and cancel.is_set():
            break
        scanned += 1
        if st.st_size >= min_size:
            items.append(
                {
                    "path": path,
                    "name": os.path.basename(path),
                    "size": st.st_size,
                    "mtime": st.st_mtime,
                    "ext": os.path.splitext(path)[1].lower().lstrip("."),
                }
            )
            total += st.st_size
    items.sort(key=lambda x: -x["size"])
    return {
        "items": items[:limit],
        "found": len(items),
        "total_bytes": total,
        "scanned": scanned,
        "min_size": min_size,
    }


def delete_files(paths=None, recycle: bool = True, items=None) -> dict:
    """删除文件（大文件 / 重复文件 / 长期未用共用）。

    items 可带 {path, size, mtime}：删除前会校验文件大小和修改时间，扫描后被改动过的
    文件会跳过，避免按旧结果删错东西；只传 paths 时不做校验（兼容旧调用）。
    系统/程序安装目录里的文件会被护栏拦截，计入 blocked。
    """
    entries = []
    if items:
        for it in items:
            if isinstance(it, dict) and isinstance(it.get("path"), str):
                entries.append(it)
    elif paths:
        for p in paths:
            if isinstance(p, str):
                entries.append({"path": p})

    existing = []
    freed = 0
    blocked = 0
    changed = 0
    for it in entries:
        p = os.path.abspath(it["path"])
        try:
            st = os.stat(p)
        except OSError:
            continue
        if not stat.S_ISREG(st.st_mode):
            continue
        if fsutil.is_critical_delete_path(p):
            blocked += 1
            continue
        exp_size = it.get("size")
        if exp_size is not None:
            try:
                if int(exp_size) != st.st_size:
                    changed += 1
                    continue
            except (TypeError, ValueError):
                pass
        exp_mtime = it.get("mtime")
        if exp_mtime is not None:
            try:
                if abs(float(exp_mtime) - st.st_mtime) > 2:
                    changed += 1
                    continue
            except (TypeError, ValueError):
                pass
        existing.append(p)
        freed += st.st_size

    if not existing:
        return {"ok": 0, "fail": 0, "blocked": blocked, "changed": changed, "freed": 0}

    if recycle:
        res = winapi.send_to_recycle_bin(existing)
        ok = res["ok"]
        fail = res["fail"]
        # 进回收站的文件并没有立刻释放空间，这里返回的大小仅作参考
        return {
            "ok": ok,
            "fail": fail,
            "blocked": blocked,
            "changed": changed,
            "freed": 0,
            "moved": ok,
            "size": freed,
        }

    ok = fail = 0
    freed_ok = 0
    for p in existing:
        try:
            os.chmod(p, 0o777)
        except OSError:
            pass
        try:
            size = os.path.getsize(p)
            os.remove(p)
            ok += 1
            freed_ok += size
        except OSError:
            fail += 1
    return {
        "ok": ok,
        "fail": fail,
        "blocked": blocked,
        "changed": changed,
        "freed": freed_ok,
    }
