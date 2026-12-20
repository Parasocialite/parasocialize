#!/usr/bin/env python3
"""
discovery.py - durable discovery layer for Parasocialize.

The daily engine produces fresh, source-grounded material. This module turns it
into things a reader or crawler can keep finding:

  - data/brief_history.json: one compact record per UTC day's grounded brief
    (ok or honest skipped/failed), so a brief can have a permanent permalink and
    an RSS entry instead of disappearing when brief_today.json is replaced.
  - data/topic_hubs.json: curated, auto-populated topic hubs joining related
    encyclopedia entries, signed reporting and daily-brief mentions.
  - entry_coverage(): brief -> entry, story -> entry and hub -> entry backlinks.
  - page metadata enhancement: canonical/OG/Twitter tags, JSON-LD (NewsArticle,
    Article, CollectionPage, WebSite/Organization, WebPage), the optional
    privacy-first Cloudflare Web Analytics beacon (only when a site tag is
    configured), and an idempotent model-free metadata pass.
  - data/page_lastmod.json: content-hash tracking so sitemap lastmod moves only
    when a page actually changes (ignoring the story pages' 'Nd ago' label,
    which would otherwise flap every page every day).

No model key, no cookies, no invented facts. All data read here already passed
the site's source gates.
"""
from __future__ import annotations

import datetime
import hashlib
import html
import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SITE = "https://www.parasocialize.com"
BRIEF_HISTORY = DATA / "brief_history.json"
TOPIC_HUBS = DATA / "topic_hubs.json"
PAGE_LASTMOD = DATA / "page_lastmod.json"
DEFAULT_OG = SITE + "/img/podcasts/parasocialize.jpg"
EXCLUDE_PARTS = {".git", "node_modules", "dist", "data", "tools",
                 "research-cache", "episode", "__pycache__"}

BRIEF_NOTE = ("Stateful record of every UTC day's grounded brief, written by "
              "tools/discovery.py from daily_brief.py's validated document. "
              "One record per day, newest last; source excerpts stay in the "
              "day's own validation and are not duplicated here.")
PAGE_NOTE = ("Content-hash lastmod ledger for sitemap.xml, written by "
             "tools/discovery.py during build_cards.py. A page keeps its "
             "old lastmod while its bytes (ignoring relative 'Nd ago' labels) "
             "are unchanged; it moves to the build date only when it changes.")
HUB_NOTE = ("Curated topic hubs for /topics/. A hub names subjects and seeds; "
            "membership in entries, signed stories and briefs is computed at "
            "build time from the record and is never written back here.")


def now_utc():
    return datetime.datetime.now(datetime.timezone.utc)


def load_json(path, default):
    try:
        return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save_json(path, obj, indent=1):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=indent) + "\n",
                    encoding="utf-8")


def plain(s) -> str:
    s = html.unescape(str(s or ""))
    s = re.sub(r"<[^>]+>", " ", s)
    return " ".join(s.split())


def esc(s) -> str:
    return html.escape(str(s if s is not None else ""), quote=True)


# ---------------------------------------------------------------- brief history
def _brief_sources_meta(sources):
    out = []
    for s in sources or []:
        if not isinstance(s, dict):
            continue
        out.append({
            "id": s.get("id"),
            "title": plain(s.get("title"))[:240],
            "url": str(s.get("url") or "").strip(),
            "publisher": plain(s.get("publisher"))[:120],
            "at": str(s.get("at") or "")[:40],
            "chars": int(s.get("chars") or 0),
        })
    return out


def compact_brief_record(doc):
    """Store what an archive page/feed needs, without repeated excerpts."""
    day = str(doc.get("date") or "")[:10]
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", day):
        return None
    st = str(doc.get("status") or "failed")
    rec = {
        "date": day,
        "status": st,
        "generated_at": str(doc.get("generated_at") or ""),
        "sources": _brief_sources_meta(doc.get("sources")),
    }
    if st != "ok":
        rec["reason"] = str(doc.get("reason") or "")[:300]
        return rec
    bb = doc.get("brief") or {}
    rec.update({
        "model": str(doc.get("model") or ""),
        "attempts": doc.get("attempts"),
        "title": plain(bb.get("title")),
        "paragraphs": [
            {"text": plain(p.get("text")),
             "quote": plain(p.get("quote")),
             "source": p.get("source"),
             "entries": list(p.get("entries") or [])}
            for p in (bb.get("paragraphs") or []) if isinstance(p, dict)
        ],
        "entries": list(doc.get("entries") or []),
    })
    return rec


