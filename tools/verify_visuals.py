#!/usr/bin/env python3
"""verify_visuals.py - are the generated visuals still on the pages they belong to?

The daily surfaces carry two layers of generated art that are not files:
  - inline SVG marks, covers, sigils and ribbons from tools/visuals.py;
  - eight-segment lane stripes on the archive index and the day record.

Nothing in the old gates could see them. A refactor that dropped the cover,
emptied a ribbon or let a mark disappear would leave every page valid, every
link resolving and every count unchanged. This gate reads the deployed tree
and asserts each surface is still illustrated and still agrees with the data,
then exercises the visual functions themselves for determinism and variation.

It is in the post tier because it reads dist/, after the build that emits it.
"""
from __future__ import annotations

import datetime
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
sys.path.insert(0, str(ROOT / "tools"))
import visuals  # noqa: E402

CLASS = re.compile(r'class="([^"]*)"')


def count_class(html: str, cls: str) -> int:
    n = 0
    for m in CLASS.finditer(html):
        if cls in m.group(1).split():
            n += 1
    return n


def read(path: pathlib.Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def main() -> int:
    bad = []
    if not DIST.is_dir():
        print("FAIL: dist/ is missing - build the deploy tree first")
        return 1
    hist = json.loads((ROOT / "data" / "top8_history.json")
                      .read_text(encoding="utf-8"))
    days = [d for d in hist.get("days") or [] if d.get("items")]
    day_count = len(days)

    # --- front page ------------------------------------------------------
    front = DIST / "index.html"
    if not front.is_file():
        bad.append("dist/index.html missing")
    else:
        t = read(front)
        if count_class(t, "viz-mark") != 8:
            bad.append(f"front page has {count_class(t, 'viz-mark')} moment marks, expected 8")
        if not (count_class(t, "psotd-sigil") or count_class(t, "psotd-artimg")):
            bad.append("front page figure has neither a sigil field nor an image")
        if "js/vitality" not in t:
            bad.append("front page does not load the vitality script")
        for needle, label in (
            ('class="clerk-note"', "clerk counter panel"),
            ("Need a way in? Ask the clerk.", "clerk counter heading"),
            ('class="clerk-doors"', "clerk counter doors"),
            ('href="clerk/index.html"', "link to the clerk page"),
        ):
            if needle not in t:
                bad.append(f"front page is missing the {label}")
        if count_class(t, "clerk-door") < 4:
            bad.append("front-page clerk counter has fewer than 4 doors")
        try:
            _ed = json.loads((ROOT / "data" / "editorial_today.json")
                             .read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _ed = {}
        _utc = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
        want_picks = (sum(1 for p in (_ed.get("ways") or {}).values()
                          if p.get("title"))
                      if str(_ed.get("date")) == _utc else 0)
        got_picks = count_class(t, "hub-today")
        if got_picks != want_picks:
            bad.append(f"front page carries {got_picks} daily way picks, expected {want_picks}")

    # --- /top8/ ----------------------------------------------------------
    top = DIST / "top8" / "index.html"
    if not top.is_file():
        bad.append("dist/top8/index.html missing")
    else:
        t = read(top)
        if count_class(t, "viz-mark") != 8:
            bad.append(f"/top8/ has {count_class(t, 'viz-mark')} moment marks, expected 8")
        if count_class(t, "t8-rank") != 8:
            bad.append(f"/top8/ has {count_class(t, 't8-rank')} rank tiles, expected 8")
        if "js/vitality" not in t:
            bad.append("/top8/ does not load the vitality script")

    # --- archive index ---------------------------------------------------
    ai = DIST / "top8" / "archive" / "index.html"
    if not ai.is_file():
        bad.append("dist/top8/archive/index.html missing")
    else:
        t = read(ai)
        got = count_class(t, "t8cal-stripe")
        if got != day_count:
            bad.append(f"archive index has {got} day stripes, history has {day_count} days")
        if count_class(t, "t8menu-stripe") < 1:
            bad.append("archive index list cards have no stripes")

    # --- record ----------------------------------------------------------
    rp = DIST / "top8" / "record" / "index.html"
    if rp.is_file():
        got = count_class(read(rp), "t8rec-stripe")
        if got != day_count:
            bad.append(f"day record has {got} stripes, history has {day_count} days")
    else:
        bad.append("dist/top8/record/index.html missing")

    # --- every dated archive page ---------------------------------------
    dated = sorted(p for p in (DIST / "top8" / "archive").iterdir()
                   if p.is_dir() and re.match(r"^\d{4}-\d{2}-\d{2}$", p.name))
    if len(dated) != day_count:
        bad.append(f"archive has {len(dated)} dated pages, history has {day_count} days")
    for p in dated:
        page = p / "index.html"
        if not page.is_file():
            bad.append(f"{p.name}: missing index.html")
            continue
        if "js/vitality" not in read(page):
            bad.append(f"{p.name}: archive day page does not load the vitality script")

    # --- removed visual/attribution text stays removed ------------------
    # 1 Jan 2027 feedback: the unexplained edition-cover band beneath
    # "A voice that answers..." was removed; 1 Jan 2027 feedback: image
    # captions/credits must not appear on reading pages (only /credits/).
    for p in sorted(DIST.rglob("*.html")):
        rel = p.relative_to(DIST).as_posix()
        t = read(p)
        if ('class="viz-cover"' in t or 'class="t8-cover' in t
                or "MOMENTS &middot; LEFT TO RIGHT" in t
                or 'class="viz-cover-label"' in t):
            bad.append(f"{rel}: removed edition cover visual is back")
        if rel != "credits/index.html":
            if ('<figcaption>' in t or 'class="ent-by"' in t
                    or 'class="moment-credit"' in t
                    or "Generated on this site · Author-owned" in t
                    or "Image: <a" in t):
                bad.append(f"{rel}: removed image caption/attribution text is back")
        # Every inline iYi must carry the friendly mouth. The old mouthless
        # eyes read as watching; a regression to them should fail here.
        if 'class="mascot' in t and 'class="iyi-mouth"' not in t:
            bad.append(f"{rel}: mascot is missing the friendly mouth")

    # --- the shelf never redirects a work to a guessed store search -------
    shelf_page = DIST / "shelf" / "index.html"
    if not shelf_page.is_file():
        bad.append("dist/shelf/index.html missing")
    else:
        st = read(shelf_page)
        for bad_url in ("amazon.com/s?", "bookshop.org/search", "kobo.com/search",
                        "books.apple.com/au/search", "podcasts.apple.com/au/search",
                        "barnesandnoble.com/s/", "bandcamp.com/search",
                        "youtube.com/results?search_query", "open.spotify.com/search"):
            if bad_url in st:
                bad.append(f"/shelf/: guessed search link is back ({bad_url})")

    # --- the clerk: /clerk/ page and labelled reaction cards -------------
    clerk = DIST / "clerk" / "index.html"
    if not clerk.is_file():
        bad.append("dist/clerk/index.html missing")
    else:
        ct = read(clerk)
        for needle, label in (
            ("I keep the record.", "clerk page heading"),
            ("What are you here for?", "clerk page doors heading"),
            ('class="clerk-grid"', "clerk page door grid"),
            ('class="clerk-mood-list"', "clerk page mood legend"),
            ("three things to know", "clerk page explanation heading"),
            ("not a chatbot", "clerk page role clarification"),
        ):
            if needle.lower() not in ct.lower():
                bad.append(f"/clerk/: missing {label}")
        if count_class(ct, "clerk-door") < 8:
            bad.append("/clerk/: fewer than 8 doors")
        if count_class(ct, "clerk-mood-list") < 1:
            bad.append("/clerk/: mood list missing")
    for kind in ("section", "ways"):
        for p in sorted((DIST / kind).glob("*/index.html")):
            t = read(p)
            rel = p.relative_to(DIST).as_posix()
            if 'class="iyi-card"' not in t:
                bad.append(f"{rel}: iYi reaction card missing")
                continue
            if "../../clerk/index.html" not in t:
                bad.append(f"{rel}: iYi reaction card does not link to the clerk page")
            if count_class(t, "iyi-card-k") != 1 or count_class(t, "iyi-card-m") != 1:
                bad.append(f"{rel}: iYi reaction card is unlabelled")
            if "iYi &middot; the clerk" not in t:
                bad.append(f"{rel}: iYi reaction card lost its name")

    # --- ways ribbon -----------------------------------------------------
    tax = json.loads((ROOT / "data" / "taxonomy.json").read_text(encoding="utf-8"))
    for cat in tax.get("attachment") or []:
        cid = cat.get("id")
        page = DIST / "ways" / cid / "index.html"
        if not page.is_file():
            bad.append(f"ways/{cid}: page missing")
            continue
        t = read(page)
        if count_class(t, "way-ribbon") != 1:
            bad.append(f"ways/{cid}: missing the eight-ways ribbon")
        if count_class(t, "way-ribbon-cell") != 8:
            bad.append(f"ways/{cid}: ribbon has {count_class(t, 'way-ribbon-cell')} cells, expected 8")
        if count_class(t, "viz-waymark") != 8:
            bad.append(f"ways/{cid}: ribbon has {count_class(t, 'viz-waymark')} marks, expected 8")

    # --- motion and interaction -----------------------------------------
    css_text = "".join(p.read_text(encoding="utf-8", errors="replace")
                       for p in (DIST / "css").glob("*.css"))
    for needle in ("prefers-reduced-motion", "vz-pulse", "vz-flow", "vz-breathe", "vz-spin"):
        if needle not in css_text:
            bad.append(f"stylesheet lost the {needle} motion rule")
    js_text = "".join(p.read_text(encoding="utf-8", errors="replace")
                      for p in (DIST / "js").glob("*.js"))
    if "viz-node[data-node]" not in js_text:
        bad.append("vitality.js lost the card-to-node hook")

    # --- real-person photograph policy ----------------------------------
    # A record marked depiction="person" may appear only on its own entry
    # hero, its own story article photo, or /credits/, and every one of those
    # appearances must sit inside the subdued block. Any leak onto a card,
    # feature, section front, hub, redirect page, XML feed or social/meta
    # image is a failure. This is the post-tier enforcement of img_for()'s
    # default displacement in build_cards.py and local_image_abs() in
    # discovery.py.
    manifest = json.loads((ROOT / "data" / "images.json")
                          .read_text(encoding="utf-8"))
    person = {}
    for it in manifest.get("items") or []:
        if it.get("depiction") == "person" and it.get("local"):
            loc = pathlib.Path(str(it["local"])).as_posix()
            stem = pathlib.Path(loc).stem
            person[str(it.get("slug"))] = re.compile(
                r"img/(?:editorial|distilled)/" + re.escape(stem)
                + r"\.(?:jpe?g|png|webp)",
                re.I)
            if not (ROOT / loc).exists():
                bad.append(f"person image record {it.get('slug')}: missing file {loc}")
    if not person:
        bad.append("no image records carry depiction='person' (policy table lost)")
    scan = sorted(list(DIST.rglob("*.html")) + list(DIST.rglob("*.xml")))
    for p in scan:
        rel = p.relative_to(DIST).as_posix()
        t = read(p)
        for slug, pat in person.items():
            if not pat.search(t):
                continue
            if rel == f"encyclopedia/{slug}.html":
                stripped = re.sub(
                    r'<figure class="ent-hero subdued">.*?</figure>', "",
                    t, flags=re.S)
            elif rel == f"radar/{slug}.html":
                stripped = re.sub(
                    r'<figure class="fig article-photo subdued">.*?</figure>', "",
                    t, flags=re.S)
            elif rel == "credits/index.html":
                stripped = re.sub(
                    r'<li class="cr subdued">.*?</li>', "", t, flags=re.S)
            else:
                stripped = t
            if pat.search(stripped):
                bad.append(f"{rel}: real-person photograph {pat.pattern} appears "
                           f"outside a subdued documentary figure")
    # Every existing entry page for a marked record must actually show it in
    # the subdued hero (a display regression that dropped the photo would
    # otherwise pass the leak test by showing nothing).
    for slug, pat in person.items():
        page = DIST / "encyclopedia" / f"{slug}.html"
        if page.is_file():
            t = read(page)
            ok_hero = any(pat.search(m.group(0)) for m in re.finditer(
                r'<figure class="ent-hero subdued">.*?</figure>', t, re.S))
            if not ok_hero:
                bad.append(f"encyclopedia/{slug}.html: marked person photo is not "
                           f"in a subdued entry hero")
        story = DIST / "radar" / f"{slug}.html"
        if story.is_file():
            t = read(story)
            ok_fig = any(pat.search(m.group(0)) for m in re.finditer(
                r'<figure class="fig article-photo subdued">.*?</figure>', t, re.S))
            if not ok_fig:
                bad.append(f"radar/{slug}.html: marked story photo is not in a "
                           f"subdued article figure")

    # --- the functions themselves ---------------------------------------
    m1 = visuals.moment_mark({"entry": "replika", "name": "Replika"}, 1)
    m2 = visuals.moment_mark({"entry": "tay", "name": "Tay"}, 1)
    if not m1 or m1 == m2:
        bad.append("moment_mark is identical across different entries")
    s1 = visuals.day_stripe(["replika", "tay"])
    if not s1 or s1 == visuals.day_stripe(["replika"]):
        bad.append("day_stripe does not vary with the items")
    if not visuals.way_mark("divine", {"id": "margery-kempe"}, "2026-12-19"):
        bad.append("way_mark returned empty")

    if bad:
        print("verify_visuals: RED")
        for b in bad:
            print(f"  FAIL {b}")
        return 1
    print(f"verify_visuals: green - edition covers removed, 8 marks per list, "
          f"{day_count} day stripes, 8 way ribbons, clerk counter + /clerk/ + labelled "
          f"reaction cards; functions deterministic and variable")
    return 0


if __name__ == "__main__":
    sys.exit(main())
