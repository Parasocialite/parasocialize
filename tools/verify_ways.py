#!/usr/bin/env python3
"""The eight ways on the front page, and the pages behind them.

WHY THIS EXISTS
The front page's hub used to be ten section tiles, and the classification that
the site actually argues with is the eight attachment categories. Moving the
front page onto that axis makes two claims that can silently stop being true:
that all eight ways are on the page, and that a reader can get from a tile to
everything filed on that way. Neither is visible from any other gate.

So this reads the deployed tree, not the source:
  - the front page carries eight `.hub` tiles, one per attachment category,
    and each links to its way;
  - each ways page links every story and every entry placed on that category,
    plus the taxonomy definition and the other seven ways;
  - a category with no story says so, and its front-page tile counts entries
    rather than claiming stories it does not have;
  - the sitemap lists every ways page.

A category that gains its first story changes the tile copy from entries to
stories; a placement that moves must move on the page. Both are checked here.
"""
import html, json, pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
sys.stdout.reconfigure(encoding="utf-8")


def read(p):
    return p.read_text(encoding="utf-8", errors="replace")


def main():
    tax = json.loads(read(ROOT / "data" / "taxonomy.json"))
    cats = tax["attachment"]
    spl = json.loads(read(ROOT / "data" / "story_placements.json"))["placements"]
    pla = json.loads(read(ROOT / "data" / "taxonomy_placements.json"))["assignments"]
    if not DIST.exists():
        sys.exit("REFUSING: dist/ is missing. build_deploy.py must run first.")
    pages = list(DIST.rglob("*.html"))
    if len(pages) < 100:
        sys.exit(f"REFUSING: dist/ holds {len(pages)} pages. Measuring a tree "
                 f"this small is measuring the wrong tree.")

    failures = []
    index = read(DIST / "index.html")
    if "Eight ways it shows up" not in index:
        failures.append("front page does not carry the eight-ways kicker")
    tiles = re.findall(
        r'<a class="hub"[^>]*href="ways/([a-z-]+)/index\.html"(.*?)</a>',
        index, re.S)
    n_tiles = len(re.findall(r'<a class="hub"', index))
    if n_tiles != 8:
        failures.append(f"front page carries {n_tiles} hub tiles, expected 8")
    got = [c for c, _ in tiles]
    for a in cats:
        if a["id"] not in got:
            failures.append(f"{a['id']}: not a front-page tile")
    if sorted(got) != sorted(a["id"] for a in cats):
        failures.append(f"front-page tiles are {sorted(got)}, expected "
                        f"{sorted(a['id'] for a in cats)}")

    # The clearer header and the donut chart: every count must come from the
    # placement files, and every slice's way link/legend count must be present.
    if "Eight kinds of other end." not in index:
        failures.append("front page missing the clearer eight-ways heading")
    chart = re.search(r'<figure class="way-share".*?</figure>', index, re.S)
    if not chart:
        failures.append("front page missing the way-share ratio chart")
    else:
        cb = chart.group(0)
        if "Where the parasocial is found" not in cb:
            failures.append("ratio chart missing its heading")
        total_e, total_s = len(pla), len(spl)
        if f"{total_e} encyclopedia entries and {total_s} stories" not in cb:
            failures.append("ratio chart caption does not match the placement totals")
        for a in cats:
            cid = a["id"]
            e = sum(1 for v in pla.values() if v.get("cat") == cid)
            s = sum(1 for v in spl.values() if v.get("cat") == cid)
            n = e + s
            pct = 100.0 * n / max(1, total_e + total_s)
            if f"ways/{cid}/index.html" not in cb:
                failures.append(f"ratio chart legend has no link for {cid}")
            if f"<b>{pct:.1f}%</b>" not in cb:
                failures.append(f"ratio chart percentage wrong for {cid}")
            if f"{n} placements &middot; {e} " not in cb:
                failures.append(f"ratio chart count wrong for {cid}")
    tax_file = DIST / "taxonomy" / "index.html"
    tchart = None
    if not tax_file.exists():
        failures.append("taxonomy page missing (ratio chart expected)")
    else:
        tax_page = read(tax_file)
        tchart = re.search(r'<figure class="way-share".*?</figure>', tax_page, re.S)
        if not tchart:
            failures.append("taxonomy page missing the way-share ratio chart")
        elif "Where the parasocial is found" not in tchart.group(0):
            failures.append("taxonomy ratio chart missing its heading")
        for a in cats:
            if f"../ways/{a['id']}/index.html" not in (tchart.group(0) if tchart else ""):
                failures.append(f"taxonomy ratio chart legend has no link for {a['id']}")

    # Concrete baseline examples inside the chart legend: every way must have
    # one, it must be an encyclopedia entry actually filed on that way, and
    # its linked title and gloss must render on both chart copies. Examples
    # live in data/way_examples.json so they are checked, not hand-typed in
    # the builder where they could drift from the record.
    try:
        examples = json.loads(read(ROOT / "data" / "way_examples.json"))
        enc = {e["id"]: e for e in json.loads(
            read(ROOT / "data" / "encyclopedia.json"))["entries"]}
    except (OSError, ValueError) as exc:
        examples, enc = {}, {}
        failures.append(f"ratio chart examples unreadable: {exc}")
    chart_front = chart.group(0) if chart else ""
    chart_tax = tchart.group(0) if tchart else ""
    for a in cats:
        cid = a["id"]
        ex = examples.get(cid) or {}
        exid = str(ex.get("id") or "")
        gloss = str(ex.get("gloss") or "").strip()
        if not exid:
            failures.append(f"ratio chart example missing for {cid}")
            continue
        if exid not in enc:
            failures.append(f"ratio chart example {exid} for {cid} is not an encyclopedia entry")
            continue
        if (pla.get(exid) or {}).get("cat") != cid:
            failures.append(f"ratio chart example {exid} is not filed on way {cid}")
        if not gloss:
            failures.append(f"ratio chart example {exid} for {cid} has no gloss")
        title = html.escape(str(enc[exid].get("title") or exid), quote=True)
        g = html.escape(gloss, quote=True)
        for name, cb, link in (("front", chart_front, f"encyclopedia/{exid}.html"),
                               ("taxonomy", chart_tax, f"../encyclopedia/{exid}.html")):
            if not cb:
                continue
            if link not in cb:
                failures.append(f"{name} ratio chart has no example link for {cid} ({link})")
            if f">{title}</a>" not in cb:
                failures.append(f"{name} ratio chart example title wrong for {cid}")
            if g not in cb:
                failures.append(f"{name} ratio chart example gloss missing for {cid}")

    sitemap = read(DIST / "sitemap.xml")
    for a in cats:
        cid = a["id"]
        page = DIST / "ways" / cid / "index.html"
        if not page.exists():
            failures.append(f"{cid}: ways page missing")
            continue
        body = read(page)
        page_tile = next((seg for c, seg in tiles if c == cid), "")
        mine = [s for s, v in spl.items() if v.get("cat") == cid]
        entries = [e for e, v in pla.items() if v.get("cat") == cid]
        for slug in mine:
            if f"../../radar/{slug}.html" not in body:
                failures.append(f"{cid}: story {slug} is not on its way page")
        for eid in entries:
            if f"../../encyclopedia/{eid}.html" not in body:
                failures.append(f"{cid}: entry {eid} is not on its way page")
        if f"../../taxonomy/index.html#tx-{cid}" not in body:
            failures.append(f"{cid}: no link to its definition")
        for b in cats:
            if b["id"] != cid and f"../../ways/{b['id']}/index.html" not in body:
                failures.append(f"{cid}: does not link the way {b['id']}")
        if not mine:
            if "No story is filed on this way yet." not in body:
                failures.append(f"{cid}: no stories and no honest empty state")
            if "entries →" not in page_tile:
                failures.append(f"{cid}: no stories but the tile does not "
                                f"count entries")
            if "stories →" in page_tile or "story →" in page_tile:
                failures.append(f"{cid}: no stories but the tile claims one")
        else:
            if not ("stories →" in page_tile or "story →" in page_tile):
                failures.append(f"{cid}: has {len(mine)} stories but the tile "
                                f"does not count them")
        if f"/ways/{cid}/" not in sitemap:
            failures.append(f"{cid}: missing from sitemap.xml")

    if failures:
        print("FAIL")
        for f in failures:
            print(" ", f)
        return 1
    print(f"ok · {len(cats)} ways · {len(spl)} placed stories · "
          f"{len(pla)} placed entries · 8 front-page tiles")
    return 0


if __name__ == "__main__":
    sys.exit(main())
