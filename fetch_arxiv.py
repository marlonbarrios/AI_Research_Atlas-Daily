#!/usr/bin/env python3
"""Fetch the most recent arXiv papers for the configured categories.

Uses only the Python standard library. Output is written to:
    data/raw/papers-YYYY-MM-DD.json   (one snapshot per local day)
    data/raw/latest.json              (copy of the most recent successful fetch)
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RAW_DIR = ROOT / "data" / "raw"

ATOM = "http://www.w3.org/2005/Atom"
ARXIV = "http://arxiv.org/schemas/atom"
NS = {"atom": ATOM, "arxiv": ARXIV}

ID_RE = re.compile(r"/abs/(.+?)(?:v\d+)?$")
WS_RE = re.compile(r"\s+")


def clean(text: str | None) -> str:
    return WS_RE.sub(" ", (text or "")).strip()


def local_date() -> str:
    return datetime.now().astimezone().strftime("%Y-%m-%d")


def write_json_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def build_url(api_url: str, query: str, start: int, count: int) -> str:
    params = {
        "search_query": query,
        "start": start,
        "max_results": count,
        "sortBy": "submittedDate",
        "sortOrder": "descending",
    }
    return f"{api_url}?{urllib.parse.urlencode(params)}"


def fetch_xml(url: str, request_cfg: dict, deadline: float | None = None) -> bytes:
    retries = int(request_cfg.get("retries", 3))
    timeout = float(request_cfg.get("timeout_seconds", 30))
    headers = {"User-Agent": request_cfg.get("user_agent", "ai-research-atlas/1.0")}
    last_error: Exception | None = None

    for attempt in range(1, retries + 1):
        remaining = None if deadline is None else deadline - time.time()
        if remaining is not None and remaining <= 5:
            raise RuntimeError("time budget exhausted before request")
        attempt_timeout = timeout if remaining is None else min(timeout, remaining)
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=attempt_timeout) as resp:
                data = resp.read()
            if not data.lstrip().startswith(b"<?xml") and b"<feed" not in data[:2000]:
                raise ValueError("response is not an Atom feed")
            return data
        except Exception as exc:  # noqa: BLE001 - network/parse errors should be retried
            last_error = exc
            if attempt < retries:
                wait = min(45, 5 * (2 ** (attempt - 1)))
                if deadline is not None:
                    wait = min(wait, deadline - time.time() - 5)
                    if wait <= 0:
                        break
                print(f"  ! request failed ({exc}); retrying in {wait:.0f}s [{attempt}/{retries}]", flush=True)
                time.sleep(wait)
    raise RuntimeError(f"request failed after {retries} attempts: {last_error}")


def parse_entry(entry: ET.Element, group_id: str) -> dict | None:
    raw_id = clean(entry.findtext("atom:id", namespaces=NS))
    match = ID_RE.search(raw_id)
    if not match:
        return None
    base_id = match.group(1)
    title = clean(entry.findtext("atom:title", namespaces=NS))
    if not title:
        return None

    authors = [clean(a.findtext("atom:name", namespaces=NS)) for a in entry.findall("atom:author", NS)]
    categories = [c.get("term", "") for c in entry.findall("atom:category", NS) if c.get("term")]
    primary_el = entry.find("arxiv:primary_category", NS)
    primary = primary_el.get("term", "") if primary_el is not None else (categories[0] if categories else "")

    link_abs = f"https://arxiv.org/abs/{base_id}"
    link_pdf = f"https://arxiv.org/pdf/{base_id}"
    for link in entry.findall("atom:link", NS):
        href = link.get("href", "")
        if link.get("title") == "pdf" and href:
            link_pdf = href.replace("http://", "https://")
        elif link.get("rel") == "alternate" and href:
            link_abs = href.replace("http://", "https://")

    journal_doi = clean(entry.findtext("arxiv:doi", namespaces=NS)) or None
    arxiv_doi = f"10.48550/arXiv.{base_id}"

    return {
        "id": base_id,
        "title": title,
        "abstract": clean(entry.findtext("atom:summary", namespaces=NS)),
        "authors": [a for a in authors if a],
        "categories": categories,
        "primary_category": primary,
        "published": clean(entry.findtext("atom:published", namespaces=NS)),
        "updated": clean(entry.findtext("atom:updated", namespaces=NS)),
        "comment": clean(entry.findtext("arxiv:comment", namespaces=NS)) or None,
        "journal_ref": clean(entry.findtext("arxiv:journal_ref", namespaces=NS)) or None,
        "doi": journal_doi or arxiv_doi,
        "doi_url": f"https://doi.org/{journal_doi or arxiv_doi}",
        "doi_is_arxiv": journal_doi is None,
        "abs_url": link_abs,
        "pdf_url": link_pdf,
        "found_in": [group_id],
    }


def fetch_group(cat: dict, request_cfg: dict, deadline: float | None = None) -> tuple[list[dict], int]:
    """Fetch up to `limit` recent entries for one category group."""
    api_url = request_cfg["api_url"]
    limit = int(cat.get("limit", 50))
    page_size = max(1, min(limit, int(request_cfg.get("page_size", 100))))
    delay = float(request_cfg.get("delay_seconds", 3.0))
    query = cat.get("query") or f"cat:{cat['id']}"

    papers: list[dict] = []
    total_reported: int | None = None
    start = 0
    while len(papers) < limit:
        count = min(page_size, limit - len(papers))
        url = build_url(api_url, query, start, count)
        if start > 0 or len(papers) > 0:
            time.sleep(delay)
        xml_bytes = fetch_xml(url, request_cfg, deadline)
        root = ET.fromstring(xml_bytes)
        if total_reported is None:
            total_text = root.findtext("{http://a9.com/-/spec/opensearch/1.1/}totalResults")
            total_reported = int(total_text) if total_text and total_text.isdigit() else None
        entries = root.findall("atom:entry", NS)
        if not entries:
            break
        for entry in entries:
            parsed = parse_entry(entry, cat["id"])
            if parsed:
                papers.append(parsed)
        start += len(entries)
        if len(entries) < count:
            break
    return papers, total_reported or 0


def merge(existing: dict | None, incoming: dict) -> dict:
    if existing is None:
        return incoming
    found = list(existing.get("found_in", []))
    for g in incoming.get("found_in", []):
        if g not in found:
            found.append(g)
    existing["found_in"] = found
    # Prefer whichever record has richer metadata.
    if not existing.get("doi_is_arxiv") and incoming.get("doi_is_arxiv"):
        pass
    elif existing.get("doi_is_arxiv") and not incoming.get("doi_is_arxiv"):
        for key in ("doi", "doi_url", "doi_is_arxiv", "journal_ref"):
            existing[key] = incoming[key]
    if not existing.get("comment") and incoming.get("comment"):
        existing["comment"] = incoming["comment"]
    if len(incoming.get("authors", [])) > len(existing.get("authors", [])):
        existing["authors"] = incoming["authors"]
    if len(incoming.get("categories", [])) > len(existing.get("categories", [])):
        existing["categories"] = incoming["categories"]
    return existing


def main() -> int:
    config = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    request_cfg = config.get("request", {})
    groups = config.get("categories", [])
    if not groups:
        print("No categories configured in config.json", file=sys.stderr)
        return 2

    date = local_date()
    started = time.time()
    budget = float(request_cfg.get("max_total_seconds", 600))
    deadline = started + budget
    by_id: dict[str, dict] = {}
    stats: dict[str, dict] = {}
    failures: list[str] = []

    for i, cat in enumerate(groups):
        gid = cat["id"]
        print(f"[{i + 1}/{len(groups)}] fetching {gid}: {cat.get('query') or ('cat:' + gid)} (limit {cat.get('limit', 50)})", flush=True)
        if deadline - time.time() <= 5:
            failures.append(f"{gid}: skipped (time budget of {budget:.0f}s exhausted)")
            stats[gid] = {"fetched": 0, "total_available": None, "error": "time budget exhausted"}
            print(f"  ! skipping {gid}: time budget of {budget:.0f}s exhausted", flush=True)
            continue
        try:
            papers, total = fetch_group(cat, request_cfg, deadline)
        except Exception as exc:  # noqa: BLE001
            failures.append(f"{gid}: {exc}")
            stats[gid] = {"fetched": 0, "total_available": None, "error": str(exc)}
            print(f"  ! {gid} failed: {exc}", flush=True)
            continue
        added = 0
        for paper in papers:
            pid = paper["id"]
            if pid in by_id:
                merge(by_id[pid], paper)
            else:
                by_id[pid] = paper
                added += 1
        stats[gid] = {"fetched": len(papers), "new_unique": added, "total_available": total}
        print(f"  got {len(papers)} papers ({added} new, {total} total in category)", flush=True)
        if i < len(groups) - 1:
            pause = min(float(request_cfg.get("delay_seconds", 3.0)), max(0.0, deadline - time.time() - 5))
            if pause > 0:
                time.sleep(pause)

    if not by_id:
        print("No papers fetched; keeping previous snapshot untouched.", file=sys.stderr)
        return 1

    papers = sorted(by_id.values(), key=lambda p: (p.get("published", ""), p["id"]), reverse=True)
    payload = {
        "date": date,
        "fetched_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": request_cfg.get("api_url"),
        "categories_requested": [c["id"] for c in groups],
        "stats": stats,
        "failures": failures,
        "count": len(papers),
        "papers": papers,
    }
    out = RAW_DIR / f"papers-{date}.json"
    write_json_atomic(out, payload)
    write_json_atomic(RAW_DIR / "latest.json", payload)

    print(f"Saved {len(papers)} unique papers to {out.relative_to(ROOT)} in {time.time() - started:.1f}s")
    if failures:
        print("Warnings: " + "; ".join(failures), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
