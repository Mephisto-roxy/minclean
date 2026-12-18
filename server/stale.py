"""长期未使用的文件：扫描、作用推断与删除建议。

思路：
- 按「最后活动时间」= max(最后修改时间, 最后访问时间) 判断多久没用过；
  Windows 默认可能关闭访问时间记录，此时 atime 不会晚于 mtime，取 max 自然退回 mtime。
- 对每个命中的文件推断「文件作用」（分类 + 一句话说明）和删除建议：
    delete  推荐删除（安装包、镜像、下载的压缩包、日志/临时/备份文件、缓存等）
    caution 谨慎（来历不明、需自己确认的文件）
    keep    建议保留（文档、照片、视频、代码、游戏存档等个人数据）
"""
from __future__ import annotations

import os
import re
import time

from .fsutil import walk_files

# 整盘扫描时额外跳过的目录：系统目录 + 开发依赖目录
STALE_SKIP_DIRS = {
    "windows",
    "program files",
    "program files (x86)",
    "programdata",
    "winsxs",
    "msocache",
    "node_modules",
    ".git",
    ".svn",
    ".hg",
    ".venv",
    "venv",
    "site-packages",
    "__pycache__",
    ".gradle",
    ".next",
    ".nuxt",
    ".mypy_cache",
    ".pytest_cache",
    ".tox",
    ".cargo",
}

CACHE_DIRS = {
    "cache",
    "caches",
    "cachestorage",
    "code cache",
    "gpucache",
    "dawncache",
    "dawnwebgpucache",
    "shadercache",
    "cache_data",
    "temp",
    "tmp",
    "logs",
}

MEDIA_DIRS = {"videos", "pictures", "music", "视频", "图片", "音乐", "相册"}
DOC_DIRS = {"documents", "文档"}
DOWNLOAD_DIRS = {"downloads", "下载"}
DESKTOP_DIRS = {"desktop", "桌面"}
CHAT_DIRS = {"wechat files", "xwechat_files", "tencent files", "qq files", "nt_qq", "weixin"}

INSTALLER_NAME_RE = re.compile(r"(setup|installer|install[-_ ]|安装|_x64|x64[-_ ]?setup|redist)", re.I)

# 扩展名 -> (分类, 作用说明, 建议, 建议理由)
EXT_RULES: dict[str, tuple[str, str, str, str]] = {}

for _ext in ("msi", "msix", "msixbundle", "appx", "appxbundle", "msp"):
    EXT_RULES[_ext] = ("安装包", "软件安装包（MSI/MSIX），软件装好后一般不再需要", "delete", "安装包，装完后通常可以删除")

for _ext in ("iso", "img", "vhd", "vhdx", "vmdk", "wim", "esd", "dmg"):
    EXT_RULES[_ext] = ("光盘/磁盘镜像", "系统镜像或虚拟机磁盘文件，不装系统、不用虚拟机时基本用不到", "delete", "镜像文件体积大，确认不再需要即可删除")

for _ext in ("apk", "xapk", "apks", "ipa"):
    EXT_RULES[_ext] = ("手机安装包", "安卓/iOS 应用安装包，手机装完或不用模拟器时可删", "delete", "手机安装包，通常装完就不需要了")

for _ext in ("zip", "rar", "7z", "tar", "gz", "bz2", "xz", "tgz", "cab", "zst", "lz4", "001", "z01"):
    EXT_RULES[_ext] = ("压缩包", "压缩包，可能是下载的资料、素材或备份", "caution", "删前确认里面的内容已解压或不再需要")

for _ext in ("log", "tmp", "temp", "bak", "old", "dmp", "mdmp", "chk", "part", "crdownload", "download", "torrent", "torrentpart", "aria2"):
    EXT_RULES[_ext] = ("日志/临时/备份", "日志、临时文件、下载残留或旧备份，通常可以安全删除", "delete", "临时/日志类文件，删掉一般没有影响")

