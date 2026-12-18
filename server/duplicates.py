"""重复文件查找（先按大小分组，再比头部哈希，最后全量 SHA-256）。

判定依据是文件内容哈希（头部 64KB SHA-1 预筛 + 全量 SHA-256），与文件名无关。
为避免误删，额外做了几件事：
- 同一物理文件（硬链接）只算一份，不当作重复；
- 程序/系统文件（dll/exe、Windows、Program Files、node_modules 等）标记 protected，
  默认不勾选；每组优先保留程序/系统文件，没有才保留第一份；
- 可节省空间按磁盘实际占用（NTFS 压缩/稀疏后的 alloc）估算，而不是逻辑大小。
"""
from __future__ import annotations

import hashlib
import os
from collections import defaultdict

from . import fsutil, winapi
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
                if len(fs) <= 1:
                    continue
                # 硬链接去重：同一个物理文件有多个路径时只算一份
                seen_ids = set()
                unique = []
                for p, m in fs:
                    ident = fsutil.file_identity(p)
                    if ident is not None:
                        if ident in seen_ids:
                            continue
                        seen_ids.add(ident)
                    unique.append((p, m))
                if len(unique) <= 1:
                    continue
                infos = []
                for p, m in unique:
                    alloc = winapi.file_alloc_size(p)
                    infos.append(
                        {
                            "path": p,
                            "name": os.path.basename(p),
                            "mtime": m,
                            "alloc": alloc,
                            "protected": fsutil.is_system_or_program_file(p),
                        }
                    )
                # 建议保留：优先保留程序/系统文件（不动它们），否则第一份
                keep_idx = next((i for i, it in enumerate(infos) if it["protected"]), 0)
                keep = infos[keep_idx]["path"]
                total_alloc = sum(it["alloc"] for it in infos)
                wasted = max(0, total_alloc - infos[keep_idx]["alloc"])
                groups.append(
                    {
                        "id": f"{size}-{fh[:12]}",
                        "size": size,
                        "count": len(infos),
                        "wasted": wasted,
                        "hash": fh[:16],
                        "keep": keep,
                        "protected_only": all(it["protected"] for it in infos),
                        "files": infos,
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


def delete(paths, recycle: bool = True, items=None) -> dict:
    return delete_files(paths, recycle=recycle, items=items)
