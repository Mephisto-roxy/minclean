"""本地 HTTP 服务：静态页面 + JSON API + 后台任务。"""
from __future__ import annotations

import json
import mimetypes
import os
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from . import APP_NAME, APP_VERSION, bigfiles, core, diskmap, duplicates, stale, startup, winapi
from .rules import RuleSet

_rules_lock = threading.Lock()
_rules: RuleSet | None = None


def get_rules() -> RuleSet:
    global _rules
    with _rules_lock:
        if _rules is None:
            _rules = RuleSet.load(core.RULES_FILE)
        return _rules


# --------------------------------------------------------------------------
# 后台任务
# --------------------------------------------------------------------------
class Job:
    def __init__(self, kind: str):
        self.id = uuid.uuid4().hex[:12]
        self.kind = kind
        self.status = "running"  # running | done | error | cancelled
        self.progress = {"label": "准备中…", "done": None, "total": None}
        self.result = None
        self.error = None
        self.cancel = threading.Event()
        self.started = time.time()

    def set_progress(self, label, done=None, total=None):
        p = {"label": label, "done": done, "total": total}
        if done is not None and total:
            p["pct"] = round(min(100.0, done * 100.0 / total), 1)
        self.progress = p

    def snapshot(self):
        return {
            "id": self.id,
            "kind": self.kind,
            "status": self.status,
            "progress": self.progress,
            "result": self.result,
            "error": self.error,
        }


_jobs: dict[str, Job] = {}
_jobs_lock = threading.Lock()


def start_job(kind: str, fn) -> Job:
    job = Job(kind)
    with _jobs_lock:
        finished = [k for k, v in _jobs.items() if v.status != "running"]
        if len(finished) > 30:
            for k in finished[: len(finished) - 30]:
                _jobs.pop(k, None)
        _jobs[job.id] = job

    def runner():
        try:
            res = fn(job)
            if job.cancel.is_set():
                job.status = "cancelled"
            else:
                job.result = res
                job.status = "done"
        except Exception as exc:  # noqa: BLE001
            job.status = "error"
            job.error = f"{type(exc).__name__}: {exc}"

    threading.Thread(target=runner, daemon=True).start()
    return job


def _job_junk_scan(job: Job):
    return get_rules().scan(progress=job.set_progress)


def _job_junk_clean(job: Job, ids: list):
    res = get_rules().clean(ids, progress=job.set_progress)
    detail = "、".join(i["title"] for i in res["items"][:6])
    core.add_history("垃圾清理", res["freed"], res["deleted"], detail)
    return res


def _job_big_scan(job: Job, roots, min_mb):
    min_size = int(float(min_mb) * 1024 * 1024)
    return bigfiles.scan(roots, min_size, progress=job.set_progress, cancel=job.cancel)


def _job_dup_scan(job: Job, roots, min_mb):
    min_size = int(float(min_mb) * 1024 * 1024)
    return duplicates.scan(roots, min_size, progress=job.set_progress, cancel=job.cancel)


def _job_disk_scan(job: Job, path, depth):
    return diskmap.scan(path, depth=depth, progress=job.set_progress, cancel=job.cancel)


def _job_stale_scan(job: Job, roots, days, min_mb):
    min_size = int(float(min_mb) * 1024 * 1024)
    return stale.scan(roots, days=int(days), min_size=min_size, progress=job.set_progress, cancel=job.cancel)


JOB_TYPES = {
    "junk_scan": lambda job, p: _job_junk_scan(job),
    "junk_clean": lambda job, p: _job_junk_clean(job, p.get("ids") or []),
    "big_scan": lambda job, p: _job_big_scan(job, p.get("roots") or [], p.get("min_mb", 50)),
    "dup_scan": lambda job, p: _job_dup_scan(job, p.get("roots") or [], p.get("min_mb", 1)),
    "disk_scan": lambda job, p: _job_disk_scan(job, p.get("path") or "C:\\", int(p.get("depth", 2))),
    "stale_scan": lambda job, p: _job_stale_scan(job, p.get("roots") or [], p.get("days", 365), p.get("min_mb", 10)),
}


# --------------------------------------------------------------------------
# HTTP 处理
# --------------------------------------------------------------------------
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".json": "application/json; charset=utf-8",
}


