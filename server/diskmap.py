"""磁盘空间分析：生成可下钻的目录大小树，供前端画矩形树图（treemap）。"""
from __future__ import annotations

import os
import stat

from .fsutil import SKIP_DIRS, dir_size, is_reparse


def scan(path: str, depth: int = 2, max_children: int = 24, progress=None, cancel=None) -> dict:
    path = os.path.abspath(os.path.expandvars(path))
    if not os.path.exists(path):
        return {"error": "路径不存在"}
    state = {"dirs": 0, "files": 0, "top_files": []}

    def add_top(p: str, name: str, size: int):
        if size <= 0:
            return
        tf = state["top_files"]
        tf.append({"path": p, "name": name, "size": size})
        if len(tf) > 120:
            tf.sort(key=lambda x: -x["size"])
            del tf[25:]

    def build(p: str, name: str, level: int):
        if cancel is not None and cancel.is_set():
            return None
        if os.path.isfile(p):
            try:
                st = os.stat(p)
            except OSError:
                return None
            add_top(p, name, st.st_size)
            return {"name": name, "path": p, "size": st.st_size, "is_dir": False, "children": []}

        state["dirs"] += 1
        if progress and state["dirs"] % 40 == 0:
            progress(f"正在统计：{p}", state["dirs"], None)
        try:
            with os.scandir(p) as it:
                entries = list(it)
        except OSError:
            entries = []

        children = []
        total = 0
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
                if level < depth:
                    node = build(e.path, e.name, level + 1)
                    if node is None:
                        continue
                    total += node["size"]
                    children.append(node)
                else:
                    sz = dir_size(e.path)
                    total += sz
                    children.append(
                        {"name": e.name, "path": e.path, "size": sz, "is_dir": True, "children": None}
                    )
            elif stat.S_ISREG(st.st_mode):
                state["files"] += 1
                total += st.st_size
                add_top(e.path, e.name, st.st_size)
                if level < depth:
                    children.append(
                        {"name": e.name, "path": e.path, "size": st.st_size, "is_dir": False, "children": []}
                    )

        children.sort(key=lambda c: -c["size"])
        children = children[:max_children]
        return {"name": name, "path": p, "size": total, "is_dir": True, "children": children}

    root = build(path, os.path.basename(path.rstrip("\\/")) or path, 0)
    if root is None:
        return {"error": "无法访问该路径"}
    top = sorted(state["top_files"], key=lambda x: -x["size"])[:15]
    return {
        "root": root,
        "top_files": top,
        "dirs": state["dirs"],
        "files": state["files"],
    }
