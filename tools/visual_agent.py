#!/usr/bin/env python3
"""visual_agent.py - plan and source free, truthful imagery for text-heavy entries.

The first sourcing tool, image_scout.py, searched one hand-written query at a
time. That produced 25 sourced photographs and left 167 of 266 encyclopedia
entries as text-only pages. This agent works on the whole gap:

  1. INVENTORY + PRIORITY. Every missing encyclopedia image is scored by how
     visible the entry is (Top 8 history, feature lists, daily edition, hubs)
     and by how much prose sits on its page. The result is written to
     data/visual_queue.json with a route: `photo` (try Wikimedia Commons /
     Wikipedia page image first) or `simulacrum` (an unpeopled generated scene
     is the honest route; tools/gen_simulacrum.py renders those prompts).
  2. BETTER SEARCH. For an entry it queries the Wikipedia page-image endpoint
     and Wikimedia Commons REST search (including matching categories), tests
     several query variants, batches imageinfo, enforces the free-licence,
     MIME, size and aspect filters, rejects real-person/portrait candidates by
     default (person photos are displaced from cards by the image policy),
     removes files already in use, and ranks candidates by title/description
     overlap with the entry's own terms.
  3. STAGING + CONTACT SHEET. Downloads the top candidates to the non-deployed
     research-cache/visual-agent/ folder and builds one labelled contact sheet
     so the agent or a person can open them, write a frame caption, and accept
     with `--accept`. Acceptance writes an `unchecked` record only; tools/look.py
     is still the only path to `illustrative` or `exact`.

    python tools\\visual_agent.py --plan
    python tools\\visual_agent.py --search the-answer-machine --limit 4
    python tools\\visual_agent.py --sheet
    python tools\\visual_agent.py --accept the-answer-machine 0 --caption "A beige answering machine on a dark side table."
    python tools\\look.py the-answer-machine illustrative "<what the frame showed>" --apply

Nothing here invents a caption, a licence or an identity. If no candidate
passes the filters and the visual review, the entry stays honest and text-only
until the generative route supplies an unpeopled illustration.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import html
import io
import json
import pathlib
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
MAN = ROOT / "data" / "images.json"
ENC = ROOT / "data" / "encyclopedia.json"
QUEUE = ROOT / "data" / "visual_queue.json"
QUERIES = ROOT / "data" / "visual_queries.json"
STAGE = ROOT / "research-cache" / "visual-agent"
CACHE = ROOT / "img" / "editorial"
SHEETS = STAGE / "sheets"
UA = ("Parasocialize/2.0 (https://www.parasocialize.com; "
      "counter@parasocialize.com)")
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
COMMONS_REST = "https://commons.wikimedia.org/w/rest.php/v1/search/page"
WIKI_API = "https://en.wikipedia.org/w/api.php"
ALLOWED_MIME = {"image/jpeg", "image/png", "image/webp"}
BAD_EXT = (".svg", ".gif", ".tif", ".tiff", ".webm", ".ogv", ".pdf", ".djvu",
           ".xcf")
BAD_TITLE = ("logo", "icon", "coat of arms", "flag of", "signature", "chart",
             "graph", "diagram", "map of", "locator", "plaque", "stamp",
             "coin", "banknote", "poster", "title page", "frontispiece",
             "screenshot", "screen shot", "disambiguation", "wikimedia",
             "commons", "edit-a-thon", "meetup")
# Words that usually mean the frame centres an identifiable real person. The
# site's policy keeps those out of cards, so they are not useful for filling
# the visual gap; --allow-person lifts this for a deliberate subdued portrait.
PERSON_WORDS = (
    "portrait", "headshot", "head shot", "official photo", "official portrait",
    "photograph of a man", "photograph of a woman", "photo of a man",
    "photo of a woman", "selfie", "actor", "actress", "singer", "rapper",
    "politician", "president", "prime minister", "senator", "governor",
    "mayor", "monarch", "king ", "queen ", "prince ", "princess ", "model ",
    "athlete", "footballer", "basketball player", "baseball player",
    "crowd", "audience", "protest", "demonstration", "cosplay", "dancer",
    "performer", "band ", "cast of", "family photo", "wedding",
)
STOP = {
    "the", "a", "an", "of", "and", "or", "in", "on", "at", "to", "for", "from",
    "by", "with", "as", "is", "are", "was", "were", "be", "been", "it", "its",
    "this", "that", "these", "those", "into", "over", "under", "about", "not",
    "no", "but", "than", "then", "when", "where", "who", "which", "what",
    "one", "two", "new", "old", "more", "most", "very", "his", "her", "their",
    "they", "them", "he", "she", "we", "you", "i", "has", "have", "had",
    "do", "does", "did", "can", "could", "would", "should", "will", "may",
    "might", "just", "also", "so", "if", "how", "why", "all", "any", "each",
    "every", "other", "some", "such", "only", "own", "same", "too", "out",
    "up", "down", "off", "again", "once", "here", "there", "both", "few",
    "many", "much", "made", "make", "makes", "making", "like", "well", "even",
    "back", "still", "being", "because", "through", "before", "after", "while",
}

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


# --------------------------------------------------------------- small utils
def load_json(path, default):
    try:
        return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save_json(path, obj, indent=1):
    pathlib.Path(path).parent.mkdir(parents=True, exist_ok=True)
    pathlib.Path(path).write_text(
        json.dumps(obj, ensure_ascii=False, indent=indent) + "\n",
        encoding="utf-8")


def plain(value):
    s = re.sub(r"<[^>]+>", " ", str(value or ""))
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def licence_ok(name):
    s = (name or "").strip().lower()
    if not s:
        return False
    if re.search(r"(^|[^a-z])(nc|nd)([^a-z]|$)", s) or "noncommercial" in s \
            or "no derivative" in s or "fair use" in s:
        return False
    if any(k in s for k in ("public domain", "cc0", "cc zero", "cc-zero",
                            "pd-", "pd ")):
        return True
    return s.startswith("cc by") or "cc-by" in s or "attribution" in s


def http_json(url, timeout=35):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def http_bytes(url, timeout=50):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept-Encoding": "identity",
        "Accept": "image/jpeg, image/png, image/webp, image/*;q=0.8"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


def load_enc():
    return {e["id"]: e for e in
            load_json(ENC, {"entries": []}).get("entries", [])}


def load_manifest():
    return load_json(MAN, {"items": []})


def live_images(man, for_="encyclopedia"):
    out = {}
    for i in man.get("items", []):
        loc = i.get("local")
        if i.get("for", "encyclopedia") == for_ and loc \
                and (ROOT / loc).exists():
            out.setdefault(i.get("slug"), []).append(i)
    return out


def load_queue():
    q = load_json(QUEUE, {"_note": (
        "Visual-gap plan and staging queue written by tools/visual_agent.py. "
        "Candidate files are staged in research-cache/visual-agent/ (not "
        "deployed). `--accept` writes an unchecked record to data/images.json; "
        "tools/look.py is the only path to illustrative/exact."), "entries": {}})
    q.setdefault("entries", {})
    return q


def query_override(eid):
    """Curated search phrases/must-terms/categories for hard subjects."""
    doc = load_json(QUERIES, {})
    spec = (doc.get("entries") or {}).get(eid) or {}
    if not isinstance(spec, dict):
        return [], None, []
    qs = [str(x).strip() for x in (spec.get("queries") or []) if str(x).strip()]
    must = [str(x).strip().lower() for x in (spec.get("must") or []) if str(x).strip()]
    cats = [str(x).strip() for x in (spec.get("categories") or []) if str(x).strip()]
    return qs, (must or None), cats


# -------------------------------------------------------------- text helpers
def tokenize(text):
    return [w for w in re.findall(r"[a-z0-9]+", str(text or "").lower())
            if len(w) >= 3 and w not in STOP]


def core_terms(entry):
    """Terms that a relevant picture's title or description should mention."""
    id_words = [w for w in re.split(r"[-_]+", entry.get("id", "").lower())
                if w and w not in STOP]
    title_words = tokenize(entry.get("title"))
    out = []
    for w in id_words + title_words:
        if w not in out:
            out.append(w)
    return out


