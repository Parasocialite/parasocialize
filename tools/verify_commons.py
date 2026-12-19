#!/usr/bin/env python3
"""The Commons: the conversation side, and the door to it from every page.

WHY THIS EXISTS
The Commons is hosted on GitHub Discussions, not in this repository. The site
is a static folder: there is no server, login or database here, so the page
renders a snapshot (`data/commons.json`) written at build time by
`tools/commons.py --fetch`. That makes four claims which can silently stop
being true, and none of them is visible from any other gate:

  - the deployed page exists, names the snapshot's real thread count, prints
    the snapshot's fetch time, and links every thread the snapshot carries;
  - the categories, the rules and the "start a thread" / "open" doors are on
    the page, so a reader can actually get to GitHub and post; the four topic
    categories link straight to GitHub's `new?category=` form and the
    announcement/poll shelves do not;
  - each thread row shows the snapshot's opening excerpt and real counts; when
    the snapshot carries comments, the page renders the latest replies as
    cards linking to those comments, and when it carries none, the page says
    so instead of hiding the room's silence;
  - a snapshot with more threads than the 30 the page renders says how many
    it is showing;
  - the eight attachment ways are a strip of marks linking to `/ways/<id>/`;
  - the front page carries the band, the hero door and the footer link, and
    every encyclopedia entry offers the Commons from its own page;
  - the scheduled workflow actually refreshes the snapshot (`--fetch`), allows
    that step to fail without stopping the edition, and has the
    `discussions: read` permission to do it.

An empty snapshot is a legitimate state (a fresh clone before the first
fetch): the page then has to show its honest empty line, not a fabricated
thread. Both states are checked.

Reads dist/, data/commons.json, data/taxonomy.json, data/encyclopedia.json and
the workflow, so it belongs in the post tier after the build.
"""
import datetime
import html
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
sys.stdout.reconfigure(encoding="utf-8")

REPO = "Parasocialite/parasocialize"
BASE = f"https://github.com/{REPO}/discussions"
START_CATS = ("show-and-tell", "general", "q-a", "ideas")


def read(p):
    return p.read_text(encoding="utf-8", errors="replace")


def when(iso):
    d = datetime.datetime.strptime(str(iso)[:19], "%Y-%m-%dT%H:%M:%S")
    return f"{d.day} {d.strftime('%B %Y')}, {d:%H:%M} UTC"


