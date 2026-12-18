"""极简清理 安装程序（同一个 exe 也充当卸载程序）。

用法：
    双击运行                      打开安装向导（可选安装目录、桌面快捷方式等）
    --silent [--dir PATH] [--no-desktop] [--no-startmenu] [--no-launch]
                                  静默安装（自动化/命令行用）
    --uninstall [--silent] [--remove-data | --keep-data]
                                  卸载（安装目录里的「卸载.exe」默认带 --uninstall）

安装逻辑：把内嵌的 极简清理.exe 复制到目标目录，复制自身为「卸载.exe」，
按选项创建桌面 / 开始菜单快捷方式，并在 HKCU 的 Uninstall 键登记，出现在
Windows「设置 → 应用」和本软件的「应用卸载」列表里。默认装到
%LOCALAPPDATA%\\Programs\\MinClean，不需要管理员权限。
"""
from __future__ import annotations

import argparse
import ctypes
import os
import shutil
import subprocess
import sys
import threading
import time
import winreg

APP_NAME = "极简清理"
APP_DISPLAY = "极简清理 · Windows 版"
APP_VERSION = "1.3.0"
PUBLISHER = "MinClean"
INSTALL_EXE_NAME = "极简清理.exe"
UNINSTALL_EXE_NAME = "卸载.exe"
SHORTCUT_NAME = "极简清理.lnk"
REG_UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\MinClean"
CREATE_NO_WINDOW = 0x08000000

GUID_DESKTOP = "B4BFCC3A-DB2C-424C-B029-7FE99A87C641"
GUID_PROGRAMS = "A77F5D77-2E2B-44C3-A6A2-ABA601054A51"  # Start Menu\Programs


# --------------------------------------------------------------------------
# 路径与资源
# --------------------------------------------------------------------------
def resource_dir() -> str:
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.executable)))
    return os.path.dirname(os.path.abspath(__file__))


def payload_exe() -> str:
    candidates = [
        os.path.join(resource_dir(), "payload", INSTALL_EXE_NAME),
        os.path.join(resource_dir(), "dist", INSTALL_EXE_NAME),
    ]
    for p in candidates:
        if os.path.isfile(p):
            return p
    return candidates[0]


def icon_file() -> str:
    return os.path.join(resource_dir(), "assets", "minclean.ico")


def data_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "MinClean")


def default_install_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "Programs", "MinClean")


def _known_folder(guid_str: str) -> str | None:
    try:
        import uuid
        from ctypes import wintypes

        class _GUID(ctypes.Structure):
            _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        ole32 = ctypes.WinDLL("ole32", use_last_error=True)
        g = _GUID()
        ctypes.memmove(ctypes.byref(g), uuid.UUID(guid_str).bytes_le, 16)
        p = ctypes.c_wchar_p()
        hr = shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(p))
        if hr == 0 and p.value:
            path = p.value
            ole32.CoTaskMemFree(p)
            return path
    except Exception:
        return None
    return None


def desktop_dir() -> str:
    return _known_folder(GUID_DESKTOP) or os.path.join(os.path.expanduser("~"), "Desktop")


def startmenu_dir() -> str:
    base = _known_folder(GUID_PROGRAMS)
    if not base:
        base = os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs")
    return base


# --------------------------------------------------------------------------
# 注册表读写
# --------------------------------------------------------------------------
def read_existing() -> dict:
    """读取已安装信息；没有则返回空 dict。"""
    info: dict = {}
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_UNINSTALL_KEY) as k:
            for name, key in (("version", "DisplayVersion"), ("location", "InstallLocation"), ("uninstall", "UninstallString")):
                try:
                    val, _ = winreg.QueryValueEx(k, key)
                    info[name] = str(val)
                except OSError:
                    pass
    except OSError:
        pass
    return info