def add_brief_history(doc, path=BRIEF_HISTORY):
    """Insert/replace one day's compact record. Returns record or None."""
    rec = compact_brief_record(doc)
    if not rec:
        return None
    hist = load_json(path, {"_note": BRIEF_NOTE, "days": []})
    days = [d for d in (hist.get("days") or [])
            if isinstance(d, dict) and str(d.get("date") or "") != rec["date"]]
    days.append(rec)
    days.sort(key=lambda d: str(d.get("date") or ""))
    hist = {"_note": BRIEF_NOTE, "days": days,
            "updated": str(doc.get("generated_at") or now_utc().isoformat())}
    save_json(path, hist, indent=1)
    return rec


def load_brief_days(path=BRIEF_HISTORY):
    doc = load_json(path, {"days": []})
    return [d for d in (doc.get("days") or []) if isinstance(d, dict)]


def ok_brief_days(days=None):
    days = load_brief_days() if days is None else days
    out = []
    for d in days:
        if d.get("status") != "ok":
            continue
        if not str(d.get("title") or "").strip():
            continue
        if not isinstance(d.get("paragraphs"), list):
            continue
        out.append(d)
    out.sort(key=lambda d: str(d.get("date") or ""), reverse=True)
    return out


# ------------------------------------------------------------------ topic hubs
def load_topic_hubs(path=TOPIC_HUBS):
    doc = load_json(path, {"hubs": []})
    return [h for h in (doc.get("hubs") or [])
            if isinstance(h, dict) and h.get("slug")]


def match_terms(text, terms) -> bool:
    low = str(text or "").lower()
    for term in terms or []:
        t = str(term or "").strip().lower()
        if not t:
            continue
        if not re.search(r"(?<![a-z0-9])" + re.escape(t)
                         + r"(?:s|es)?(?![a-z0-9])", low):
            continue
        return True
    return False


def _story_text(card) -> str:
    bits = [card.get("headline"), card.get("one_line"), card.get("take")]
    for s in card.get("sources") or []:
        if isinstance(s, dict):
            bits += [s.get("title"), s.get("publisher")]
    return " ".join(str(b or "") for b in bits)


def _entry_text(entry) -> str:
    # Title/summary only: significance often mentions other subjects by analogy
    # ("every companion app is this argument...") and would pull unrelated
    # entries into a keyword-matched hub.
    return " ".join(str(entry.get(k) or "") for k in
                    ("id", "title", "summary")) + " " + \
        " ".join(str(s) for s in (entry.get("sections") or []))


def _brief_text(day) -> str:
    bits = [day.get("title")]
    for p in day.get("paragraphs") or []:
        if isinstance(p, dict):
            bits += [p.get("text"), p.get("quote")]
    for s in day.get("sources") or []:
        if isinstance(s, dict):
            bits.append(s.get("title"))
    return " ".join(str(b or "") for b in bits)


def match_hubs(hubs, entries, cards, brief_days):
    """Return {slug: {hub, entries, cards, briefs}} by the hub's own rules."""
    out = {}
    for hub in hubs:
        hslug = str(hub["slug"])
        eids = set(hub.get("entry_ids") or [])
        ekeys = hub.get("entry_keywords") or []
        esecs = set(hub.get("entry_sections") or [])
        members = {"hub": hub, "entries": [], "cards": [], "briefs": []}
        for e in entries:
            if (e.get("id") in eids
                    or (esecs and set(e.get("sections") or []) & esecs)
                    or (ekeys and match_terms(_entry_text(e), ekeys))):
                members["entries"].append(e)
        members["entries"].sort(key=lambda e: (
            int(e.get("year") or 0), str(e.get("title") or "")))
        matched_eids = {e.get("id") for e in members["entries"]}
        s_slugs = set(hub.get("story_slugs") or [])
        s_sections = set(hub.get("story_sections") or [])
        s_keys = hub.get("story_keywords") or []
        for c in cards:
            in_sec = c.get("section") in s_sections
            if (c.get("slug") in s_slugs
                    or (s_sections and in_sec and
                        (not s_keys or match_terms(_story_text(c), s_keys)))
                    or (s_keys and match_terms(_story_text(c), s_keys))):
                members["cards"].append(c)
        members["cards"].sort(key=lambda c: (str(c.get("filed") or ""),
                                             c.get("res") or 0), reverse=True)
        b_keys = hub.get("brief_keywords") or []
        for day in ok_brief_days(brief_days):
            paras = day.get("paragraphs") or []
            day_eids = {eid for p in paras for eid in (p.get("entries") or [])}
            if (day_eids & matched_eids) or (
                    b_keys and match_terms(_brief_text(day), b_keys)):
                members["briefs"].append(day)
        members["briefs"].sort(key=lambda d: str(d.get("date") or ""),
                               reverse=True)
        out[hslug] = members
    return out


