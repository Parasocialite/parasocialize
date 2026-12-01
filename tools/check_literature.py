#!/usr/bin/env python3
"""check_literature.py - is the supplied document still the document?

Two questions, split by what they need:

  --data   (source tier, no build)  the extracted data still describes the PDF
                                    on disk, keeps its structure, and contains
                                    none of the transcript's framing.
  --pages  (post tier, dist/)       every part has a page, every page says what
                                    the data says, and the hub, downloads and
                                    sitemap carry all of them.

The PDF is a source, not a finding. This gate can prove that the extracted
file is the file that was parsed; it cannot prove a date in the document is
true, and the page says so. That limit is the point of the layer.
"""
from __future__ import annotations

import csv
import hashlib
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
DATA = ROOT / "data" / "literature.json"
ASSET = ROOT / "assets" / "parasocial-literature.pdf"
SITE = "https://www.parasocialize.com"
SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
FRAMING = ("I apologize", "You're absolutely right", "Thank you for pointing",
           "Here's a 10-slide", "Your Name & Date", "Additional Notes",
           "I am still under development")
BULLET = ("\u25cf", "\u25cb")


def load():
    try:
        return json.loads(DATA.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"FAIL: cannot read {DATA.relative_to(ROOT)}: {exc}")
        return None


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
    m = re.search(r'id="lit-index">(.*?)</script>', hub, re.S)
    if not m:
        bad.append("hub has no embedded search index")
    else:
        try:
            index = json.loads(m.group(1))
        except ValueError:
            index = None
            bad.append("embedded search index is not valid JSON")
        if index is not None:
            if len(index) != entries:
                bad.append(f"search index has {len(index)} rows, data has {entries}")
            for row in index[:1]:
                for key in ("t", "s", "l", "x", "a"):
                    if key not in row:
                        bad.append(f"search row missing {key!r}")
    for name in ("source.json", "source.csv"):
        if name not in hub:
            bad.append(f"hub does not offer {name}")

    # downloads exist and agree with the data
    sj = DIST / "literature" / "source.json"
    if not sj.is_file():
        bad.append("dist/literature/source.json is missing")
    else:
        try:
            copy = json.loads(sj.read_text(encoding="utf-8"))
        except ValueError:
            bad.append("dist/literature/source.json is not JSON")
        else:
            if copy.get("parts") != doc.get("parts") or \
                    copy.get("entries") != doc.get("entries"):
                bad.append("deployed source.json disagrees with data/literature.json")
    sc = DIST / "literature" / "source.csv"
    if not sc.is_file():
        bad.append("dist/literature/source.csv is missing")
    else:
        with sc.open(encoding="utf-8", newline="") as fh:
            rows = list(csv.reader(fh))
        if not rows or rows[0][:3] != ["part", "section", "kind"]:
            bad.append("dist/literature/source.csv has an unexpected header")
        elif len(rows) - 1 != doc.get("entries", 0) + doc.get("subheads", 0):
            bad.append(f"source.csv has {len(rows) - 1} rows, data has "
                       f"{doc.get('entries', 0) + doc.get('subheads', 0)} blocks")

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
        if "Cite this part" not in html:
            bad.append(f"literature/{slug}: no citation block")

    if parts:
        first = (DIST / "literature" / sections[0]["slug"] / "index.html")
        if first.is_file() and 'class="lit-next"' not in first.read_text(
                encoding="utf-8", errors="replace"):
            bad.append("first part has no next link")
        last = (DIST / "literature" / sections[-1]["slug"] / "index.html")
        if last.is_file() and 'class="lit-prev"' not in last.read_text(
                encoding="utf-8", errors="replace"):
            bad.append("last part has no previous link")

    actual_dirs = {p.name for p in (DIST / "literature").iterdir() if p.is_dir()}
    for extra in sorted(actual_dirs - expected_dirs):
        bad.append(f"stale part page in dist: literature/{extra}/")
    for missing in sorted(expected_dirs - actual_dirs):
        bad.append(f"part directory missing from dist: literature/{missing}/")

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
    doc = load()
    if doc is None:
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
    where = "deployed pages" if pages else "data and source PDF"
    print(f"literature --{mode}: {where} agree "
          f"({sections} parts, {entries} entries, {heads} sub-headings)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
