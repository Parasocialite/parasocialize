#!/usr/bin/env python3
"""verify_discovery.py - the durable discovery layer is really deployed.

Reads dist/ after build_deploy.py and asserts all four pieces:
  1. daily brief archive: every ok brief in brief_history.json has a permanent
     /brief/<date>/ page with title, paragraphs, verified quotes, source URLs,
     record entry links, archive index link and entries in both brief/feed.xml
     and the main radar.xml;
  2. sitemap/metadata: sitemap lastmod matches data/page_lastmod.json for every
     registered page, dates are not one frozen constant, every indexable page
     has parseable JSON-LD and per-page OG/Twitter metadata/URL, expected
     Article/NewsArticle/CollectionPage types;
  3. backlinks/topic hubs: brief -> entry -> brief anchors exist, topic hubs
     exist and are linked from /topics/ and their member entries link back;
  4. measurement: weekly_review.json exists with honest analytics status,
     recommendations enter plan.json, and the Cloudflare beacon is present iff
     PARASOCIALIZE_ANALYTICS_TAG was configured (no silent third-party script).
"""
from __future__ import annotations

import datetime
import html
import json
import os
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
sys.path.insert(0, str(ROOT / "tools"))
import discovery as disc  # noqa: E402

SITE = "https://www.parasocialize.com"