class Handler(BaseHTTPRequestHandler):
    server_version = "MinClean/" + APP_VERSION
    protocol_version = "HTTP/1.1"

    # -- 基础输出 -----------------------------------------------------------
    def log_message(self, fmt, *args):  # 静默日志
        pass

    def _send_json(self, obj, status: int = 200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass

    def _send_file(self, path: str):
        try:
            with open(path, "rb") as fh:
                body = fh.read()
        except OSError:
            self._send_json({"error": "not found"}, 404)
            return
        ext = os.path.splitext(path)[1].lower()
        ctype = CONTENT_TYPES.get(ext) or mimetypes.guess_type(path)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass

    def _read_body(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0 or length > 8 * 1024 * 1024:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    # -- GET ---------------------------------------------------------------
    def do_GET(self):
        self.server.last_request = time.time()  # type: ignore[attr-defined]
        path = urlparse(self.path).path
        try:
            if path in ("/", "/index.html"):
                self._send_file(os.path.join(core.WEB_DIR, "index.html"))
            elif path.startswith("/static/"):
                rel = path[len("/static/"):].replace("/", os.sep)
                full = os.path.normpath(os.path.join(core.WEB_DIR, rel))
                if not full.startswith(os.path.normpath(core.WEB_DIR) + os.sep):
                    self._send_json({"error": "forbidden"}, 403)
                else:
                    self._send_file(full)
            elif path == "/api/ping":
                self._send_json({"ok": True, "app": APP_NAME, "version": APP_VERSION})
            elif path == "/api/overview":
                self._send_json(self._overview())
            elif path.startswith("/api/job/"):
                job_id = path[len("/api/job/"):].strip("/")
                with _jobs_lock:
                    job = _jobs.get(job_id)
                if not job:
                    self._send_json({"error": "任务不存在"}, 404)
                else:
                    self._send_json(job.snapshot())
            elif path == "/api/startup":
                self._send_json({"items": startup.list_startup()})
            elif path == "/api/apps":
                self._send_json({"items": startup.list_apps()})
            elif path == "/api/history":
                self._send_json({"items": core.get_history(40)})
            elif path == "/api/rules":
                rs = get_rules()
                self._send_json(
                    {
                        "stats": rs.stats(),
                        "filters": list(rs.filters.values()),
                        "categories": [
                            {
                                "title": c.get("title"),
                                "tips": c.get("tips"),
                                "items": [
                                    {
                                        "id": str(i.get("id")),
                                        "title": i.get("title"),
                                        "tips": i.get("tips"),
                                        "recommend": bool(i.get("recommend")),
                                        "paths": [p.get("value") for p in i.get("paths", [])],
                                    }
                                    for i in c.get("items", [])
                                ],
                            }
                            for c in rs.categories
                        ],
                    }
                )
            else:
                self._send_json({"error": "not found"}, 404)
        except Exception as exc:  # noqa: BLE001
            self._send_json({"error": f"{type(exc).__name__}: {exc}"}, 500)

    def _overview(self) -> dict:
        return {
            "app": {"name": APP_NAME, "version": APP_VERSION},
            "admin": winapi.is_admin(),
            "cpu": winapi.get_cpu_usage(),
            "memory": winapi.get_memory_status(),
            "disks": winapi.get_disks(),
            "recycle": winapi.query_recycle_bin(),
            "rules": get_rules().stats(),
            "uptime": winapi.get_uptime(),
            "data_dir": core.DATA_DIR,
            "home": os.path.expanduser("~"),
            "localappdata": os.environ.get("LOCALAPPDATA", ""),
            "user_folders": stale.user_folders(),
        }

    # -- POST --------------------------------------------------------------
    def do_POST(self):
        self.server.last_request = time.time()  # type: ignore[attr-defined]
        path = urlparse(self.path).path
        body = self._read_body()
        try:
            if path == "/api/job/start":
                kind = body.get("type")
                if kind not in JOB_TYPES:
                    self._send_json({"error": "未知任务类型"}, 400)
                    return
                job = start_job(kind, lambda j: JOB_TYPES[kind](j, body.get("params") or {}))
                self._send_json({"job_id": job.id})
            elif path.startswith("/api/job/") and path.endswith("/cancel"):
                job_id = path[len("/api/job/"): -len("/cancel")].strip("/")
                with _jobs_lock:
                    job = _jobs.get(job_id)
                if job:
                    job.cancel.set()
                    self._send_json({"ok": True})
                else:
                    self._send_json({"ok": False, "error": "任务不存在"}, 404)
            elif path in ("/api/bigfiles/delete", "/api/duplicates/delete", "/api/stale/delete"):
                res = bigfiles.delete_files(
                    body.get("paths") or [], recycle=bool(body.get("recycle", True)), items=body.get("items")
                )
                if res.get("ok"):
                    kind = "大文件清理" if path.startswith("/api/bigfiles") else "旧文件清理" if path.startswith("/api/stale") else "重复文件清理"
                    core.add_history(kind, res.get("freed", 0) or res.get("size", 0), res.get("ok", 0), "")
                self._send_json(res)
            elif path == "/api/startup/toggle":
                res = startup.toggle_startup(str(body.get("id", "")), bool(body.get("enable")))
                self._send_json(res)
            elif path == "/api/apps/uninstall":
                res = startup.uninstall(str(body.get("id", "")))
                self._send_json(res)
            elif path == "/api/memory/clean":
                before = winapi.get_memory_status()
                res = winapi.empty_working_sets()
                time.sleep(0.3)
                after = winapi.get_memory_status()
                freed = max(0, before["used"] - after["used"])
                core.add_history("内存释放", freed, res["ok"], f"整理了 {res['ok']} 个进程的工作集")
                self._send_json({"before": before, "after": after, "freed": freed, **res})
            elif path == "/api/open":
                target = str(body.get("path", ""))
                if body.get("reveal"):
                    ok = winapi.reveal_in_explorer(target)
                else:
                    ok = winapi.shell_open(target)
                self._send_json({"ok": ok})
            elif path == "/api/elevate":
                ok = winapi.elevate_self()
                self._send_json({"ok": ok, "message": "已请求管理员权限" if ok else "提权失败"})
                if ok:
                    stop = getattr(self.server, "stop_callback", None)

                    def _later():
                        time.sleep(1.5)
                        if stop:
                            stop()

                    threading.Thread(target=_later, daemon=True).start()
            elif path == "/api/shutdown":
                self._send_json({"ok": True})
                stop = getattr(self.server, "stop_callback", None)
                if stop:
                    threading.Thread(target=stop, daemon=True).start()
            else:
                self._send_json({"error": "not found"}, 404)
        except Exception as exc:  # noqa: BLE001
            self._send_json({"error": f"{type(exc).__name__}: {exc}"}, 500)


def create_server(port: int, stop_callback=None) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    httpd.daemon_threads = True
    httpd.stop_callback = stop_callback  # type: ignore[attr-defined]
    httpd.last_request = time.time()  # type: ignore[attr-defined]
    return httpd
