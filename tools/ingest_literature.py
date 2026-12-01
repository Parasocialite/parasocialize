#!/usr/bin/env python3
"""Parse the supplied document into data/literature.json.

The file is a collected document rather than one clean reading list: it moves
from literature through film, art, theology, children's media, its misuse, the
internet, education, talk shows and reality TV, and ends with a ten-slide
lecture outline. This tool reproduces its headings and entries in the order the
document gives them and drops the framing paragraphs between them.

The mapping is structural rather than guessed:
  - bold blocks are headings (banners without a trailing colon, sub-headings
    with one);
  - non-bold blocks are split at the bullet glyphs, because one PDF block can
    hold several bullets;
  - hollow bullets belong to the entry above them;
  - numbered items outside a bullet are entries too.

Everything in the output is the document's. Nothing here verifies a date, a
title or an attribution, and the `status` field says so.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re
import sys
import unicodedata

import pymupdf

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_PDF = ROOT / "assets" / "parasocial-literature.pdf"
OUT = ROOT / "data" / "literature.json"
FIRST_TITLE = "Literature: the first pass"
DECK_TITLE = "A ten-slide PowerPoint for a Speech 100 course"


def clean(t: str) -> str:
    return re.sub(r"\s+", " ", t.replace("\u200b", "")).strip()


def slug(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    s = s.lower().replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def entry_from(body: str) -> dict:
    body = body.strip()
    if body.lower().startswith("title: "):
        return {"lead": body[7:].strip(), "note": ""}
    first = body.find(":")
    if 0 < first < 110:
        cut = first
        head = body[:first].strip()
        if head.lower() in {"title", "slide 1"} or re.match(r"^(slide \d+|\d)", head, re.I):
            nxt = body.find(":", first + 1)
            if 0 < nxt < 130:
                cut = nxt
        return {"lead": body[:cut].strip(), "note": body[cut + 1:].strip()}
    return {"lead": body, "note": ""}


def parse(pdf: pathlib.Path) -> tuple[list[dict], int]:
    doc = pymupdf.open(pdf)
    sections: list[dict] = []
    cur = {"title": FIRST_TITLE, "entries": []}

    def push():
        if cur["entries"]:
            sections.append({"title": cur["title"], "entries": cur["entries"][:]})
        cur["entries"] = []

    stopped = False
    for page in doc:
        if stopped:
            break
        blocks = []
        for b in page.get_text("dict")["blocks"]:
            spans = [s for l in b.get("lines", []) for s in l["spans"]]
            if not spans:
                continue
            text = clean(" ".join(s["text"] for s in spans))
            if not text:
                continue
            bold = sum(len(s["text"]) for s in spans if "Bold" in s["font"])
            total = sum(len(s["text"]) for s in spans)
            blocks.append((text, bold / total if total else 0))

        for text, bfrac in blocks:
            # The one banner the PDF did not set in bold, buried at the end of
            # the block that holds the previous section's last three bullets.
            trailer = None
            if " From Wannabes to War Rooms:" in text:
                text = text.split(" From Wannabes to War Rooms:", 1)[0]
                bfrac = 0
                trailer = ("From Wannabes to War Rooms: The Evolution of "
                           "Parasociality in Competition Reality TV")

            if bfrac > 0.9:
                if text.startswith("Additional Notes"):
                    stopped = True
                    break
                if re.match(r"^Slide \d+:", text):
                    if not cur["title"].startswith("A ten-slide"):
                        push()
                        cur["title"] = DECK_TITLE
                        cur["entries"] = []
                    cur["entries"].append({"head": text})
                elif text.endswith(":") and len(text) < 120:
                    cur["entries"].append({"head": text.rstrip(":")})
                else:
                    push()
                    cur = {"title": text, "entries": []}
                continue

            parts = re.split(r"(?=[\u25cf\u25cb])", text)[1:]
            numbered = re.match(r"^(\d+)\.\s+(.+)$", text)
            if numbered and not parts:
                cur["entries"].append(entry_from(numbered.group(2)))
                continue
            last = None
            for part in parts:
                marker = part[:1]
                body = part.lstrip("\u25cf\u25cb").strip()
                if len(body) < 25:
                    continue
                if marker == "\u25cb":
                    target = last
                    if target is None and cur["entries"] and not cur["entries"][-1].get("head"):
                        target = cur["entries"][-1]
                    if target is not None:
                        target["note"] = ((target["note"] + " \u00b7 " + body)
                                          if target["note"] else body)
                        continue
                last = entry_from(body)
                cur["entries"].append(last)

            if trailer:
                push()
                cur = {"title": trailer, "entries": []}

    push()
    sections = [s for s in sections if s["entries"]]

    # stable ids, unique slugs, and an anchor for every visible block
    used = set()
    for idx, sec in enumerate(sections, 1):
        sec["id"] = f"lit-{idx:02d}"
        base = slug(sec["title"]) or sec["id"]
        candidate, k = base, 2
        while candidate in used:
            candidate = f"{base}-{k}"
            k += 1
        used.add(candidate)
        sec["slug"] = candidate
        for n, e in enumerate(sec["entries"], 1):
            e["n"] = n
            e["anchor"] = f"e-{n}"
    return sections, doc.page_count


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf", type=pathlib.Path, default=DEFAULT_PDF)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    if not a.pdf.is_file():
        print(f"FAIL: source PDF not found: {a.pdf}")
        return 1

    sections, pages = parse(a.pdf)
    entries = sum(1 for s in sections for e in s["entries"] if "head" not in e)
    heads = sum(1 for s in sections for e in s["entries"] if "head" in e)
    if not sections or not entries:
        print("FAIL: parsed no sections/entries")
        return 1

    # A corpus file that silently loses most of itself is the failure this
    # project records more than any other. Refuse rather than write.
    if OUT.exists():
        try:
            old = json.loads(OUT.read_text(encoding="utf-8"))
            old_sections = len(old.get("sections") or [])
            old_entries = sum(1 for s in old.get("sections") or []
                              for e in s.get("entries") or [] if "head" not in e)
        except (OSError, ValueError):
            old_sections = old_entries = 0
        if old_sections and len(sections) < old_sections * 0.9:
            print(f"REFUSING: sections would fall {old_sections} -> {len(sections)}")
            return 1
        if old_entries and entries < old_entries * 0.9:
            print(f"REFUSING: entries would fall {old_entries} -> {entries}")
            return 1

    blob = a.pdf.read_bytes()
    doc = {
        "_note": ("The supplied PDF reproduced section by section, in its own "
                  "order. Every date, title and attribution is the document's, "
                  "not independently checked; nothing here is promoted into the "
                  "encyclopedia. The document's framing paragraphs are omitted; "
                  "its headings and entries are kept."),
        "source": {
            "file": a.pdf.name,
            "path": "/assets/" + a.pdf.name,
            "pages": pages,
            "bytes": len(blob),
            "sha256": hashlib.sha256(blob).hexdigest(),
            "extracted": __import__("datetime").date.today().isoformat(),
        },
        "provenance": "pdf",
        "status": "unverified",
        "parts": len(sections),
        "entries": entries,
        "subheads": heads,
        "sections": sections,
    }

    print(f"{len(sections)} parts, {entries} entries, {heads} sub-headings, "
          f"{pages} pages, sha256 {doc['source']['sha256'][:16]}")
    if a.dry_run:
        print("dry run; not written")
        return 0

    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n",
                   encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