def generate_queries(entry, extra=None):
    """Query variants, in try order, from the entry's own vocabulary."""
    out = []

    def add(q):
        q = " ".join(str(q or "").split())
        if q and q.lower() not in {x.lower() for x in out}:
            out.append(q)

    for q in extra or []:
        add(q)
    eid = entry.get("id", "")
    id_words = [w for w in re.split(r"[-_]+", eid.lower())
                if w and w not in {"the", "a", "an"}]
    id_phrase = " ".join(id_words)
    title = str(entry.get("title") or "").strip()
    # Editorial titles are often a sentence ("The recurring delivery"); the
    # id ("the-subscription-box") names the object. Try both, shortest first.
    if title and len(title.split()) <= 6 and title.lower() != id_phrase:
        add(title)
    add(id_phrase)
    # Add a summary phrase when the entry id is short/generic: first few
    # content words are too noisy, so use only the first 3-4 significant words
    # of summary as a last fallback query.
    sw = tokenize(entry.get("summary"))
    if sw:
        add(" ".join(sw[:4]))
    return out


def bad_title(title, terms):
    low = str(title or "").lower()
    if any(low.endswith(x) for x in BAD_EXT):
        return True
    termset = {t.lower().rstrip("s") for t in terms}
    # Species names are a classic false positive when a human-made object
    # shares a common word ("Green Shield" stamps vs the green shield bug).
    for w in ("bug", "nymph", "beetle", "moth", "butterfly", "caterpillar",
              "spider", "fungus", "mushroom", "bird", "fish", "frog", "snake",
              "lizard"):
        if re.search(r"\b" + w + r"\b", low) and w.rstrip("s") not in termset:
            return True
    for b in BAD_TITLE:
        if b in low:
            # Let a needed subject term through: trading stamps, Green Shield
            # Stamps and I Want You posters are the subject, not clutter.
            bwords = [w.rstrip("s") for w in b.split()]
            if any(bw in termset for bw in bwords):
                continue
            return True
    return False


