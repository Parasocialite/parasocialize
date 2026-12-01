#!/usr/bin/env python3
"""check_literature.py - is the reading list still the list, and is it placed?

Two questions, split by what they need:

  --data   (source tier, no build)  the extracted text still describes the PDF
                                    on disk, keeps its structure, and every
                                    part is either offered somewhere or
                                    declared unplaced with a reason.
  --pages  (post tier, dist/)       every part has a page, every placement
                                    links it from the subject it belongs to,
                                    and the hub is a menu rather than a source
                                    appendix.

The PDF is a source, not a finding. This gate can prove that the extracted
file is the file that was parsed; it cannot prove a date in the document is
true, and the page says so once. That limit is the point of the layer.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
DATA = ROOT / "data" / "literature.json"
PLACEMENTS = ROOT / "data" / "literature_placements.json"
ASSET = ROOT / "assets" / "parasocial-literature.pdf"
SITE = "https://www.parasocialize.com"
SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
FRAMING = ("I apologize", "You're absolutely right", "Thank you for pointing",
           "Here's a 10-slide", "Your Name & Date", "Additional Notes",
           "I am still under development")
BULLET = ("\u25cf", "\u25cb")


def load_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def valid_surfaces():
    """The pages that can carry a reading-list link."""
    surfaces = set()
    for kind in ("section", "ways"):
        base = ROOT / kind
        if base.is_dir():
            for d in base.iterdir():
                if (d / "index.html").is_file():
                    surfaces.add(f"{kind}/{d.name}")
    return surfaces


def check_data(doc) -> list[str]:
    bad = []
    src = doc.get("source") or {}
    if not ASSET.is_file():
        bad.append(f"missing source PDF: {ASSET.relative_to(ROOT)}")
    else:
        blob = ASSET.read_bytes()
        if len(blob) != src.get("bytes"):
            bad.append(f"PDF size {len(blob)} != recorded {src.get('bytes')}")
        digest = hashlib.sha256(blob).hexdigest()
        if digest != src.get("sha256"):
            bad.append(f"PDF sha256 {digest[:16]} != recorded "
                       f"{str(src.get('sha256'))[:16]}")
    if doc.get("status") != "unverified":
        bad.append("status must stay 'unverified': nobody here read the works")
    if doc.get("provenance") != "pdf":
        bad.append("provenance must stay 'pdf'")

    sections = doc.get("sections") or []
    parts = len(sections)
    entries = sum(1 for s in sections for e in s["entries"] if "head" not in e)
    heads = sum(1 for s in sections for e in s["entries"] if "head" in e)
    if doc.get("parts") != parts:
        bad.append(f"parts {doc.get('parts')} != sections {parts}")
    if doc.get("entries") != entries:
        bad.append(f"entries {doc.get('entries')} != counted {entries}")
    if doc.get("subheads") != heads:
        bad.append(f"subheads {doc.get('subheads')} != counted {heads}")
    if not sections:
        bad.append("no sections")
        return bad

    seen_slugs, seen_ids = set(), set()
    for i, sec in enumerate(sections, 1):
        want_id = f"lit-{i:02d}"
        if sec.get("id") != want_id:
            bad.append(f"section {i}: id {sec.get('id')!r} != {want_id}")
        if sec.get("id") in seen_ids:
            bad.append(f"duplicate section id {sec.get('id')}")
        seen_ids.add(sec.get("id"))
        slug = sec.get("slug") or ""
        if not SLUG.match(slug):
            bad.append(f"section {i}: bad slug {slug!r}")
        if slug in seen_slugs:
            bad.append(f"duplicate slug {slug}")
        seen_slugs.add(slug)
        if not str(sec.get("title") or "").strip():
            bad.append(f"section {i}: empty title")
        rows = sec.get("entries") or []
        if not rows:
            bad.append(f"section {i} '{sec.get('title')}': no entries")
        for n, e in enumerate(rows, 1):
            where = f"{slug} #{n}"
            if e.get("n") != n:
                bad.append(f"{where}: n {e.get('n')} != {n}")
            if e.get("anchor") != f"e-{n}":
                bad.append(f"{where}: anchor {e.get('anchor')} != e-{n}")
            is_head = "head" in e
            if is_head:
                if not str(e.get("head") or "").strip():
                    bad.append(f"{where}: empty heading")
                if e.get("note"):
                    bad.append(f"{where}: heading carries a note")
                if "lead" in e:
                    bad.append(f"{where}: heading carries a lead")
            else:
                if not str(e.get("lead") or "").strip():
                    bad.append(f"{where}: empty lead")
                if not isinstance(e.get("note"), str):
                    bad.append(f"{where}: note is not a string")

    # The transcript's own voice and the deck's instructions are not entries.
    text = "\n".join(
        " ".join(str(v) for k, v in e.items() if k in ("lead", "note", "head"))
        for s in sections for e in s["entries"])
    for phrase in FRAMING:
        if phrase in text:
            bad.append(f"framing text leaked into the entries: {phrase!r}")
    for glyph in BULLET:
        if glyph in text:
            bad.append(f"bullet glyph {glyph!r} reached the text")

    # Where the list is offered, and what is deliberately not offered.
    pl = load_json(PLACEMENTS)
    if not isinstance(pl, dict):
        bad.append("data/literature_placements.json is missing or invalid")
        return bad
    by_slug = {s["slug"]: s for s in sections}
    surfaces = valid_surfaces()
    placed, pairs = set(), set()
    for p in pl.get("placements") or []:
        part, surface = p.get("part"), p.get("surface")
        if part not in by_slug:
            bad.append(f"placement names an unknown part: {part}")
        if surface not in surfaces:
            bad.append(f"placement names an unknown surface: {surface}")
        if (part, surface) in pairs:
            bad.append(f"duplicate placement: {part} on {surface}")
        pairs.add((part, surface))
        placed.add(part)
    unplaced = {u.get("part"): u for u in pl.get("unplaced") or []}
    for part, rec in unplaced.items():
        if part not in by_slug:
            bad.append(f"unplaced names an unknown part: {part}")
        if not str(rec.get("why") or "").strip():
            bad.append(f"unplaced part {part} has no reason")
    for slug in by_slug:
        if slug not in placed and slug not in unplaced:
            bad.append(f"part is neither placed nor declared unplaced: {slug}")
    return bad


def check_pages(doc) -> list[str]:
    bad = []
    if not DIST.is_dir():
        return ["dist/ is missing - build the deploy tree first"]
    hub_file = DIST / "literature" / "index.html"
    if not hub_file.is_file():
        return ["literature/index.html is missing from dist/"]
    hub = hub_file.read_text(encoding="utf-8", errors="replace")
    sections = doc.get("sections") or []
    parts = len(sections)
    entries = sum(1 for s in sections for e in s["entries"] if "head" not in e)

    cards = hub.count('class="lit-part"')
    if cards != parts:
        bad.append(f"hub has {cards} part cards, data has {parts}")
    if 'id="lit-tpl"' not in hub:
        bad.append("hub has no search-result template")
    if 'id="lit-q"' not in hub:
        bad.append("hub has no search field")
    if "Reproduced from a reading list supplied by the author" not in hub:
        bad.append("hub has no quiet attribution line")
    for stale in ("SHA-256", "source.json", "source.csv"):
        if stale in hub:
            bad.append(f"hub still carries the source apparatus: {stale}")
    m = re.search(r'id="lit-index">(.*?)</script>', hub, re.S)
    if not m:
        bad.append("hub has no embedded search index")
    else:
        try:
            index = json.loads(m.group(1))
        except ValueError:
            index = None
            bad.append("embedded search index is not valid JSON")
        if index is not None and len(index) != entries:
            bad.append(f"search index has {len(index)} rows, data has {entries}")

    expected_dirs = set()
    for i, sec in enumerate(sections, 1):
        slug = sec["slug"]
        expected_dirs.add(slug)
        page = DIST / "literature" / slug / "index.html"
        if not page.is_file():
            bad.append(f"missing part page: literature/{slug}/index.html")
            continue
        html = page.read_text(encoding="utf-8", errors="replace")
        canon = f'<link rel="canonical" href="{SITE}/literature/{slug}/">'
        if canon not in html:
            bad.append(f"literature/{slug}: canonical missing or wrong")
        if f"Part {i:02d} of {parts:02d}" not in html:
            bad.append(f"literature/{slug}: kicker does not say part {i} of {parts}")
        if sec["title"] not in html:
            bad.append(f"literature/{slug}: title missing")
        want_items = sum(1 for e in sec["entries"] if "head" not in e)
        want_heads = sum(1 for e in sec["entries"] if "head" in e)
        got_items = html.count('class="lit-item"')
        got_heads = html.count('class="lit-sub"')
        if got_items != want_items:
            bad.append(f"literature/{slug}: {got_items} entries, data has {want_items}")
        if got_heads != want_heads:
            bad.append(f"literature/{slug}: {got_heads} sub-headings, data has {want_heads}")
        for e in sec["entries"]:
            if f'id="{e["anchor"]}"' not in html:
                bad.append(f"literature/{slug}: missing anchor {e['anchor']}")
                break
        if i > 1:
            prev = sections[i - 2]["slug"]
            if f'href="../{prev}/index.html"' not in html:
                bad.append(f"literature/{slug}: no link to previous part")
        if i < parts:
            nxt = sections[i]["slug"]
            if f'href="../{nxt}/index.html"' not in html:
                bad.append(f"literature/{slug}: no link to next part")
        if "supplied by the author" not in html:
            bad.append(f"literature/{slug}: no quiet attribution line")

    if parts:
        first = DIST / "literature" / sections[0]["slug"] / "index.html"
        if first.is_file() and 'class="lit-next"' not in first.read_text(
                encoding="utf-8", errors="replace"):
            bad.append("first part has no next link")
        last = DIST / "literature" / sections[-1]["slug"] / "index.html"
        if last.is_file() and 'class="lit-prev"' not in last.read_text(
                encoding="utf-8", errors="replace"):
            bad.append("last part has no previous link")

    actual_dirs = {p.name for p in (DIST / "literature").iterdir() if p.is_dir()}
    for extra in sorted(actual_dirs - expected_dirs):
        bad.append(f"stale part page in dist: literature/{extra}/")
    for missing in sorted(expected_dirs - actual_dirs):
        bad.append(f"part directory missing from dist: literature/{missing}/")

    # Every placement is a real link on the page it claims, and at least one of
    # those pages reaches the hub itself.
    pl = load_json(PLACEMENTS) or {}
    by_slug = {s["slug"]: s for s in sections}
    reaches_hub = False
    for p in pl.get("placements") or []:
        part, surface = p.get("part"), p.get("surface")
        if part not in by_slug:
            bad.append(f"placement names an unknown part: {part}")
            continue
        target = DIST / surface / "index.html"
        if not target.is_file():
            bad.append(f"placement surface has no page: {surface}")
            continue
        html = target.read_text(encoding="utf-8", errors="replace")
        if f"literature/{part}/index.html" not in html:
            bad.append(f"{surface} does not link the part it claims: {part}")
        if "literature/index.html" in html:
            reaches_hub = True
    if not reaches_hub:
        bad.append("no placed page reaches the reading-list hub")

    sm = ROOT / "sitemap.xml"
    sitemap = sm.read_text(encoding="utf-8") if sm.is_file() else ""
    if f"{SITE}/literature/" not in sitemap:
        bad.append("sitemap does not list the literature hub")
    for sec in sections:
        if f"{SITE}/literature/{sec['slug']}/" not in sitemap:
            bad.append(f"sitemap does not list literature/{sec['slug']}/")
            break
    return bad


def main() -> int:
    doc = load_json(DATA)
    if doc is None:
        print(f"FAIL: cannot read {DATA.relative_to(ROOT)}")
        return 1
    pages = "--pages" in sys.argv
    bad = check_pages(doc) if pages else check_data(doc)
    mode = "pages" if pages else "data"
    if bad:
        print(f"literature --{mode}: RED")
        for b in bad:
            print(f"  FAIL {b}")
        return 1
    sections = len(doc.get("sections") or [])
    entries = doc.get("entries", 0)
    heads = doc.get("subheads", 0)
    where = "deployed pages and placements" if pages else "data, placements and source PDF"
    print(f"literature --{mode}: {where} agree "
          f"({sections} parts, {entries} entries, {heads} sub-headings)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
