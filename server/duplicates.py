"""重复文件查找（先按大小分组，再比头部哈希，最后全量 SHA-256）。"""
from __future__ import annotations

import hashlib
import os
from collections import defaultdict

from .bigfiles import delete_files
from .fsutil import walk_files

HEAD_BYTES = 64 * 1024
CHUNK = 1024 * 1024


def _hash_head(path: str) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        h.update(fh.read(HEAD_BYTES))
    return h.hexdigest()


def _hash_full(path: str, cancel=None):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            if cancel is not None and cancel.is_set():
                return None
            buf = fh.read(CHUNK)
            if not buf:
                break
            h.update(buf)
    return h.hexdigest()


def scan(roots, min_size: int, max_groups: int = 200, progress=None, cancel=None) -> dict:
    by_size: dict[int, list] = defaultdict(list)
    scanned = 0
    for path, st in walk_files(roots, progress=progress, cancel=cancel):
        if cancel is not None and cancel.is_set():
            break
        scanned += 1
        if st.st_size >= min_size:
            by_size[st.st_size].append((path, st.st_mtime))

    candidates = {s: v for s, v in by_size.items() if len(v) > 1}
    total_cand = sum(len(v) for v in candidates.values())
    hashed = 0
    groups = []
    for size, files in sorted(candidates.items(), key=lambda kv: -kv[0]):
        if cancel is not None and cancel.is_set():
            break
        quick: dict[str, list] = defaultdict(list)
        for p, m in files:
            try:
                quick[_hash_head(p)].append((p, m))
            except OSError:
                pass
        for q, qs in quick.items():
            if len(qs) < 2:
                continue
            full: dict[str, list] = defaultdict(list)
            for p, m in qs:
                if cancel is not None and cancel.is_set():
                    break
                try:
                    fh = _hash_full(p, cancel)
                except OSError:
                    fh = None
                hashed += 1
                if progress and hashed % 20 == 0:
                    progress(f"正在比对内容… {hashed}/{total_cand}", hashed, total_cand)
                if fh:
                    full[fh].append((p, m))
            for fh, fs in full.items():
                if len(fs) > 1:
                    groups.append(
                        {
                            "id": f"{size}-{fh[:12]}",
                            "size": size,
                            "count": len(fs),
                            "wasted": size * (len(fs) - 1),
                            "hash": fh[:16],
                            "files": [
                                {"path": p, "name": os.path.basename(p), "mtime": m} for p, m in fs
                            ],
                        }
                    )

    groups.sort(key=lambda g: -g["wasted"])
    total_wasted = sum(g["wasted"] for g in groups)
    if progress:
        progress("比对完成", total_cand, total_cand)
    return {
        "groups": groups[:max_groups],
        "group_count": len(groups),
        "total_wasted": total_wasted,
        "scanned": scanned,
        "min_size": min_size,
    }


def delete(paths, recycle: bool = True) -> dict:
    return delete_files(paths, recycle=recycle)
