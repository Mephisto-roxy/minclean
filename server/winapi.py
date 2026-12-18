"""Windows API 封装（纯 ctypes，标准库，无第三方依赖）。"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
else:  # 方便在非 Windows 上做单元测试
    kernel32 = shell32 = psapi = None


# --------------------------------------------------------------------------
# 基础信息
# --------------------------------------------------------------------------
def is_admin() -> bool:
    if not IS_WINDOWS:
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def get_memory_status() -> dict:
    """返回物理内存使用情况（字节）。"""
    if not IS_WINDOWS:
        return {"total": 0, "avail": 0, "used": 0, "pct": 0.0}
    st = _MEMORYSTATUSEX()
    st.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
    if not kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
        return {"total": 0, "avail": 0, "used": 0, "pct": 0.0}
    total = int(st.ullTotalPhys)
    avail = int(st.ullAvailPhys)
    used = total - avail
    return {
        "total": total,
        "avail": avail,
        "used": used,
        "pct": round(used * 100.0 / total, 1) if total else 0.0,
    }


class _FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]


def _ft_to_int(ft: _FILETIME) -> int:
    return (ft.dwHighDateTime << 32) | ft.dwLowDateTime


_cpu_prev = None


def get_cpu_usage() -> float:
    """基于 GetSystemTimes 的两次采样差值计算 CPU 占用率。首次调用返回 0。"""
    global _cpu_prev
    if not IS_WINDOWS:
        return 0.0
    idle, kern, user = _FILETIME(), _FILETIME(), _FILETIME()
    if not kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user)):
        return 0.0
    cur = (_ft_to_int(idle), _ft_to_int(kern), _ft_to_int(user))
    prev, _cpu_prev = _cpu_prev, cur
    if prev is None:
        return 0.0
    idle_d = cur[0] - prev[0]
    total = (cur[1] - prev[1]) + (cur[2] - prev[2])
    if total <= 0:
        return 0.0
    busy = total - idle_d
    return round(max(0.0, min(100.0, busy * 100.0 / total)), 1)


def get_uptime() -> int:
    if not IS_WINDOWS:
        return 0
    return int(kernel32.GetTickCount64() // 1000)


def get_disks() -> list[dict]:
    """枚举本机磁盘（固定磁盘 + 可移动磁盘）的容量信息。"""
    if not IS_WINDOWS:
        return []
    out = []
    try:
        mask = kernel32.GetLogicalDrives()
    except Exception:
        return []
    for i in range(26):
        if not (mask & (1 << i)):
            continue
        root = f"{chr(65 + i)}:\\"
        dtype = kernel32.GetDriveTypeW(root)
        if dtype not in (2, 3):  # DRIVE_REMOVABLE, DRIVE_FIXED
            continue
        free_avail = ctypes.c_ulonglong()
        total = ctypes.c_ulonglong()
        total_free = ctypes.c_ulonglong()
        if not kernel32.GetDiskFreeSpaceExW(
            root, ctypes.byref(free_avail), ctypes.byref(total), ctypes.byref(total_free)
        ):
            continue
        total_b = int(total.value)
        if total_b == 0:
            continue
        label_buf = ctypes.create_unicode_buffer(261)
        fs_buf = ctypes.create_unicode_buffer(261)
        kernel32.GetVolumeInformationW(
            root, label_buf, 261, None, None, None, fs_buf, 261
        )
        used_b = total_b - int(total_free.value)
        out.append(
            {
                "letter": chr(65 + i),
                "root": root,
                "label": label_buf.value or ("可移动磁盘" if dtype == 2 else "本地磁盘"),
                "fs": fs_buf.value,
                "total": total_b,
                "free": int(free_avail.value),
                "used": used_b,
                "pct": round(used_b * 100.0 / total_b, 1),
            }
        )
    return out


# --------------------------------------------------------------------------
# 回收站
# --------------------------------------------------------------------------
class _SHQUERYRBINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("i64Size", ctypes.c_longlong),
        ("i64NumItems", ctypes.c_longlong),
    ]


def query_recycle_bin() -> dict:
    """查询回收站占用大小与文件数。"""
    if not IS_WINDOWS:
        return {"size": 0, "count": 0}
    info = _SHQUERYRBINFO()
    info.cbSize = ctypes.sizeof(_SHQUERYRBINFO)
    try:
        rc = shell32.SHQueryRecycleBinW(None, ctypes.byref(info))
        if rc != 0:
            return {"size": 0, "count": 0}
    except Exception:
        return {"size": 0, "count": 0}
    return {"size": max(0, int(info.i64Size)), "count": max(0, int(info.i64NumItems))}


def empty_recycle_bin() -> int:
    """清空回收站，返回清理前回收站占用字节数（无法精确统计时返回 0）。"""
    if not IS_WINDOWS:
        return 0
    before = query_recycle_bin()["size"]
    flags = 0x1 | 0x2 | 0x4  # NOCONFIRMATION | NOPROGRESSUI | NOSOUND
    try:
        shell32.SHEmptyRecycleBinW(None, None, flags)
    except Exception:
        pass
    return before


class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", wintypes.LPCWSTR),
        ("pTo", wintypes.LPCWSTR),
        ("fFlags", ctypes.c_ushort),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


def file_alloc_size(path: str) -> int:
    """文件在磁盘上的实际占用（考虑 NTFS 压缩/稀疏）；失败时回退逻辑大小。"""
    if IS_WINDOWS:
        try:
            kernel32.GetCompressedFileSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
            kernel32.GetCompressedFileSizeW.restype = wintypes.DWORD
            hi = wintypes.DWORD(0)
            lo = kernel32.GetCompressedFileSizeW(path, ctypes.byref(hi))
            if lo != 0xFFFFFFFF:
                return (int(hi.value) << 32) | int(lo)
        except Exception:
            pass
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def send_to_recycle_bin(paths: list[str]) -> dict:
    """通过 SHFileOperationW(FOF_ALLOWUNDO) 把文件移入回收站。返回成功/失败数量。"""
    if not IS_WINDOWS:
        return {"ok": 0, "fail": len(paths)}
    ok = fail = 0
    FO_DELETE = 3
    FOF_SILENT = 0x0004
    FOF_NOCONFIRMATION = 0x0010
    FOF_ALLOWUNDO = 0x0040
    FOF_NOERRORUI = 0x0400
    flags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_NOERRORUI | FOF_SILENT

    def _delete_batch(ps: list[str]) -> bool:
        op = _SHFILEOPSTRUCTW()
        op.hwnd = None
        op.wFunc = FO_DELETE
        op.pFrom = "\0".join(ps) + "\0\0"
        op.pTo = None
        op.fFlags = flags
        try:
            rc = shell32.SHFileOperationW(ctypes.byref(op))
        except Exception:
            return False
        return rc == 0 and not op.fAnyOperationsAborted

    def _one(p: str) -> bool:
        return _delete_batch([p])

    # SHFileOperationW 一次可以处理一批文件，比逐个调用快得多（几百个文件时尤其明显）
    batch: list[str] = []
    BATCH_SIZE = 100
    for p in paths:
        p = os.path.abspath(p)
        if not os.path.exists(p):
            fail += 1
            continue
        # SHFileOperationW 不支持超长路径，超长时退回逐个处理
        if len(p) >= 250:
            if _one(p):
                ok += 1
            else:
                fail += 1
        else:
            batch.append(p)

    for i in range(0, len(batch), BATCH_SIZE):
        chunk = batch[i : i + BATCH_SIZE]
        if _delete_batch(chunk):
            ok += sum(1 for p in chunk if not os.path.exists(p))
            fail += sum(1 for p in chunk if os.path.exists(p))
        else:
            # 整批失败时逐个重试，尽量把能删的删掉
            for p in chunk:
                if _one(p):
                    ok += 1
                else:
                    fail += 1
    return {"ok": ok, "fail": fail}


# --------------------------------------------------------------------------
# 内存释放
# --------------------------------------------------------------------------
PROCESS_SET_QUOTA = 0x0100
PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def empty_working_sets() -> dict:
    """对所有可访问的进程调用 EmptyWorkingSet，让系统回收其工作集内存。"""
    if not IS_WINDOWS:
        return {"ok": 0, "total": 0}
    try:
        psapi.EmptyWorkingSet.argtypes = [wintypes.HANDLE]
        psapi.EmptyWorkingSet.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    except Exception:
        pass
    arr_size = 1024 * 8
    pids = (wintypes.DWORD * arr_size)()
    needed = wintypes.DWORD()
    if not psapi.EnumProcesses(ctypes.byref(pids), ctypes.sizeof(pids), ctypes.byref(needed)):
        return {"ok": 0, "total": 0}
    count = needed.value // ctypes.sizeof(wintypes.DWORD)
    ok = 0
    for i in range(count):
        pid = int(pids[i])
        if pid == 0:
            continue
        h = kernel32.OpenProcess(
            PROCESS_SET_QUOTA | PROCESS_QUERY_INFORMATION | PROCESS_QUERY_LIMITED_INFORMATION, False, pid
        )
        if not h:
            h = kernel32.OpenProcess(PROCESS_SET_QUOTA | PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not h:
            continue
        try:
            if psapi.EmptyWorkingSet(h):
                ok += 1
        finally:
            kernel32.CloseHandle(h)
    return {"ok": ok, "total": count}


# --------------------------------------------------------------------------
# 外壳操作
# --------------------------------------------------------------------------
def shell_open(path: str) -> bool:
    try:
        os.startfile(path)  # type: ignore[attr-defined]
        return True
    except Exception:
        return False


def reveal_in_explorer(path: str) -> bool:
    """在资源管理器中定位文件/文件夹。"""
    if not IS_WINDOWS:
        return False
    try:
        path = os.path.abspath(path)
        if os.path.isdir(path):
            subprocess.Popen(["explorer", path])
        else:
            subprocess.Popen(["explorer", "/select,", path])
        return True
    except Exception:
        return False


def run_command(cmd: str) -> bool:
    """启动外部命令（例如卸载程序），不等待结束。"""
    try:
        subprocess.Popen(cmd, shell=False)
        return True
    except Exception:
        try:
            subprocess.Popen(cmd, shell=True)
            return True
        except Exception:
            return False


def elevate_self() -> bool:
    """通过 UAC 以管理员身份重新启动本程序（新实例使用独立端口）。"""
    if not IS_WINDOWS:
        return False
    if getattr(sys, "frozen", False):
        # 打包后的 exe：直接以管理员身份重新启动自己
        exe = sys.executable
        params = "--force-new"
    else:
        exe = sys.executable
        pythonw = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.isfile(pythonw):
            exe = pythonw
        app_py = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app.py")
        params = f'"{app_py}" --force-new'
    try:
        rc = shell32.ShellExecuteW(None, "runas", exe, params, None, 1)
        return int(rc) > 32
    except Exception:
        return False
