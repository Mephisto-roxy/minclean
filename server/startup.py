"""启动项管理 + 已安装应用卸载（注册表读取，纯标准库）。"""
from __future__ import annotations

import hashlib
import os
import shutil
import winreg

from . import core, winapi

# --------------------------------------------------------------------------
# 启动项
# --------------------------------------------------------------------------
RUN_KEYS = [
    (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", "HKCU", "当前用户 · 注册表"),
    (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Run", "HKLM", "所有用户 · 注册表"),
    (
        winreg.HKEY_LOCAL_MACHINE,
        r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run",
        "HKLM32",
        "所有用户 · 注册表 (32位)",
    ),
]

APPROVED_KEYS = {
    "HKCU": (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"),
    "HKLM": (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"),
    "HKLM32": (
        winreg.HKEY_LOCAL_MACHINE,
        r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run32",
    ),
}

STARTUP_FOLDERS = [
    (os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs\Startup"), "当前用户 · 启动文件夹"),
    (
        os.path.join(os.environ.get("PROGRAMDATA", ""), r"Microsoft\Windows\Start Menu\Programs\Startup"),
        "所有用户 · 启动文件夹",
    ),
]


def _make_id(*parts) -> str:
    return hashlib.md5("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:12]


def _approved_disabled(source: str, name: str) -> bool:
    info = APPROVED_KEYS.get(source)
    if not info:
        return False
    try:
        with winreg.OpenKey(info[0], info[1]) as k:
            data, _ = winreg.QueryValueEx(k, name)
            if isinstance(data, (bytes, bytearray)) and len(data) >= 1:
                return bool(data[0] & 1)  # 0x02 启用，0x03 等奇数表示禁用
    except OSError:
        pass
    return False


def _clear_approved(source: str, name: str) -> None:
    info = APPROVED_KEYS.get(source)
    if not info:
        return
    try:
        with winreg.OpenKey(info[0], info[1], 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, name)
    except OSError:
        pass


def _load_backups() -> dict:
    data = core.read_json(core.STARTUP_BACKUP_FILE, {})
    if not isinstance(data, dict):
        data = {}
    data.setdefault("registry", {})
    data.setdefault("folder", {})
    return data


def _save_backups(data: dict) -> None:
    core.write_json(core.STARTUP_BACKUP_FILE, data)


def list_startup() -> list[dict]:
    items = []
    backups = _load_backups()
    for hive, path, source, location in RUN_KEYS:
        try:
            with winreg.OpenKey(hive, path) as k:
                i = 0
                while True:
                    try:
                        name, value, vtype = winreg.EnumValue(k, i)
                    except OSError:
                        break
                    i += 1
                    if not name:
                        continue
                    disabled = _approved_disabled(source, name)
                    items.append(
                        {
                            "id": _make_id("reg", source, name),
                            "name": name,
                            "command": str(value),
                            "location": location,
                            "source": "registry",
                            "enabled": not disabled,
                            "can_toggle": True,
                        }
                    )
        except OSError:
            continue

    # 被本工具禁用后备份起来的启动项
    for bid, info in backups.get("registry", {}).items():
        if any(i["id"] == bid for i in items):
            continue
        items.append(
            {
                "id": bid,
                "name": info.get("name", ""),
                "command": str(info.get("value", "")),
                "location": info.get("location", "注册表"),
                "source": "registry",
                "enabled": False,
                "can_toggle": True,
            }
        )

    for folder, location in STARTUP_FOLDERS:
        if not folder or not os.path.isdir(folder):
            continue
        try:
            names = os.listdir(folder)
        except OSError:
            names = []
        for fn in names:
            if fn.lower() == "desktop.ini":
                continue
            full = os.path.join(folder, fn)
            if not os.path.isfile(full):
                continue
            items.append(
                {
                    "id": _make_id("folder", location, fn),
                    "name": os.path.splitext(fn)[0],
                    "command": full,
                    "location": location,
                    "source": "folder",
                    "enabled": True,
                    "can_toggle": True,
                }
            )

    for bid, info in backups.get("folder", {}).items():
        if any(i["id"] == bid for i in items):
            continue
        items.append(
            {
                "id": bid,
                "name": info.get("name", ""),
                "command": info.get("original", ""),
                "location": info.get("location", "启动文件夹"),
                "source": "folder",
                "enabled": False,
                "can_toggle": True,
            }
        )

    items.sort(key=lambda x: (not x["enabled"], x["location"], x["name"].lower()))
    return items


def toggle_startup(item_id: str, enable: bool) -> dict:
    backups = _load_backups()
    item = next((i for i in list_startup() if i["id"] == item_id), None)
    if not item:
        return {"ok": False, "message": "找不到该启动项"}

    if item["source"] == "registry":
        # 按 id 定位注册表中的启动项
        target = None
        for hive, path, src, location in RUN_KEYS:
            try:
                with winreg.OpenKey(hive, path) as k:
                    i = 0
                    while True:
                        try:
                            name, value, vtype = winreg.EnumValue(k, i)
                        except OSError:
                            break
                        i += 1
                        if _make_id("reg", src, name) == item_id:
                            target = (hive, path, src, location, name, value, vtype)
                            break
            except OSError:
                continue
            if target:
                break

        if enable:
            if item_id in backups["registry"]:
                info = backups["registry"][item_id]
                try:
                    with winreg.OpenKey(
                        winreg.HKEY_CURRENT_USER if info["source"] == "HKCU" else winreg.HKEY_LOCAL_MACHINE,
                        info["path"],
                        0,
                        winreg.KEY_SET_VALUE,
                    ) as k:
                        winreg.SetValueEx(k, info["name"], 0, info.get("type", winreg.REG_SZ), info["value"])
                except OSError as exc:
                    return {"ok": False, "message": f"恢复失败：{exc}"}
                _clear_approved(info["source"], info["name"])
                backups["registry"].pop(item_id, None)
                _save_backups(backups)
                return {"ok": True, "message": "已启用"}
            if target:
                _clear_approved(target[2], target[4])
                return {"ok": True, "message": "已启用"}
            return {"ok": False, "message": "找不到备份，无法启用"}

        # 禁用：备份并删除注册表值
        if not target:
            return {"ok": False, "message": "该启动项已被禁用"}
        hive, path, src, location, name, value, vtype = target
        backups["registry"][item_id] = {
            "source": src,
            "path": path,
            "location": location,
            "name": name,
            "value": value,
            "type": vtype,
        }
        try:
            with winreg.OpenKey(hive, path, 0, winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, name)
        except OSError as exc:
            backups["registry"].pop(item_id, None)
            return {"ok": False, "message": f"禁用失败：{exc}"}
        _save_backups(backups)
        return {"ok": True, "message": "已禁用（已备份，可随时恢复）"}

    # 启动文件夹
    if enable:
        info = backups["folder"].get(item_id)
        if not info:
            return {"ok": False, "message": "找不到备份，无法启用"}
        dst = info["original"]
        try:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.move(info["backup"], dst)
        except OSError as exc:
            return {"ok": False, "message": f"恢复失败：{exc}"}
        backups["folder"].pop(item_id, None)
        _save_backups(backups)
        return {"ok": True, "message": "已启用"}

    src_path = item["command"]
    os.makedirs(core.STARTUP_BACKUP_DIR, exist_ok=True)
    backup_path = os.path.join(core.STARTUP_BACKUP_DIR, f"{item_id}_{os.path.basename(src_path)}")
    try:
        shutil.move(src_path, backup_path)
    except OSError as exc:
        return {"ok": False, "message": f"禁用失败：{exc}"}
    backups["folder"][item_id] = {
        "name": item["name"],
        "original": src_path,
        "backup": backup_path,
        "location": item["location"],
    }
    _save_backups(backups)
    return {"ok": True, "message": "已禁用（已备份，可随时恢复）"}


# --------------------------------------------------------------------------
# 已安装应用
# --------------------------------------------------------------------------
UNINSTALL_KEYS = [
    (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", "HKLM"),
    (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall", "HKLM32"),
    (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", "HKCU"),
]

_apps_cache: dict[str, dict] = {}


def _reg_get(key, name):
    try:
        value, _ = winreg.QueryValueEx(key, name)
        return value
    except OSError:
        return None


def list_apps() -> list[dict]:
    global _apps_cache
    apps = {}
    cache = {}
    for hive, path, view in UNINSTALL_KEYS:
        try:
            root = winreg.OpenKey(hive, path)
        except OSError:
            continue
        with root:
            i = 0
            while True:
                try:
                    sub_name = winreg.EnumKey(root, i)
                except OSError:
                    break
                i += 1
                try:
                    with winreg.OpenKey(root, sub_name) as sub:
                        name = _reg_get(sub, "DisplayName")
                        if not name:
                            continue
                        if _reg_get(sub, "SystemComponent") == 1:
                            continue
                        if _reg_get(sub, "ParentKeyName"):
                            continue
                        uninstall = _reg_get(sub, "UninstallString") or _reg_get(sub, "QuietUninstallString")
                        if not uninstall:
                            continue
                        version = _reg_get(sub, "DisplayVersion") or ""
                        publisher = _reg_get(sub, "Publisher") or ""
                        date = str(_reg_get(sub, "InstallDate") or "")
                        size_kb = _reg_get(sub, "EstimatedSize") or 0
                        try:
                            size = int(size_kb) * 1024
                        except (TypeError, ValueError):
                            size = 0
                        key = (str(name).lower(), str(version))
                        if key in apps:
                            continue
                        app_id = _make_id(name, version, uninstall)
                        apps[key] = {
                            "id": app_id,
                            "name": str(name),
                            "version": str(version),
                            "publisher": str(publisher),
                            "install_date": f"{date[:4]}-{date[4:6]}-{date[6:8]}" if len(date) == 8 else date,
                            "size": size,
                            "uninstall": str(uninstall),
                            "view": view,
                        }
                except OSError:
                    continue
    result = sorted(apps.values(), key=lambda a: a["name"].lower())
    _apps_cache = {a["id"]: a for a in result}
    return result


def uninstall(app_id: str) -> dict:
    app = _apps_cache.get(app_id)
    if not app:
        list_apps()
        app = _apps_cache.get(app_id)
    if not app:
        return {"ok": False, "message": "找不到该应用"}
    ok = winapi.run_command(app["uninstall"])
    return {"ok": ok, "message": "已启动卸载程序" if ok else "启动卸载程序失败"}
