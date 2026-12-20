#!/usr/bin/env python3
"""
newswire.py - one shared news candidate store for the editor, brief, sweeper and desk.

Before this module the daily wire (editor.py), the grounded brief
(daily_brief.py) and the desk sweeper (counter.py) each fetched their own news,
parsed feed dates differently, invented different aggregator filters, and kept
no shared record of what was read. This module owns the common path:

  - fetch_bing_queries() and fetch_rss_feeds(): shared RSS parsing, publisher
    URL unwrapping, aggregator rejection, RFC 822/ISO date normalisation and
    per-query recency windows;
  - fetch_article(): one readable-text extractor with a minimum-text guard;
  - data/news_candidates.json: a capped store keyed by canonical URL holding
    URL, title, publisher, published date, query/group/section memberships,
    first/last seen timestamps, fetched article excerpt, and desk state/
    decision (new, queued, rejected, why, draft id);
  - merge_items(), remember_article(), cached_article(), mark_desk(),
    editor_candidates(), desk_candidates() and prune_store().

The store is a cache and work log, not a publication: nothing here signs a
story or writes the encyclopedia. No model key is used. All network failures
are returned as error telemetry and never become facts.
"""
from __future__ import annotations

import datetime
import email.utils
import hashlib
import html as _html
import json
import pathlib
import re
import ssl
import urllib.parse
import urllib.request
from html.parser import HTMLParser

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_STORE = ROOT / "data" / "news_candidates.json"
UA = ("Mozilla/5.0 (compatible; ParasocializeNewswire/1.0; "
      "+https://www.parasocialize.com)")
TIMEOUT = 15
AGGREGATOR = {"news.google.com", "bing.com", "msn.com", "t.co",
              "tinyurl.com", "l.facebook.com"}
TRACKING_PREFIXES = ("utm_", "fbclid", "gclid", "mc_", "igshid", "vero_",
                     "ref_", "cmpid")
TRACKING_EXACT = {"ref", "source", "via", "share", "smid"}
SECTION_WIRE_GROUP = {
    "general": "The tie itself",
    "idol": "Fans & fandom",
    "creator": "Fans & fandom",
    "character": "Reality & TV",
    "companion": "AI & companions",
    "world": "Sport & crowds",
    "brand": "Virtual figures",
    "crossover": "Fans & fandom",
    "contest": "Fans & fandom",
    "grief": "Mourning & memory",
    "danger": "Fans & fandom",
}
KNOWN_DESK_SECTIONS = {"general", "idol", "creator", "character", "companion",
                       "world", "brand", "crossover", "contest", "grief",
                       "danger"}


# ------------------------------------------------------------------ text/date
def plain(s) -> str:
    s = _html.unescape(str(s or ""))
    s = re.sub(r"<[^>]+>", " ", s)
    return " ".join(s.split())


def decode_bytes(raw) -> str:
    if isinstance(raw, str):
        return raw
    for enc in ("utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def parse_pubdate(s):
    s = str(s or "").strip()
    if not s:
        return None
    try:
        d = email.utils.parsedate_to_datetime(s)
        if d.tzinfo is None:
            d = d.replace(tzinfo=datetime.timezone.utc)
        return d.astimezone(datetime.timezone.utc)
    except Exception:
        pass
    try:
        d = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=datetime.timezone.utc)
        return d.astimezone(datetime.timezone.utc)
    except Exception:
        return None


def iso_datetime(s) -> str:
    """Normalise RFC 822 / ISO / YYYY-MM-DD dates to a UTC ISO timestamp."""
    d = parse_pubdate(s)
    return d.isoformat() if d else ""


def date_from_iso(s):
    s = str(s or "").strip()
    if not s:
        return None
    d = parse_pubdate(s[:10] if len(s) >= 10 else s)
    return d.date() if d else None


def now_utc():
    return datetime.datetime.now(datetime.timezone.utc)