def person_risk(text, terms=None):
    low = " " + str(text or "").lower() + " "
    hits = [w for w in PERSON_WORDS if w in low]
    # If the entry itself is about a person, the word may be unavoidable, but
    # the policy still wants portraits out of cards; report the risk anyway.
    return hits[:3]


# ------------------------------------------------------------- data loading
def usage_scores(entries):
    """How visible is each entry? Top-8 history, features, today, hubs."""
    use = {}
    for eid in entries:
        use[eid] = 0

    def bump(eid, n=1):
        if eid in use:
            use[eid] += n

    try:
        h = load_json(ROOT / "data" / "top8_history.json", {})
        for d in h.get("days") or []:
            for eid in d.get("items") or []:
                bump(eid, 2)
    except Exception:
        pass
    try:
        f = load_json(ROOT / "data" / "features.json", {})
        for L in f.get("lists") or []:
            for it in L.get("entries") or []:
                bump(it.get("entry") or it.get("id"), 1)
        for m in (f.get("moments") or []) + (f.get("figures") or []):
            bump(m.get("entry") or m.get("figure"), 2)
    except Exception:
        pass
    try:
        ed = load_json(ROOT / "data" / "editorial_today.json", {})
        for w in (ed.get("ways") or {}).values():
            if w.get("kind") == "entry":
                bump(w.get("id"), 4)
        for eid in (ed.get("top8") or {}).get("entries") or []:
            bump(eid, 4)
        bump((ed.get("entry_of_day") or {}).get("id"), 4)
    except Exception:
        pass
    try:
        sys.path.insert(0, str(ROOT / "tools"))
        import discovery as disc  # noqa: E402
        enc_list = list(entries.values())
        members = disc.match_hubs(disc.load_topic_hubs(), enc_list, [],
                                  disc.load_brief_days())
        for mem in members.values():
            for e in mem.get("entries") or []:
                bump(e.get("id"), 1)
    except Exception:
        pass
    return use


def route_for(entry):
    """Suggest the honest first route for an entry with no image."""
    kind = str(entry.get("kind") or "").lower()
    med = set(entry.get("medium") or [])
    if kind in {"mechanism", "term", "study"}:
        return "simulacrum"
    if kind == "person":
        return "simulacrum" if "the-fanfic-writer" in entry.get("id", "") \
            or "reality-celebrity" == entry.get("id") else "photo"
    # Works and institutions usually have a named object/place; events often
    # have a place or document. Still fall back to simulacrum on no candidate.
    return "photo"


def priority_rows(enc, man):
    live = live_images(man)
    missing = [e for e in enc.values() if e["id"] not in live]
    use = usage_scores(enc)
    rows = []
    for e in missing:
        sig_len = len(str(e.get("significance") or ""))
        summary_len = len(str(e.get("summary") or ""))
        # Text weight is a log-ish proxy for how text-heavy the page reads.
        text_weight = min(8.0, (sig_len + summary_len) / 900.0)
        score = use.get(e["id"], 0) * 1.7 + text_weight
        rows.append({
            "id": e["id"], "title": e.get("title", ""),
            "kind": e.get("kind", ""), "medium": e.get("medium") or [],
            "year": e.get("year"), "usage": use.get(e["id"], 0),
            "significance_chars": sig_len, "summary_chars": summary_len,
            "priority": round(score, 2), "route": route_for(e),
            "queries": generate_queries(e)[:3],
        })
    rows.sort(key=lambda r: (-r["priority"], r["id"]))
    return rows, len(live), len(enc)


# ------------------------------------------------------------- web fetches
def commons_info(titles):
    """Batched imageinfo for File: titles -> {title: info dict}."""
    out = {}
    titles = [t for t in titles if t]
    for k in range(0, len(titles), 20):
        batch = titles[k:k + 20]
        url = COMMONS_API + "?" + urllib.parse.urlencode({
            "action": "query", "format": "json", "titles": "|".join(batch),
            "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata",
            "iiurlwidth": "1600",
        })
        try:
            data = http_json(url, 40)
        except Exception:
            continue
        for p in ((data.get("query") or {}).get("pages") or {}).values():
            title = p.get("title")
            ii = (p.get("imageinfo") or [None])[0]
            if title and ii:
                out[title] = ii
    info_low = {t.lower(): v for t, v in out.items()}
    return titles, info_low