def _write_registry(install_dir: str, exe_path: str, uninst_path: str) -> None:
    try:
        size_kb = int(os.path.getsize(exe_path) // 1024)
    except OSError:
        size_kb = 0
    loc = install_dir.rstrip("\\") + "\\"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, REG_UNINSTALL_KEY) as k:
        winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
        winreg.SetValueEx(k, "DisplayVersion", 0, winreg.REG_SZ, APP_VERSION)
        winreg.SetValueEx(k, "Publisher", 0, winreg.REG_SZ, PUBLISHER)
        winreg.SetValueEx(k, "InstallLocation", 0, winreg.REG_SZ, loc)
        winreg.SetValueEx(k, "DisplayIcon", 0, winreg.REG_SZ, exe_path + ",0")
        winreg.SetValueEx(k, "UninstallString", 0, winreg.REG_SZ, f'"{uninst_path}" --uninstall')
        winreg.SetValueEx(k, "QuietUninstallString", 0, winreg.REG_SZ, f'"{uninst_path}" --uninstall --silent')
        winreg.SetValueEx(k, "EstimatedSize", 0, winreg.REG_DWORD, size_kb)
        winreg.SetValueEx(k, "InstallDate", 0, winreg.REG_SZ, time.strftime("%Y%m%d"))
        winreg.SetValueEx(k, "NoModify", 0, winreg.REG_DWORD, 1)
        winreg.SetValueEx(k, "NoRepair", 0, winreg.REG_DWORD, 1)


def _delete_registry() -> None:
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, REG_UNINSTALL_KEY)
    except OSError:
        pass


# --------------------------------------------------------------------------
# 快捷方式
# --------------------------------------------------------------------------
def _ps_escape(s: str) -> str:
    return s.replace("'", "''")


def create_shortcut(lnk_path: str, target: str, work_dir: str, description: str = "") -> bool:
    os.makedirs(os.path.dirname(lnk_path), exist_ok=True)
    ps = (
        "$ws = New-Object -ComObject WScript.Shell; "
        f"$s = $ws.CreateShortcut('{_ps_escape(lnk_path)}'); "
        f"$s.TargetPath = '{_ps_escape(target)}'; "
        f"$s.WorkingDirectory = '{_ps_escape(work_dir)}'; "
        f"$s.IconLocation = '{_ps_escape(target)},0'; "
        f"$s.Description = '{_ps_escape(description)}'; "
        "$s.Save()"
    )
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", ps],
            creationflags=CREATE_NO_WINDOW,
            capture_output=True,
            timeout=40,
        )
    except Exception:
        return False
    return os.path.isfile(lnk_path)


def shortcut_paths() -> dict:
    return {
        "desktop": os.path.join(desktop_dir(), SHORTCUT_NAME),
        "startmenu": os.path.join(startmenu_dir(), SHORTCUT_NAME),
    }


def _remove_file(path: str) -> None:
    try:
        if os.path.isfile(path):
            os.remove(path)
    except OSError:
        pass


