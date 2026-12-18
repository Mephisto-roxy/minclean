"""规则引擎：移植自 Tencent/lemon-cleaner 的 garbage XML 规则思路。

原版结构：category -> item -> action -> path(value/level/filename/filters)，
全局 filters 用 atom 表达式组合，例如 "(7+68+69+72)"：
  + 表示「与」，| 表示「或」，括号分组，filter 的 action 为 exclude 时取反。
level 语义（与原版一致）：
  0  -> 路径本身就是一个清理单元
  1  -> 路径下的直接子项各为一个清理单元（保留目录本身）
 -1  -> 递归查找路径下文件名匹配 filename 正则的项作为清理单元
"""
from __future__ import annotations

import glob
import json
import os
import re
import shutil
import stat
import time

from . import winapi

REPARSE_POINT = 0x400

# --------------------------------------------------------------------------
# atom 表达式解析：or := and ('|' and)* ; and := primary ('+' primary)*
# --------------------------------------------------------------------------
_TOKEN_RE = re.compile(r"\d+|[()+|]")


class _AtomParser:
    def __init__(self, expr: str | None):
        self.tokens = _TOKEN_RE.findall(expr or "")
        self.pos = 0

    def _peek(self):
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def _next(self):
        tok = self._peek()
        self.pos += 1
        return tok

    def parse(self):
        if not self.tokens:
            return None
        return self._parse_or()

    def _parse_or(self):
        node = self._parse_and()
        while self._peek() == "|":
            self._next()
            node = ("or", node, self._parse_and())
        return node

    def _parse_and(self):
        node = self._parse_primary()
        while self._peek() == "+":
            self._next()
            node = ("and", node, self._parse_primary())
        return node

    def _parse_primary(self):
        tok = self._next()
        if tok == "(":
            node = self._parse_or()
            if self._peek() == ")":
                self._next()
            return node
        if tok is None:
            return ("f", "-1")
        return ("f", tok)


def parse_atom(expr: str | None):
    return _AtomParser(expr).parse()


def _is_reparse(st) -> bool:
    return bool(getattr(st, "st_file_attributes", 0) & REPARSE_POINT)


def _dir_size(path: str) -> int:
    total = 0
    stack = [path]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    try:
                        st = e.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if _is_reparse(st):
                        continue
                    if e.is_dir(follow_symlinks=False):
                        stack.append(e.path)
                    else:
                        total += st.st_size
        except OSError:
            continue
    return total


def entry_info(path: str, name: str | None = None) -> dict | None:
    try:
        st = os.lstat(path)
    except OSError:
        return None
    if _is_reparse(st):
        return None
    is_dir = stat.S_ISDIR(st.st_mode)
    if name is None:
        name = os.path.basename(path.rstrip("\\/")) or path
    size = _dir_size(path) if is_dir else st.st_size
    return {
        "name": name,
        "path": path,
        "size": size,
        "mtime": st.st_mtime,
        "is_dir": is_dir,
    }


# --------------------------------------------------------------------------
# 过滤器
# --------------------------------------------------------------------------
def _filter_condition(flt: dict, entry: dict, now: float) -> bool:
    col = flt.get("column", "")
    rel = flt.get("relation", "")
    val = flt.get("value", "")
    if col == "filename":
        actual = entry["name"]
    elif col == "filepath":
        actual = entry["path"]
    elif col == "filesize":
        actual = entry["size"]
    elif col == "age":
        actual = max(0.0, (now - entry["mtime"]) / 86400.0)
    else:
        return False

    if col in ("filesize", "age"):
        try:
            num = float(val)
        except ValueError:
            return False
        actual_num = float(actual)
        if rel == "greater":
            return actual_num > num
        if rel == "less":
            return actual_num < num
        if rel == "greater or equal":
            return actual_num >= num
        if rel == "less or equal":
            return actual_num <= num
        if rel == "is":
            return actual_num == num
        return False

    a = str(actual).lower()
    v = str(val).lower()
    if rel == "is":
        return a == v
    if rel == "is not":
        return a != v
    if rel == "begin with":
        return a.startswith(v)
    if rel == "end with":
        return a.endswith(v)
    if rel == "contain":
        return v in a
    if rel == "match":
        try:
            return re.search(val, str(actual), re.IGNORECASE) is not None
        except re.error:
            return False
    return False


def eval_filter(flt: dict | None, entry: dict, now: float) -> bool:
    if not flt:
        return True
    cond = _filter_condition(flt, entry, now)
    if flt.get("action", "include") == "exclude":
        return not cond
    return cond