def main():
    if not DIST.exists():
        sys.exit("REFUSING: dist/ is missing. build_deploy.py must run first.")
    pages = list(DIST.rglob("*.html"))
    if len(pages) < 100:
        sys.exit(f"REFUSING: dist/ holds {len(pages)} pages. Measuring a tree "
                 f"this small is measuring the wrong tree.")

    failures = []
    snap_path = ROOT / "data" / "commons.json"
    try:
        doc = json.loads(read(snap_path))
    except (OSError, ValueError) as exc:
        sys.exit(f"FAIL: data/commons.json is missing or invalid: {exc}")

    # ---- the snapshot itself ------------------------------------------------
    fetched = doc.get("fetched") or ""
    try:
        when(fetched)
    except ValueError:
        failures.append("commons.json: `fetched` is not a UTC timestamp")
    threads = doc.get("threads")
    if not isinstance(threads, list):
        failures.append("commons.json: `threads` is not a list")
        threads = []
    total = doc.get("total_threads")
    if not isinstance(total, int) or total < len(threads):
        failures.append(f"commons.json: total_threads {total!r} is not an "
                        f"integer >= len(threads) ({len(threads)})")
        total = len(threads)
    if doc.get("url") != BASE:
        failures.append(f"commons.json: url is {doc.get('url')!r}, expected {BASE!r}")
    latest_replies = doc.get("latest_replies")
    if not isinstance(latest_replies, list):
        failures.append("commons.json: `latest_replies` is not a list")
        latest_replies = []
    for i, t in enumerate(threads):
        url = str(t.get("url") or "")
        if not url.startswith(BASE + "/"):
            failures.append(f"commons.json: thread {i} url is not on the "
                            f"Commons: {url!r}")
        if not str(t.get("title") or "").strip():
            failures.append(f"commons.json: thread {i} has no title")
        if not isinstance(t.get("excerpt"), str):
            failures.append(f"commons.json: thread {i} has no string excerpt")
    for i, r in enumerate(latest_replies):
        if not str(r.get("body") or "").strip():
            failures.append(f"commons.json: reply {i} has no body")
        if not str(r.get("url") or "").startswith(BASE + "/"):
            failures.append(f"commons.json: reply {i} url is not on the "
                            f"Commons: {r.get('url')!r}")
        try:
            when(r.get("created") or "")
        except ValueError:
            failures.append(f"commons.json: reply {i} has no valid created time")
        if not str(r.get("thread_title") or "").strip():
            failures.append(f"commons.json: reply {i} names no thread")

    # ---- /commons/ ----------------------------------------------------------
    page = DIST / "commons" / "index.html"
    if not page.exists():
        failures.append("/commons/index.html is missing from dist/")
        body = ""
    else:
        body = read(page)
        unit = "thread" if total == 1 else "threads"
        if f"The commons &middot; {total} {unit} &middot; GitHub Discussions" not in body:
            failures.append(f"/commons/: kicker does not state {total} {unit}")
        if "<h1 class=\"h-title\">The commons.</h1>" not in body:
            failures.append("/commons/: missing the page heading")
        if f'href="{BASE}"' not in body:
            failures.append("/commons/: no link to open the Commons on GitHub")
        if f'href="{BASE}/new"' not in body:
            failures.append("/commons/: no 'Start a thread' link")
        if "Before you post" not in body:
            failures.append("/commons/: the rules block is missing")
        if "<ol class=\"commons-rules\">" not in body:
            failures.append("/commons/: no numbered rules list")
        for need, label in (
                ("contacting", "the no-contact rule"),
                ("source", "the source rule"),
                ("Be kind", "the kindness rule"),
                ("Corrections go to General", "the corrections rule")):
            if need not in body:
                failures.append(f"/commons/: rules are missing {label}")
        if fetched and f"Latest threads &middot; snapshot {html.escape(when(fetched))}" not in body:
            failures.append("/commons/: does not print the snapshot fetch time")

        rows = re.findall(
            r'<li class="commons-thread" data-cat="([^"]*)"><a href="([^"]+)"[^>]*>'
            r'<span class="commons-cat">([^<]*)</span>'
            r'<b class="commons-thread-title">([^<]*)</b>'
            r'(?:<span class="commons-thread-prompt">([^<]*)</span>)?'
            r'<span class="commons-thread-meta">([^<]*)<span', body)
        shown = [t for t in threads[:30]
                 if str(t.get("title") or "").strip()
                 and str(t.get("url") or "").strip()]
        if len(rows) != len(shown):
            failures.append(f"/commons/: renders {len(rows)} thread rows, "
                            f"expected {len(shown)} (latest 30 at most)")
        for i, (t, row) in enumerate(zip(shown, rows)):
            cat, href, _role, title, prompt, meta = row
            if href != str(t.get("url")):
                failures.append(f"/commons/: thread {i} links {href!r}, "
                                f"snapshot has {t.get('url')!r}")
            if html.unescape(title) != str(t.get("title") or ""):
                failures.append(f"/commons/: thread {i} title differs from snapshot")
            if cat != str(t.get("category_slug") or ""):
                failures.append(f"/commons/: thread {i} category differs from snapshot")
            if html.unescape(prompt or "") != str(t.get("excerpt") or ""):
                failures.append(f"/commons/: thread {i} opening excerpt differs "
                                f"from the snapshot")
            replies = int(t.get("replies") or 0)
            reply_lab = f"{replies} repl{'y' if replies == 1 else 'ies'}"
            if reply_lab not in html.unescape(meta):
                failures.append(f"/commons/: thread {i} does not state {reply_lab!r}")
            author = str(t.get("author") or "").strip()
            if author and f"@{author}" not in html.unescape(meta):
                failures.append(f"/commons/: thread {i} hides its author @{author}")
        if not threads and "No threads have been opened yet" not in body:
            failures.append("/commons/: empty snapshot but no honest empty state")
        if threads and "No threads have been opened yet" in body:
            failures.append("/commons/: says no threads exist while rendering threads")
        if total > len(shown):
            note = f"showing the latest {len(shown)} of {total}"
            if note not in body:
                failures.append(f"/commons/: total is {total} but the page does "
                                f"not say it is {note!r}")

        # ---- latest replies, or the honest statement that there are none ----
        want_replies = [r for r in latest_replies[:4]
                        if str(r.get("body") or "").strip()
                        and str(r.get("url") or "").strip()]
        if want_replies:
            reply_rows = re.findall(
                r'<li class="commons-reply"><a href="([^"]+)"[^>]*>'
                r'<span class="commons-reply-meta">'
                r'((?:<span class="commons-answer">Answer</span>)?[^<]*)</span>'
                r'<p class="commons-reply-body">([^<]*)</p>'
                r'<span class="commons-reply-on">on <b>([^<]*)</b>', body)
            if len(reply_rows) != len(want_replies):
                failures.append(f"/commons/: renders {len(reply_rows)} reply "
                                f"cards, expected {len(want_replies)}")
            for i, (r, row) in enumerate(zip(want_replies, reply_rows)):
                rhref, rmeta, rbody, rtitle = row
                if rhref != str(r.get("url")):
                    failures.append(f"/commons/: reply {i} links {rhref!r}, "
                                    f"snapshot has {r.get('url')!r}")
                if html.unescape(rbody) != str(r.get("body") or ""):
                    failures.append(f"/commons/: reply {i} body differs from snapshot")
                if html.unescape(rtitle) != str(r.get("thread_title") or ""):
                    failures.append(f"/commons/: reply {i} names the wrong thread")
                plain = html.unescape(rmeta)
                author = str(r.get("author") or "").strip()
                if author and f"@{author}" not in plain:
                    failures.append(f"/commons/: reply {i} hides its author @{author}")
                try:
                    day = when(r.get("created")).split(",")[0]
                    if day not in plain:
                        failures.append(f"/commons/: reply {i} does not print {day!r}")
                except ValueError:
                    pass
                if ("commons-answer" in rmeta) != bool(r.get("answer")):
                    failures.append(f"/commons/: reply {i} answer badge disagrees "
                                    f"with the snapshot")
            if "No replies yet" in body or 'class="commons-quiet"' in body:
                failures.append("/commons/: says no replies exist while rendering replies")
        else:
            if 'class="commons-replies"' in body:
                failures.append("/commons/: renders reply cards while the snapshot has none")
            if 'class="commons-quiet"' not in body or "No replies yet" not in body:
                failures.append("/commons/: zero replies in the snapshot but the "
                                "page does not say so")

        cats = [c for c in (doc.get("categories") or []) if c.get("slug")]
        if not cats:
            cats = [{"slug": s} for s in ("show-and-tell", "general", "q-a",
                                          "ideas", "polls", "announcements")]
        cat_slugs = [c["slug"] for c in cats]
        for c in cats:
            slug = c["slug"]
            if f'{BASE}/categories/{slug}"' not in body:
                failures.append(f"/commons/: no link to the category {slug!r}")
        if '<ul class="commons-cats">' not in body:
            failures.append("/commons/: no category list")
        want_start = [s for s in START_CATS if s in cat_slugs]
        for slug in want_start:
            if f'href="{BASE}/new?category={slug}"' not in body:
                failures.append(f"/commons/: no direct start-thread link for {slug!r}")
        n_start = len(re.findall(r'class="commons-cat-start"', body))
        if n_start != len(want_start):
            failures.append(f"/commons/: {n_start} start-thread links, expected "
                            f"{len(want_start)}")
        for slug in ("polls", "announcements"):
            if slug in cat_slugs and f'/new?category={slug}"' in body:
                failures.append(f"/commons/: invites new threads in the "
                                f"{slug!r} shelf")
        if not re.search(r"free\s+GitHub\s+account", body):
            failures.append("/commons/: does not say posting needs a GitHub account")

        # ---- the eight ways strip --------------------------------------------
        tax = json.loads(read(ROOT / "data" / "taxonomy.json"))
        way_ids = [str(a["id"]) for a in (tax.get("attachment") or [])
                   if a.get("id")]
        way_hrefs = re.findall(
            r'<a class="commons-way" href="\.\./ways/([a-z-]+)/index\.html"', body)
        if way_hrefs != way_ids:
            failures.append(f"/commons/: ways strip links {way_hrefs}, expected "
                            f"{way_ids}")
        if way_ids and body.count("viz-waymark") < len(way_ids):
            failures.append("/commons/: ways strip marks are missing")

    sitemap = read(DIST / "sitemap.xml")
    if "/commons/" not in sitemap:
        failures.append("sitemap.xml does not list /commons/")

    # ---- the front page and every entry -------------------------------------
    front = read(DIST / "index.html")
    band = re.search(r'<section class="section commons-band" id="commons">.*?</section>',
                     front, re.S)
    if not band:
        failures.append("front page: the commons band is missing")
    else:
        b = band.group(0)
        unit = "thread" if total == 1 else "threads"
        if f"The commons &middot; {total} {unit}" not in b:
            failures.append(f"front page: the commons band does not state "
                            f"{total} {unit}")
        if 'href="commons/index.html"' not in b:
            failures.append("front page: the commons band has no door to /commons/")
        if fetched and html.escape(f"Snapshot {when(fetched)}") not in b:
            failures.append("front page: the commons band does not print the "
                            "snapshot fetch time")
        band_rows = re.findall(
            r'<a class="commons-band-thread" href="([^"]+)"', b)
        want_band = [str(t.get("url")) for t in threads[:3]
                     if str(t.get("title") or "").strip()
                     and str(t.get("url") or "").strip()]
        if band_rows != want_band:
            failures.append(f"front page: commons band lists {band_rows}, "
                            f"expected the latest {want_band}")
        if not threads and "No threads yet" not in b:
            failures.append("front page: empty snapshot but the band does not "
                            "say so")
    hero = re.search(r'<p class="hero-doors">.*?</p>', front, re.S)
    if not hero or 'href="commons/index.html">The commons</a>' not in hero.group(0):
        failures.append("front page: the hero has no commons door")
    foot = re.search(r'<footer.*?</footer>', front, re.S)
    if not foot or 'href="commons/index.html">Commons</a>' not in foot.group(0):
        failures.append("front page: the footer has no Commons link")

    ent = json.loads(read(ROOT / "data" / "encyclopedia.json"))
    missing_cta = []
    for e in ent["entries"]:
        p = DIST / "encyclopedia" / f"{e['id']}.html"
        if not p.exists():
            missing_cta.append(f"{e['id']} (page missing)")
        elif ('<p class="ent-commons"><a href="../commons/index.html">' not in read(p)):
            missing_cta.append(e["id"])
    if missing_cta:
        failures.append(f"{len(missing_cta)} encyclopedia page(s) carry no "
                        f"Commons link: {', '.join(missing_cta[:6])}")

    # ---- the scheduled refresh ----------------------------------------------
    wf = read(ROOT / ".github" / "workflows" / "curate-twice-daily.yml")
    if "tools/commons.py --fetch" not in wf:
        failures.append("daily workflow: no `tools/commons.py --fetch` step")
    if not re.search(r'Refresh the Commons feed[\s\S]{0,400}?continue-on-error:\s*true',
                     wf):
        failures.append("daily workflow: the Commons refresh may not fail "
                        "without stopping the edition")
    if not re.search(r'^\s*discussions:\s*read\s*$', wf, re.M):
        failures.append("daily workflow: missing `discussions: read` permission")
    if "GH_TOKEN: ${{ github.token }}" not in wf:
        failures.append("daily workflow: GH_TOKEN is not wired to the job token")

    if failures:
        print("FAIL")
        for f in failures:
            print(" ", f)
        return 1
    state = f"{len(threads)} thread{'s' if len(threads) != 1 else ''}"
    nr = len(latest_replies)
    print(f"ok · /commons/ · {state} (total {total}) · {nr} recent "
          f"repl{'y' if nr == 1 else 'ies'} · {len(cats)} categories · "
          f"{len(want_start)} start links · {len(way_ids)} way marks · "
          f"{len(ent['entries'])} entry links · front band, hero, footer · "
          f"sitemap · workflow fetch")
    return 0


if __name__ == "__main__":
    sys.exit(main())