# --------------------------------------------------------------------------
# 安装 / 卸载核心
# --------------------------------------------------------------------------
def perform_install(target_dir: str, desktop: bool, startmenu: bool, progress=None) -> dict:
    """执行安装。失败抛异常。返回安装结果信息。"""

    def step(label: str):
        if progress:
            progress(label)

    target_dir = os.path.abspath(os.path.expandvars(target_dir.strip().strip('"')))
    if not target_dir or len(target_dir) < 3 or os.path.splitdrive(target_dir)[1] in ("\\", "/", ""):
        raise ValueError("安装目录无效")
    src = payload_exe()
    if not os.path.isfile(src):
        raise FileNotFoundError("安装包内缺少主程序文件")

    step("正在创建安装目录…")
    os.makedirs(target_dir, exist_ok=True)
    exe_path = os.path.join(target_dir, INSTALL_EXE_NAME)
    uninst_path = os.path.join(target_dir, UNINSTALL_EXE_NAME)

    step("正在复制程序文件…")
    try:
        shutil.copy2(src, exe_path)
    except PermissionError as exc:
        raise PermissionError("无法写入安装目录，可能程序正在运行或该目录需要管理员权限") from exc

    step("正在准备卸载程序…")
    if getattr(sys, "frozen", False):
        self_exe = os.path.abspath(sys.executable)
        if os.path.normcase(self_exe) != os.path.normcase(uninst_path):
            shutil.copy2(self_exe, uninst_path)

    step("正在创建快捷方式…")
    paths = shortcut_paths()
    if desktop:
        create_shortcut(paths["desktop"], exe_path, target_dir, "极简清理 · Windows 版")
    else:
        _remove_file(paths["desktop"])
    if startmenu:
        create_shortcut(paths["startmenu"], exe_path, target_dir, "极简清理 · Windows 版")
    else:
        _remove_file(paths["startmenu"])

    step("正在写入卸载信息…")
    _write_registry(target_dir, exe_path, uninst_path)
    os.makedirs(data_dir(), exist_ok=True)
    core_dir = data_dir()
    try:
        import json

        with open(os.path.join(core_dir, "install.json"), "w", encoding="utf-8") as fh:
            json.dump(
                {
                    "install_dir": target_dir,
                    "version": APP_VERSION,
                    "desktop_shortcut": bool(desktop),
                    "startmenu_shortcut": bool(startmenu),
                    "installed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                },
                fh,
                ensure_ascii=False,
                indent=2,
            )
    except OSError:
        pass

    return {
        "install_dir": target_dir,
        "exe": exe_path,
        "desktop_shortcut": bool(desktop),
        "startmenu_shortcut": bool(startmenu),
    }


def _schedule_self_delete(uninst_path: str, install_dir: str) -> None:
    """卸载程序自己在运行，用 cmd 延迟两秒删掉自己并清理空目录。"""
    uninst_path = os.path.abspath(uninst_path)
    install_dir = os.path.abspath(install_dir)
    cmd = (
        "cmd /c ping -n 3 127.0.0.1 >nul & "
        f'del /f /q "{uninst_path}" >nul 2>nul & '
        f'rmdir "{install_dir}" >nul 2>nul'
    )
    try:
        subprocess.Popen(cmd, creationflags=CREATE_NO_WINDOW, close_fds=True)
    except Exception:
        pass


def perform_uninstall(remove_data: bool = False, silent: bool = False) -> dict:
    """卸载：删除程序文件、快捷方式、注册表项，可选删除用户数据。"""
    info = read_existing()
    install_dir = info.get("location") or ""
    if not install_dir:
        # 从当前 exe 所在目录推断（通常就是安装目录）
        install_dir = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))
    install_dir = os.path.abspath(install_dir.rstrip("\\/"))
    result = {"ok": True, "install_dir": install_dir, "data_removed": False}

    # 1) 快捷方式
    for lnk in shortcut_paths().values():
        _remove_file(lnk)

    # 2) 程序文件
    exe_path = os.path.join(install_dir, INSTALL_EXE_NAME)
    _remove_file(exe_path)
    # 旧版可能存在的文件
    for extra in ("install.json", "使用说明.txt"):
        _remove_file(os.path.join(install_dir, extra))

    # 3) 注册表
    _delete_registry()

    # 4) 用户数据
    if remove_data:
        shutil.rmtree(data_dir(), ignore_errors=True)
        result["data_removed"] = True

    # 5) 删除自己（延迟）
    self_path = os.path.abspath(sys.executable) if getattr(sys, "frozen", False) else ""
    if self_path and os.path.dirname(self_path).lower() == install_dir.lower():
        _schedule_self_delete(self_path, install_dir)
    else:
        # 从别处运行（例如安装包自带 --uninstall）：直接清掉安装目录里的卸载器
        uninst = os.path.join(install_dir, UNINSTALL_EXE_NAME)
        if os.path.isfile(uninst):
            _schedule_self_delete(uninst, install_dir)
        try:
            os.rmdir(install_dir)
        except OSError:
            pass
    return result


