#!/usr/bin/env python3
"""
sign_draft.py - the missing bridge from the desk queue to a published card.

The sweeper and /desk/ can find and draft candidates, but until this file the
only documented "sign-off" was a note on /desk/ telling a person to set
`"state":"signed"` in data/queue.json and run build_cards.py. Nothing in the
build read that field, so following the instruction published nothing.
This tool does the signing explicitly and checks every gate-shaped invariant
before touching data:

  - the queue record exists and is still undecided;
  - headline, one-line and take are present and plain text (no markdown);
  - section, law and shelf are members of the real lists;
  - the source URL is a publisher URL (not a Google/Bing redirect or this site);
  - the story has a taxonomy placement (cat/sub from taxonomy.json) and a why,
    because every published card must be placed (verify_taxonomy);
  - the slug is unique and not a retired slug.

Without --apply it is a preview and writes nothing. With --apply it appends
the card to data/shop.json, adds the placement to data/story_placements.json,
moves the draft from data/queue.json to data/queue_reviewed.json, and stops.
Run build_cards.py (or tools/daily.py) afterwards to render the new card.
"""
from __future__ import annotations

import argparse
import datetime
import json
import pathlib
import re
import sys
from urllib.parse import urlparse

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
QUEUE = DATA / "queue.json"
REVIEWED = DATA / "queue_reviewed.json"
SHOP = DATA / "shop.json"
STORY_PLACES = DATA / "story_placements.json"
TAXONOMY = DATA / "taxonomy.json"
AISLES = {"idol", "creator", "character", "companion", "world", "brand",
          "crossover", "contest", "grief", "danger"}
LAWS = {1, 2, 3, 4, 5, 6, 7}
AGGREGATOR = {"news.google.com", "www.bing.com", "bing.com", "www.msn.com",
              "msn.com", "t.co", "tinyurl.com", "l.facebook.com"}
REVIEWED_NOTE = ("Reviewed or archived desk drafts. Kept so a decision is "
                 "never lost when the live queue is cleared; live undecided "
                 "drafts are in data/queue.json. Written by tools/counter.py "
                 "and tools/sign_draft.py.")


def load(p: pathlib.Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save(p: pathlib.Path, obj) -> None:
    # Keep each file's existing style so a sign-in produces a focused diff.
    indent = 1 if p in (SHOP, STORY_PLACES) else 2
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=indent) + "\n",
                 encoding="utf-8")


def slugify(s: str) -> str:
    s = s.lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s[:72].strip("-") or "story"


def clean_text(s) -> str:
    return " ".join(str(s or "").split())