def canonical_url(url) -> str:
    url = str(url or "").strip()
    if not url:
        return ""
    try:
        p = urllib.parse.urlsplit(url)
    except Exception:
        return ""
    if p.scheme.lower() not in ("http", "https") or not p.netloc:
        return ""
    host = p.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    path = p.path or "/"
    if len(path) > 1:
        path = path.rstrip("/")
    pairs = urllib.parse.parse_qsl(p.query, keep_blank_values=True)
    kept = []
    for k, v in pairs:
        kl = k.lower()
        if kl in TRACKING_EXACT or any(kl.startswith(x) for x in TRACKING_PREFIXES):
            continue
        kept.append((k, v))
    query = urllib.parse.urlencode(sorted(kept))
    return urllib.parse.urlunsplit((p.scheme.lower(), host, path, query, ""))


def real_domain(url) -> str:
    try:
        host = urllib.parse.urlsplit(str(url or "")).netloc.lower()
    except Exception:
        return ""
    return host[4:] if host.startswith("www.") else host


def is_aggregator(url_or_host) -> bool:
    s = str(url_or_host or "").strip().lower()
    if "://" in s:
        host = real_domain(s)
    else:
        host = s[4:] if s.startswith("www.") else s
    return host in AGGREGATOR


def unwrap_bing(link) -> str:
    link = str(link or "")
    if "bing.com/news/apiclick" not in link:
        return link
    qs = urllib.parse.urlparse(link).query
    real = urllib.parse.parse_qs(qs).get("url", [""])[0]
    return real or link


def _sha_id(url) -> str:
    return hashlib.sha1(str(url or "").encode("utf-8")).hexdigest()[:16]


def normalize_candidate(raw: dict, source: str = "") -> dict:
    url = str(raw.get("url") or raw.get("link") or "").strip()
    canonical = canonical_url(url) or url
    title = plain(raw.get("title"))[:300]
    publisher = plain(raw.get("publisher") or raw.get("feed_name") or "")
    domain = str(raw.get("domain") or real_domain(url)).lower()
    if domain.startswith("www."):
        domain = domain[4:]
    return {
        "id": _sha_id(url),
        "url": url,
        "canonical_url": canonical,
        "title": title,
        "publisher": publisher,
        "at": iso_datetime(raw.get("at")),
        "domain": domain,
        "snippet": plain(raw.get("snippet"))[:600],
        "source": source or str(raw.get("source") or "news"),
        "unresolved": bool(raw.get("unresolved")) or is_aggregator(domain),
    }


# ------------------------------------------------------------------ fetch feeds
def fetch_text(url, timeout=TIMEOUT) -> str:
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "application/rss+xml, application/atom+xml, text/html, */*",
    })
    with urllib.request.urlopen(req, timeout=timeout,
                                context=ssl.create_default_context()) as r:
        return decode_bytes(r.read())