# --------------------------------------------------------------------------
# 命令行入口
# --------------------------------------------------------------------------
def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(add_help=False)
    p.add_argument("--silent", action="store_true")
    p.add_argument("--dir", default="")
    p.add_argument("--desktop", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument("--startmenu", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument("--launch", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument("--uninstall", action="store_true")
    p.add_argument("--remove-data", action="store_true")
    p.add_argument("--keep-data", action="store_true")
    args, _ = p.parse_known_args(argv)
    return args


def _is_uninstall_invocation(args: argparse.Namespace, argv0: str) -> bool:
    name = os.path.basename(argv0).lower()
    return bool(args.uninstall or name in ("卸载.exe", "uninstall.exe") or name.startswith("uninstall"))


# --------------------------------------------------------------------------
# 图形界面
# --------------------------------------------------------------------------
# 安装向导配色，与主界面「极简浅色」保持一致：纸白底、墨黑字、墨绿强调色
BG = "#f6f6f3"
CARD = "#ffffff"
INK = "#16181b"
INK2 = "#4a4f57"
MUTED = "#8b9199"
LINE = "#e7e7e2"
BRAND = "#1f7a4d"
BRAND_HOVER = "#18623d"
BRAND_SOFT = "#edf5f0"
ACCENT_BAR = "#16181b"
FONT = "Microsoft YaHei UI"


def _center(root, w: int, h: int) -> None:
    root.update_idletasks()
    x = max(0, (root.winfo_screenwidth() - w) // 2)
    y = max(0, (root.winfo_screenheight() - h) // 2)
    root.geometry(f"{w}x{h}+{x}+{y}")


def _rounded_btn(root, parent, text, command, kind="primary", **kw):
    """画一个圆角按钮（Canvas 实现，Windows 原生 tk.Button 做不出圆角）。"""
    import tkinter as tk

    palette = {
        "primary": (BRAND, "#ffffff", BRAND_HOVER),
        "ghost": (CARD, INK, "#efefea"),
        "soft": (BRAND_SOFT, BRAND, "#e2eee6"),
    }
    bg, fg, hover = palette[kind]
    bw, bh, r = kw.pop("bw", 112), kw.pop("bh", 36), kw.pop("r", 9)
    cv = tk.Canvas(parent, width=bw, height=bh, bg=parent.cget("bg"), highlightthickness=0, cursor="hand2")

    def paint(fill):
        cv.delete("all")
        cv.create_polygon(r, 0, bw - r, 0, bw, 0, bw, r, bw, bh - r, bw, bh, bw - r, bh,
                          r, bh, 0, bh, 0, bh - r, 0, r, 0, 0,
                          smooth=True, splinesteps=24, fill=fill, outline="")
        cv.create_text(bw // 2, bh // 2, text=text, font=(FONT, 10, "bold" if kind == "primary" else "normal"), fill=fg)

    paint(bg)
    cv.bind("<Enter>", lambda e: paint(hover))
    cv.bind("<Leave>", lambda e: paint(bg))
    cv.bind("<Button-1>", lambda e: command())
    cv.set_state = lambda st: cv.configure(cursor="arrow" if st == "disabled" else "hand2") or cv.unbind("<Button-1>")
    cv.set_text = lambda t: (cv.delete("all"), paint(bg))
    cv._paint = paint
    cv._text = text
    return cv


def run_gui_installer() -> int:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    existing = read_existing()
    root = tk.Tk()
    root.title(f"{APP_NAME} 安装程序")
    root.configure(bg=BG)
    root.resizable(False, False)
    try:
        ico = icon_file()
        if os.path.isfile(ico):
            root.iconbitmap(ico)
    except Exception:
        pass

    W = 600

    # ---- 顶部：左侧深色品牌块，右侧标题 ----
    header = tk.Frame(root, bg=CARD)
    header.pack(fill="x")
    tk.Frame(header, bg=ACCENT_BAR, height=3).pack(fill="x")
    hb = tk.Frame(header, bg=CARD)
    hb.pack(fill="x", padx=30, pady=22)
    logo_img = None
    png = os.path.join(resource_dir(), "assets", "minclean.png")
    try:
        if os.path.isfile(png):
            logo_img = tk.PhotoImage(file=png)
            logo_img = logo_img.subsample(max(1, logo_img.width() // 44))
    except Exception:
        logo_img = None
    if logo_img is not None:
        tk.Label(hb, image=logo_img, bg=CARD).pack(side="left", padx=(0, 14))
    else:
        tk.Label(hb, text=APP_NAME[0], font=(FONT, 20, "bold"), fg="#ffffff", bg=ACCENT_BAR, width=2, height=1).pack(side="left", padx=(0, 14))
    htxt = tk.Frame(hb, bg=CARD)
    htxt.pack(side="left", fill="x")
    tk.Label(htxt, text=f"安装 {APP_NAME}", font=(FONT, 18, "bold"), fg=INK, bg=CARD).pack(anchor="w")
    tk.Label(htxt, text=f"Windows 版 v{APP_VERSION}  ·  垃圾清理 / 大文件 / 重复文件 / 长期未用 / 磁盘分析", font=(FONT, 9), fg=MUTED, bg=CARD).pack(anchor="w", pady=(4, 0))
    tk.Frame(header, bg=LINE, height=1).pack(fill="x")

    # ---- 内容区 ----
    body = tk.Frame(root, bg=BG)
    body.pack(fill="both", expand=True, padx=30, pady=(18, 6))

    if existing.get("version"):
        tk.Label(
            body,
            text=f"检测到已安装 {APP_NAME} v{existing.get('version')}，继续安装将覆盖原版本（清理历史等数据会保留）。",
            font=(FONT, 9), fg="#8a5a00", bg=BG, wraplength=W, justify="left",
        ).pack(anchor="w", pady=(0, 12))

    # 安装位置
    loc_box = tk.Frame(body, bg=BG)
    loc_box.pack(fill="x")
    tk.Label(loc_box, text="安装位置", font=(FONT, 10, "bold"), fg=INK, bg=BG).pack(anchor="w")
    dir_var = tk.StringVar(value=existing.get("location", "").rstrip("\\") or default_install_dir())
    row = tk.Frame(loc_box, bg=BG)
    row.pack(fill="x", pady=(8, 6))
    entry_wrap = tk.Frame(row, bg=CARD, highlightbackground=LINE, highlightcolor=BRAND, highlightthickness=1)
    entry_wrap.pack(side="left", fill="x", expand=True, padx=(0, 8))
    entry = tk.Entry(entry_wrap, textvariable=dir_var, font=(FONT, 10), relief="flat", bd=0, bg=CARD, fg=INK, insertbackground=INK)
    entry.pack(fill="x", ipady=7, padx=10)

    def browse():
        d = filedialog.askdirectory(parent=root, title="选择安装位置", initialdir=dir_var.get() if os.path.isdir(dir_var.get()) else os.path.dirname(dir_var.get()))
        if d:
            dir_var.set(os.path.normpath(d))

    tk.Button(row, text="浏览…", command=browse, font=(FONT, 9), bg=CARD, fg=INK2, relief="flat", bd=0, padx=15, pady=6, cursor="hand2", activebackground="#efefea", highlightbackground=LINE, highlightthickness=1).pack(side="left")
    tk.Label(loc_box, text="默认安装到当前用户目录，不需要管理员权限；装到 C://Program Files 等其他目录可能需要管理员身份运行。", font=(FONT, 9), fg=MUTED, bg=BG, wraplength=W, justify="left").pack(anchor="w")

    # 选项
    opt_box = tk.Frame(body, bg=CARD, highlightbackground=LINE, highlightthickness=1)
    opt_box.pack(fill="x", pady=(18, 0), ipady=0)
    tk.Label(opt_box, text="安装选项", font=(FONT, 10, "bold"), fg=INK, bg=CARD).pack(anchor="w", padx=18, pady=(14, 6))
    desk_var = tk.BooleanVar(value=True)
    menu_var = tk.BooleanVar(value=True)
    launch_var = tk.BooleanVar(value=True)
    checks = [
        (desk_var, "创建桌面快捷方式"),
        (menu_var, "创建开始菜单快捷方式"),
        (launch_var, f"安装完成后立即运行 {APP_NAME}"),
    ]
    for i, (var, text) in enumerate(checks):
        line = tk.Frame(opt_box, bg=CARD)
        line.pack(fill="x", padx=16, pady=(0, 12 if i == len(checks) - 1 else 4))
        box = tk.Canvas(line, width=18, height=18, bg=CARD, highlightthickness=0, cursor="hand2")
        box.pack(side="left", padx=(0, 10))

        def paint(canvas=box, v=var):
            canvas.delete("all")
            r = 4
            canvas.create_polygon(r, 1, 17 - r, 1, 17, 1, 17, 1 + r, 17, 17 - r, 17, 17, 17 - r, 17,
                                  r, 17, 1, 17, 1, 17 - r, 1, 1 + r, 1, 1, smooth=True, splinesteps=16,
                                  fill=BRAND if v.get() else CARD, outline=BRAND if v.get() else "#c9cdc6", width=1)
            if v.get():
                canvas.create_line(5, 9.5, 8, 12.5, 13.5, 6, fill="#ffffff", width=2, capstyle="round", joinstyle="round")

        def toggle(canvas=box, v=var):
            v.set(not v.get())
            paint(canvas, v)

        paint()
        box.bind("<Button-1>", lambda e, t=toggle: t())
        lbl = tk.Label(line, text=text, font=(FONT, 10), fg=INK, bg=CARD, anchor="w", cursor="hand2")
        lbl.pack(side="left")
        lbl.bind("<Button-1>", lambda e, t=toggle: t())

    # 底部按钮
    footer = tk.Frame(root, bg=BG)
    footer.pack(fill="x", padx=30, pady=(6, 22))
    status = tk.Label(footer, text="", font=(FONT, 9), fg=MUTED, bg=BG)
    status.pack(side="left")

    def do_cancel():
        if messagebox.askyesno("退出安装", "确定要退出安装吗？", parent=root):
            root.destroy()

    cancel_btn = _rounded_btn(root, footer, "取消", do_cancel, kind="ghost", bw=92, bh=36)
    cancel_btn.pack(side="right", padx=(10, 0))

    def start_install():
        target = dir_var.get().strip()
        if not target:
            messagebox.showwarning("安装位置", "请填写安装位置。", parent=root)
            return
        target = os.path.abspath(os.path.expandvars(target))
        # 预检可写性
        try:
            os.makedirs(target, exist_ok=True)
            probe = os.path.join(target, ".minclean_write_test")
            with open(probe, "w", encoding="utf-8") as fh:
                fh.write("ok")
            os.remove(probe)
        except Exception:
            messagebox.showerror("无法写入", f"无法写入安装目录：\n{target}\n\n请换一个目录，或右键安装程序选择「以管理员身份运行」。", parent=root)
            return
        cancel_btn.set_state("disabled")
        entry.configure(state="disabled")
        status.configure(text="正在安装…")
        pb = ttk.Progressbar(footer, mode="indeterminate", length=160, style="MinClean.Horizontal.TProgressbar")
        pb.pack(side="right", padx=(10, 0))
        pb.start(12)
        install_btn.destroy()
        result_box: dict = {}

        def worker():
            try:
                res = perform_install(
                    target,
                    desktop=bool(desk_var.get()),
                    startmenu=bool(menu_var.get()),
                    progress=lambda label: root.after(0, lambda l=label: status.configure(text=l)),
                )
                result_box["res"] = res
            except Exception as exc:  # noqa: BLE001
                result_box["err"] = str(exc)

        def finish():
            pb.stop()
            pb.destroy()
            if "err" in result_box:
                status.configure(text="安装失败")
                messagebox.showerror("安装失败", f"安装过程中出错：\n{result_box['err']}", parent=root)
                cancel_btn.set_state("normal")
                entry.configure(state="normal")
                # 失败后允许重试
                b2 = _rounded_btn(root, footer, "重新安装", start_install, kind="primary", bw=112, bh=36)
                b2.pack(side="right")
                return
            res = result_box["res"]
            for w in body.winfo_children():
                w.destroy()
            done_card = tk.Frame(body, bg=CARD, highlightbackground=LINE, highlightthickness=1)
            done_card.pack(fill="x", pady=(6, 0))
            tk.Label(done_card, text="✓", font=(FONT, 30, "bold"), fg=BRAND, bg=CARD).pack(pady=(26, 4))
            tk.Label(done_card, text="安装完成", font=(FONT, 17, "bold"), fg=INK, bg=CARD).pack()
            tk.Label(done_card, text=f"程序已安装到：{res['install_dir']}", font=(FONT, 10), fg=INK2, bg=CARD).pack(pady=(14, 2), padx=20)
            shortcuts = []
            if res["desktop_shortcut"]:
                shortcuts.append("桌面")
            if res["startmenu_shortcut"]:
                shortcuts.append("开始菜单")
            tk.Label(done_card, text="已创建快捷方式：" + ("、".join(shortcuts) if shortcuts else "未创建"), font=(FONT, 10), fg=INK2, bg=CARD).pack(pady=2)
            tk.Label(done_card, text="以后可以在 Windows「设置 → 应用」或本软件的「应用卸载」里卸载。", font=(FONT, 9), fg=MUTED, bg=CARD).pack(pady=(2, 26), padx=20)
            status.configure(text="")
            cancel_btn.set_text("完成")
            # 完成页：把取消按钮改成主按钮样式最简单的方式是重建
            cancel_btn.destroy()
            done_btn = _rounded_btn(root, footer, "完成", lambda: done(res), kind="primary", bw=112, bh=36)
            done_btn.pack(side="right", padx=(10, 0))
            footer._done_btn = done_btn

        def done(res):
            if launch_var.get():
                try:
                    subprocess.Popen([res["exe"]], cwd=res["install_dir"], close_fds=True)
                except Exception:
                    pass
            root.destroy()

        t = threading.Thread(target=worker, daemon=True)
        t.start()

        def poll():
            if t.is_alive():
                root.after(120, poll)
            else:
                root.after(0, finish)

        root.after(120, poll)

    install_btn = _rounded_btn(root, footer, "开始安装", start_install, kind="primary", bw=112, bh=36)
    install_btn.pack(side="right")

    try:
        style = ttk.Style(root)
        style.configure("MinClean.Horizontal.TProgressbar", troughcolor="#e9e9e3", background=BRAND, thickness=6, borderwidth=0)
    except Exception:
        pass

    # 把焦点放在「开始安装」按钮上，避免一打开就把光标放进输入框弹出输入法候选栏
    root.after(80, lambda: (root.focus_force(), install_btn.focus_set()))
    _center(root, 600, 470)
    root.mainloop()
    return 0


def run_gui_uninstaller() -> int:
    import tkinter as tk
    from tkinter import messagebox

    root = tk.Tk()
    root.withdraw()
    try:
        ico = icon_file()
        if os.path.isfile(ico):
            root.iconbitmap(ico)
    except Exception:
        pass
    if not messagebox.askyesno("卸载 极简清理", "确定要卸载 极简清理 吗？\n\n程序文件、桌面和开始菜单快捷方式会被删除。", parent=root):
        root.destroy()
        return 0
    ans = messagebox.askyesnocancel("删除用户数据", "是否同时删除清理历史、窗口配置等用户数据？\n\n选「是」一并删除，选「否」保留，选「取消」放弃卸载。", parent=root)
    if ans is None:
        root.destroy()
        return 0
    try:
        res = perform_uninstall(remove_data=bool(ans), silent=False)
    except Exception as exc:  # noqa: BLE001
        messagebox.showerror("卸载失败", f"卸载过程中出错：\n{exc}", parent=root)
        root.destroy()
        return 1
    msg = "极简清理 已卸载。"
    if res.get("data_removed"):
        msg += "\n清理历史等用户数据也已删除。"
    messagebox.showinfo("卸载完成", msg, parent=root)
    root.destroy()
    return 0


# --------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    args = parse_args(argv)
    argv0 = sys.argv[0] if sys.argv else ""

    if _is_uninstall_invocation(args, argv0):
        remove_data = bool(args.remove_data)
        if args.silent:
            perform_uninstall(remove_data=remove_data, silent=True)
            return 0
        return run_gui_uninstaller()

    if args.silent:
        target = args.dir or read_existing().get("location", "").rstrip("\\") or default_install_dir()
        try:
            perform_install(target, desktop=bool(args.desktop), startmenu=bool(args.startmenu))
        except Exception:
            return 1
        if args.launch:
            try:
                subprocess.Popen([os.path.join(os.path.abspath(target), INSTALL_EXE_NAME)], cwd=os.path.abspath(target), close_fds=True)
            except Exception:
                pass
        return 0

    return run_gui_installer()


if __name__ == "__main__":
    sys.exit(main())