for _ext in ("mp4", "mkv", "avi", "mov", "wmv", "flv", "webm", "m4v", "rmvb", "rm", "ts", "3gp", "mpg", "mpeg"):
    EXT_RULES[_ext] = ("视频", "视频文件，属于个人媒体资料", "keep", "个人视频，建议自己确认后再删")

for _ext in ("mp3", "flac", "wav", "aac", "m4a", "ogg", "wma", "ape", "opus", "mid"):
    EXT_RULES[_ext] = ("音频", "音乐或录音文件，属于个人媒体资料", "keep", "个人音频，建议自己确认后再删")

for _ext in ("jpg", "jpeg", "png", "gif", "bmp", "webp", "heic", "heif", "tif", "tiff", "raw", "cr2", "nef", "arw", "dng", "svg", "ico"):
    EXT_RULES[_ext] = ("图片", "图片或照片，属于个人资料", "keep", "个人图片，建议自己确认后再删")

for _ext in ("psd", "psb", "ai", "sketch", "fig", "xd", "blend", "c4d", "aep", "prproj", "drp", "fcpxml", "3ds", "max"):
    EXT_RULES[_ext] = ("设计/工程源文件", "设计、剪辑或三维软件的工程源文件，删了可能无法再编辑", "caution", "源文件删了不好恢复，确认项目已结束再删")

for _ext in ("doc", "docx", "pdf", "xls", "xlsx", "ppt", "pptx", "txt", "md", "rtf", "odt", "ods", "odp", "csv", "wps", "et", "dps", "epub", "mobi", "azw3", "chm"):
    EXT_RULES[_ext] = ("文档", "文档、表格、演示或电子书，属于个人资料", "keep", "个人文档，建议先打开确认")

for _ext in ("py", "pyw", "js", "mjs", "cjs", "ts", "jsx", "tsx", "java", "c", "cc", "cpp", "h", "hpp", "cs", "go", "rs", "rb", "php", "swift", "kt", "html", "htm", "css", "scss", "less", "json", "xml", "yml", "yaml", "toml", "sql", "sh", "bat", "cmd", "ps1", "ipynb", "vue", "svelte", "lua", "dart", "r", "m", "asm"):
    EXT_RULES[_ext] = ("代码/配置", "代码或配置文件，可能是某个项目的源码", "keep", "源码删了可能找不回来，确认不是项目再删")

for _ext in ("db", "sqlite", "sqlite3", "mdb", "accdb", "ldb", "dat", "mdf", "ldf", "bak_db"):
    EXT_RULES[_ext] = ("数据库/数据文件", "数据库或软件数据文件，可能存着记录、聊天数据或存档", "caution", "删前确认里面没有要保留的数据")

for _ext in ("pak", "vpk", "bsa", "esm", "esp", "nbt", "schematic", "litematic", "mcworld", "mcpack", "mcaddon", "sav", "save"):
    EXT_RULES[_ext] = ("游戏文件", "游戏资源、模组或存档文件", "keep", "游戏存档/模组，删了进度就没了")

for _ext in ("ttf", "otf", "woff", "woff2", "ttc"):
    EXT_RULES[_ext] = ("字体", "字体文件", "caution", "字体文件，确认没在用这个字体再删")

for _ext in ("dll", "sys", "ocx", "drv", "so", "dylib", "lib", "a", "pdb"):
    EXT_RULES[_ext] = ("程序组件", "程序依赖的库或组件，删除可能导致软件无法运行", "keep", "程序组件，不建议直接删")

for _ext in ("exe", "com", "scr", "msc"):
    EXT_RULES[_ext] = ("可执行程序", "可执行程序，可能是绿色软件、工具或游戏", "caution", "确认不是正在用的程序再删")

for _ext in ("jar", "war", "class", "pyc", "pyd", "o", "obj"):
    EXT_RULES[_ext] = ("编译产物", "编译/打包产生的中间文件", "caution", "编译产物，确认不是发行包再删")


