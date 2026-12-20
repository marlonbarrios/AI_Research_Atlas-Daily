#!/usr/bin/env python3
"""Local web server for AI Research Atlas.

Serves the generated site/ folder and adds a small JSON API used by the page:

    GET  /api/health                 -> {ok, app, time}
    GET  /api/stats                  -> download counts per category / topic
    POST /api/download {ids:[...]}   -> start a background PDF download job
    GET  /api/download/status?id=... -> job progress / result

Run it through ./serve.sh (PORT defaults to 8000, HOST to 127.0.0.1).
"""

from __future__ import annotations

import json
import os
import sys
import threading
import uuid
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import download_pdfs

ROOT = Path(__file__).resolve().parent
SITE_DIR = ROOT / "site"
HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8000"))
WORKERS = int(os.environ.get("ATLAS_WORKERS", "3"))
MAX_IDS = 400
MAX_BODY = 256 * 1024
MAX_JOBS = 80
MAX_FAILED_REPORTED = 60

JOBS: dict[str, dict] = {}
JOB_ORDER: list[str] = []
JOBS_LOCK = threading.Lock()


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _job_copy(job: dict) -> dict:
    out = dict(job)
    out["failed"] = list(job.get("failed") or [])
    return out


def _run_job(job_id: str, ids: list[str]) -> None:
    def on_progress(snap: dict) -> None:
        with JOBS_LOCK:
            job = JOBS.get(job_id)
            if not job:
                return
            job["completed"] = snap["completed"]
            job["downloaded"] = snap["downloaded"]
            job["skipped"] = snap["skipped"]
            job["failed"] = snap["failed"][:MAX_FAILED_REPORTED]
            job["failed_count"] = snap["failed_count"]
            job["last"] = snap["last"]

    try:
        catalog = download_pdfs.load_catalog()
        summary = download_pdfs.download_many(
            ids, catalog=catalog, workers=WORKERS, progress=on_progress
        )
        stats = download_pdfs.compute_stats(catalog=catalog)
        with JOBS_LOCK:
            job = JOBS.get(job_id)
            if job:
                job["completed"] = summary["completed"]
                job["downloaded"] = summary["downloaded"]
                job["skipped"] = summary["skipped"]
                job["failed"] = summary["failed"][:MAX_FAILED_REPORTED]
                job["failed_count"] = summary["failed_count"]
                job["stats"] = stats
                job["finished_at"] = now_iso()
                job["state"] = "done"
    except Exception as exc:  # noqa: BLE001
        with JOBS_LOCK:
            job = JOBS.get(job_id)
            if job:
                job["state"] = "error"
                job["error"] = f"{type(exc).__name__}: {exc}"
                job["finished_at"] = now_iso()


def start_job(ids: list[str]) -> dict:
    job_id = uuid.uuid4().hex[:12]
    job = {
        "id": job_id,
        "state": "running",
        "created_at": now_iso(),
        "started_at": now_iso(),
        "finished_at": None,
        "total": len(ids),
        "completed": 0,
        "downloaded": 0,
        "skipped": 0,
        "failed": [],
        "failed_count": 0,
        "last": None,
        "error": None,
        "stats": None,
    }
    with JOBS_LOCK:
        JOBS[job_id] = job
        JOB_ORDER.append(job_id)
        # prune the oldest finished jobs if the history grows too long
        while len(JOB_ORDER) > MAX_JOBS:
            old_id = JOB_ORDER[0]
            old = JOBS.get(old_id)
            if old and old.get("state") == "running":
                break
            JOB_ORDER.pop(0)
            JOBS.pop(old_id, None)
        snapshot = _job_copy(job)
    thread = threading.Thread(target=_run_job, args=(job_id, ids), daemon=True, name=f"atlas-dl-{job_id}")
    thread.start()
    return snapshot


class AtlasHandler(SimpleHTTPRequestHandler):
    server_version = "AtlasHTTP/1.0"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(SITE_DIR), **kwargs)

    def log_message(self, fmt, *args):  # keep static access quiet, log API calls
        if self.path.startswith("/api/"):
            sys.stderr.write(f"[atlas {now_iso()}] {fmt % args}\n")

    def end_headers(self):
        path = urlparse(self.path).path
        if not path.startswith("/api/") and (
            path == "/" or path.endswith(".json") or path.endswith(".html") or path.endswith("/")
        ):
            self.send_header("Cache-Control", "no-store")
        super().end_headers()

    # ---------- helpers ----------

    def _json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _api_stats(self) -> None:
        try:
            stats = download_pdfs.compute_stats()
        except Exception as exc:  # noqa: BLE001
            self._json(500, {"ok": False, "error": f"{type(exc).__name__}: {exc}"})
            return
        self._json(200, {"ok": True, **stats})

    def _api_status(self, parsed) -> None:
        qs = parse_qs(parsed.query)
        job_id = (qs.get("id") or [""])[0]
        with JOBS_LOCK:
            job = JOBS.get(job_id)
            snapshot = _job_copy(job) if job else None
        if not snapshot:
            self._json(404, {"ok": False, "error": "unknown job id"})
            return
        self._json(200, {"ok": True, "job": snapshot})

    def _api_download_start(self) -> None:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            self._json(400, {"ok": False, "error": "missing JSON body"})
            return
        if length > MAX_BODY:
            self._json(413, {"ok": False, "error": "request body is too large (max 400 ids)"})
            return
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            self._json(400, {"ok": False, "error": "invalid JSON body"})
            return
        ids = payload.get("ids") if isinstance(payload, dict) else None
        if not isinstance(ids, list) or not ids or not all(isinstance(v, str) and v.strip() for v in ids):
            self._json(400, {"ok": False, "error": "body must be {\"ids\": [\"2612.12345\", ...]}"})
            return
        if len(ids) > MAX_IDS:
            self._json(400, {"ok": False, "error": f"too many ids (max {MAX_IDS} per job)"})
            return
        job = start_job(ids)
        self._json(200, {"ok": True, "job": job["id"], "total": job["total"]})

    # ---------- HTTP verbs ----------

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/health":
            self._json(200, {"ok": True, "app": "ai-research-atlas", "time": now_iso()})
            return
        if parsed.path == "/api/stats":
            self._api_stats()
            return
        if parsed.path == "/api/download/status":
            self._api_status(parsed)
            return
        if parsed.path.startswith("/api/"):
            self._json(404, {"ok": False, "error": "unknown API endpoint"})
            return
        super().do_GET()

    def do_HEAD(self):
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/"):
            if parsed.path == "/api/health":
                self._json(200, {"ok": True, "app": "ai-research-atlas", "time": now_iso()})
            else:
                self._json(404, {"ok": False, "error": "unknown API endpoint"})
            return
        super().do_HEAD()

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/download":
            self._api_download_start()
            return
        if parsed.path.startswith("/api/"):
            self._json(404, {"ok": False, "error": "unknown API endpoint"})
            return
        self._json(405, {"ok": False, "error": "method not allowed"})


class AtlasServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main() -> int:
    if not (SITE_DIR / "index.html").exists():
        print("site/index.html not found — run build_graph.py first.", file=sys.stderr)
        return 1
    download_pdfs.DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
    try:
        server = AtlasServer((HOST, PORT), AtlasHandler)
    except OSError as exc:
        print(f"Could not listen on {HOST}:{PORT}: {exc}", file=sys.stderr)
        return 1
    print(f"AI Research Atlas → http://localhost:{PORT}", flush=True)
    print(f"  serving {SITE_DIR}", flush=True)
    print(f"  PDF downloads → {download_pdfs.DOWNLOADS_DIR}  (Ctrl-C to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