def eval_atom(node, filters: dict, entry: dict, now: float) -> bool:
    if node is None:
        return True
    kind = node[0]
    if kind == "f":
        return eval_filter(filters.get(node[1]), entry, now)
    if kind == "and":
        return eval_atom(node[1], filters, entry, now) and eval_atom(node[2], filters, entry, now)
    if kind == "or":
        return eval_atom(node[1], filters, entry, now) or eval_atom(node[2], filters, entry, now)
    return True


# --------------------------------------------------------------------------
# 路径展开与清理单元枚举
# --------------------------------------------------------------------------
def expand_path(pattern: str) -> list[str]:
    expanded = os.path.expandvars(pattern)
    if "%" in expanded:  # 还有没解析出来的环境变量
        return []
    expanded = os.path.normpath(expanded)
    if any(ch in expanded for ch in "*?"):
        try:
            return [p for p in glob.glob(expanded) if os.path.exists(p)]
        except OSError:
            return []
    return [expanded] if os.path.exists(expanded) else []


def _iter_level1(root: str):
    try:
        with os.scandir(root) as it:
            children = [e.path for e in it]
    except OSError:
        return
    for p in children:
        info = entry_info(p)
        if info:
            yield info


def _iter_walk_match(root: str, pattern: str | None):
    try:
        rx = re.compile(pattern, re.IGNORECASE) if pattern else None
    except re.error:
        rx = None
    stack = [root]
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
            if _is_reparse(st):
                continue
            if e.is_dir(follow_symlinks=False):
                stack.append(e.path)
            if rx is None or rx.search(e.name):
                info = entry_info(e.path, e.name)
                if info:
                    yield info


def iter_units(path_def: dict, filters: dict, now: float):
    """按 level 语义产出清理单元（已通过过滤器）。"""
    level = int(path_def.get("level", 1))
    atom = parse_atom(path_def.get("filters"))
    fname = path_def.get("filename")
    fname_rx = None
    if fname:
        try:
            fname_rx = re.compile(fname, re.IGNORECASE)
        except re.error:
            fname_rx = None

    for root in expand_path(path_def.get("value", "")):
        if level == 0:
            info = entry_info(root)
            if not info:
                continue
            if fname_rx and not fname_rx.search(info["name"]):
                continue
            if eval_atom(atom, filters, info, now):
                yield info
        elif level == 1:
            for info in _iter_level1(root):
                if fname_rx and not fname_rx.search(info["name"]):
                    continue
                if eval_atom(atom, filters, info, now):
                    yield info
        elif level == -1:
            for info in _iter_walk_match(root, fname):
                if eval_atom(atom, filters, info, now):
                    yield info


def collect_units(item: dict, filters: dict, now: float) -> list[dict]:
    seen = set()
    units = []
    for pdef in item.get("paths", []):
        for u in iter_units(pdef, filters, now):
            key = os.path.normcase(os.path.abspath(u["path"]))
            if key in seen:
                continue
            seen.add(key)
            units.append(u)
    return units


# --------------------------------------------------------------------------
# 安全删除
# --------------------------------------------------------------------------
_PROTECTED_NAMES = {
    "windows",
    "users",
    "program files",
    "program files (x86)",
    "programdata",
}


def is_safe_to_delete(path: str) -> bool:
    """拒绝删除盘符根目录、系统关键目录等明显危险的目标。"""
    try:
        p = os.path.normcase(os.path.abspath(path)).rstrip("\\/")
    except Exception:
        return False
    if len(p) <= 3:
        return False
    _, rest = os.path.splitdrive(p)
    parts = [x for x in rest.split(os.sep) if x]
    if not parts:
        return False

    is_dir = os.path.isdir(path)
    if is_dir:
        protected = set()
        for var in (
            "WINDIR",
            "USERPROFILE",
            "LOCALAPPDATA",
            "APPDATA",
            "PROGRAMDATA",
            "PROGRAMFILES",
            "PROGRAMFILES(X86)",
            "TEMP",
        ):
            v = os.environ.get(var)
            if v:
                protected.add(os.path.normcase(os.path.abspath(v)).rstrip("\\/"))
        if p in protected:
            return False
        # 一级目录（C:\Windows、C:\Users 之类）不能删
        if len(parts) <= 1:
            return False
        if len(parts) == 2 and parts[0] in _PROTECTED_NAMES:
            return False
    return True


def _rmtree_onerror(func, path, exc):
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except OSError:
        pass


def _log_delete_error(path: str, exc: BaseException) -> None:
    log_path = os.environ.get("LEMON_DEBUG_LOG")
    if not log_path:
        return
    try:
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%H:%M:%S')} DELETE FAIL {path} -> {type(exc).__name__}: {exc}\n")
    except OSError:
        pass