def classify(path: str, now: float | None = None) -> dict:
    """推断文件的作用和删除建议。返回 category / purpose / advice / reason。"""
    now = now or time.time()
    low = path.replace("/", "\\").lower()
    parts = [p for p in low.split("\\") if p]
    name = parts[-1] if parts else low
    dirs = parts[:-1]
    dir_set = set(dirs)
    ext = os.path.splitext(name)[1].lstrip(".")

    # 1) Office 临时锁文件
    if name.startswith("~$"):
        return {"category": "Office 临时文件", "purpose": "Office 打开文档时生成的临时锁文件", "advice": "delete", "reason": "临时文件，可直接删除"}

    # 2) 特殊目录：游戏 / 聊天记录
    if "steamapps" in dir_set:
        return {"category": "游戏文件", "purpose": "Steam 游戏本体或创意工坊文件", "advice": "keep", "reason": "删了要重新下载，建议保留"}
    if ".minecraft" in dir_set:
        return {"category": "游戏文件", "purpose": "Minecraft 游戏、模组或存档文件", "advice": "keep", "reason": "游戏文件，删了存档/模组就没了"}
    if dir_set & CHAT_DIRS:
        base = EXT_RULES.get(ext)
        if base and base[2] == "delete" and ext in ("log", "tmp", "bak", "old"):
            pass  # 聊天目录里的日志临时文件照常可删
        else:
            return {"category": "聊天软件文件", "purpose": "微信/QQ 保存的聊天文件、图片或已接收文件", "advice": "caution", "reason": "删了可能丢掉别人发给你的文件，确认后再删"}

    # 3) 缓存/临时目录里的文件
    if dir_set & CACHE_DIRS and not (dir_set & {"logs"} and ext in ("doc", "docx", "pdf", "xlsx")):
        return {"category": "缓存文件", "purpose": "软件缓存目录里的文件，删除后软件会自动重建", "advice": "delete", "reason": "缓存文件，删掉一般不影响使用"}

    # 4) 扩展名基础判断
    cat, purpose, advice, reason = EXT_RULES.get(
        ext, ("其他文件", "未能识别类型的文件，可能是某个软件的数据或自定义格式", "caution", "来历不明，删前先打开确认是什么")
    )

    in_downloads = bool(dir_set & DOWNLOAD_DIRS)
    in_desktop = bool(dir_set & DESKTOP_DIRS)
    in_media = bool(dir_set & MEDIA_DIRS)
    in_docs = bool(dir_set & DOC_DIRS)

    # 5) exe 细判：安装程序 vs 普通程序
    if ext in ("exe", "msi", "msix", "appx") and INSTALLER_NAME_RE.search(name):
        cat, purpose, advice, reason = ("安装程序", "软件安装程序，软件装好后一般不再需要", "delete", "安装程序，装完后通常可以删除")
    elif ext == "exe" and in_downloads:
        cat, purpose, advice, reason = ("安装程序", "下载文件夹里的可执行文件，多半是软件安装包或下载工具", "delete", "下载的安装程序，装好后一般不再需要")

    # 6) 位置覆盖
    if in_downloads:
        if advice != "delete":
            if cat in ("压缩包", "安装包", "安装程序", "光盘/磁盘镜像", "手机安装包", "日志/临时/备份"):
                advice, reason = "delete", "位于下载文件夹的压缩包/安装包，解压或装完后一般不再需要"
            else:
                advice, reason = "caution", "位于下载文件夹，删前确认是否还需要"
    elif in_desktop:
        if advice == "keep":
            advice, reason = "caution", "位于桌面，删前确认是否还需要"
    elif in_media and cat in ("图片", "视频", "音频"):
        advice, reason = "keep", "个人媒体文件，建议自己确认后再删"
    elif in_docs and cat in ("文档", "代码/配置", "设计/工程源文件"):
        advice, reason = "keep", "个人文档/资料，建议先打开确认"

    return {"category": cat, "purpose": purpose, "advice": advice, "reason": reason}


