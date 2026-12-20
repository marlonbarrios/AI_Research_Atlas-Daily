#!/usr/bin/env python3
"""Tag arXiv papers by topic and build the browsable network site.

Inputs:
    config.json                  category groups & request settings
    topics.json                  editable topic list (name, color, keywords)
    data/raw/latest.json         most recent fetch (or --input <snapshot>)
    template.html                page shell with an __INLINE_DATA__ placeholder

Outputs:
    site/data/days/<date>.json   graph snapshot for the day
    site/data/latest.json        copy of the newest snapshot
    site/data/manifest.json      available days for the date picker
    site/days/<date>.html        standalone page for every day snapshot
    site/index.html              self-contained latest page (latest data inlined)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SITE_DIR = ROOT / "site"
DAYS_DIR = SITE_DIR / "data" / "days"
PAGES_DIR = SITE_DIR / "days"
RAW_DIR = ROOT / "data" / "raw"
TEMPLATE = ROOT / "template.html"
TAG_LINK_MIN = 3
ATLAS_START = "2026-12-19"
VIEWPORT_META = '<meta name="viewport" content="width=device-width, initial-scale=1">'
WS_RE = re.compile(r"\s+")


def norm(text: str) -> str:
    """Lowercase, unify dashes/quotes and collapse whitespace for keyword matching."""
    s = (text or "").lower().replace("\u2019", "'").replace("\u2018", "'")
    s = re.sub(r"[\-\u2010-\u2015]", " ", s)
    return WS_RE.sub(" ", s).strip()


def write_json_atomic(path: Path, payload: object, compact: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        if compact:
            json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
        else:
            json.dump(payload, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def compile_topics(topics_cfg: dict) -> list[dict]:
    compiled = []
    for index, topic in enumerate(topics_cfg["topics"]):
        name = topic["name"].strip()
        patterns = []
        seen = set()
        for kw in topic.get("keywords", []):
            key = norm(kw)
            if not key or key in seen:
                continue
            seen.add(key)
            pat = re.compile(r"(?<![a-z0-9])" + re.escape(key) + r"(?![a-z0-9])")
            patterns.append((key, pat))
        compiled.append({
            "index": index,
            "name": name,
            "color": topic.get("color", "#64748b"),
            "keywords": patterns,
        })
    if not any(t["name"] == "Other" for t in compiled):
        compiled.append({"index": len(compiled), "name": "Other", "color": "#64748b", "keywords": []})
    return compiled


def group_matches(paper_categories: list[str], group: dict) -> bool:
    match = group.get("match")
    prefixes = group.get("match_prefixes", [])
    if match is None and not prefixes:
        return group["id"] in paper_categories
    cats = set(paper_categories)
    if match and any(c in cats for c in match):
        return True
    return any(cat.startswith(prefix) for cat in paper_categories for prefix in prefixes)


def classify(title: str, abstract: str, topics: list[dict], cfg: dict) -> tuple[list[str], list[dict]]:
    tw = float(cfg.get("title_weight", 4))
    aw = float(cfg.get("abstract_weight", 1))
    min_score = float(cfg.get("min_score", 3))
    max_tags = int(cfg.get("max_tags_per_paper", 2))

    ranked = []
    for topic in topics:
        if not topic["keywords"]:
            continue  # keyword-less topics (i.e. "Other") are fallback-only
        score = 0.0
        title_hits = 0
        for _, pat in topic["keywords"]:
            if pat.search(title):
                score += tw
                title_hits += 1
            if pat.search(abstract):
                score += aw
        if score >= min_score:
            ranked.append((score, title_hits, topic["index"], topic["name"]))
        # keep early exit cheap for the common case
    ranked.sort(key=lambda r: (-r[0], -r[1], r[2]))
    chosen = ranked[:max_tags]
    if not chosen:
        return ["Other"], []
    return [c[3] for c in chosen], [{"topic": c[3], "score": c[0], "title_hits": c[1]} for c in ranked[:4]]


def build_date(raw: dict, topic_cfg: dict, config: dict, topics: list[dict]) -> tuple[dict, list[dict]]:
    topic_by_name = {t["name"]: t for t in topics}
    groups = config["categories"]
    group_ids = [g["id"] for g in groups]

    tag_counts: Counter[str] = Counter()
    tag_pairs: Counter[tuple[str, str]] = Counter()
    group_counts: Counter[str] = Counter()
    group_counts.update({gid: 0 for gid in group_ids})

    papers_out = []
    diagnostics = []
    for raw_paper in raw.get("papers", []):
        base_id = raw_paper["id"]
        title = raw_paper.get("title", "").strip()
        abstract = raw_paper.get("abstract", "").strip()
        tags, debug = classify(norm(title), norm(abstract), topics, topic_cfg)
        primary_tag = tags[0]
        tag_counts.update(tags)
        if len(tags) >= 2:
            for i in range(len(tags)):
                for j in range(i + 1, len(tags)):
                    a, b = sorted((tags[i], tags[j]), key=lambda n: topic_by_name[n]["index"])
                    tag_pairs[(a, b)] += 1

        categories = raw_paper.get("categories", [])
        groups_for_paper = [g["id"] for g in groups if group_matches(categories, g)]
        for gid in raw_paper.get("found_in", []):
            if gid in group_counts and gid not in groups_for_paper:
                groups_for_paper.append(gid)
        # preserve config order
        groups_for_paper = [gid for gid in group_ids if gid in groups_for_paper]
        if not groups_for_paper:
            # Last resort: keep the paper reachable via the first searched group.
            groups_for_paper = [raw_paper.get("found_in", [group_ids[0]])[0]]
            group_counts[groups_for_paper[0]] += 1
        for gid in groups_for_paper:
            group_counts[gid] += 1

        node = {
            "id": f"p:{base_id}",
            "type": "paper",
            "arxiv_id": base_id,
            "label": title,
            "title": title,
            "abstract": abstract,
            "authors": raw_paper.get("authors", []),
            "categories": categories,
            "primary_category": raw_paper.get("primary_category", ""),
            "groups": groups_for_paper,
            "tags": tags,
            "primary_tag": primary_tag,
            "color": topic_by_name[primary_tag]["color"],
            "published": raw_paper.get("published", ""),
            "updated": raw_paper.get("updated", ""),
            "comment": raw_paper.get("comment"),
            "journal_ref": raw_paper.get("journal_ref"),
            "doi": raw_paper.get("doi"),
            "doi_url": raw_paper.get("doi_url"),
            "doi_is_arxiv": bool(raw_paper.get("doi_is_arxiv", True)),
            "arxiv_url": raw_paper.get("abs_url") or f"https://arxiv.org/abs/{base_id}",
            "pdf_url": raw_paper.get("pdf_url") or f"https://arxiv.org/pdf/{base_id}",
            "found_in": raw_paper.get("found_in", []),
            "val": 2,
        }
        papers_out.append(node)
        if primary_tag == "Other":
            diagnostics.append({"id": base_id, "title": title, "scores": debug})

    # Tag nodes (only topics that actually occur, in topics.json order)
    tag_nodes = []
    tag_id_by_name: dict[str, str] = {}
    for topic in topics:
        count = tag_counts.get(topic["name"], 0)
        if count <= 0:
            continue
        tid = f"t:{topic['index']}"
        tag_id_by_name[topic["name"]] = tid
        tag_nodes.append({
            "id": tid,
            "type": "tag",
            "label": topic["name"],
            "color": topic["color"],
            "count": count,
            "val": count,
        })

    links = []
    for paper in papers_out:
        for tag_name in paper["tags"]:
            links.append({"source": paper["id"], "target": tag_id_by_name[tag_name], "type": "paper-tag"})
    for (a, b), count in sorted(tag_pairs.items(), key=lambda kv: (-kv[1], kv[0])):
        if count >= TAG_LINK_MIN and a in tag_id_by_name and b in tag_id_by_name:
            links.append({
                "source": tag_id_by_name[a],
                "target": tag_id_by_name[b],
                "type": "tag-tag",
                "value": count,
            })

    by_topic = {t["name"]: tag_counts.get(t["name"], 0) for t in topics}
    graph = {
        "date": raw.get("date") or datetime.now().astimezone().strftime("%Y-%m-%d"),
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "fetched_at": raw.get("fetched_at"),
        "counts": {
            "papers": len(papers_out),
            "tags": len(tag_nodes),
            "links": len(links),
            "paper_tag_links": sum(1 for l in links if l["type"] == "paper-tag"),
            "tag_tag_links": sum(1 for l in links if l["type"] == "tag-tag"),
            "by_group": {gid: group_counts.get(gid, 0) for gid in group_ids},
            "by_topic": by_topic,
        },
        "nodes": papers_out + tag_nodes,
        "links": links,
    }
    return graph, diagnostics


def refresh_manifest_and_latest(max_date: str | None = None) -> dict:
    entries = []
    for path in sorted(DAYS_DIR.glob("*.json")):
        try:
            day = json.loads(path.read_text(encoding="utf-8"))
            counts = day.get("counts", {})
            entries.append({
                "date": day.get("date") or path.stem,
                "papers": counts.get("papers", 0),
                "tags": counts.get("tags", 0),
                "links": counts.get("links", 0),
                "by_topic": counts.get("by_topic", {}),
                "by_group": counts.get("by_group", {}),
                "fetched_at": day.get("fetched_at"),
                "generated_at": day.get("generated_at"),
            })
        except Exception as exc:  # noqa: BLE001
            print(f"  ! skipping unreadable day file {path.name}: {exc}", file=sys.stderr)
    entries.sort(key=lambda e: e["date"], reverse=True)
    if not entries:
        raise RuntimeError("no day snapshots found in site/data/days")
    latest = entries[0]["date"]
    manifest = {
        "latest": latest,
        "started": ATLAS_START,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "days": entries,
    }
    write_json_atomic(SITE_DIR / "data" / "manifest.json", manifest, compact=False)
    latest_payload = json.loads((DAYS_DIR / f"{latest}.json").read_text(encoding="utf-8"))
    write_json_atomic(SITE_DIR / "data" / "latest.json", latest_payload)
    return manifest


def write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def render_page(template: str, manifest: dict, day_payload: dict, page_kind: str) -> str:
    if "__INLINE_DATA__" not in template:
        raise RuntimeError("template.html is missing the __INLINE_DATA__ placeholder")
    inline = json.dumps(
        {"manifest": manifest, "day": day_payload, "page": page_kind},
        ensure_ascii=False, separators=(",", ":"),
    ).replace("<", "\\u003c")
    return template.replace("__INLINE_DATA__", inline)


def write_pages(manifest: dict) -> None:
    """Write site/index.html (latest) and one standalone page per day snapshot.

    Day pages live in site/days/<date>.html and get <base href="../"> so shared
    assets (lib/, data/) resolve from the site root whether served over HTTP or
    opened directly from disk. The manifest inlined in every page lists all days,
    which feeds the Snapshot dropdown.
    """
    template = TEMPLATE.read_text(encoding="utf-8")
    if VIEWPORT_META not in template:
        raise RuntimeError("template.html is missing the viewport meta tag")
    day_template = template.replace(VIEWPORT_META, VIEWPORT_META + '\n<base href="../">', 1)

    PAGES_DIR.mkdir(parents=True, exist_ok=True)
    wanted = set()
    for entry in sorted(manifest["days"], key=lambda e: e["date"]):
        date = entry["date"]
        payload = json.loads((DAYS_DIR / f"{date}.json").read_text(encoding="utf-8"))
        write_text_atomic(PAGES_DIR / f"{date}.html", day_template.replace(
            "__INLINE_DATA__",
            json.dumps({"manifest": manifest, "day": payload, "page": "day"},
                       ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c"),
        ))
        wanted.add(f"{date}.html")
    for old in PAGES_DIR.glob("*.html"):
        if old.name not in wanted:
            old.unlink()

    latest_payload = json.loads((DAYS_DIR / f"{manifest['latest']}.json").read_text(encoding="utf-8"))
    write_text_atomic(SITE_DIR / "index.html", render_page(template, manifest, latest_payload, "index"))

    # The About page is authored as a standalone file and copied into site/ so
    # every rebuild publishes it alongside index.html and the day pages.
    # Counts and dates are filled from the manifest so the page never goes stale.
    about_src = ROOT / "about.html"
    if about_src.exists():
        latest = next(e for e in manifest["days"] if e["date"] == manifest["latest"])
        latest_dt = datetime.strptime(latest["date"], "%Y-%m-%d")
        about_html = about_src.read_text(encoding="utf-8")
        replacements = {
            "{{TOPIC_COUNT}}": str(len(latest.get("by_topic", {}))),
            "{{PAPER_COUNT}}": str(latest.get("papers", 0)),
            "{{LATEST_DATE_LONG}}": f"{latest_dt.strftime('%b')} {latest_dt.day}, {latest_dt.year}",
        }
        for token, value in replacements.items():
            about_html = about_html.replace(token, value)
        write_text_atomic(SITE_DIR / "about.html", about_html)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=None, help="raw snapshot to build from (default: data/raw/latest.json)")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()

    input_path = args.input or (RAW_DIR / "latest.json")
    if not input_path.exists():
        print(f"Raw snapshot not found: {input_path}. Run fetch_arxiv.py first.", file=sys.stderr)
        return 1

    raw = json.loads(input_path.read_text(encoding="utf-8"))
    config = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    topic_cfg = json.loads((ROOT / "topics.json").read_text(encoding="utf-8"))
    topics = compile_topics(topic_cfg)

    graph, diagnostics = build_date(raw, topic_cfg, config, topics)
    date = graph["date"]
    write_json_atomic(DAYS_DIR / f"{date}.json", graph)
    manifest = refresh_manifest_and_latest()
    write_pages(manifest)

    if not args.quiet:
        c = graph["counts"]
        print(f"Built {date}: {c['papers']} papers, {c['tags']} topics, {c['links']} links "
              f"({c['paper_tag_links']} paper-topic, {c['tag_tag_links']} topic-topic)")
        print("  groups: " + ", ".join(f"{k}={v}" for k, v in c["by_group"].items()))
        print("  topics: " + ", ".join(f"{k}={v}" for k, v in c["by_topic"].items() if v))
        others = c["by_topic"].get("Other", 0)
        print(f"  untagged papers (Other): {others}")
        if diagnostics and "-v" in sys.argv:
            for d in diagnostics:
                print(f"    - [{d['id']}] {d['title']}")
        print(f"  wrote site/data/days/{date}.json, site/data/manifest.json, site/days/<date>.html ({len(manifest['days'])} day pages), site/index.html")
    return 0


if __name__ == "__main__":
    sys.exit(main())