def delete_unit(path: str, is_dir: bool) -> bool:
    if not is_safe_to_delete(path):
        return False
    try:
        if is_dir:
            try:
                shutil.rmtree(path, onexc=_rmtree_onerror)  # Python 3.12+
            except TypeError:
                shutil.rmtree(path, onerror=_rmtree_onerror)
        else:
            try:
                os.chmod(path, stat.S_IWRITE)
            except OSError:
                pass
            os.remove(path)
        ok = not os.path.exists(path)
        if not ok:
            _log_delete_error(path, RuntimeError("still exists after delete"))
        return ok
    except OSError as exc:
        _log_delete_error(path, exc)
        return False


# --------------------------------------------------------------------------
# 规则集
# --------------------------------------------------------------------------
class RuleSet:
    def __init__(self, data: dict):
        self.data = data
        self.name = data.get("name", "rules")
        self.version = data.get("version", "")
        self.updated = data.get("updated", "")
        self.filters = {str(f["id"]): f for f in data.get("filters", [])}
        self.categories = data.get("categories", [])

    @classmethod
    def load(cls, path: str) -> "RuleSet":
        with open(path, "r", encoding="utf-8") as fh:
            return cls(json.load(fh))

    # -- 查询 ---------------------------------------------------------------
    def iter_items(self):
        for cat in self.categories:
            for item in cat.get("items", []):
                yield cat, item

    def find_item(self, item_id: str):
        for cat, item in self.iter_items():
            if str(item["id"]) == str(item_id):
                return cat, item
        return None, None

    def stats(self) -> dict:
        items = list(self.iter_items())
        return {
            "name": self.name,
            "version": self.version,
            "updated": self.updated,
            "categories": len(self.categories),
            "items": len(items),
            "filters": len(self.filters),
            "paths": sum(len(i.get("paths", [])) for _, i in items),
        }

    # -- 扫描 ---------------------------------------------------------------
    def _scan_item(self, item: dict, now: float) -> tuple[int, int]:
        if item.get("type") == "recyclebin":
            rb = winapi.query_recycle_bin()
            return rb["size"], rb["count"]
        units = collect_units(item, self.filters, now)
        return sum(u["size"] for u in units), len(units)

    def scan(self, progress=None) -> dict:
        """扫描所有规则项，返回分类/条目/大小/数量（不删除任何东西）。"""
        now = time.time()
        items = list(self.iter_items())
        total = len(items)
        out = {"version": self.version, "updated": self.updated, "categories": []}
        done = 0
        for cat in self.categories:
            c_out = {
                "id": str(cat["id"]),
                "title": cat.get("title", ""),
                "tips": cat.get("tips", ""),
                "icon": cat.get("icon", "system"),
                "items": [],
            }
            for item in cat.get("items", []):
                if progress:
                    progress(f"正在扫描：{item.get('title', '')}", done, total)
                size, count = self._scan_item(item, now)
                done += 1
                paths = item.get("paths", [])
                admin = bool(item.get("admin")) or any(p.get("admin") for p in paths)
                c_out["items"].append(
                    {
                        "id": str(item["id"]),
                        "title": item.get("title", ""),
                        "tips": item.get("tips", ""),
                        "recommend": bool(item.get("recommend", False)),
                        "admin": admin,
                        "type": item.get("type", "files"),
                        "size": int(size),
                        "count": int(count),
                    }
                )
            out["categories"].append(c_out)
        if progress:
            progress("扫描完成", total, total)
        return out

    # -- 清理 ---------------------------------------------------------------
    def clean(self, item_ids: list[str], progress=None) -> dict:
        """清理指定条目，返回释放字节数、删除数量、跳过数量。"""
        now = time.time()
        wanted = {str(i) for i in item_ids}
        targets = [(cat, item) for cat, item in self.iter_items() if str(item["id"]) in wanted]
        result = {"freed": 0, "deleted": 0, "skipped": 0, "items": []}
        total = len(targets)
        for idx, (_cat, item) in enumerate(targets):
            title = item.get("title", "")
            if progress:
                progress(f"正在清理：{title}", idx, total)
            freed = deleted = skipped = 0
            if item.get("type") == "recyclebin":
                freed = winapi.empty_recycle_bin()
                deleted = 1 if freed else 0
            else:
                for u in collect_units(item, self.filters, now):
                    if delete_unit(u["path"], u["is_dir"]):
                        freed += u["size"]
                        deleted += 1
                    else:
                        skipped += 1
            result["freed"] += freed
            result["deleted"] += deleted
            result["skipped"] += skipped
            result["items"].append(
                {
                    "id": str(item["id"]),
                    "title": title,
                    "freed": freed,
                    "deleted": deleted,
                    "skipped": skipped,
                }
            )
        if progress:
            progress("清理完成", total, total)
        return result
