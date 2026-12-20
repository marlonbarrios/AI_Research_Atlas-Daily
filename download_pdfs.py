#!/usr/bin/env python3
"""Download arXiv PDFs for archived papers.

Used by serve.py for the in-app Download buttons and runnable directly as a CLI
fallback:

    python3 download_pdfs.py --id 2612.29329
    python3 download_pdfs.py --day 2026-12-19 --topic "LLMs & Foundation Models"
    python3 download_pdfs.py --all --limit 20
    python3 download_pdfs.py --stats

Files are saved as downloads/<arxiv_id>.pdf; existing files are skipped. A
ledger (downloads/ledger.json) records metadata so the site can report download
counts per category and topic ("most downloaded category").
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SITE_DIR = ROOT / "site"
DAYS_DIR = SITE_DIR / "data" / "days"
DOWNLOADS_DIR = ROOT / "downloads"
LEDGER_PATH = DOWNLOADS_DIR / "ledger.json"

USER_AGENT = "ai-research-atlas/1.0 (personal research visualizer; PDF downloader)"
PDF_URL = "https://arxiv.org/pdf/{id}"
ID_RE = re.compile(r"^(?:\d{4}\.\d{4,5}|[a-z][a-z\-]*(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?$")
RETRYABLE_HTTP = {403, 408, 429, 500, 502, 503, 504}
MAX_PDF_BYTES = 300 * 1024 * 1024
_LEDGER_LOCK = threading.Lock()


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def normalize_id(value: object) -> str | None:
    """Return a clean arXiv id (e.g. 2612.29329) or None if it is not valid."""
    if not isinstance(value, str):
        return None
    s = value.strip()
    for prefix in ("arxiv:", "p:"):
        if s.lower().startswith(prefix):
            s = s[len(prefix):]
    s = s.replace("https://arxiv.org/abs/", "").replace("https://arxiv.org/pdf/", "")
    s = s.strip().strip("/")
    if not ID_RE.match(s):
        return None
    return s


def safe_name(arxiv_id: str) -> str:
    return arxiv_id.replace("/", "_") + ".pdf"


def load_snapshot(day: str | None = None, path: Path | None = None) -> dict:
    if path is not None:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    if day:
        p = DAYS_DIR / f"{day}.json"
        if not p.exists():
            raise FileNotFoundError(f"no snapshot for {day} at {p}")
        return json.loads(p.read_text(encoding="utf-8"))
    manifest_path = SITE_DIR / "data" / "manifest.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        latest = manifest.get("latest")
        if latest and (DAYS_DIR / f"{latest}.json").exists():
            return json.loads((DAYS_DIR / f"{latest}.json").read_text(encoding="utf-8"))
    latest_path = SITE_DIR / "data" / "latest.json"
    if latest_path.exists():
        return json.loads(latest_path.read_text(encoding="utf-8"))
    raise FileNotFoundError("no built snapshot found; run build_graph.py first")


def catalog_from_snapshot(snapshot: dict) -> dict[str, dict]:
    catalog: dict[str, dict] = {}
    for node in snapshot.get("nodes", []):
        if node.get("type") != "paper":
            continue
        arxiv_id = normalize_id(node.get("arxiv_id"))
        if not arxiv_id:
            continue
        catalog[arxiv_id] = {
            "id": arxiv_id,
            "title": node.get("title") or node.get("label") or "",
            "categories": node.get("categories") or [],
            "groups": node.get("groups") or [],
            "tags": node.get("tags") or [],
            "primary_tag": node.get("primary_tag") or "",
            "published": node.get("published") or "",
            "pdf_url": node.get("pdf_url") or PDF_URL.format(id=arxiv_id),
            "arxiv_url": node.get("arxiv_url") or f"https://arxiv.org/abs/{arxiv_id}",
        }
    return catalog


def load_catalog() -> dict[str, dict]:
    return catalog_from_snapshot(load_snapshot())


def load_ledger(path: Path | None = None) -> dict:
    p = path or LEDGER_PATH
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("downloads"), dict):
            return data
    except Exception:
        pass
    return {"updated_at": None, "downloads": {}}


def save_ledger(ledger: dict, path: Path | None = None) -> None:
    p = path or LEDGER_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    ledger["updated_at"] = now_iso()
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(ledger, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def record_download(out_dir: Path, arxiv_id: str, info: dict | None, source: str = "downloaded") -> None:
    """Add/refresh one entry in downloads/ledger.json (thread-safe, cross-job safe)."""
    ledger_path = out_dir / "ledger.json"
    target = out_dir / safe_name(arxiv_id)
    meta = info or {}
    with _LEDGER_LOCK:
        ledger = load_ledger(ledger_path)
        entry = {
            "id": arxiv_id,
            "file": target.name,
            "bytes": target.stat().st_size if target.exists() else 0,
            "downloaded_at": now_iso(),
            "title": meta.get("title", ""),
            "categories": meta.get("categories", []),
            "groups": meta.get("groups", []),
            "tags": meta.get("tags", []),
            "primary_tag": meta.get("primary_tag", ""),
            "published": meta.get("published", ""),
            "source": source,
        }
        old = ledger["downloads"].get(arxiv_id)
        if old and source == "existing":
            # keep the original timestamp/title when we already know this download
            entry["downloaded_at"] = old.get("downloaded_at") or entry["downloaded_at"]
            entry["source"] = old.get("source") or "existing"
            for key in ("title", "categories", "groups", "tags", "primary_tag", "published"):
                if not entry[key] and old.get(key):
                    entry[key] = old[key]
        ledger["downloads"][arxiv_id] = entry
        save_ledger(ledger, ledger_path)


def download_one(arxiv_id: str, out_dir: Path, catalog: dict[str, dict],
                 timeout: float = 60, retries: int = 2, delay: float = 0.35) -> dict:
    target = out_dir / safe_name(arxiv_id)
    info = catalog.get(arxiv_id)
    if target.exists() and target.stat().st_size > 0:
        record_download(out_dir, arxiv_id, info, source="existing")
        return {"id": arxiv_id, "status": "skipped", "bytes": target.stat().st_size}

    url = (info or {}).get("pdf_url") or PDF_URL.format(id=arxiv_id)
    last_err = "download failed"
    attempts = max(0, int(retries)) + 1
    for attempt in range(attempts):
        part = target.with_suffix(".pdf.part")
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/pdf,*/*;q=0.8",
            })
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = getattr(resp, "status", 200)
                if status != 200:
                    raise urllib.error.HTTPError(url, status, f"HTTP {status}", resp.headers, None)
                first = resp.read(65536)
                if not first.lstrip()[:5].startswith(b"%PDF"):
                    ctype = resp.headers.get("Content-Type", "unknown")
                    raise ValueError(f"response is not a PDF (content-type {ctype})")
                size = len(first)
                with part.open("wb") as fh:
                    fh.write(first)
                    while True:
                        chunk = resp.read(262144)
                        if not chunk:
                            break
                        size += len(chunk)
                        if size > MAX_PDF_BYTES:
                            raise ValueError("PDF is larger than 300 MB")
                        fh.write(chunk)
                if size < 1024:
                    raise ValueError("downloaded file is suspiciously small")
                os.replace(part, target)
            record_download(out_dir, arxiv_id, info, source="downloaded")
            if delay:
                time.sleep(delay)
            return {"id": arxiv_id, "status": "downloaded", "bytes": size}
        except Exception as exc:  # noqa: BLE001
            try:
                part.unlink()
            except OSError:
                pass
            retryable = isinstance(exc, (urllib.error.URLError, TimeoutError, ConnectionError, ValueError))
            code = getattr(exc, "code", None)
            if isinstance(code, int) and code in RETRYABLE_HTTP:
                retryable = True
            elif isinstance(code, int):
                retryable = False
            last_err = f"{type(exc).__name__}: {exc}" if not isinstance(exc, urllib.error.HTTPError) else f"HTTP {exc.code} {exc.reason}"
            if attempt + 1 < attempts and retryable:
                time.sleep(min(8.0, 1.5 * (attempt + 1)))
                continue
            break
    return {"id": arxiv_id, "status": "failed", "error": last_err}


def download_many(ids: list[str], out_dir: Path | None = None, workers: int = 3,
                  delay: float = 0.35, progress=None, timeout: float = 60,
                  retries: int = 2, catalog: dict[str, dict] | None = None) -> dict:
    """Download PDFs concurrently. progress(snapshot) is called after each item."""
    out = Path(out_dir) if out_dir else DOWNLOADS_DIR
    out.mkdir(parents=True, exist_ok=True)
    catalog = catalog if catalog is not None else load_catalog()

    clean: list[str] = []
    seen: set[str] = set()
    failed: list[dict] = []
    for raw in ids or []:
        norm = normalize_id(raw)
        if not norm:
            failed.append({"id": str(raw), "error": "invalid arXiv id"})
            continue
        if norm in seen:
            continue
        seen.add(norm)
        clean.append(norm)

    total = len(clean) + len(failed)
    counts = {"completed": len(failed), "total": total, "downloaded": 0, "skipped": 0,
              "failed_count": len(failed), "last": None}
    state_lock = threading.Lock()

    def emit(last: dict | None) -> None:
        if progress is None:
            return
        with state_lock:
            snap = {
                "completed": counts["completed"], "total": counts["total"],
                "downloaded": counts["downloaded"], "skipped": counts["skipped"],
                "failed": list(failed), "failed_count": counts["failed_count"],
                "last": last,
            }
        try:
            progress(snap)
        except Exception:  # noqa: BLE001 - progress callbacks must never break downloads
            pass

    if failed:
        emit(None)

    def work(arxiv_id: str) -> dict:
        return download_one(arxiv_id, out, catalog, timeout=timeout, retries=retries, delay=delay)

    if clean:
        max_workers = max(1, min(int(workers or 1), 8, len(clean)))
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = [pool.submit(work, arxiv_id) for arxiv_id in clean]
            for fut in as_completed(futures):
                try:
                    res = fut.result()
                except Exception as exc:  # noqa: BLE001
                    res = {"id": "unknown", "status": "failed", "error": f"{type(exc).__name__}: {exc}"}
                with state_lock:
                    counts["completed"] += 1
                    if res["status"] == "downloaded":
                        counts["downloaded"] += 1
                    elif res["status"] == "skipped":
                        counts["skipped"] += 1
                    else:
                        counts["failed_count"] += 1
                        failed.append({"id": res.get("id", "?"), "error": res.get("error", "download failed")})
                    last = {"id": res.get("id"), "status": res.get("status"), "error": res.get("error")}
                emit(last)

    return {
        "total": total,
        "completed": counts["completed"],
        "downloaded": counts["downloaded"],
        "skipped": counts["skipped"],
        "failed": failed,
        "failed_count": counts["failed_count"],
        "out_dir": str(out),
    }


def compute_stats(catalog: dict[str, dict] | None = None, out_dir: Path | None = None) -> dict:
    """Download counts computed from the PDFs actually present in downloads/."""
    out = Path(out_dir) if out_dir else DOWNLOADS_DIR
    catalog = catalog if catalog is not None else load_catalog()
    ledger = load_ledger(out / "ledger.json")
    by_group: dict[str, int] = {}
    by_tag: dict[str, int] = {}
    total_files = 0
    total_bytes = 0
    files: list[dict] = []
    items: list[tuple[str, Path]] = []
    if out.exists():
        for path in sorted(out.glob("*.pdf")):
            if path.is_file() and path.stat().st_size > 0:
                items.append((path.stem, path))
    for stem, path in items:
        arxiv_id = stem.replace("_", "/") if stem not in catalog else stem
        if arxiv_id not in catalog and normalize_id(stem):
            arxiv_id = stem  # ledger-only download (e.g. CLI --id outside the snapshot)
        info = catalog.get(arxiv_id) or ledger.get("downloads", {}).get(arxiv_id) or {}
        size = path.stat().st_size
        total_files += 1
        total_bytes += size
        groups = info.get("groups") or []
        tags = info.get("tags") or []
        for gid in groups:
            by_group[gid] = by_group.get(gid, 0) + 1
        for tag in tags:
            by_tag[tag] = by_tag.get(tag, 0) + 1
        files.append({"id": arxiv_id, "bytes": size, "groups": groups, "tags": tags})
    top_group = max(by_group.items(), key=lambda kv: (kv[1], kv[0]))[0] if by_group else None
    top_tag = max(by_tag.items(), key=lambda kv: (kv[1], kv[0]))[0] if by_tag else None
    return {
        "generated_at": now_iso(),
        "catalog_papers": len(catalog),
        "total_files": total_files,
        "total_bytes": total_bytes,
        "by_group": dict(sorted(by_group.items(), key=lambda kv: (-kv[1], kv[0]))),
        "by_tag": dict(sorted(by_tag.items(), key=lambda kv: (-kv[1], kv[0]))),
        "top_group": top_group,
        "top_group_count": by_group.get(top_group, 0) if top_group else 0,
        "top_tag": top_tag,
        "top_tag_count": by_tag.get(top_tag, 0) if top_tag else 0,
        "files": files[:500],
    }


def select_ids(snapshot: dict, topic: str | None = None, group: str | None = None,
               search: str | None = None, all_papers: bool = False) -> list[str]:
    ids: list[str] = []
    topic_l = (topic or "").strip().lower()
    group_l = (group or "").strip().lower()
    search_l = (search or "").strip().lower()
    for node in snapshot.get("nodes", []):
        if node.get("type") != "paper":
            continue
        arxiv_id = normalize_id(node.get("arxiv_id"))
        if not arxiv_id:
            continue
        if topic_l and not any(t.lower() == topic_l for t in node.get("tags", [])):
            continue
        if group_l and not any(g.lower() == group_l for g in node.get("groups", [])):
            continue
        if search_l:
            hay = " ".join([
                node.get("title", ""), node.get("abstract", ""), " ".join(node.get("authors", [])),
                " ".join(node.get("tags", [])), arxiv_id,
            ]).lower()
            if search_l not in hay:
                continue
        ids.append(arxiv_id)
    return ids


def main() -> int:
    parser = argparse.ArgumentParser(description="Download arXiv PDFs for AI Research Atlas papers.")
    parser.add_argument("--id", dest="ids", action="append", default=[], help="arXiv id to download (repeatable)")
    parser.add_argument("--all", action="store_true", help="select every paper in the snapshot")
    parser.add_argument("--day", default=None, help="snapshot date (default: latest built snapshot)")
    parser.add_argument("--input", type=Path, default=None, help="explicit graph JSON to select from")
    parser.add_argument("--topic", default=None, help="only papers tagged with this topic")
    parser.add_argument("--group", default=None, help="only papers in this category group (e.g. cs.LG)")
    parser.add_argument("--search", default=None, help="only papers whose text/abstract contains this")
    parser.add_argument("--limit", type=int, default=None, help="maximum number of papers to download")
    parser.add_argument("--out", type=Path, default=DOWNLOADS_DIR, help="output folder (default: downloads/)")
    parser.add_argument("--workers", type=int, default=3, help="parallel downloads (default: 3)")
    parser.add_argument("--delay", type=float, default=0.35, help="seconds to wait after each request")
    parser.add_argument("--stats", action="store_true", help="print download statistics as JSON and exit")
    args = parser.parse_args()

    if args.stats:
        print(json.dumps(compute_stats(out_dir=args.out), ensure_ascii=False, indent=2))
        return 0

    snapshot = load_snapshot(day=args.day, path=args.input)
    catalog = catalog_from_snapshot(snapshot)
    if args.ids and not (args.all or args.topic or args.group or args.search):
        ids = list(args.ids)
    elif args.all or args.topic or args.group or args.search:
        ids = select_ids(snapshot, topic=args.topic, group=args.group, search=args.search, all_papers=args.all)
    else:
        parser.error("choose papers with --id, --all, --topic, --group or --search (or use --stats)")
    if args.limit is not None:
        ids = ids[:max(0, args.limit)]
    if not ids:
        print("No papers selected.", file=sys.stderr)
        return 1

    seen_last: dict = {}

    def on_progress(snap: dict) -> None:
        last = snap.get("last")
        if not last or last == seen_last.get("last"):
            return
        seen_last["last"] = last
        status = last.get("status")
        if status == "failed":
            detail = f" ({last.get('error')})"
        else:
            detail = ""
        print(f"[{snap['completed']}/{snap['total']}] {status} {last.get('id')}{detail}", flush=True)

    print(f"Downloading {len(ids)} PDF(s) to {args.out} ...")
    summary = download_many(ids, out_dir=args.out, workers=args.workers, delay=args.delay,
                            progress=on_progress, catalog=catalog)
    stats = compute_stats(catalog=catalog, out_dir=args.out)
    print(f"Done: {summary['downloaded']} downloaded, {summary['skipped']} already saved, "
          f"{summary['failed_count']} failed.")
    for fail in summary["failed"][:10]:
        print(f"  ! {fail['id']}: {fail['error']}")
    if stats["total_files"]:
        print(f"downloads/: {stats['total_files']} PDF(s), {stats['total_bytes'] / 1048576:.1f} MB")
        if stats.get("top_group"):
            print(f"  most downloaded category: {stats['top_group']} ({stats['top_group_count']})")
        if stats.get("top_tag"):
            print(f"  most downloaded topic: {stats['top_tag']} ({stats['top_tag_count']})")
    return 0 if summary["failed_count"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