def wikipedia_page_image(queries, terms):
    """The lead image of the best matching Wikipedia article, as a File title."""
    best = None
    for q in queries[:3]:
        try:
            data = http_json(WIKI_API + "?" + urllib.parse.urlencode({
                "action": "query", "format": "json", "list": "search",
                "srsearch": q, "srlimit": "4",
            }), 25)
        except Exception:
            continue
        for hit in (data.get("query") or {}).get("search") or []:
            title = str(hit.get("title") or "")
            low = title.lower()
            th = [t for t in terms if t in low]
            need = max(1, int(0.6 * len(terms) + 0.999))
            if len(terms) > 1:
                need = max(2, need)
            # A real title match, not one accidental short token: the page
            # must carry most of the entry's terms ("John the Baptist" alone
            # is not the Cambridge church).
            if th and len(th) >= need:
                best = title
                break
        if best:
            break
    if not best:
        return None, []
    try:
        data = http_json(WIKI_API + "?" + urllib.parse.urlencode({
            "action": "query", "format": "json", "titles": best,
            "prop": "pageimages", "piprop": "name|thumbnail|original",
            "pithumbsize": "1600", "redirects": "1",
        }), 25)
    except Exception:
        return None, []
    pages = ((data.get("query") or {}).get("pages") or {}).values()
    for p in pages:
        name = p.get("pageimage")
        if name:
            return "File:" + str(name), [best]
    return None, [best]


def commons_search(query):
    """REST page search; returns File: titles and relevant Category: titles."""
    try:
        data = http_json(COMMONS_REST + "?" + urllib.parse.urlencode({
            "q": query, "limit": "30"}), 40)
    except Exception:
        return [], []
    files, cats = [], []
    for p in data.get("pages") or []:
        t = str(p.get("title") or "")
        if t.startswith("File:"):
            files.append(t)
        elif t.startswith("Category:"):
            cats.append(t)
    return files, cats


def category_files(cat_title, limit=18):
    try:
        data = http_json(COMMONS_API + "?" + urllib.parse.urlencode({
            "action": "query", "format": "json", "generator": "categorymembers",
            "gcmtitle": cat_title, "gcmtype": "file", "gcmlimit": str(limit),
            "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata",
            "iiurlwidth": "1600",
        }), 40)
    except Exception:
        return {}
    out = {}
    for p in ((data.get("query") or {}).get("pages") or {}).values():
        t = p.get("title")
        ii = (p.get("imageinfo") or [None])[0]
        if t and ii:
            out[t] = ii
    return out


# ----------------------------------------------------------- candidate ranks
def candidate_from_info(title, ii, source, query, terms, allow_person,
                        strict=None, focus=None):
    low = str(title or "").lower()
    mime = str(ii.get("mime") or "").lower()
    if mime and mime not in ALLOWED_MIME:
        return None
    if bad_title(title, terms):
        return None
    try:
        w, h = int(ii.get("width") or 0), int(ii.get("height") or 0)
    except Exception:
        w = h = 0
    if max(w, h) < 900 or min(w, h) < 450:
        return None
    if h and (w / h > 3.2 or w / h < 0.35):
        return None
    em = ii.get("extmetadata") or {}
    licence = (plain((em.get("LicenseShortName") or {}).get("value"))
               or plain((em.get("UsageTerms") or {}).get("value")))
    if not licence_ok(licence):
        return None
    desc = plain((em.get("ImageDescription") or {}).get("value"))
    risk = person_risk(title + " " + desc, terms)
    if risk and not allow_person:
        return None
    body = (low + " " + desc.lower())
    if strict and not all(t in body for t in strict):
        return None
    if focus and not any(t in body for t in focus):
        return None
    title_low = low
    hits_t = [t for t in terms if t in title_low]
    hits_d = [t for t in terms if t in desc.lower()]
    if not hits_t and not hits_d:
        return None
    # Require a meaningful match: exact phrase or at least 2 distinct terms
    # (or one term when the entry vocabulary is only one word).
    if len(terms) > 1 and not (len(set(hits_t + hits_d)) >= 2):
        return None
    score = 0.0
    score += 4.0 * len(set(hits_t)) + 1.6 * len(set(hits_d))
    for ph in (" ".join(terms), " ".join(terms[:2])):
        if ph and ph in body:
            score += 3.0
    # Prefer landscape banners and well-resolved files for the hero crop.
    if w and h:
        ar = w / h
        if 1.1 <= ar <= 2.1:
            score += 2.0
        elif 0.8 <= ar < 1.1:
            score += 0.8
        if min(w, h) >= 900:
            score += 1.0
    if source == "wikipedia-pageimage":
        score += 4.0
    author = plain((em.get("Artist") or {}).get("value"))
    if len(author) > 90:
        author = author[:87].rstrip() + "..."
    page_url = (ii.get("descriptionurl") or
                "https://commons.wikimedia.org/wiki/" +
                urllib.parse.quote(title.replace(" ", "_")))
    url = ii.get("thumburl") or ii.get("url")
    if not url:
        return None
    return {
        "title": title.replace("File:", ""), "page": page_url, "url": url,
        "author": author or "Wikimedia Commons contributor",
        "licence": licence, "mime": mime or "image/jpeg",
        "w": w, "h": h, "description": desc[:300],
        "source": source, "query": query, "score": round(score, 2),
        "person_risk": risk, "title_low": title_low,
    }