# --------------------------------------------------------- backlinks / coverage
def effective_crosslinks(cards, entries, stored=None):
    """Stored editor links unioned with the deterministic crosslink matcher."""
    computed = {}
    try:
        import crosslink
        computed, _ = crosslink.build(cards, entries)
    except Exception:
        computed = {}
    stored = stored or {}
    out = {}
    for c in cards:
        slug = c.get("slug")
        ids = []
        for src in (stored.get(slug), computed.get(slug)):
            for eid in src or []:
                if eid not in ids:
                    ids.append(eid)
        if ids:
            out[slug] = ids[:8]
    return out


def entry_coverage(entries, cards, brief_days, hubs_members,
                   story_links=None) -> dict:
    by_eid = {e.get("id"): e for e in entries}
    cov = {eid: {"stories": [], "briefs": [], "hubs": []} for eid in by_eid}
    card_by_slug = {c.get("slug"): c for c in cards}
    for slug, eids in (story_links or {}).items():
        c = card_by_slug.get(slug) or {}
        if not c.get("headline"):
            continue
        for eid in eids or []:
            if eid in cov:
                cov[eid]["stories"].append({
                    "slug": slug, "headline": c.get("headline") or slug,
                    "one_line": c.get("one_line") or "",
                    "filed": str(c.get("filed") or "")[:10],
                    "publisher": ((c.get("sources") or [{}])[0].get("publisher")
                                  or ""),
                })
    for eid in cov:
        cov[eid]["stories"].sort(key=lambda s: s["filed"], reverse=True)
        seen = set()
        cov[eid]["stories"] = [
            s for s in cov[eid]["stories"]
            if not (s["slug"] in seen or seen.add(s["slug"]))
        ]
    for day in ok_brief_days(brief_days):
        for pi, para in enumerate(day.get("paragraphs") or [], 1):
            if not isinstance(para, dict):
                continue
            for eid in para.get("entries") or []:
                if eid not in cov:
                    continue
                cov[eid]["briefs"].append({
                    "date": day.get("date"),
                    "title": day.get("title") or "",
                    "anchor": f"brief-p{pi}",
                    "paragraph": para.get("text") or "",
                    "quote": para.get("quote") or "",
                })
    for eid in cov:
        cov[eid]["briefs"].sort(key=lambda b: str(b.get("date") or ""),
                                reverse=True)
    for slug, mem in (hubs_members or {}).items():
        hub = mem.get("hub") or {}
        for e in mem.get("entries") or []:
            eid = e.get("id")
            if eid in cov:
                cov[eid]["hubs"].append({
                    "slug": slug, "title": hub.get("title") or slug,
                    "blurb": hub.get("blurb") or "",
                })
    return cov


# ------------------------------------------------------------ page images/meta
def _manifest_map(manifest):
    return {i.get("slug"): i for i in ((manifest or {}).get("items") or [])
            if isinstance(i, dict)}


def local_image_abs(manifest, slug, allow_person=False):
    """Absolute URL for a local image record, or "" if it cannot be shared.

    Open Graph / JSON-LD images are promotional slots, so records marked as
    depicting real people are displaced here as they are on cards.
    """
    it = _manifest_map(manifest).get(slug) or {}
    if it.get("depiction") == "person" and not allow_person:
        return ""
    local = str(it.get("local") or "").strip()
    if local and (ROOT / local).exists():
        if local.startswith("http"):
            return local
        return SITE + "/" + local.lstrip("/")
    return ""


