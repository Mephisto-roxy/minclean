"""大文件查找与删除。"""
from __future__ import annotations

import os

from . import core, winapi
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


def delete_files(paths, recycle: bool = True) -> dict:
    paths = [os.path.abspath(p) for p in (paths or []) if isinstance(p, str)]
    existing = []
    freed = 0
    for p in paths:
        try:
            if os.path.isfile(p):
                existing.append(p)
                freed += os.path.getsize(p)
        except OSError:
            pass
    if not existing:
        return {"ok": 0, "fail": 0, "freed": 0}

    if recycle:
        res = winapi.send_to_recycle_bin(existing)
        ok = res["ok"]
        fail = res["fail"]
        # 进回收站的文件并没有立刻释放空间，这里返回的大小仅作参考
        return {"ok": ok, "fail": fail, "freed": 0, "moved": ok, "size": freed}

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
    return {"ok": ok, "fail": fail, "freed": freed_ok}