def search_entry(entry, limit=4, allow_person=False, extra_queries=None,
                 must=None, download=True, used_pages=None, used_hashes=None,
                 categories=None):
    """Find, rank and stage candidate images for one missing entry."""
    terms = must if must else core_terms(entry)
    terms = [t.lower() for t in terms if t]
    id_terms = [w for w in re.split(r"[-_]+", entry.get("id", "").lower())
                if w and w not in STOP]
    strict = [t.lower() for t in must] if must else None
    focus = None if strict else id_terms
    queries = generate_queries(entry, extra_queries)
    used_pages = set(used_pages or [])
    used_hashes = set(used_hashes or [])
    raw = []  # (title, ii, source, query)
    # 1. Wikipedia lead image
    wt, wpages = wikipedia_page_image(queries, terms)
    if wt:
        titles, info_low = commons_info([wt])
        ii = info_low.get(wt.lower())
        if ii:
            raw.append((wt, ii, "wikipedia-pageimage", queries[0]))
    # 2. Commons REST search over each query; pull relevant category members
    seen_t = set()
    for q in queries:
        files, cats = commons_search(q)
        for t in files:
            if t.lower() in seen_t:
                continue
            seen_t.add(t.lower())
            if bad_title(t, terms):
                continue
            raw.append((t, None, "commons-rest", q))
        for c in cats:
            clow = c.lower()
            if not any(term in clow for term in terms):
                continue
            for t, ii in category_files(c).items():
                if t.lower() in seen_t:
                    continue
                seen_t.add(t.lower())
                raw.append((t, ii, "commons-category", q))
    # 3. Explicit curated Commons categories (bypass the title-term gate on
    #    the category name itself; candidate_from_info still scores terms).
    for c in categories or []:
        if not str(c).lower().startswith("category:"):
            continue
        for t, ii in category_files(c).items():
            if t.lower() in seen_t:
                continue
            seen_t.add(t.lower())
            raw.append((t, ii, "commons-category", c))
    # Batch imageinfo for items that still need it
    need = [t for t, ii, _s, _q in raw if ii is None]
    info_low = {}
    if need:
        _, info_low = commons_info(need)
    scored = []
    seen_page = set()
    for title, ii, source, query in raw:
        if ii is None:
            ii = info_low.get(title.lower())
        if not ii:
            continue
        c = candidate_from_info(title, ii, source, query, terms,
                                allow_person, strict=strict, focus=focus)
        if not c:
            continue
        if c["page"] in seen_page or c["page"] in used_pages:
            continue
        seen_page.add(c["page"])
        scored.append(c)
    scored.sort(key=lambda c: (-c["score"], c["title"]))
    # Download the best few; skip byte-identical duplicates and over-large files.
    out_dir = STAGE / entry["id"]
    staged = []
    for c in scored:
        if len(staged) >= max(1, limit):
            break
        try:
            blob = http_bytes(c["url"], 50)
        except Exception:
            continue
        if len(blob) < 4000 or len(blob) > 20 * 1024 * 1024:
            continue
        if blob[:3] == b"\xff\xd8\xff":
            ext = "jpg"
        elif blob[:8] == b"\x89PNG\r\n\x1a\n":
            ext = "png"
        elif blob[:4] == b"RIFF" and blob[8:12] == b"WEBP":
            ext = "webp"
        else:
            continue
        digest = hashlib.sha256(blob).hexdigest()
        if digest in used_hashes:
            continue
        if not download:
            staged.append({**c, "hash": digest[:12], "ext": ext,
                           "bytes": len(blob)})
            continue
        out_dir.mkdir(parents=True, exist_ok=True)
        dest = out_dir / f"{len(staged):02d}_{digest[:12]}.{ext}"
        dest.write_bytes(blob)
        try:
            from PIL import Image
            im = Image.open(io.BytesIO(blob))
            im.load()
            iw, ih = im.size
        except Exception:
            dest.unlink(missing_ok=True)
            continue
        c = dict(c)
        c.update({
            "n": len(staged), "file": dest.relative_to(ROOT).as_posix(),
            "w": iw, "h": ih, "bytes": len(blob), "hash": digest[:12],
            "status": "open", "note": "",
        })
        used_hashes.add(digest)
        staged.append(c)
    if not staged:
        return []
    return staged