def fetch_bing_queries(queries, now=None):
    """Fetch Bing News RSS for a list of query specs.

    Each spec is a dict: {query, label, section?, group?, max_age_days?}.
    Returns (items, telemetry). Items are normalised candidate dicts and keep
    all query/group/section fields needed by both the editor and the sweeper.
    """
    import time
    now = now or now_utc()
    items, telemetry = [], []
    for spec in queries or []:
        q = str(spec.get("query") or "").strip()
        if not q:
            continue
        label = str(spec.get("label") or "bing")[:80]
        url = ("https://www.bing.com/news/search?q="
               + urllib.parse.quote_plus(q) + "&format=RSS")
        t0 = time.time()
        try:
            text = fetch_text(url)
        except Exception as ex:
            telemetry.append({"feed": label, "ok": False,
                              "error": str(ex)[:140]})
            continue
        kept = 0
        max_age = spec.get("max_age_days")
        for m in re.finditer(r"<item>(.*?)</item>", text, re.S | re.I):
            blk = m.group(1)
            ti = re.search(r"<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>", blk, re.S | re.I)
            lk = re.search(r"<link>(.*?)</link>", blk, re.S | re.I)
            de = re.search(r"<description>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</description>", blk, re.S | re.I)
            dt = re.search(r"<pubDate>(.*?)</pubDate>", blk, re.S | re.I)
            src = re.search(r"<News:Source>(.*?)</News:Source>", blk, re.S | re.I)
            if not (ti and lk):
                continue
            real = unwrap_bing(_html.unescape(lk.group(1).strip()))
            if not real.startswith(("http://", "https://")):
                continue
            if is_aggregator(real):
                continue
            title = plain(ti.group(1))
            publisher = plain(src.group(1)) if src else ""
            if publisher:
                for sep in (" - ", " | "):
                    suffix = sep + publisher
                    if title.endswith(suffix):
                        title = title[:-len(suffix)].strip()
                        break
            if not title or len(title) < 18:
                continue
            if max_age is not None and dt:
                when = parse_pubdate(dt.group(1))
                if when is not None:
                    age = now - when
                    if age > datetime.timedelta(days=float(max_age) + 1):
                        continue
            domain = real_domain(real)
            it = {
                "id": _sha_id(real), "title": title,
                "snippet": plain(de.group(1))[:600] if de else "",
                "url": real,
                "at": iso_datetime(dt.group(1)) if dt else "",
                "feed": label,
                "feed_name": publisher or "Bing News",
                "publisher": publisher,
                "tier": 1 if src else 2,
                "domain": domain,
                "unresolved": False,
                "source": "bing-news",
                "query": q,
                "label": label,
            }
            if spec.get("section"):
                it["section"] = spec["section"]
                it["queried_section"] = spec["section"]
                it["desk_section"] = spec["section"]
            if spec.get("group"):
                it["group"] = spec["group"]
            items.append(it)
            kept += 1
            if kept >= 25:
                break
        telemetry.append({"feed": label, "ok": True, "items": kept,
                          "ms": int((time.time() - t0) * 1000), "query": q})
    return items, telemetry


def fetch_rss_feeds(feeds, timeout=TIMEOUT):
    """Fetch publication RSS/Atom feeds into the same candidate shape."""
    import time
    items, telemetry = [], []
    for f in feeds or []:
        url, fid = f.get("url", ""), f.get("id", "")
        if not url:
            continue
        t0 = time.time()
        try:
            raw = fetch_text(url, timeout=timeout)
        except Exception as ex:
            telemetry.append({"feed": fid, "ok": False, "error": str(ex)[:140]})
            continue
        kept = 0
        try:
            for m in re.finditer(r"<item>(.*?)</item>|<entry>(.*?)</entry>",
                                 raw, re.S | re.I):
                blk = m.group(1) or m.group(2) or ""
                ti = re.search(r"<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>", blk, re.S | re.I)
                lk = re.search(r"<link[^>]*>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</link>", blk, re.S | re.I)
                if not (ti and lk):
                    lk = re.search(r'<link[^>]*href="([^"]+)"', blk, re.I)
                de = (re.search(r"<description>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</description>", blk, re.S | re.I)
                      or re.search(r"<summary[^>]*>(.*?)</summary>", blk, re.S | re.I)
                      or re.search(r"<content[^>]*>(.*?)</content>", blk, re.S | re.I))
                dt = (re.search(r"<pubDate>(.*?)</pubDate>", blk, re.S | re.I)
                      or re.search(r"<updated>(.*?)</updated>", blk, re.S | re.I)
                      or re.search(r"<published>(.*?)</published>", blk, re.S | re.I))
                if not (ti and lk):
                    continue
                title = plain(ti.group(1))
                link = _html.unescape(lk.group(1).strip())
                if not title or len(title) < 18 or not link.startswith(("http://", "https://")):
                    continue
                if is_aggregator(link):
                    continue
                items.append({
                    "id": _sha_id(link), "title": title,
                    "snippet": plain(de.group(1))[:600] if de else "",
                    "url": link,
                    "at": iso_datetime(dt.group(1)) if dt else "",
                    "feed": fid,
                    "feed_name": f.get("name", fid),
                    "publisher": f.get("name", fid),
                    "tier": f.get("tier", 3),
                    "domain": real_domain(link),
                    "unresolved": False,
                    "source": "rss",
                    "query": "",
                    "label": fid,
                    "desk_section": f"rss:{fid}",
                })
                kept += 1
        except Exception as ex:
            telemetry.append({"feed": fid, "ok": False,
                              "error": f"parse: {str(ex)[:120]}"})
            continue
        telemetry.append({"feed": fid, "ok": True, "items": kept,
                          "ms": int((time.time() - t0) * 1000)})
    return items, telemetry