def card_og_image(manifest, card):
    own = local_image_abs(manifest, card.get("slug"))
    if own:
        return own
    return local_image_abs(manifest, f"aisle-{card.get('section')}") or ""


def _attr(raw, pat):
    m = re.search(pat, raw or "", re.I | re.S)
    return html.unescape(m.group(1)).strip() if m else ""


def _head_parts(text):
    title = _attr(text, r"<title[^>]*>(.*?)</title>")
    desc = _attr(text, r'<meta[^>]+name=["\']description["\'][^>]+content=["\'](.*?)["\']')
    canonical = _attr(text, r'<link[^>]+rel=["\']canonical["\'][^>]+href=["\'](.*?)["\']')
    if not title:
        title = _attr(text, r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\'](.*?)["\']')
    if not desc:
        desc = _attr(text, r'<meta[^>]+property=["\']og:description["\'][^>]+content=["\'](.*?)["\']')
    return plain(title), plain(desc), canonical


def _set_meta(head: str, attr: str, key: str, content: str) -> str:
    if not content:
        return head
    pat = re.compile(rf'<meta\s+{attr}=["\']{re.escape(key)}["\'][^>]*>', re.I)
    new = f'<meta {attr}="{key}" content="{esc(content)}">'
    if pat.search(head):
        return pat.sub(lambda _: new, head, count=1)
    return head + new + "\n"


def json_ld_script(obj) -> str:
    body = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    body = body.replace("</", "<\\/")
    return ('<script type="application/ld+json">' + body + '</script>\n')


def organization_ld():
    return {"@type": "Organization", "name": "Parasocialize", "url": SITE + "/",
            "logo": {"@type": "ImageObject",
                     "url": SITE + "/icon-512.png"}}


def website_ld():
    return {"@type": "WebSite", "name": "Parasocialize",
            "url": SITE + "/", "description":
            "A source-honest field guide to one-sided attachment.",
            "publisher": organization_ld()}


def news_article_ld(title, desc, url, date, *, date_modified=None,
                    body="", section="", citations=None, mentions=None,
                    image=""):
    out = {
        "@context": "https://schema.org", "@type": "NewsArticle",
        "headline": plain(title)[:200], "description": plain(desc)[:350],
        "url": url, "mainEntityOfPage": {"@type": "WebPage", "@id": url},
        "datePublished": str(date)[:10],
        "dateModified": str(date_modified or date)[:10],
        "author": {"@type": "Organization", "name": "Parasocialize",
                   "url": SITE + "/"},
        "publisher": organization_ld(),
        "isPartOf": {"@type": "WebSite", "name": "Parasocialize",
                     "url": SITE + "/"},
    }
    if body:
        out["articleBody"] = plain(body)
    if section:
        out["articleSection"] = str(section)
    cites = [c for c in (citations or []) if str(c or "").startswith("http")]
    if cites:
        out["citation"] = cites
    if mentions:
        out["mentions"] = mentions
    if image:
        out["image"] = [image]
    return out


def article_ld(title, desc, url, *, citations=None, keywords=None,
               image=""):
    out = {
        "@context": "https://schema.org", "@type": "Article",
        "headline": plain(title)[:200], "description": plain(desc)[:350],
        "url": url, "mainEntityOfPage": {"@type": "WebPage", "@id": url},
        "author": {"@type": "Organization", "name": "Parasocialize",
                   "url": SITE + "/"},
        "publisher": organization_ld(),
        "isPartOf": {"@type": "WebSite", "name": "Parasocialize",
                     "url": SITE + "/"},
    }
    cites = [c for c in (citations or []) if str(c or "").startswith("http")]
    if cites:
        out["citation"] = cites
    if keywords:
        out["keywords"] = ", ".join(str(k) for k in keywords if k)
    if image:
        out["image"] = [image]
    return out


def collection_ld(title, desc, url, items, *, about=""):
    out = {
        "@context": "https://schema.org", "@type": "CollectionPage",
        "name": plain(title)[:200], "description": plain(desc)[:350],
        "url": url, "isPartOf": {"@type": "WebSite", "name": "Parasocialize",
                                 "url": SITE + "/"},
        "mainEntity": {
            "@type": "ItemList",
            "itemListElement": [
                {"@type": "ListItem", "position": i,
                 "url": str(u), "name": plain(n)[:180]}
                for i, (n, u) in enumerate(items[:60], 1)
                if str(u or "").startswith("http")
            ],
        },
    }
    if about:
        out["about"] = {"@type": "Thing", "name": plain(about)}
    return out