def stage_hashes(man):
    out = set()
    for i in man.get("items", []):
        loc = i.get("local")
        if loc and (ROOT / loc).exists() and str(loc).startswith("img/"):
            try:
                out.add(hashlib.sha256((ROOT / loc).read_bytes()).hexdigest())
            except OSError:
                pass
    return out


def used_pages(man):
    out = set()
    for i in man.get("items", []):
        src = i.get("src") or {}
        if src.get("page"):
            out.add(src["page"])
    return out


# ------------------------------------------------------------- actions
def cmd_plan(write=False, limit=25):
    enc = load_enc()
    man = load_manifest()
    rows, have, total = priority_rows(enc, man)
    q = load_queue()
    missing_ids = {r["id"] for r in rows}
    # Drop stale pending rows for entries that now have an image; keep records
    # with accepted candidates as provenance of what was sourced.
    for eid in list(q["entries"]):
        if eid in missing_ids:
            continue
        v = q["entries"][eid]
        if v.get("status") != "accepted" and not any(
                c.get("status") == "accepted" for c in v.get("candidates") or []):
            q["entries"].pop(eid, None)
    for r in rows:
        rec = q["entries"].get(r["id"]) or {}
        rec.update({
            "entry_title": r["title"], "kind": r["kind"],
            "medium": r["medium"], "usage": r["usage"],
            "priority": r["priority"], "route": r["route"],
            "queries": r["queries"],
        })
        rec.setdefault("candidates", [])
        rec.setdefault("status", "pending")
        q["entries"][r["id"]] = rec
    q["updated"] = now_iso()
    q["coverage"] = {"with_image": have, "total": total,
                     "missing": len(rows)}
    if write:
        save_json(QUEUE, q)
    print(f"visual coverage: {have}/{total} entries have a local image "
          f"({100 * have / max(1, total):.0f}%), {len(rows)} missing")
    print("photo route:", sum(1 for r in rows if r["route"] == "photo"),
          "· simulacrum route:",
          sum(1 for r in rows if r["route"] == "simulacrum"))
    for r in rows[:limit]:
        print(f"  {r['priority']:5.2f} {r['route']:10} use={r['usage']:<2} "
              f"{r['id']:30} {str(r['title'])[:46]:46} q={' | '.join(r['queries'][:2])[:60]}")
    return 0


def cmd_status():
    enc = load_enc()
    man = load_manifest()
    rows, have, total = priority_rows(enc, man)
    q = load_queue()
    print(f"encyclopedia entries: {total}")
    print(f"  with a local image: {have} ({100 * have / max(1, total):.0f}%)")
    print(f"  without one:        {total - have}")
    print(f"  visual queue:       {len(q.get('entries') or {})} entries, "
          f"{sum(1 for v in q['entries'].values() if v.get('candidates'))} with candidates")
    st = {}
    for v in q.get("entries", {}).values():
        st[v.get("status", "pending")] = st.get(v.get("status", "pending"), 0) + 1
    print("  queue status:", ", ".join(f"{k}={n}" for k, n in sorted(st.items())))
    return 0


def cmd_search(ids, limit=4, allow_person=False, extra_queries=None,
               must=None):
    enc = load_enc()
    man = load_manifest()
    q = load_queue()
    live = live_images(man)
    known_pages = used_pages(man)
    used_hashes = stage_hashes(man)
    rows_by_id = {r["id"]: r for r in priority_rows(enc, man)[0]}
    done = 0
    for eid in ids:
        if eid not in enc:
            print(f"SKIP {eid}: unknown entry")
            continue
        if eid in live:
            print(f"SKIP {eid}: already has a local image")
            continue
        entry = enc[eid]
        cur_q, cur_must, cur_cats = query_override(eid)
        use_extra = list(extra_queries or []) or cur_q or None
        use_must = must or cur_must
        t0 = time.time()
        cands = search_entry(entry, limit=limit, allow_person=allow_person,
                             extra_queries=use_extra, must=use_must,
                             used_pages=known_pages, used_hashes=used_hashes,
                             categories=cur_cats)
        info = rows_by_id.get(eid, {})
        rec = q["entries"].get(eid) or {}
        rec.update({
            "entry_title": entry.get("title", ""),
            "kind": entry.get("kind", ""),
            "medium": entry.get("medium") or [],
            "usage": info.get("usage", 0),
            "priority": info.get("priority", 0),
            "route": info.get("route", "photo"),
            "queries": generate_queries(entry, use_extra),
            "must": use_must or core_terms(entry),
            "categories": cur_cats,
            "searched": datetime.date.today().isoformat(),
            "candidates": cands,
            "status": "staged" if cands else "no-match",
            "searched_at": now_iso(),
        })
        q["entries"][eid] = rec
        q["updated"] = now_iso()
        if cands:
            known_pages.update(c["page"] for c in cands)
            done += 1
            print(f"{eid}: {len(cands)} candidate(s) in {time.time()-t0:.1f}s")
            for c in cands:
                print(f"  [{c['n']}] {c['w']}x{c['h']} {c['licence']} "
                      f"score={c['score']} {c['source']} {c['title'][:70]}")
        else:
            print(f"{eid}: no candidate passed (terms={rec['must']})")
    save_json(QUEUE, q)
    print(f"\nstaged {done}/{len(ids)} entries; queue -> {QUEUE.relative_to(ROOT)}")
    return 0