# ---------------------------------------------------------------- article read
class _PageText(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "header",
            "form", "aside", "template"}
    BLOCK = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr",
             "td", "th", "section", "article", "blockquote"}

    def __init__(self):
        super().__init__()
        self.skip = 0
        self.out = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag in self.BLOCK and not self.skip:
            self.out.append(" ")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        elif tag in self.BLOCK and not self.skip:
            self.out.append(" ")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def extract_readable(raw_html) -> str:
    p = _PageText()
    p.feed(decode_bytes(raw_html))
    return re.sub(r"\s+", " ", " ".join(p.out)).strip()


def fetch_article(url, timeout=12, limit=6000) -> str:
    """Fetch a publisher page and return readable text, or "" on failure."""
    if not url or not url.startswith(("http://", "https://")):
        return ""
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.1",
        })
        with urllib.request.urlopen(req, timeout=timeout,
                                    context=ssl.create_default_context()) as r:
            ctype = (r.headers.get("Content-Type") or "").lower()
            if ctype and "html" not in ctype:
                return ""
            raw = r.read(400000)
        text = extract_readable(raw)
        if len(text) < 120:
            return ""
        return text[:limit]
    except Exception:
        return ""


# ------------------------------------------------------------------ the store
def default_store(now=None) -> dict:
    return {
        "_note": ("Shared news candidate store written by tools/newswire.py; "
                  "fed by editor.py, daily_brief.py and counter.py. Holds "
                  "publisher URLs, dates, query/group tags, cached article "
                  "excerpts and desk state/decisions. Capped by age and count."),
        "schema": 1,
        "updated": (now or now_utc()).isoformat(),
        "items": {},
    }


def load_store(path=DEFAULT_STORE) -> dict:
    try:
        d = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
        if isinstance(d, dict) and isinstance(d.get("items"), dict):
            return d
    except (OSError, ValueError):
        pass
    return default_store()