def webpage_ld(title, desc, url):
    return {
        "@context": "https://schema.org", "@type": "WebPage",
        "name": plain(title)[:200], "url": url,
        "description": plain(desc)[:350],
        "isPartOf": {"@type": "WebSite", "name": "Parasocialize",
                     "url": SITE + "/"},
    }


def analytics_snippet(tag: str) -> str:
    tag = str(tag or "").strip()
    if not tag:
        return ""
    payload = esc(json.dumps({"token": tag}, separators=(",", ":")))
    return ('<script defer src="https://static.cloudflareinsights.com/'
            f'beacon.min.js" data-cf-beacon="{payload}"></script>\n')


def inject_analytics(text: str, tag: str) -> str:
    text = re.sub(r'<script[^>]+cloudflareinsights\.com/beacon\.min\.js'
                  r'[^>]*>.*?</script>\s*', "", text, flags=re.I | re.S)
    snip = analytics_snippet(tag)
    if snip and "</body>" in text:
        text = text.replace("</body>", snip + "</body>", 1)
    return text


def _brief_day_ld(day):
    url = f"{SITE}/brief/{day.get('date')}/"
    paras = day.get("paragraphs") or []
    body = "\n\n".join(str(p.get("text") or "") for p in paras
                       if isinstance(p, dict))
    desc = (paras[0].get("text") if paras else day.get("title")) or ""
    citations = [s.get("url") for s in (day.get("sources") or [])
                 if isinstance(s, dict)]
    mentions = [{"@type": "Thing", "name": str(eid), "url":
                 f"{SITE}/encyclopedia/{eid}.html"}
                for eid in (day.get("entries") or [])]
    return news_article_ld(day.get("title") or "Daily brief", desc, url,
                           day.get("date"), body=body, citations=citations,
                           mentions=mentions, section="Daily brief")