def cmd_batch(limit=10, route="photo", allow_person=False):
    enc = load_enc()
    man = load_manifest()
    q = load_queue()
    live = live_images(man)
    ids = []
    for r in priority_rows(enc, man)[0]:
        if len(ids) >= limit:
            break
        if route and r["route"] != route:
            continue
        old = q["entries"].get(r["id"]) or {}
        if old.get("status") == "no-match":
            continue
        if q["entries"].get(r["id"], {}).get("candidates"):
            continue
        ids.append(r["id"])
    if not ids:
        print("no queued entries need searching")
        return 0
    print(f"batch search ({route or 'any'} route): {len(ids)} entries")
    return cmd_search(ids, limit=4, allow_person=allow_person)


def cmd_accept(eid, n, caption, depiction=""):
    enc = load_enc()
    if eid not in enc:
        sys.exit(f"unknown entry id {eid!r}")
    if not caption or len(caption.strip()) < 15:
        sys.exit("refusing: an accepted image needs a caption describing the "
                 "frame (at least 15 characters). Pass --caption.")
    q = load_queue()
    v = q["entries"].get(eid)
    if not v:
        sys.exit(f"{eid}: not in the visual queue; run --search first")
    cand = next((c for c in v.get("candidates", [])
                 if c.get("n") == n and c.get("status") == "open"), None)
    if cand is None:
        sys.exit(f"{eid}: no open candidate {n}")
    src_file = ROOT / cand["file"]
    if not src_file.exists():
        sys.exit(f"{eid}: staged file is missing: {cand['file']}")
    blob = src_file.read_bytes()
    digest = hashlib.sha256(blob).hexdigest()[:12]
    if digest not in src_file.name:
        sys.exit(f"{eid}: staged file hash does not match its name")
    if not licence_ok(cand.get("licence")):
        sys.exit(f"{eid}: licence {cand.get('licence')!r} is not accepted")
    man = load_manifest()
    live = live_images(man)
    if eid in live:
        sys.exit(f"{eid}: already has a local image; refusing to overwrite")
    for i in man.get("items", []):
        loc = i.get("local")
        if loc and (ROOT / loc).exists() and \
                hashlib.sha256((ROOT / loc).read_bytes()).hexdigest()[:12] == digest:
            sys.exit(f"{eid}: identical file already used by {i.get('slug')!r}")
    CACHE.mkdir(parents=True, exist_ok=True)
    ext = src_file.suffix.lower()
    dest = CACHE / f"{eid}-{digest}{ext}"
    dest.write_bytes(blob)
    rec = {
        "slug": eid, "for": "encyclopedia",
        "caption": caption.strip(),
        "q": cand.get("query") or (v.get("queries") or [""])[0],
        "must": v.get("must") or [],
        "kind": "unchecked",
        "note": ("Scouted by tools/visual_agent.py from Wikimedia Commons; "
                 "accepted after review of the staged file. Not yet opened "
                 "for kind - run look.py."),
        "local": dest.relative_to(ROOT).as_posix(),
        "src": {
            "title": cand.get("title") or "",
            "author": cand.get("author") or "Wikimedia Commons contributor",
            "licence": cand.get("licence") or "",
            "credit": "Wikimedia Commons",
            "page": cand.get("page") or "",
        },
        "cached": datetime.date.today().isoformat(),
    }
    if depiction:
        rec["depiction"] = depiction
    man["items"].append(rec)
    q["entries"][eid]["status"] = "accepted"
    cand["status"] = "accepted"
    cand["accepted_local"] = rec["local"]
    q["updated"] = now_iso()
    save_json(MAN, man, indent=1)
    save_json(QUEUE, q)
    print(f"{eid}: accepted candidate {n} -> {rec['local']} (unchecked)")
    print(f"  next: python tools\\look.py {eid} illustrative \"<what the frame "
          f"shows>\" --note \"Identity rests on the Commons record.\" --apply")
    return 0