def save_store(path, store: dict, now=None, prune=True) -> dict:
    now = now or now_utc()
    if prune:
        prune_store(store, now)
    store["updated"] = now.isoformat()
    pathlib.Path(path).parent.mkdir(parents=True, exist_ok=True)
    pathlib.Path(path).write_text(
        json.dumps(store, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return store


def _append_unique(lst, value) -> None:
    if value and value not in lst:
        lst.append(value)


def _find_item(store: dict, url=None, canonical=None):
    items = store.get("items") or {}
    if canonical:
        for it in items.values():
            if it.get("canonical_url") == canonical:
                return it
    if url:
        can = canonical_url(url)
        for it in items.values():
            if it.get("url") == url or it.get("canonical_url") == can:
                return it
    return None


def merge_items(store: dict, items, purpose: str, now=None,
                group_key: str = "group") -> dict:
    """Merge fetched/raw candidates into the store, unioning query metadata."""
    now = now or now_utc()
    now_iso = now.isoformat()
    if not isinstance(store.get("items"), dict):
        store["items"] = {}
    items_map = store["items"]
    stats = {"added": 0, "updated": 0}
    for raw in items or []:
        if not isinstance(raw, dict):
            continue
        norm = normalize_candidate(raw)
        if not norm["url"] or not norm["canonical_url"]:
            continue
        existing = _find_item(store, url=norm["url"],
                              canonical=norm["canonical_url"])
        if existing is None:
            key = norm["id"]
            if key in items_map:
                key = hashlib.sha1(norm["canonical_url"].encode()).hexdigest()[:16]
            existing = dict(norm)
            existing.update({
                "queries": [], "editor_queries": [], "editor_groups": [],
                "desk_queries": [], "desk_sections": [],
                "first_seen": now_iso, "last_seen": now_iso,
                "fetched": False, "fetch_status": "", "fetched_at": "",
                "article_chars": 0, "article_excerpt": "",
                "desk_state": "", "desk_why": "", "desk_at": "",
                "desk_draft_id": "",
            })
            items_map[key] = existing
            stats["added"] += 1
        else:
            if not existing.get("title") and norm.get("title"):
                existing["title"] = norm["title"]
            if not existing.get("publisher") and norm.get("publisher"):
                existing["publisher"] = norm["publisher"]
            if len(norm.get("snippet") or "") > len(existing.get("snippet") or ""):
                existing["snippet"] = norm["snippet"]
            if norm.get("at") and (not existing.get("at")
                                   or norm["at"] > existing["at"]):
                existing["at"] = norm["at"]
            if raw.get("unresolved"):
                existing["unresolved"] = True
            existing["last_seen"] = now_iso
            stats["updated"] += 1
        q = str(raw.get("query") or raw.get("editor_query") or "").strip()
        g = str(raw.get(group_key) or raw.get("group")
                or raw.get("desk_section") or "").strip()
        _append_unique(existing.setdefault("queries", []), q)
        if purpose == "editor":
            _append_unique(existing.setdefault("editor_queries", []), q)
            _append_unique(existing.setdefault("editor_groups", []), g)
        elif purpose == "desk":
            _append_unique(existing.setdefault("desk_queries", []), q)
            _append_unique(existing.setdefault("desk_sections", []), g)
            mapped = SECTION_WIRE_GROUP.get(g)
            if mapped:
                _append_unique(existing.setdefault("editor_groups", []), mapped)
        else:
            _append_unique(existing.setdefault("editor_groups", []), g)
        existing["source"] = existing.get("source") or norm.get("source") or "news"
    return stats


def remember_article(store: dict, url: str, text: str, now=None,
                     limit: int = 4200) -> bool:
    it = _find_item(store, url=url, canonical=canonical_url(url))
    if it is None:
        return False
    now = now or now_utc()
    text = str(text or "").strip()
    ok = len(text) >= 120
    it["fetched"] = ok
    it["fetch_status"] = "ok" if ok else "failed"
    it["fetched_at"] = now.isoformat()
    if ok:
        it["article_chars"] = len(text)
        it["article_excerpt"] = text[:limit]
        it["article_pruned"] = False
    else:
        it["article_chars"] = 0
        it["article_excerpt"] = ""
    return True


def cached_article(store: dict, url: str, now=None, max_age_hours=12,
                   min_chars: int = 350) -> str:
    it = _find_item(store, url=url, canonical=canonical_url(url))
    if not it or it.get("fetch_status") != "ok":
        return ""
    excerpt = str(it.get("article_excerpt") or "")
    if len(excerpt) < min_chars:
        return ""
    fetched = parse_pubdate(it.get("fetched_at"))
    now = now or now_utc()
    if not fetched or (now - fetched) > datetime.timedelta(hours=max_age_hours):
        return ""
    return excerpt


def mark_desk(store: dict, url: str, outcome: str, why: str = "",
              draft_id: str = "", now=None) -> bool:
    it = _find_item(store, url=url, canonical=canonical_url(url))
    if it is None:
        return False
    it["desk_state"] = outcome
    it["desk_why"] = str(why or "")[:300]
    it["desk_at"] = (now or now_utc()).isoformat()
    if draft_id:
        it["desk_draft_id"] = draft_id
    return True


def editor_candidates(store: dict, now, query_windows: dict,
                      default_age_days: int = 7, limit: int = 120) -> list[dict]:
    now = now or now_utc()
    out = []
    for it in (store.get("items") or {}).values():
        groups = it.get("editor_groups") or []
        if not groups or it.get("unresolved"):
            continue
        windows = [int(query_windows.get(q, 0))
                   for q in (it.get("editor_queries") or [])
                   if query_windows.get(q)]
        max_days = max(windows) if windows else int(default_age_days)
        ref = date_from_iso(it.get("at")) or date_from_iso(it.get("last_seen"))
        if ref is None:
            continue
        if (now.date() - ref).days > max_days + 1:
            continue
        out.append({
            "title": it.get("title") or "",
            "url": it.get("url") or "",
            "publisher": it.get("publisher") or "",
            "at": it.get("at") or "",
            "query": ((it.get("editor_queries") or [""])[0]),
            "group": groups[0],
        })
    out.sort(key=lambda x: x.get("at") or "", reverse=True)
    seen, uniq = set(), []
    for n in out:
        key = re.sub(r"\W+", "", n["title"].lower())[:80]
        if not key or key in seen:
            continue
        seen.add(key)
        uniq.append(n)
        if len(uniq) >= limit:
            break
    return uniq


def desk_candidates(store: dict, now, max_age_days: int = 7) -> list[dict]:
    now = now or now_utc()
    out = []
    for it in (store.get("items") or {}).values():
        if it.get("desk_state") in ("queued", "rejected", "evicted"):
            continue
        if it.get("unresolved"):
            continue
        published = date_from_iso(it.get("at"))
        ref = published or date_from_iso(it.get("last_seen"))
        if ref is not None and (now.date() - ref).days > max_age_days:
            continue
        sections = [s for s in (it.get("desk_sections") or [])
                    if s in KNOWN_DESK_SECTIONS]
        out.append({
            "id": it.get("id") or _sha_id(it.get("url")),
            "title": it.get("title") or "",
            "snippet": it.get("snippet") or "",
            "url": it.get("url") or "",
            "at": it.get("at") or "",
            "feed": (it.get("source") or "store"),
            "feed_name": it.get("publisher") or it.get("domain") or "news",
            "tier": 1 if it.get("publisher") else 2,
            "domain": it.get("domain") or real_domain(it.get("url")),
            "unresolved": bool(it.get("unresolved")),
            "queried_section": sections[0] if sections else None,
            "from_store": True,
        })
    out.sort(key=lambda x: x.get("at") or "", reverse=True)
    return out


def prune_store(store: dict, now=None, keep_days: int = 21,
                max_items: int = 600, text_days: int = 7) -> dict:
    now = now or now_utc()
    cutoff = now - datetime.timedelta(days=keep_days)
    text_cut = now - datetime.timedelta(days=text_days)
    kept = []
    for it in (store.get("items") or {}).values():
        last = parse_pubdate(it.get("last_seen"))
        first = parse_pubdate(it.get("first_seen"))
        stamp = last or first
        if stamp is not None and stamp < cutoff:
            continue
        if stamp is not None and stamp < text_cut and it.get("article_excerpt"):
            it["article_excerpt"] = ""
            it["article_pruned"] = True
        kept.append((stamp or datetime.datetime.min.replace(
            tzinfo=datetime.timezone.utc), it))
    kept.sort(key=lambda pair: pair[0], reverse=True)
    kept = kept[:max_items]
    store["items"] = {it.get("id") or _sha_id(it.get("canonical_url")): it
                      for _, it in kept}
    return store