def enhance_site(data, enc, manifest, brief_days, hubs_members,
                 analytics_tag: str = "", today: str = "",
                 root=ROOT):
    """Idempotent social/OG/JSON-LD/brief-feed/analytics metadata pass."""
    root = pathlib.Path(root)
    today = today or now_utc().date().isoformat()
    cards_by_slug = {c.get("slug"): c for c in (data.get("cards") or [])}
    entries_by_id = {e.get("id"): e for e in (enc.get("entries") or [])}
    ok_days = ok_brief_days(brief_days)
    day_by_date = {str(d.get("date"))[:10]: d for d in ok_days}
    brief_default = DEFAULT_OG
    changed = 0
    for path in sorted(root.rglob("*.html")):
        relp = path.relative_to(root)
        if any(part in EXCLUDE_PARTS or part.startswith(".")
               for part in relp.parts):
            continue
        rel = relp.as_posix()
        try:
            src = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if "</head>" not in src:
            continue
        head, sep, rest = src.partition("</head>")
        title, desc, canonical = _head_parts(head)
        canonical = canonical or (SITE + "/" + (
            rel[:-10] + "/" if rel.endswith("index.html") and rel != "index.html"
            else rel.replace("index.html", "")))
        noindex = bool(re.search(r'<meta[^>]+name=["\']robots["\'][^>]+'
                                 r'content=["\'][^"\']*noindex', head, re.I))
        image = ""
        ld_obj = None
        og_type = "website"
        m_card = re.match(r"^radar/(.+)\.html$", rel)
        m_entry = re.match(r"^encyclopedia/(.+)\.html$", rel)
        m_brief = re.match(r"^brief/(\d{4}-\d{2}-\d{2})/index\.html$", rel)
        m_hub = re.match(r"^topics/([^/]+)/index\.html$", rel)
        if m_card:
            c = cards_by_slug.get(m_card.group(1))
            if c:
                image = card_og_image(manifest, c)
                og_type = "article"
                if not noindex:
                    ld_obj = news_article_ld(
                        c.get("headline") or title, c.get("one_line") or desc,
                        canonical, c.get("filed") or today,
                        body=c.get("take") or "",
                        section=c.get("section") or "",
                        citations=[s.get("url") for s in
                                   (c.get("sources") or []) if isinstance(s, dict)],
                        image=image)
        elif m_entry:
            e = entries_by_id.get(m_entry.group(1))
            if e:
                image = local_image_abs(manifest, e.get("id")) or ""
                og_type = "article"
                if not noindex:
                    ld_obj = article_ld(
                        e.get("title") or title, e.get("summary") or desc,
                        canonical,
                        citations=[s.get("url") for s in
                                   (e.get("sources") or []) if isinstance(s, dict)],
                        keywords=list(e.get("medium") or []) +
                        list(e.get("sections") or []), image=image)
        elif m_brief:
            day = day_by_date.get(m_brief.group(1))
            if day:
                image = brief_default
                og_type = "article"
                if not noindex:
                    ld_obj = _brief_day_ld(day)
        elif rel == "brief/index.html":
            image = brief_default
            if not noindex:
                ld_obj = collection_ld(
                    title or "Daily briefs", desc or
                    "Source-checked daily briefs from the wire and the record.",
                    canonical, [(d.get("title") or d.get("date"),
                                 f"{SITE}/brief/{d.get('date')}/")
                                for d in ok_days], about="Daily briefs")
        elif rel == "topics/index.html":
            if not noindex:
                ld_obj = collection_ld(
                    title or "Topics", desc or "Topic hubs from the record.",
                    canonical,
                    [((hubs_members.get(h.get("slug")) or {}).get("hub", h)
                      .get("title") or h.get("slug"),
                      f"{SITE}/topics/{h.get('slug')}/")
                     for h in (hubs_members.values() and
                               [m.get("hub") for m in hubs_members.values()]
                               or [])], about="Topics")
        elif m_hub:
            mem = hubs_members.get(m_hub.group(1))
            if mem:
                hub = mem.get("hub") or {}
                for e in mem.get("entries") or []:
                    image = local_image_abs(manifest, e.get("id")) or ""
                    if image:
                        break
                if not noindex:
                    items = [(e.get("title"), f"{SITE}/encyclopedia/{e.get('id')}.html")
                             for e in (mem.get("entries") or [])]
                    items += [(c.get("headline"), f"{SITE}/radar/{c.get('slug')}.html")
                              for c in (mem.get("cards") or [])]
                    items += [((d.get("title") or "Daily brief"),
                               f"{SITE}/brief/{d.get('date')}/")
                              for d in (mem.get("briefs") or [])]
                    ld_obj = collection_ld(
                        hub.get("title") or title, hub.get("blurb") or desc,
                        canonical, items, about=hub.get("title") or "")
        elif rel == "index.html":
            image = brief_default
            if not noindex:
                ld_obj = {"@context": "https://schema.org",
                          "@graph": [website_ld(), organization_ld()]}
        if not ld_obj and not noindex:
            ld_obj = webpage_ld(title, desc, canonical)
        # ---- global social/feed metadata (seed for non-build_cards pages) ----
        head = _set_meta(head, "property", "og:type", og_type)
        head = _set_meta(head, "property", "og:site_name", "Parasocialize")
        head = _set_meta(head, "property", "og:url", canonical)
        head = _set_meta(head, "property", "og:title", title)
        head = _set_meta(head, "property", "og:description", desc)
        head = _set_meta(head, "property", "og:image", image or brief_default)
        width = "summary_large_image" if (image or brief_default) else "summary"
        head = _set_meta(head, "name", "twitter:card", width)
        head = _set_meta(head, "name", "twitter:title", title)
        head = _set_meta(head, "name", "twitter:description", desc)
        head = _set_meta(head, "name", "twitter:image", image or brief_default)
        if "/brief/feed.xml" not in head:
            head += (f'<link rel="alternate" type="application/rss+xml" '
                     f'title="Parasocialize - daily briefs" '
                     f'href="{SITE}/brief/feed.xml">\n')
        head = re.sub(r'\s*<script\s+type=["\']application/ld\+json["\']'
                      r'[^>]*>.*?</script>', "", head, flags=re.I | re.S)
        if ld_obj is not None:
            head += json_ld_script(ld_obj)
        out = head + sep + rest
        if not noindex:
            out = inject_analytics(out, analytics_tag)
        elif analytics_tag:
            out = inject_analytics(out, "")
        if out != src:
            path.write_text(out, encoding="utf-8")
            changed += 1
    return changed