def cmd_reject(eid, n, reason):
    q = load_queue()
    v = q["entries"].get(eid)
    if not v:
        sys.exit(f"{eid}: not in the visual queue")
    cand = next((c for c in v.get("candidates", []) if c.get("n") == n), None)
    if cand is None:
        sys.exit(f"{eid}: no candidate {n}")
    cand["status"] = "rejected"
    cand["note"] = reason or "rejected on review"
    q["updated"] = now_iso()
    save_json(QUEUE, q)
    print(f"{eid}: candidate {n} rejected ({cand['note']})")
    return 0


def cmd_sheet(max_tiles=12, min_status="open"):
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception as exc:
        sys.exit(f"Pillow required for contact sheets: {exc}")
    q = load_queue()
    items = []
    for eid, v in sorted(q.get("entries", {}).items()):
        for c in v.get("candidates", []):
            if c.get("status") == min_status:
                items.append((eid, c))
    if not items:
        print("no open candidates to sheet")
        return 0
    items = items[:max_tiles]
    cols, tile_w, tile_h, pad, cap = 4, 360, 225, 14, 46
    rows = (len(items) + cols - 1) // cols
    W = cols * tile_w + (cols + 1) * pad
    H = rows * (tile_h + cap + pad) + pad
    sheet = Image.new("RGB", (W, H), (18, 13, 10))
    d = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype("consola.ttf", 13)
        small = ImageFont.truetype("consola.ttf", 11)
    except Exception:
        font = small = ImageFont.load_default()
    for idx, (eid, c) in enumerate(items):
        r, col = divmod(idx, cols)
        x = pad + col * (tile_w + pad)
        y = pad + r * (tile_h + cap + pad)
        p = ROOT / c["file"]
        try:
            im = Image.open(p).convert("RGB")
            im.thumbnail((tile_w, tile_h))
            ox = x + (tile_w - im.width) // 2
            oy = y + (tile_h - im.height) // 2
            sheet.paste(im, (ox, oy))
        except Exception:
            d.rectangle([x, y, x + tile_w, y + tile_h], outline=(120, 80, 50))
        d.text((x, y + tile_h + 4), f"{eid} [{c['n']}] {c['w']}x{c['h']} "
               f"{c['licence']}", fill=(245, 230, 210), font=font)
        d.text((x, y + tile_h + 21), f"{c['title'][:58]}", fill=(170, 160, 145),
               font=small)
    SHEETS.mkdir(parents=True, exist_ok=True)
    out = SHEETS / (datetime.datetime.now().strftime("sheet-%Y%m%d-%H%M%S")
                    + ".jpg")
    sheet.save(out, "JPEG", quality=88)
    print(f"contact sheet ({len(items)} tiles) -> {out}")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--write", action="store_true",
                    help="with --plan: save the priority queue")
    ap.add_argument("--limit", type=int, default=25)
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--search", nargs="+", metavar="ENTRY_ID")
    ap.add_argument("--batch", action="store_true",
                    help="search the top missing entries of a route")
    ap.add_argument("--route", default="photo", choices=["photo", "simulacrum", "any"])
    ap.add_argument("--query", action="append", default=[],
                    help="extra query phrase (repeatable)")
    ap.add_argument("--must", default="",
                    help="comma-separated required terms for scoring")
    ap.add_argument("--allow-person", action="store_true",
                    help="allow real-person candidates (they are displaced "
                         "from cards; normally leave off)")
    ap.add_argument("--accept", nargs=2, metavar=("ENTRY_ID", "N"))
    ap.add_argument("--caption", default="")
    ap.add_argument("--depiction", default="",
                    help="optional depiction marker, e.g. person")
    ap.add_argument("--reject", nargs=2, metavar=("ENTRY_ID", "N"))
    ap.add_argument("--reason", default="")
    ap.add_argument("--sheet", action="store_true")
    ap.add_argument("--sheet-size", type=int, default=12)
    a = ap.parse_args()
    if a.plan:
        return cmd_plan(a.write, a.limit)
    if a.status:
        return cmd_status()
    if a.search:
        must = [x.strip().lower() for x in a.must.split(",") if x.strip()] \
            or None
        return cmd_search(a.search, a.limit, a.allow_person,
                          a.query or None, must)
    if a.batch:
        route = None if a.route == "any" else a.route
        return cmd_batch(a.limit, route, a.allow_person)
    if a.accept:
        return cmd_accept(a.accept[0], int(a.accept[1]), a.caption, a.depiction)
    if a.reject:
        return cmd_reject(a.reject[0], int(a.reject[1]), a.reason)
    if a.sheet:
        return cmd_sheet(a.sheet_size)
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