def load(p, default=None):
    try:
        return json.loads(pathlib.Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {} if default is None else default


def read(p):
    return pathlib.Path(p).read_text(encoding="utf-8", errors="replace")


def main() -> int:
    if not DIST.is_dir() or len(list(DIST.rglob("*.html"))) < 100:
        print("REFUSING: dist/ is missing or too small; build_deploy.py must run first")
        return 1
    bad = []
    entries = {e.get("id"): e for e in
               (load(ROOT / "data" / "encyclopedia.json", {"entries": []})
                .get("entries") or [])}
    cards = {c.get("slug"): c for c in
             (load(ROOT / "data" / "shop.json", {"cards": []}).get("cards") or [])}
    brief_days = disc.load_brief_days()
    ok_days = disc.ok_brief_days(brief_days)
    today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()

    # ---------------- 1. brief archive, permalinks, feeds -----------------
    if not ok_days:
        bad.append("brief_history.json has no ok brief record")
    idx = DIST / "brief" / "index.html"
    if not idx.exists():
        bad.append("dist/brief/index.html missing")
    feed_brief = DIST / "brief" / "feed.xml"
    if not feed_brief.exists():
        bad.append("dist/brief/feed.xml missing")
    main_rss = DIST / "radar.xml"
    if not main_rss.exists():
        bad.append("dist/radar.xml missing")
    brief_feed_text = read(feed_brief) if feed_brief.exists() else ""
    main_rss_text = read(main_rss) if main_rss.exists() else ""
    idx_text = read(idx) if idx.exists() else ""
    for d in ok_days:
        dt = str(d.get("date") or "")[:10]
        page = DIST / "brief" / dt / "index.html"
        if not page.exists():
            bad.append(f"brief permalink page missing for {dt}")
            continue
        body = read(page)
        if 'rel="canonical"' not in body or f'/{dt}/' not in body:
            bad.append(f"/brief/{dt}/ has no canonical permalink")
        if html.escape(str(d.get("title") or "")) not in body:
            bad.append(f"/brief/{dt}/ missing brief title")
        if f'/{dt}/' not in idx_text:
            bad.append(f"/brief/ index does not link {dt}")
        link = f"{SITE}/brief/{dt}/"
        if link not in brief_feed_text:
            bad.append(f"brief feed missing {dt}")
        if link not in main_rss_text:
            bad.append(f"radar.xml missing brief {dt}")
        srcs = {s.get("id"): s for s in d.get("sources") or []}
        for i, p in enumerate(d.get("paragraphs") or [], 1):
            if f'id="brief-p{i}"' not in body:
                bad.append(f"/brief/{dt}/ paragraph anchor p{i} missing")
            if html.escape(str(p.get("text") or "")) not in body:
                bad.append(f"/brief/{dt}/ paragraph {i} text missing")
            q = html.escape(str(p.get("quote") or ""))
            if q and q not in body:
                bad.append(f"/brief/{dt}/ paragraph {i} quote missing")
            s = srcs.get(p.get("source")) or {}
            if str(s.get("url") or "") and f'href="{html.escape(str(s["url"]))}"' not in body:
                bad.append(f"/brief/{dt}/ source URL missing")
            for eid in p.get("entries") or []:
                if f'../../encyclopedia/{eid}.html' not in body:
                    bad.append(f"/brief/{dt}/ missing entry link {eid}")
                ep = DIST / "encyclopedia" / f"{eid}.html"
                if ep.exists():
                    et = read(ep)
                    href = f'../brief/{dt}/index.html#brief-p{i}'
                    if href not in et:
                        bad.append(f"entry {eid} has no backlink to {href}")
                else:
                    bad.append(f"brief cites missing entry page {eid}")
    # today/front link to today's permalink when today's brief is ok
    today_ok = next((d for d in ok_days if str(d.get("date"))[:10] == today), None)
    if today_ok:
        for label, f in (("/today/", DIST / "today" / "index.html"),
                         ("/", DIST / "index.html")):
            if f.exists():
                t = read(f)
                if f'brief/{today}/index.html' not in t:
                    bad.append(f"{label} does not link today's brief permalink")

    # ---------------- 2. sitemap, metadata, JSON-LD -----------------------
    sm = DIST / "sitemap.xml"
    if not sm.exists():
        bad.append("dist/sitemap.xml missing")
    else:
        smt = read(sm)
        rows = re.findall(r"<loc>([^<]+)</loc><lastmod>([^<]+)</lastmod>", smt)
        if not rows:
            bad.append("sitemap has no loc/lastmod pairs")
        if len(rows) != len(re.findall(r"<url>", smt)):
            bad.append("some sitemap URL(s) lack lastmod")
        pm = load(ROOT / "data" / "page_lastmod.json", {"pages": {}}).get("pages") or {}
        lastmods = set()
        for loc, lm in rows:
            lastmods.add(lm)
            rel = disc.url_to_rel(loc)
            rec = pm.get(rel)
            if not rec:
                bad.append(f"sitemap URL not tracked in page_lastmod.json: {rel}")
            elif str(rec.get("lastmod"))[:10] != lm:
                bad.append(f"sitemap lastmod {lm} != page_lastmod {rec.get('lastmod')} for {rel}")
            if not re.match(r"^\d{4}-\d{2}-\d{2}$", lm):
                bad.append(f"invalid lastmod {lm!r} for {loc}")
        if len(rows) > 60 and len(lastmods) < 2:
            bad.append("all sitemap lastmod dates are one frozen constant")
    meta_checked = 0
    og_images = set()
    ld_types = set()
    for p in sorted(DIST.rglob("*.html")):
        rel = p.relative_to(DIST).as_posix()
        if rel == "404.html":
            continue
        text = read(p)
        head = text.split("</head>", 1)[0]
        if re.search(r'<meta[^>]+name="robots"[^>]+content="[^"]*noindex', head, re.I):
            continue
        meta_checked += 1
        for key in ("og:title", "og:description", "og:url", "og:image"):
            if f'property="{key}"' not in head:
                bad.append(f"{rel}: missing {key}")
                break
        for key in ("twitter:card", "twitter:title", "twitter:description", "twitter:image"):
            if f'name="{key}"' not in head:
                bad.append(f"{rel}: missing {key}")
                break
        mimg = re.search(r'property="og:image" content="([^"]+)"', head)
        if mimg:
            og_images.add(mimg.group(1))
            if not mimg.group(1).startswith("https://"):
                bad.append(f"{rel}: relative og:image")
        if 'rel="alternate" type="application/rss+xml" title="Parasocialize - daily briefs"' not in head:
            bad.append(f"{rel}: missing brief feed alternate")
        lds = re.findall(r'<script type="application/ld\+json">(.*?)</script>', head, re.S)
        if not lds:
            bad.append(f"{rel}: no JSON-LD")
            continue
        try:
            ld = json.loads(lds[0])
        except Exception as ex:
            bad.append(f"{rel}: invalid JSON-LD ({str(ex)[:50]})")
            continue
        t = ld.get("@type") or ""
        if isinstance(t, list):
            ld_types.update(x for x in t if x)
        elif t:
            ld_types.add(t)
        for g in ld.get("@graph") or []:
            gt = (g or {}).get("@type") or ""
            if isinstance(gt, list):
                ld_types.update(x for x in gt if x)
            elif gt:
                ld_types.add(gt)
        if str(ld.get("@context") or "") != "https://schema.org":
            bad.append(f"{rel}: JSON-LD missing schema.org context")
        if rel.startswith("radar/") and t != "NewsArticle":
            bad.append(f"{rel}: expected NewsArticle JSON-LD, got {t}")
        if rel.startswith("encyclopedia/") and rel != "encyclopedia/index.html":
            if rel.endswith(".html") and "/" not in rel[len("encyclopedia/"):]:
                if t != "Article":
                    bad.append(f"{rel}: expected Article JSON-LD, got {t}")
        if re.match(r"brief/\d{4}-\d{2}-\d{2}/index\.html$", rel) and t != "NewsArticle":
            bad.append(f"{rel}: expected NewsArticle JSON-LD, got {t}")
        if rel.startswith("topics/") and not rel == "topics/index.html" and t != "CollectionPage":
            bad.append(f"{rel}: expected CollectionPage JSON-LD, got {t}")
    if meta_checked < 100:
        bad.append(f"only {meta_checked} indexable pages checked for metadata")
    if len(og_images) < 2:
        bad.append("og:image is not page-specific (only one image across the site)")
    for need in ("NewsArticle", "Article", "CollectionPage", "WebSite", "Organization"):
        if need not in ld_types:
            bad.append(f"JSON-LD types missing from deployed pages: {need}")

    # ---------------- 3. topic hubs and backlinks -------------------------
    hubs = disc.load_topic_hubs()
    hubs_members = disc.match_hubs(
        hubs, list(entries.values()), list(cards.values()), brief_days)
    ti = DIST / "topics" / "index.html"
    if not ti.exists():
        bad.append("dist/topics/index.html missing")
    else:
        tit = read(ti)
        for h in hubs:
            if f'{h.get("slug")}/index.html' not in tit:
                bad.append(f"/topics/ does not link hub {h.get('slug')}")
    for slug, mem in hubs_members.items():
        hp = DIST / "topics" / slug / "index.html"
        if not hp.exists():
            bad.append(f"topic hub page missing: {slug}")
            continue
        ht = read(hp)
        if not mem.get("entries") and not mem.get("cards") and not mem.get("briefs"):
            bad.append(f"topic hub {slug} is empty")
        for e in (mem.get("entries") or [])[:3]:
            if f'../../encyclopedia/{e.get("id")}.html' not in ht:
                bad.append(f"topic hub {slug} missing entry {e.get('id')}")
        for c in (mem.get("cards") or [])[:2]:
            if f'../../radar/{c.get("slug")}.html' not in ht:
                bad.append(f"topic hub {slug} missing story {c.get('slug')}")
        for e in (mem.get("entries") or [])[:2]:
            ep = DIST / "encyclopedia" / f"{e.get('id')}.html"
            if ep.exists() and f'../topics/{slug}/index.html' not in read(ep):
                bad.append(f"entry {e.get('id')} does not link back to hub {slug}")

    # ---------------- 4. privacy-first measurement ------------------------
    wr = load(ROOT / "data" / "weekly_review.json")
    if not wr:
        bad.append("data/weekly_review.json missing (run tools/weekly_review.py)")
    else:
        if not wr.get("generated") or not wr.get("metrics"):
            bad.append("weekly_review.json lacks generated/metrics")
        an = wr.get("analytics") or {}
        if an.get("status") not in ("ok", "skipped", "failed"):
            bad.append(f"weekly_review analytics has invalid status {an.get('status')!r}")
        if an.get("status") in ("skipped", "failed") and not an.get("reason"):
            bad.append("weekly_review skipped/failed analytics lacks a reason")
        recs = wr.get("recommendations")
        if not isinstance(recs, list):
            bad.append("weekly_review recommendations is not a list")
        elif recs and not all(r.get("target") and r.get("why") and r.get("command")
                              for r in recs):
            bad.append("weekly_review recommendation lacks target/why/command")
        plan = load(ROOT / "data" / "plan.json")
        if not plan:
            bad.append("data/plan.json missing")
        else:
            pwr = plan.get("weekly_review") or {}
            if pwr.get("generated") != wr.get("generated"):
                bad.append("plan.json weekly_review.generated does not match weekly_review.json")
            if recs and not any(a.get("kind") == "feedback" for a in plan.get("actions") or []):
                bad.append("weekly recommendations did not enter plan.json actions")
    # Optional cookieless beacon: present only when a site tag was configured.
    tag = os.environ.get("PARASOCIALIZE_ANALYTICS_TAG", "").strip()
    for rel in ("index.html", "today/index.html"):
        f = DIST / rel
        if not f.exists():
            continue
        has = "cloudflareinsights.com/beacon.min.js" in read(f)
        if tag and not has:
            bad.append(f"{rel}: analytics tag configured but beacon missing")
        if not tag and has:
            bad.append(f"{rel}: analytics beacon present without configured tag")

    if bad:
        for b in bad[:30]:
            print(f"FAIL {b}")
        print(f"\ndiscovery gate: RED ({len(bad)} problem(s))")
        return 1
    print(f"ok · discovery: {len(ok_days)} brief permalink(s) + brief feed/main RSS · "
          f"{meta_checked} pages with metadata/JSON-LD · {len(hubs_members)} topic hubs · "
          f"sitemap lastmods tracked · weekly feedback in plan · analytics "
          f"{(wr.get('analytics') or {}).get('status')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