def taxonomy_owner(tax: dict) -> dict:
    out = {}
    for c in tax.get("attachment") or []:
        for s in c.get("sub") or []:
            out[s["id"]] = c["id"]
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Preview or sign a queued draft into a story card.")
    ap.add_argument("qid", help="queue id, e.g. raw-1234abcd or d-1234abcd")
    ap.add_argument("--headline")
    ap.add_argument("--one-line", dest="one_line")
    ap.add_argument("--take")
    ap.add_argument("--section")
    ap.add_argument("--law", type=int)
    ap.add_argument("--shelf", default=None)
    ap.add_argument("--url")
    ap.add_argument("--publisher")
    ap.add_argument("--source-title", dest="source_title")
    ap.add_argument("--slug")
    ap.add_argument("--cat", help="taxonomy attachment category")
    ap.add_argument("--sub", help="taxonomy attachment sub-category")
    ap.add_argument("--why", help="taxonomy placement reason")
    ap.add_argument("--filed", help="filing date YYYY-MM-DD (default today UTC)")
    ap.add_argument("--apply", action="store_true", help="write data files")
    a = ap.parse_args(argv)

    queue = load(QUEUE, [])
    reviewed = load(REVIEWED, {"_note": REVIEWED_NOTE, "items": []})
    shop = load(SHOP, {})
    placements_doc = load(STORY_PLACES, {"placements": {}})
    tax = load(TAXONOMY, {})

    item = next((d for d in queue if d.get("id") == a.qid), None)
    if not item:
        sys.exit(f"sign_draft: {a.qid!r} is not in data/queue.json")
    if item.get("decision"):
        sys.exit(f"sign_draft: {a.qid!r} already has a decision "
                 f"({item.get('decision')!r}); live queue holds undecided drafts only")

    headline = clean_text(a.headline if a.headline is not None else item.get("headline"))
    one_line = clean_text(a.one_line if a.one_line is not None else item.get("one_line"))
    take = clean_text(a.take if a.take is not None else item.get("take"))
    section = a.section if a.section is not None else item.get("section")
    law = a.law if a.law is not None else item.get("law")
    shelf = a.shelf if a.shelf is not None else item.get("shelf")
    url = str(a.url if a.url is not None else item.get("url") or "").strip()
    publisher = clean_text(a.publisher if a.publisher is not None else
                           (item.get("publisher") or item.get("feed") or ""))
    source_title = clean_text(a.source_title if a.source_title is not None else
                              (item.get("source_title") or item.get("headline") or ""))
    filed = a.filed or datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    slug = a.slug or slugify(headline)

    bad = []
    if not headline:
        bad.append("headline is required")
    if not one_line:
        bad.append("one_line is required")
    if not take:
        bad.append("take is required")
    for name, text in (("headline", headline), ("one_line", one_line), ("take", take)):
        if "**" in text or text.startswith("#"):
            bad.append(f"{name} contains markdown; cards render plain text")
    if section not in AISLES:
        bad.append(f"section {section!r} is not one of {sorted(AISLES)}")
    if law not in LAWS:
        bad.append(f"law {law!r} is not 1-7")
    shelf_ids = {s.get("id") for s in (shop.get("shelf") or [])}
    if shelf and shelf not in shelf_ids:
        bad.append(f"shelf {shelf!r} is not one of {sorted(shelf_ids)}")
    u = urlparse(url)
    host = u.netloc.lower()
    if u.scheme not in ("http", "https") or not host:
        bad.append("source url must be a full http(s) URL")
    if host in AGGREGATOR:
        bad.append(f"source url host {host!r} is a redirect/aggregator, not a publisher")
    if "parasocialize.com" in host:
        bad.append("source url cannot be this site")
    if not publisher:
        bad.append("publisher is required")
    if not source_title:
        bad.append("source-title is required")
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", filed):
        bad.append("--filed must be YYYY-MM-DD")
    if not re.match(r"^[a-z0-9]+(?:-[a-z0-9]+)*$", slug or ""):
        bad.append(f"slug {slug!r} is not lowercase ASCII-hyphenated")
    owners = taxonomy_owner(tax)
    if a.cat not in owners.values():
        bad.append(f"--cat {a.cat!r} is not a taxonomy category")
    if a.sub not in owners:
        bad.append(f"--sub {a.sub!r} is not a taxonomy sub-category")
    elif a.cat and owners[a.sub] != a.cat:
        bad.append(f"--sub {a.sub!r} belongs to {owners[a.sub]!r}, not {a.cat!r}")
    if not clean_text(a.why):
        bad.append("--why is required: a placement needs its own sentence")

    card_slugs = {c.get("slug") for c in (shop.get("cards") or [])}
    retired = {r.get("slug") for r in (shop.get("_retired_sources") or [])}
    if slug in card_slugs:
        bad.append(f"slug {slug!r} already exists on the shelf")
    if slug in retired:
        bad.append(f"slug {slug!r} is a retired slug")
    if slug in (placements_doc.get("placements") or {}):
        bad.append(f"slug {slug!r} already has a story placement")

    if bad:
        for b in bad:
            print(f"  FAIL {b}")
        return 1

    source = {"publisher": publisher, "title": source_title, "url": url,
              "via": "report", "at": filed}
    res = min(99, 55 + 9 + len(headline) // 12 + len(take) // 22)
    due = (datetime.date.fromisoformat(filed) + datetime.timedelta(days=30)).isoformat()
    card = {
        "slug": slug,
        "headline": headline,
        "section": section,
        "law": law,
        "shelf": shelf or None,
        "one_line": one_line,
        "take": take,
        "kicker": "",
        "sources": [source],
        "filed": filed,
        "due": due,
        "state": "OUT",
        "machine": False,
        "signed": True,
        "res": res,
        "sightings": 1,
        "needs": None,
    }
    placement = {"cat": a.cat, "sub": a.sub, "why": clean_text(a.why)}

    print(f"sign_draft: {'APPLY' if a.apply else 'PREVIEW'} {a.qid} -> /radar/{slug}.html")
    print(f"  headline: {headline}")
    print(f"  section/law/shelf: {section} / {law} / {shelf or '-'}")
    print(f"  source: {publisher} - {source_title} - {url}")
    print(f"  placement: {a.cat}/{a.sub} - {clean_text(a.why)}")
    if not a.apply:
        print("  nothing written; re-run with --apply to sign and add the card")
        return 0

    shop.setdefault("cards", []).append(card)
    save(SHOP, shop)
    placements_doc.setdefault("placements", {})[slug] = placement
    save(STORY_PLACES, placements_doc)

    queue = [d for d in queue if d.get("id") != a.qid]
    save(QUEUE, queue)
    item = dict(item)
    item.update({"state": "signed", "decision": "signed",
                 "decision_why": f"Signed by hand; card /radar/{slug}.html.",
                 "decided": filed, "card": slug})
    reviewed.setdefault("items", []).append(item)
    reviewed["_note"] = REVIEWED_NOTE
    reviewed["updated"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    save(REVIEWED, reviewed)
    print(f"  signed {slug}; run python tools/build_cards.py and gates.py --post")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