def scan(roots, days: int = 365, min_size: int = 10 * 1024 * 1024, limit: int = 400, progress=None, cancel=None) -> dict:
    """扫描长期未使用的文件。只读操作。"""
    now = time.time()
    days = max(1, int(days or 365))
    cutoff = now - days * 86400
    items: list[dict] = []
    scanned = 0
    matched = 0
    total = 0
    seen: set[str] = set()
    counts = {"delete": 0, "caution": 0, "keep": 0}

    def _progress(label, done=None, total_=None):
        if progress:
            progress(label, done, total_)

    for path, st in walk_files(roots, progress=_progress, cancel=cancel, extra_skip=STALE_SKIP_DIRS):
        if cancel is not None and cancel.is_set():
            break
        # 多个扫描位置可能重叠（例如同时选了用户文件夹和 C 盘），同一个文件只算一次
        if path in seen:
            continue
        seen.add(path)
        scanned += 1
        size = st.st_size
        if size < min_size:
            continue
        mtime = st.st_mtime
        atime = getattr(st, "st_atime", 0) or 0
        # 只认合理范围内的访问时间（避免个别文件系统给出未来时间）
        if atime > now + 3600 or atime < 0:
            atime = 0
        last_used = max(mtime, atime)
        if last_used >= cutoff:
            continue
        matched += 1
        total += size
        info = classify(path, now)
        counts[info["advice"]] = counts.get(info["advice"], 0) + 1
        items.append(
            {
                "path": path,
                "name": os.path.basename(path),
                "size": size,
                "mtime": mtime,
                "atime": atime,
                "last_used": last_used,
                "age_days": round((now - last_used) / 86400, 1),
                "ext": os.path.splitext(path)[1].lower().lstrip("."),
                **info,
            }
        )
        if progress and matched % 500 == 0:
            progress(f"已找到 {matched} 个旧文件…", scanned, None)

    items.sort(key=lambda x: (-x["size"], x["last_used"]))
    return {
        "items": items[:limit],
        "found": matched,
        "total_bytes": total,
        "scanned": scanned,
        "days": days,
        "min_size": min_size,
        "limit": limit,
        "roots": list(roots or []),
        "counts": counts,
    }


# --------------------------------------------------------------------------
# 常用文件夹（Known Folders）
# --------------------------------------------------------------------------
_KNOWN_FOLDER_GUIDS = {
    "Desktop": "B4BFCC3A-DB2C-424C-B029-7FE99A87C641",
    "Documents": "FDD39AD0-238F-46AF-ADB4-6C85480369C7",
    "Downloads": "374DE290-123F-4565-9164-39C4925E467B",
    "Pictures": "33E28130-4E1E-4676-835A-98395C3BC3BB",
    "Music": "4BD8D571-6D19-48D3-BE97-422220080E43",
    "Videos": "18989B1D-99B5-455B-841C-AB7C74E4DDFC",
}


def user_folders() -> list[dict]:
    """返回当前用户的常用文件夹（桌面/文档/下载/图片/音乐/视频），跳过不存在的。"""
    result: list[dict] = []
    home = os.path.expanduser("~")
    try:
        import ctypes
        import uuid
        from ctypes import wintypes

        class _GUID(ctypes.Structure):
            _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        ole32 = ctypes.WinDLL("ole32", use_last_error=True)
        for label, guid_str in _KNOWN_FOLDER_GUIDS.items():
            u = uuid.UUID(guid_str)
            g = _GUID()
            raw = u.bytes_le
            ctypes.memmove(ctypes.byref(g), raw, 16)
            p = ctypes.c_wchar_p()
            hr = shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(p))
            if hr == 0 and p.value:
                path = p.value
                ole32.CoTaskMemFree(p)
                if os.path.isdir(path):
                    result.append({"key": label, "label": label, "path": path})
        if result:
            return result
    except Exception:
        pass
    # 兜底：按常见英文名拼
    for label in ("Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos"):
        path = os.path.join(home, label)
        if os.path.isdir(path):
            result.append({"key": label, "label": label, "path": path})
    return result