# --------------------------------------------------------------- sitemap dates
def page_date_seed(data, enc, brief_days, hubs_members, today=""):
    """Initial lastmod dates for pages without an existing hash record."""
    today = today or now_utc().date().isoformat()
    seed = {}
    for c in data.get("cards") or []:
        seed[f"radar/{c.get('slug')}.html"] = str(c.get("filed") or today)[:10]
    for d in ok_brief_days(brief_days):
        seed[f"brief/{d.get('date')}/index.html"] = str(d.get("date"))[:10]
    latest_brief = (str((ok_brief_days(brief_days) or [{}])[0].get("date") or "")
                    [:10] or today)
    seed["brief/index.html"] = latest_brief
    for slug, mem in (hubs_members or {}).items():
        dates = [str(c.get("filed") or "")[:10] for c in mem.get("cards") or []]
        dates += [str(d.get("date") or "")[:10] for d in mem.get("briefs") or []]
        seed[f"topics/{slug}/index.html"] = max(dates) if dates else today
    seed["topics/index.html"] = max(
        [v for k, v in seed.items() if k.startswith("topics/")] or [today])
    return seed


def load_page_lastmod(path=PAGE_LASTMOD):
    doc = load_json(path, {"pages": {}})
    return doc.get("pages") if isinstance(doc.get("pages"), dict) else {}


def url_to_rel(url: str) -> str:
    path = str(url or "")
    if path.startswith(SITE):
        path = path[len(SITE):]
    path = path.split("#")[0].split("?")[0].strip("/")
    if not path:
        return "index.html"
    if path.endswith(".html"):
        return path
    return path + "/index.html"


def update_page_lastmod(root=ROOT, now=None, seed=None, path=PAGE_LASTMOD):
    root = pathlib.Path(root)
    now = now or now_utc()
    today = now.date().isoformat()
    seed = seed or {}
    prev = load_page_lastmod(path)
    pages = {}
    for f in sorted(root.rglob("*.html")):
        relp = f.relative_to(root)
        if any(part in EXCLUDE_PARTS or part.startswith(".")
               for part in relp.parts):
            continue
        rel = relp.as_posix()
        try:
            raw = f.read_bytes()
        except OSError:
            continue
        # Line endings differ between a Windows checkout (CRLF) and the Linux
        # runner (LF). Normalise to LF before hashing so the same page does not
        # look newly edited on every platform and reset every lastmod.
        raw_lf = raw.replace(b"\r\n", b"\n")
        # The optional cookieless analytics beacon is boilerplate injected into
        # every page; enabling/disabling it is not a content edit and must not
        # move every lastmod to the day it was switched on.
        def _strip_analytics(b):
            return re.sub(rb'<script[^>]+cloudflareinsights\.com/beacon\.min\.js'
                          rb'[^>]*>.*?</script>\s*', b"", b, flags=re.I | re.S)
        raw_lf = _strip_analytics(raw_lf)
        norm = re.sub(rb"(?:\xc2\xb7|&middot;|\xb7) (?:today|\d+d ago)", b" - age", raw_lf)
        h = hashlib.sha256(norm).hexdigest()
        old = prev.get(rel) or {}
        # Migration: hashes written before line-ending normalisation were taken
        # over CRLF on Windows. If the only difference is EOL, keep the date.
        legacy_norm = re.sub(rb"(?:\xc2\xb7|&middot;|\xb7) (?:today|\d+d ago)",
                             b" - age", _strip_analytics(raw))
        legacy_h = hashlib.sha256(legacy_norm).hexdigest()
        if (old.get("hash") == h or old.get("hash") == legacy_h) and old.get("lastmod"):
            lm = old["lastmod"]
        elif old:
            lm = today
        else:
            lm = seed.get(rel) or today
        pages[rel] = {"hash": h, "lastmod": str(lm)[:10]}
    doc = {"_note": PAGE_NOTE, "updated": now.isoformat(), "pages": pages}
    save_json(path, doc, indent=1)
    return pages


def sitemap_lastmod(url: str, pages: dict, fallback: str) -> str:
    rec = (pages or {}).get(url_to_rel(url)) or {}
    return str(rec.get("lastmod") or fallback)[:10]
