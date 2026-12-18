"""通用工具：数据目录、历史记录、JSON 读写。"""
from __future__ import annotations

import json
import os
import sys
import threading
import time

def _resource_dir() -> str:
    """资源根目录：源码运行时是项目根；PyInstaller 打包后是解包临时目录。"""
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.executable)))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


APP_DIR = _resource_dir()
WEB_DIR = os.path.join(APP_DIR, "web")
RULES_FILE = os.environ.get("LEMON_RULES_FILE") or os.path.join(APP_DIR, "rules", "win_rules.json")


def _data_dir() -> str:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        d = os.path.join(base, "MinClean")
        old = os.path.join(base, "LemonCleanerWin")
        # 改名前的数据目录：新目录不存在时把旧目录整体搬过来，历史记录不丢
        if not os.path.isdir(d) and os.path.isdir(old):
            try:
                os.replace(old, d)
            except OSError:
                try:
                    import shutil

                    shutil.move(old, d)
                except Exception:
                    pass
        if not os.path.isdir(d) and os.path.isdir(old):
            d = old  # 迁移失败就继续用旧目录
    else:
        d = os.path.join(os.path.expanduser("~"), ".minclean")
    os.makedirs(d, exist_ok=True)
    return d


DATA_DIR = _data_dir()
HISTORY_FILE = os.path.join(DATA_DIR, "history.json")
STARTUP_BACKUP_FILE = os.path.join(DATA_DIR, "startup_backups.json")
STARTUP_BACKUP_DIR = os.path.join(DATA_DIR, "startup_backup")

_lock = threading.Lock()


def read_json(path: str, default):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return default


def write_json(path: str, data) -> None:
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except Exception:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass


# --------------------------------------------------------------------------
# 清理历史
# --------------------------------------------------------------------------
def add_history(kind: str, freed: int, deleted: int, detail: str = "") -> None:
    with _lock:
        items = read_json(HISTORY_FILE, [])
        if not isinstance(items, list):
            items = []
        items.insert(
            0,
            {
                "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                "kind": kind,
                "freed": int(freed),
                "deleted": int(deleted),
                "detail": detail,
            },
        )
        items = items[:60]
        write_json(HISTORY_FILE, items)


def get_history(limit: int = 30) -> list:
    items = read_json(HISTORY_FILE, [])
    if not isinstance(items, list):
        return []
    return items[:limit]


def format_size(n: float) -> str:
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024 or unit == "TB":
            if unit == "B":
                return f"{int(n)} B"
            return f"{n:.2f} {unit}" if n < 100 else f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n:.1f} TB"
