#!/usr/bin/env python
"""极简清理 Windows 版 —— 启动入口。

用法：
    python app.py               启动服务并用 Edge 应用窗口打开界面
    python app.py --no-window   只启动本地服务（调试/测试用）
    python app.py --port 8765   指定端口
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import threading
import time
import webbrowser
from urllib.request import urlopen

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from server import APP_NAME, APP_VERSION, core, httpd  # noqa: E402

DEFAULT_PORT = 8765


def _browser_candidates() -> list[str]:
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    local = os.environ.get("LOCALAPPDATA", "")
    return [
        os.path.join(pf86, r"Microsoft\Edge\Application\msedge.exe"),
        os.path.join(pf, r"Microsoft\Edge\Application\msedge.exe"),
        os.path.join(local, r"Microsoft\Edge\Application\msedge.exe"),
        os.path.join(pf, r"Google\Chrome\Application\chrome.exe"),
        os.path.join(pf86, r"Google\Chrome\Application\chrome.exe"),
        os.path.join(local, r"Google\Chrome\Application\chrome.exe"),
    ]


def find_browser() -> str | None:
    for path in _browser_candidates():
        if path and os.path.isfile(path):
            return path
    return None


def ping(port: int) -> bool:
    try:
        with urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=0.7) as resp:
            return resp.status == 200
    except Exception:
        return False


def open_window(port: int) -> None:
    url = f"http://127.0.0.1:{port}/"
    exe = find_browser()
    if exe:
        profile = os.path.join(core.DATA_DIR, "window_profile")
        args = [
            exe,
            f"--app={url}",
            "--window-size=1240,820",
            f"--user-data-dir={profile}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            "--disable-sync",
            "--disable-background-mode",
            "--disk-cache-size=1",
            "--disable-features=Translate,msEdgeSidebarV2,msEdgeShoppingAssistant,msEdgeFirstRunExperience",
        ]
        try:
            subprocess.Popen(args, close_fds=True)
            return
        except Exception:
            pass
    webbrowser.open(url)


def pick_port(preferred: int, skip_ping: bool = False) -> int:
    for port in range(preferred, preferred + 30):
        # 已有本程序在运行
        if not skip_ping and ping(port):
            return -port
        import socket

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.2)
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    raise RuntimeError("找不到可用端口")


def main() -> int:
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--no-window", action="store_true", help="只启动服务，不打开窗口")
    parser.add_argument("--force-new", action="store_true", help="忽略已运行实例，强制启动新实例")
    args = parser.parse_args()

    port = pick_port(args.port, skip_ping=args.force_new)
    if port < 0:  # 已有实例在跑，直接开窗口
        if not args.no_window:
            open_window(-port)
        return 0

    stop_event = threading.Event()

    def request_stop():
        stop_event.set()

    httpd_server = httpd.create_server(port, stop_callback=request_stop)
    t = threading.Thread(target=httpd_server.serve_forever, daemon=True)
    t.start()

    def watchdog():
        # 页面关闭后前端轮询停止；作为兜底，长时间没有任何请求也自动退出。
        # 打包成 exe 后窗口一关就尽快退出进程，源码运行留长一点方便调试。
        default_idle = "12" if getattr(sys, "frozen", False) else "120"
        idle_timeout = float(os.environ.get("LEMON_IDLE_TIMEOUT", default_idle))
        while not stop_event.wait(5):
            last = getattr(httpd_server, "last_request", time.time())
            if time.time() - last > idle_timeout:
                stop_event.set()
                break

    threading.Thread(target=watchdog, daemon=True).start()

    print(f"{APP_NAME} v{APP_VERSION} 已启动：http://127.0.0.1:{port}/")
    if not args.no_window:
        open_window(port)
    try:
        while not stop_event.wait(0.5):
            pass
    except KeyboardInterrupt:
        pass
    httpd_server.shutdown()
    httpd_server.server_close()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:
        import traceback

        try:
            with open(os.path.join(core.DATA_DIR, "error.log"), "a", encoding="utf-8") as fh:
                fh.write(time.strftime("[%Y-%m-%d %H:%M:%S]\n") + traceback.format_exc() + "\n")
        except Exception:
            pass
        raise
