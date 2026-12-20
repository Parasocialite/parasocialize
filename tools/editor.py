#!/usr/bin/env python3
"""editor.py - the daily edition: a figure, a new top 8, and eight ways forward.

WHAT THIS IS FOR
The site had three daily features that were not actually daily. The
parasocialite rotated through a fixed roster that included a game show; the
top 8 alternated two lists written months apart, so the cartoons list came
round again; and the eight "ways it shows up" pages changed only when somebody
edited a placement. The result was a site that was correct and not current.

This is the agent that produces one edition per UTC day:

  * a **figure** - a real person or a fictional character, never a format, a
    show or an institution - preferably named in today's wires, otherwise the
    record's case for today's theme;
  * a **new top 8** - eight ranked entries drawn from the encyclopedia, so
    every claim is already sourced on its own page, framed by a theme chosen
    from the news when one fits and by rotation when none does;
  * a **daily pick for each of the eight ways** - one story or entry per
    attachment category, with the placement reason printed and the previous
    week's picks visible under it.

WHAT IT WILL NOT DO
It does not write a new fact. It does not invent a citation, a date, a name or
a quotation. The prose on a generated top 8 is the entry's own summary and
significance, cleaned and clipped; the list's framing is hand-written in
data/top8_themes.json; the figure's breakdown is the entry's summary unless the
old roster already had a better line. The only new sentences are connective:
the date, the theme's stated argument, and a headline and link from a real
wire item. That is the boundary this site exists to keep.

NEWS
Primary source is Google News RSS, queried for the last three to fourteen
days. It is public, current and returns a publisher link. The queue built by
tools/counter.py is the fallback when the fetch fails. A day with no wire
match is still a day: the theme rotates and the figure is chosen from the
record, and the page says which happened.

USAGE
    python tools/editor.py              # build today's edition if absent
    python tools/editor.py --refresh    # rebuild today's edition in place
    python tools/editor.py --dry-run    # print selections, write nothing
    python tools/editor.py --check      # validate today's edition, write nothing
"""
from __future__ import annotations

import argparse
import datetime
import email.utils
import hashlib
import html
import json
import pathlib
import re
import sys
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))
import atlas  # noqa: E402  (the closed medium list)

EDITORIAL = DATA / "editorial_today.json"
WAYS_HISTORY = DATA / "ways_history.json"
FIGURES = DATA / "parasocialite.json"
THEMES = DATA / "top8_themes.json"
FEATURES = DATA / "features.json"
TOP8_HISTORY = DATA / "top8_history.json"
PSOTD_HISTORY = DATA / "parasocialite_history.json"
PRACTICES = DATA / "practices.json"
KNOWLEDGE_HISTORY = DATA / "knowledge_history.json"
PRACTICE_HISTORY = DATA / "practice_history.json"
WIRE_HISTORY = DATA / "wire_history.json"

UA = "Mozilla/5.0 (compatible; ParasocializeEditor/1.0)"
QUERIES = (
    ("parasocial", "when:3d"),
    ("celebrity fandom", "when:3d"),
    ("AI companion", "when:7d"),
    ("celebrity death", "when:3d"),
    ("K-pop fandom", "when:7d"),
    ("reality TV fandom", "when:7d"),
    ("virtual influencer", "when:14d"),
    ("fan mail", "when:14d"),
    ("sports fans", "when:3d"),
    ("theatre fandom", "when:14d"),
    ("parasocial relationships", "when:7d"),
    ("chatbot companion", "when:7d"),
)
# The daily wire groups. Every fresh headline carries the query that found it
# and a plain group label, so a reader sees why it is on a parasocial site.
# `cap` is the most items one group may take in a day; six items total.
WIRE_GROUPS = {
    "parasocial": ("The tie itself", 2),
    "parasocial relationships": ("The tie itself", 2),
    "celebrity fandom": ("Fans & fandom", 2),
    "K-pop fandom": ("Fans & fandom", 1),
    "AI companion": ("AI & companions", 2),
    "chatbot companion": ("AI & companions", 2),
    "virtual influencer": ("Virtual figures", 1),
    "fan mail": ("Letters & replies", 1),
    "reality TV fandom": ("Reality & TV", 1),
    "theatre fandom": ("Stage & screen", 1),
    "sports fans": ("Sport & crowds", 1),
    "celebrity death": ("Mourning & memory", 1),
}
WIRE_DEFAULT_GROUP = ("The wire", 1)
WIRE_LIMIT = 6
# Each group only takes a headline whose own title supports the label: an RSS
# query for "fan mail" also returns a story about a football fan, and a wire
# called "Letters & replies" cannot carry that. Empty tuple means any title.
WIRE_GROUP_TERMS = {
    "The tie itself": ("parasocial",),
    "Fans & fandom": ("fan", "fans", "fandom", "stan", "stans", "k-pop",
                      "idol", "idols", "army", "swiftie", "celebrity",
                      "stalker", "sasaeng", "superfan", "harassment"),
    "AI & companions": ("chatbot", "chatbots", "companion", "companions",
                        "ai", "artificial", "virtual", "robot", "replika",
                        "girlfriend", "boyfriend"),
    "Virtual figures": ("influencer", "influencers", "virtual", "avatar",
                        "vtuber", "ai", "digital"),
    "Letters & replies": ("letter", "letters", "fan mail", "mail",
                          "autograph", "autographs", "wrote", "writing",
                          "reply", "replies"),
    "Reality & TV": ("reality", "tv", "television", "strictly", "bachelor",
                     "survivor", "housewives", "contestant", "contestants",
                     "finale", "season", "episode"),
    "Stage & screen": ("theatre", "theater", "stage", "musical", "broadway",
                       "west end", "actor", "actress", "play", "fan", "fans"),
    "Sport & crowds": ("fan", "fans", "crowd", "crowds", "supporters",
                       "supporter", "stadium", "stands", "ultras"),
    "Mourning & memory": ("death", "died", "dies", "funeral", "memorial",
                          "mourning", "grief", "obituary", "buried"),
}
WIRE_BAD = ("top 10", "top ten", "most-searched", "most searched",
            "horoscope", "quiz", "crossword", "odds", "best bets",
            "how to watch", "where to watch", "photos", "in pictures",
            "live updates", "recap", "predictions", "what time",
            "tv schedule", "streaming guide", "refs ", "referee",
            "officiating", "phantom call", "penalty flag")
# Words that are real theme keywords but too ambiguous for matching against a
# general news headline ("assistant referee" is not an AI assistant).
NEWS_AMBIGUOUS = {"assistant"}
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN",
          "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")


def utc_today() -> datetime.date:
    return datetime.datetime.now(datetime.timezone.utc).date()


def fmt_date(iso: str) -> str:
    d = datetime.date.fromisoformat(str(iso)[:10])
    return f"{d.day:02d} {MONTHS[d.month - 1]} {d.year}"


def load(path: pathlib.Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save(path: pathlib.Path, obj) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n",
                    encoding="utf-8")


def plain(s) -> str:
    s = html.unescape(str(s or ""))
    s = re.sub(r"<[^>]+>", " ", s)
    s = s.replace("**", "").replace("*", "").replace("`", "")
    return " ".join(s.split())


def clip_sentences(s, limit: int) -> str:
    """A sentence boundary, or a clause, but never half a word."""
    s = plain(s)
    if len(s) <= limit:
        return s
    out = ""
    for part in re.split(r"(?<=[.!?])\s+", s):
        if not out:
            out = part
            continue
        if len(out) + 1 + len(part) <= limit:
            out += " " + part
        else:
            break
    if len(out) > limit:
        cut = out[:limit]
        m = None
        for m in re.finditer(r"[,;:]\s", cut):
            pass
        if m and m.start() > max(80, limit // 2):
            cut = cut[:m.start()]
        out = cut.rstrip(" ,;:") + "."
    return out.strip()


def year_label(e) -> str:
    y = e.get("year")
    ye = e.get("year_end")
    if y is None:
        return ""
    y = int(y)
    ye = int(ye) if ye not in (None, "") else None

    def one(n):
        return f"{abs(n)} BC" if n < 0 else str(n)

    if ye and ye != y:
        return f"{one(y)}–{one(ye)}"
    return one(y)


def entry_show(e) -> str:
    media = e.get("medium") or []
    if isinstance(media, str):
        media = [media]
    labels = []
    for m in media:
        label = atlas.MEDIA_LABEL.get(m, str(m).replace("_", " "))
        if label and label not in labels:
            labels.append(label)
    span = year_label(e)
    if labels and span:
        return f"{' / '.join(labels[:2])} · {span}"
    return " / ".join(labels[:2]) or span or "the record"


def stable(*parts) -> float:
    h = hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(h[:10], 16) / float(0xFFFFFFFFFF)


# ------------------------------------------------------------------ the wires
def parse_pubdate(s):
    try:
        d = email.utils.parsedate_to_datetime(s)
        if d.tzinfo is None:
            d = d.replace(tzinfo=datetime.timezone.utc)
        return d.astimezone(datetime.timezone.utc)
    except Exception:
        return None


def _window_days(window):
    m = re.search(r"when:(\d+)d", str(window or ""))
    return int(m.group(1)) if m else 14


def _unwrap_bing(link):
    if "bing.com/news/apiclick" not in (link or ""):
        return link
    qs = urllib.parse.urlparse(link).query
    real = urllib.parse.parse_qs(qs).get("url", [""])[0]
    return real or link


def fetch_bing_news() -> list[dict]:
    """Fetch the same RSS angles from Bing News, which returns publisher URLs.

    Google News RSS links are news.google.com redirect pages; this site's note
    says each wire link opens the publisher. Bing's RSS gives the real URL (and
    often the source name), so the daily wire now stores a link a reader can
    actually open. If Bing fails or returns too few items, gather_news falls
    back to Google News RSS as before.
    """
    out = []
    now = datetime.datetime.now(datetime.timezone.utc)
    for query, window in QUERIES:
        days = _window_days(window)
        url = ("https://www.bing.com/news/search?q="
               + urllib.parse.quote_plus(query)
               + "&format=RSS&setmkt=en-US")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            raw = urllib.request.urlopen(req, timeout=15).read()
            text = raw.decode("utf-8", "replace")
        except Exception:
            continue
        for block in re.findall(r"<item>(.*?)</item>", text, re.S | re.I):
            t = re.search(r"<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>",
                          block, re.S | re.I)
            l = re.search(r"<link>(.*?)</link>", block, re.S | re.I)
            p = re.search(r"<pubDate>(.*?)</pubDate>", block, re.S | re.I)
            src = re.search(r"<News:Source>(.*?)</News:Source>",
                            block, re.S | re.I)
            if not (t and l):
                continue
            title = plain(t.group(1))
            link = _unwrap_bing(html.unescape(l.group(1).strip()))
            publisher = plain(src.group(1)) if src else ""
            if publisher:
                for sep in (" - ", " | ", " — ", " – "):
                    suffix = sep + publisher
                    if title.endswith(suffix):
                        title = title[:-len(suffix)].strip()
                        break
            if not title or not link.startswith("http"):
                continue
            host = urllib.parse.urlparse(link).netloc.lower()
            if host in ("www.msn.com", "msn.com", "news.google.com",
                        "www.bing.com", "bing.com"):
                continue
            # A bare tag/category landing page is not a news story.
            path = urllib.parse.urlparse(link).path.lower().strip("/")
            if path in ("", "categories/celebrity-death", "celebrity-death"):
                continue
            when = parse_pubdate(p.group(1)) if p else None
            if when and (now - when).days > days + 1:
                continue
            out.append({"title": title, "url": link,
                        "publisher": publisher,
                        "at": when.isoformat() if when else "",
                        "query": query})
    seen, uniq = set(), []
    for n in sorted(out, key=lambda x: x["at"], reverse=True):
        key = re.sub(r"\W+", "", n["title"].lower())[:80]
        if key in seen:
            continue
        seen.add(key)
        uniq.append(n)
    return uniq


def fetch_google_news() -> list[dict]:
    out = []
    for query, window in QUERIES:
        url = ("https://news.google.com/rss/search?q="
               + urllib.parse.quote(f"{query} {window}")
               + "&hl=en-US&gl=US&ceid=US:en")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            raw = urllib.request.urlopen(req, timeout=15).read()
            text = raw.decode("utf-8", "replace")
        except Exception:
            continue
        for block in re.findall(r"<item>(.*?)</item>", text, re.S):
            t = re.search(r"<title>(.*?)</title>", block, re.S)
            l = re.search(r"<link>(.*?)</link>", block, re.S)
            p = re.search(r"<pubDate>(.*?)</pubDate>", block, re.S)
            src = re.search(
                r"<source[^>]*>(.*?)</source>", block, re.S)
            if not (t and l):
                continue
            title = plain(t.group(1))
            link = html.unescape(l.group(1).strip())
            publisher = plain(src.group(1)) if src else ""
            if publisher:
                for sep in (" - ", " – ", " — "):
                    suffix = sep + publisher
                    if title.endswith(suffix):
                        title = title[:-len(suffix)].strip()
                        break
            if not title or not link.startswith("http"):
                continue
            when = parse_pubdate(p.group(1)) if p else None
            out.append({"title": title, "url": link,
                        "publisher": publisher,
                        "at": when.isoformat() if when else "",
                        "query": query})
    # Dedupe by title; newest first.
    seen, uniq = set(), []
    for n in sorted(out, key=lambda x: x["at"], reverse=True):
        key = re.sub(r"\W+", "", n["title"].lower())[:80]
        if key in seen:
            continue
        seen.add(key)
        uniq.append(n)
    return uniq


def queue_news() -> list[dict]:
    q = load(DATA / "queue.json", [])
    out = []
    for x in q:
        title = plain(x.get("headline"))
        url = str(x.get("url") or "").strip()
        if not title or not url or title.lower().startswith("draft:"):
            continue
        out.append({"title": title, "url": url,
                    "publisher": plain(x.get("domain") or x.get("feed") or ""),
                    "at": "", "query": "queue"})
    return out


def gather_news() -> tuple[list[dict], str]:
    live = fetch_bing_news()
    if len(live) >= 4:
        # Bing returns real publisher URLs, so prefer it alone once it has
        # enough items to run the wire. Falling back to Google at only 3-5
        # items would silently reintroduce news.google.com redirect links.
        return live[:80], "bing-news-rss"
    fallback = fetch_google_news()
    live = live + [n for n in fallback
                   if n["url"] not in {x["url"] for x in live}]
    if len(live) >= 4:
        return live[:80], "bing+google-news-rss"
    fallback = queue_news()
    return (live + fallback)[:80], ("news+queue" if live
                                    else "queue-fallback")


def news_age_days(n) -> float:
    if not n.get("at"):
        return 30.0
    try:
        d = datetime.datetime.fromisoformat(n["at"])
        if d.tzinfo is None:
            d = d.replace(tzinfo=datetime.timezone.utc)
        return max(0.0, (datetime.datetime.now(datetime.timezone.utc)
                         - d).total_seconds() / 86400)
    except ValueError:
        return 30.0


def recency_weight(n) -> float:
    a = news_age_days(n)
    if a <= 2:
        return 1.0
    if a <= 7:
        return 0.8
    if a <= 14:
        return 0.5
    return 0.2


# ---------------------------------------------------------------- selection
def history_days(path):
    return load(path, {"days": []}).get("days") or []


def used_entries(days, window=14, today=None):
    """Entry ids the top 8 carried recently, so a daily list is actually new."""
    cutoff = (today or utc_today()) - datetime.timedelta(days=window)
    used = set()
    for d in days:
        try:
            if datetime.date.fromisoformat(str(d.get("date"))[:10]) < cutoff:
                continue
        except ValueError:
            continue
        for item in d.get("items") or []:
            used.add(str(item))
    return used


def last_used_theme(days) -> dict:
    last = {}
    for d in days:
        t = d.get("theme")
        if t:
            last[t] = max(last.get(t, ""), str(d.get("date") or ""))
    return last


def kw_hit(term, text) -> bool:
    """Word-boundary keyword hit. `ai` must not match `said` or `daily`."""
    t = str(term or "").strip().lower()
    if not t:
        return False
    return bool(re.search(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])",
                          str(text or "").lower()))


def theme_match(theme, e, placement) -> tuple[bool, float, int]:
    if theme.get("all"):
        return True, 0.0, 0
    text = " ".join(str(e.get(k) or "") for k in
                    ("title", "summary", "significance", "era")).lower()
    media = e.get("medium") or []
    if isinstance(media, str):
        media = [media]
    sections = e.get("sections") or []
    if isinstance(sections, str):
        sections = [sections]
    kw = [k.lower() for k in theme.get("keywords") or []]
    hits = sum(1 for k in kw if kw_hit(k, text))
    med = 1 if any(m in media for m in (theme.get("media") or [])) else 0
    cat = 1 if placement and placement.get("cat") in (theme.get("cats") or []) else 0
    sec = 1 if any(s in sections for s in (theme.get("sections") or [])) else 0
    yr = e.get("year")
    in_years = True
    if theme.get("year_min") is not None:
        in_years = in_years and yr is not None and int(yr) >= theme["year_min"]
    if theme.get("year_max") is not None:
        in_years = in_years and yr is not None and int(yr) <= theme["year_max"]
    year_filter = (theme.get("year_min") is not None or
                   theme.get("year_max") is not None)
    # A dated theme is a claim about when. Two keyword hits must not pull a
    # 2024 entry into a list whose standfirst says "dated 2000 to 2009" (or a
    # pre-2010 entry into "since 2010"): the year filter is the spine, not a
    # bonus point. This was open before the 2000s theme was added.
    if year_filter and not in_years:
        return False, 0.0, hits
    structural = any(theme.get(k) for k in ("media", "cats", "sections")) or year_filter
    if structural:
        # A medium, category, section or year is the theme's spine. One
        # keyword hit is not enough to join a sport list; two are evidence
        # that the entry is about the thing rather than merely containing
        # the word.
        matched = bool(med or cat or sec or (year_filter and in_years)
                       or hits >= 2)
    else:
        matched = hits >= 1
    score = hits * 2 + med * 5 + cat * 4 + sec * 3
    if year_filter and in_years:
        score += 1
    return matched, score, hits


def theme_supply(theme, entries, placements, used, n=8):
    """Unseen concrete entries a theme can still draw from."""
    if theme.get("all"):
        # The open shelf takes the whole record (terms, studies and thesis
        # included), unseen first; themed lists still draw only on concrete
        # applications. That widens the repeat-free pool from 207 to 255.
        return sum(1 for e in entries if e["id"] not in used)
    count = 0
    for e in entries:
        if not concrete(e) or e["id"] in used:
            continue
        ok, _score, _hits = theme_match(theme, e, placements.get(e["id"]))
        if ok:
            count += 1
            if count >= n:
                break
    return count


def choose_theme(themes, news, days, today, entries=None, placements=None):
    active = [t for t in themes if not t.get("retired")]
    if entries is None:
        entries = (load(DATA / "encyclopedia.json", {"entries": []})
                   .get("entries") or [])
    if placements is None:
        placements = (load(DATA / "taxonomy_placements.json",
                           {"assignments": {}}).get("assignments") or {})
    past = [d for d in days
            if str(d.get("date"))[:10] != today.isoformat()]
    last = last_used_theme(past)
    all_ids = {t["id"] for t in active if t.get("all")}
    recent = {t for t, d in last.items()
              if t not in all_ids and d
              and (today - datetime.date.fromisoformat(d[:10])).days < 21}
    # A theme is eligible when it was not used in the last 21 days AND still
    # has eight concrete entries that were not shown in the last 21 days.
    # `used` is the 21-day window, not all history: once every entry has been
    # used, a theme can return as long as its own shelf has older rows. That
    # keeps the headline changing daily without repeating an entry inside 21
    # days (the open shelf is the pressure valve when no specific shelf is
    # deep enough).
    used = used_entries(past, 21, today)
    pool = [t for t in active if t["id"] not in recent]
    eligible = [t for t in pool
                if theme_supply(t, entries, placements, used) >= 8]
    if not eligible:
        # Should not happen while 207 concrete entries outnumber 21*8, but if
        # a custom run is short, relax theme recency before theme supply.
        eligible = ([t for t in active
                     if theme_supply(t, entries, placements, used) >= 8]
                    or [t for t in active if t.get("all")] or (pool or active))
    scored = []
    for t in eligible or (pool or active):
        s = 0.0
        words = [str(k).lower() for k in
                 (t.get("keywords") or []) + (t.get("tags") or [])
                 if str(k).lower() not in NEWS_AMBIGUOUS]
        for n in news:
            text = (n["title"] + " " + n.get("publisher", "")).lower()
            if any(w and kw_hit(w, text) for w in words):
                s += recency_weight(n)
        # Prefer a specific theme over the open shelf at equal news score,
        # then a theme never used, then the least recently used, then hash.
        used_on = last.get(t["id"], "")
        scored.append((s, bool(t.get("all")), used_on,
                       stable(today, t["id"]), t))
    scored.sort(key=lambda x: (-x[0], x[1], 0 if x[2] == "" else 1,
                               x[2], x[3]))
    best = scored[0][4]
    matched = scored[0][0] > 0
    return best, matched


def choose_figure(figures, news, theme, days, today):
    psotd = [m for m in figures if m.get("selectable")]
    # Any use at all: a figure should not return until the bank has cycled.
    used = {str(d.get("member")) for d in days if d.get("date")}
    yesterday = ""
    for d in reversed(days):
        if str(d.get("date"))[:10] == (today - datetime.timedelta(days=1)).isoformat():
            yesterday = str(d.get("member"))
            break

    # A used figure cannot come back until the bank has cycled, so the news
    # match has to run inside the unused pool. Scoring used figures down by a
    # few points was not enough: a direct headline hit (12) beat an unused
    # candidate (0), the editor picked the repeat, and the record's own guard
    # then substituted somebody else - which is how the page ended up with a
    # figure nobody had chosen for that day's news.
    unused = [m for m in psotd if str(m.get("id")) not in used]
    pool = unused or psotd

    best = None
    for m in pool:
        direct, source = 0, None
        for n in news:
            text = (n["title"] + " " + n.get("publisher", "")).lower()
            for alias in m.get("aliases") or []:
                a = str(alias).lower().strip()
                if len(a) < 3 or not re.search(r"\b" + re.escape(a) + r"\b", text):
                    continue
                ctx = [c.lower() for c in m.get("context") or []]
                if ctx and not any(c in text for c in ctx):
                    continue
                direct += 1
                if source is None:
                    source = n
                break
        theme_hits = len(set(m.get("tags") or []) &
                         set((theme.get("tags") or []) + (theme.get("keywords") or [])))
        score = direct * 12 + theme_hits * 1.5
        if m["id"] == yesterday:
            score -= 2
        score += stable(today, m["id"]) * 0.01
        if best is None or score > best[0]:
            best = (score, m, direct, source)
    _, m, direct, source = best

    # Does the figure belong to the theme at all? `theme_hits` was already
    # computed for the score and then never used to decide what the page says,
    # so the sentence below claimed "this figure is the record's case for it"
    # for every figure on every day. On 2026-11-02 the front page paired Miguel
    # de Cervantes with an edition about AI companions and told the reader he
    # was its case. He is a fine figure and he has nothing to do with it.
    _theme_hits = (len(set(m.get("tags") or []) &
                       set((theme.get("tags") or []) +
                           (theme.get("keywords") or []))) if theme else 0)

    # One shared word is not relevance. The first wire match here fired on
    # "fans" in a sports headline for an AI-companion theme, which is the same
    # defect recorded against the way cards: a confident link is worse than no
    # link. A wire has to share a word that actually distinguishes the theme.
    GENERIC = {"fan", "fans", "fandom", "celebrity", "celebrities", "star",
               "stars", "social", "media", "show", "shows", "online",
               "internet", "viral", "news", "people", "world", "new", "today",
               "year", "years", "life", "love", "death", "culture", "public",
               "digital", "content", "creator", "creators", "audience",
               "assistant"}

    fig = dict(m)
    if direct and source:
        fig["why_today"] = (f"Named in today's news: “{clip_sentences(source['title'], 150)}”.")
        fig["source"] = source
    elif theme:
        _keys = {str(k).lower() for k in
                 (theme.get("keywords") or []) + (theme.get("tags") or [])}
        _meaningful = {k for k in _keys if k not in GENERIC and len(k) > 3}
        wire = next((n for n in news
                     if any(k in n["title"].lower() for k in _meaningful)), None)
        if wire and _theme_hits:
            fig["why_today"] = (
                f"Today's edition: {theme['home_title']}, set by "
                f"“{clip_sentences(wire['title'], 130)}”. This figure is the "
                f"record's case for it.")
            fig["source"] = wire
        elif wire:
            # The edition has its story; the figure is the day's other turn and
            # the page says so rather than borrowing the theme's authority.
            fig["why_today"] = (
                f"Today's edition: {theme['home_title']}, set by "
                f"“{clip_sentences(wire['title'], 130)}”. The figure is the "
                f"day's separate turn.")
            fig["source"] = wire
        elif _theme_hits:
            fig["why_today"] = (f"Today's edition: {theme['home_title']}. "
                                f"This figure is the record's case for it.")
            fig["source"] = None
        else:
            fig["why_today"] = (f"Today's edition: {theme['home_title']}. "
                                f"The figure is the day's separate turn.")
            fig["source"] = None
    else:
        fig["why_today"] = "No headline today set the edition; the record's turn."
        fig["source"] = None
    return fig


def choose_entries(entries, theme, placements, days, today, n=8):
    """Eight entries, unseen first; repeats only after the whole pool has run.

    Every day before `today` counts: a concrete entry that has already appeared
    in the daily record is not shown again while any concrete entry is still
    unseen. When all 207 have been used, the least recently used rows go first,
    which spaces a return by roughly the size of the pool (about 26 days),
    never by a seven- or fourteen-day window.

    The theme is only a ranking inside the unseen pool. `choose_theme` refuses
    a theme with fewer than eight unseen matches, so a normal run fills all
    eight from its own shelf; if a caller hands in a thinner theme, remaining
    slots still come from unseen entries rather than a recent repeat.
    """
    last = {}
    for d in days:
        date = str(d.get("date"))[:10]
        if date >= today.isoformat():
            continue
        for item in d.get("items") or []:
            eid = str(item)
            if date > last.get(eid, ""):
                last[eid] = date

    def _row(e):
        used_at = last.get(e["id"])
        p = placements.get(e["id"])
        ok, score, _hits = theme_match(theme, e, p)
        rank = (score + stable(today, e["id"]) * 0.05) if ok else -1e9
        # Unseen first, then the longest-unused; theme score only breaks a tie
        # between two entries with the same last-used date.
        return (0 if used_at is None else 1, used_at or "", -rank,
                e["id"], e, ok)

    open_all = bool(theme.get("all"))
    rows = [_row(e) for e in entries
            if concrete(e) or open_all]
    theme_rows = sorted((r for r in rows if r[5]), key=lambda r: r[:4])
    other_rows = sorted((r for r in rows if not r[5]), key=lambda r: r[:4])

    picked, names = [], set()

    def _add(seq):
        for r in seq:
            if len(picked) >= n:
                return
            e = r[4]
            key = str(e.get("title") or e["id"]).strip().lower()
            if key in names or e in picked:
                continue
            picked.append(e)
            names.add(key)

    _add(theme_rows)
    _add(other_rows)
    return picked[:n], bool(theme_rows)


def _norm_title(s) -> str:
    return re.sub(r"\W+", "", str(s or "").lower())[:80]


def choose_knowledge_entry(entries, days, today, exclude_ids=None, n=1,
                           theme=None, placements=None):
    """The daily file: never shown here before; today's theme first.

    Rotation is still the floor (an unseen entry, then least recent), but while
    unseen entries remain the chooser now prefers an entry that actually
    matches today's edition theme before an unrelated one. Image richness and
    the stable tie-break rank inside each group. On 2026-12-20 the page picked
    an ancient-Egypt entry on an AI-companion day because relevance was not a
    term in this chooser at all.
    """
    exclude = set(exclude_ids or ())
    last = {}
    for d in days:
        date = str(d.get("date"))[:10]
        eid = d.get("entry")
        if not eid or date >= today.isoformat():
            continue
        if date > last.get(eid, ""):
            last[eid] = date
    pretty = set()
    try:
        for it in load(DATA / "images.json", {"items": []}).get("items") or []:
            gen = it.get("generation") or {}
            if (it.get("for") == "encyclopedia" and it.get("local")
                    and (not gen or gen.get("source") ==
                         "data/simulacrum_prompts.json")):
                pretty.add(it.get("slug"))
    except (AttributeError, TypeError):
        pretty = set()

    def fits_theme(e):
        if not theme or not placements:
            return False
        try:
            return bool(theme_match(theme, e, placements.get(e["id"]))[0])
        except Exception:
            return False

    def best(seq):
        rich = [e for e in seq if e["id"] in pretty]
        use = rich or list(seq)
        return sorted(use, key=lambda e: (
            -stable(today, "file", e["id"]), e["id"]))[0]

    pool = [e for e in entries if e["id"] not in exclude] or list(entries)
    unused = [e for e in pool if e["id"] not in last]
    if unused:
        themed = [e for e in unused if fits_theme(e)]
        if themed:
            return best(themed)
        return best(unused)
    themed = [e for e in pool if fits_theme(e)]
    ranked = sorted(themed or pool, key=lambda e: (
        last.get(e["id"], ""), -stable(today, "file", e["id"]), e["id"]))
    return ranked[0]


def choose_practice(practices, days, today, theme=None, entries_by_id=None,
                    placements=None):
    """Today's know-how: unseen until cycled; prefer the theme when one fits."""
    last = {}
    for d in days:
        date = str(d.get("date"))[:10]
        pid = d.get("practice")
        if not pid or date >= today.isoformat():
            continue
        if date > last.get(pid, ""):
            last[pid] = date

    def fits_theme(p):
        if not theme or not entries_by_id or not placements:
            return False
        e = entries_by_id.get(p.get("entry"))
        if not e:
            return False
        try:
            return bool(theme_match(theme, e, placements.get(e["id"]))[0])
        except Exception:
            return False

    unused = [p for p in practices if p["id"] not in last]
    if unused:
        themed = [p for p in unused if fits_theme(p)]
        ranked = sorted(themed or unused, key=lambda p: (
            -stable(today, "practice", p["id"]), p["id"]))
        return ranked[0]
    themed = [p for p in practices if fits_theme(p)]
    ranked = sorted(themed or practices, key=lambda p: (
        last.get(p["id"], ""), -stable(today, "practice", p["id"]), p["id"]))
    return ranked[0]


def choose_wire(news, wire_days, feature_lists, today, limit=WIRE_LIMIT):
    """Today's fresh wire: unseen URLs/titles, one group cap each, newest first."""
    seen_urls, seen_titles = set(), set()
    for d in wire_days:
        for it in d.get("items") or []:
            if it.get("url"):
                seen_urls.add(str(it["url"]))
            if it.get("title"):
                seen_titles.add(_norm_title(it["title"]))
    for L in feature_lists or []:
        for it in L.get("news") or []:
            if it.get("url"):
                seen_urls.add(str(it["url"]))
            if it.get("title"):
                seen_titles.add(_norm_title(it["title"]))
    counts, out = {}, []
    for n in news:
        url = str(n.get("url") or "")
        title = str(n.get("title") or "").strip()
        if not url.startswith("http") or not title:
            continue
        if url in seen_urls or _norm_title(title) in seen_titles:
            continue
        group, cap = WIRE_GROUPS.get(str(n.get("query") or ""),
                                     WIRE_DEFAULT_GROUP)
        low = title.lower()
        if any(b in low for b in WIRE_BAD):
            continue
        terms = WIRE_GROUP_TERMS.get(group, ())
        if terms and not any(kw_hit(term, low) for term in terms):
            continue
        if counts.get(group, 0) >= cap:
            continue
        out.append({
            "title": title, "url": url,
            "publisher": str(n.get("publisher") or ""),
            "at": str(n.get("at") or ""),
            "query": str(n.get("query") or ""),
            "group": group,
        })
        counts[group] = counts.get(group, 0) + 1
        seen_urls.add(url)
        seen_titles.add(_norm_title(title))
        if len(out) >= limit:
            break
    return out


def entry_item(e, theme, i):
    why = clip_sentences(e.get("significance"), 360) or \
        clip_sentences(e.get("summary"), 240) or \
        "The entry's own page carries the argument."
    what = clip_sentences(e.get("summary"), 240) or plain(e.get("title"))
    return {"rank": i + 1,
            "name": plain(e.get("title")),
            "show": entry_show(e),
            "what": what,
            "why": why,
            "law": theme.get("law", 6),
            "entry": e["id"],
            "stage": "featured"}


def clean_why(s):
    """Placement prose without the editorial annotations in brackets."""
    s = re.sub(r"\[[^\]]*\]", " ", str(s or ""))
    return clip_sentences(s, 300)


def concrete(e) -> bool:
    """A concrete application, not the site's own argument or a definition.

    Thesis entries are the site's editorial position; terms and studies are
    the vocabulary and the evidence. A daily list or a way pick is supposed to
    show the thing happening, so those are excluded even when a keyword
    matches. The list still has 200+ concrete entries to draw from.
    """
    return (e.get("provenance") != "thesis"
            and e.get("kind") not in ("term", "study"))


def best_detail(s, limit: int = 240) -> str:
    """A concrete sentence from an entry's significance, for the daily figure.

    The summary is the block's two-sentence breakdown; this is the detail that
    makes a reader want the entry - a year, a quote, a specific thing that
    happened. It prefers a later sentence in the budget, because the first is
    usually the thesis and the later one is the evidence.
    """
    text = plain(s)
    parts = [p for p in re.split(r"(?<=[.!?])\s+", text) if p.strip()]
    later = [p for p in parts[1:] if 70 <= len(p) <= limit]
    if later:
        return max(later, key=len)
    anyp = [p for p in parts if 70 <= len(p) <= limit]
    if anyp:
        return max(anyp, key=len)
    return clip_sentences(text, limit)


GENERIC_NEWS = {
    "social", "media", "public", "people", "online", "internet",
    "relationship", "parasocial", "politics", "political", "story",
    "stories", "world", "today", "comments", "comment", "content",
    "celebrity", "famous", "culture", "cultural", "screen", "series",
}


def news_words(s) -> set:
    return {w for w in re.findall(r"[a-z]{6,}", str(s or "").lower())
            if w not in GENERIC_NEWS}


def wire_matches(title, text: str, news: list[dict], limit: int = 2) -> list[dict]:
    """Current wire items that share the pick's own title, not just its topic.

    Body words alone matched "Our Lady of Guadalupe" to a Survivor AI story on
    "others" and "recognize". A wire needs at least one distinctive word from
    the pick's title and one more shared subject word; a title is the shortest
    honest statement of what the pick is about.
    """
    tw_title = news_words(title)
    tw_all = tw_title | news_words(text)
    out = []
    for n in news:
        nw = news_words(n["title"])
        if len(tw_title & nw) >= 1 and len(tw_all & nw) >= 2:
            out.append(n)
        if len(out) >= limit:
            break
    return out


def choose_ways(tax, entries, cards, placements, story_places, news, theme,
                days, today, figure=None, top8_ids=None, image_slugs=None):
    byid = {e["id"]: e for e in entries}
    byslug = {c["slug"]: c for c in cards}
    last_used = {}
    for d in days:
        date = str(d.get("date"))[:10]
        if date >= today.isoformat():
            continue
        for p in (d.get("picks") or {}).values():
            rid = str(p.get("id"))
            if date > last_used.get(rid, ""):
                last_used[rid] = date
    picks = {}
    chosen = set()
    for cat in tax.get("attachment") or []:
        cid = cat["id"]
        rows = []
        for eid, p in placements.items():
            if p.get("cat") != cid:
                continue
            e = byid.get(eid)
            if not e or not concrete(e):
                continue
            text = " ".join(str(e.get(k) or "") for k in
                            ("title", "summary", "significance")).lower()
            s = len(set((theme.get("tags") or []) +
                        (theme.get("keywords") or [])) &
                    set(re.findall(r"[a-z]{4,}", text))) * 0.5
            # news overlap: entry text shares a distinctive word with a headline
            ttl = news_words(e.get("title"))
            tw = ttl | news_words(text)
            for n in news:
                nw = news_words(n["title"])
                if len(ttl & nw) >= 1 and len(tw & nw) >= 2:
                    s += recency_weight(n) * 2
                    break
            why = str((placements.get(eid) or {}).get("why") or "")
            if figure and eid == figure.get("entry"):
                s -= 6
            if top8_ids and eid in top8_ids:
                s -= 4
            if eid == "crossover" or "definition of the" in why.lower() or \
                    "category-defining" in why.lower():
                s -= 10
            s += stable(today, "way", eid) * 0.02
            rows.append((s, "entry", eid, e))
        for slug, p in story_places.items():
            if p.get("cat") != cid:
                continue
            c = byslug.get(slug)
            if not c:
                continue
            text = " ".join(str(c.get(k) or "") for k in
                            ("headline", "one_line", "take", "section")).lower()
            s = len(set((theme.get("tags") or []) +
                        (theme.get("keywords") or [])) &
                    set(re.findall(r"[a-z]{4,}", text))) * 0.5
            if image_slugs and slug in image_slugs:
                # A real photograph is what makes a daily case look like a
                # front page rather than a bibliography entry. It is only a
                # score bonus; the never-repeated rule below still decides.
                s += 4
            ttl = news_words(c.get("headline"))
            tw = ttl | news_words(text)
            for n in news:
                nw = news_words(n["title"])
                if len(ttl & nw) >= 1 and len(tw & nw) >= 2:
                    s += recency_weight(n) * 2
                    break
            s += stable(today, "way", slug) * 0.02
            rows.append((s, "story", slug, c))
        if not rows:
            continue
        rows = [r for r in rows if r[2] not in chosen]
        fresh = [r for r in rows if r[2] not in last_used]
        if fresh:
            # Never used before, best score first.
            fresh.sort(key=lambda x: (-x[0], x[2]))
            s, kind, rid, obj = fresh[0]
        else:
            # Every candidate has been used: the longest-unused goes first,
            # with the day's score only breaking ties. That replaces the old
            # seven-day window, which let a pick return after eight days.
            old = sorted(rows, key=lambda x: (last_used.get(x[2], ""),
                                              -x[0], x[2]))
            if not old:
                continue
            s, kind, rid, obj = old[0]
        if kind == "entry":
            p = placements.get(rid) or {}
            picks[cid] = {
                "kind": "entry", "id": rid,
                "title": plain(obj.get("title")),
                "why": clean_why(p.get("why")),
                "href": f"encyclopedia/{rid}.html",
                "meta": entry_show(obj),
            }
        else:
            p = story_places.get(rid) or {}
            picks[cid] = {
                "kind": "story", "id": rid,
                "title": plain(obj.get("headline")),
                "why": clean_why(p.get("why") or obj.get("one_line")),
                "href": f"radar/{rid}.html",
                "meta": f"Story · {obj.get('section') or ''}".strip(" ·"),
            }
        text = " ".join(str(obj.get(k) or "") for k in
                        ("title", "summary", "significance", "headline",
                         "one_line", "take")).lower()
        wires = wire_matches(picks[cid]["title"], text, news)
        story_n = sum(1 for q in story_places.values()
                      if q.get("cat") == cid)
        entry_n = sum(1 for q in placements.values()
                      if q.get("cat") == cid)
        days_n = 1 + sum(1 for d in days
                         if cid in (d.get("picks") or {}))
        picks[cid].update({
            "story_count": story_n,
            "entry_count": entry_n,
            "days_recorded": days_n,
            "wire_count": len(wires),
            "wires": [{"title": w["title"], "url": w["url"],
                       "publisher": w.get("publisher", "")}
                      for w in wires],
            "track": (f"{story_n} stories · {entry_n} entries · "
                      f"{days_n} daily case"
                      + ("s" if days_n != 1 else "")),
        })
        chosen.add(rid)
    return picks


# -------------------------------------------------------------------- writes
def upsert_feature_list(feat, new_list, today):
    before_keys = sorted(feat)
    lists = feat.setdefault("lists", [])
    before_n = len(lists)
    replaced = None
    for i, L in enumerate(lists):
        if str(L.get("released") or "")[:10] == today or \
                L.get("slug") == new_list["slug"]:
            replaced = i
            break
    if replaced is None:
        lists.append(new_list)
    else:
        lists[replaced] = new_list
    assert sorted(feat) == before_keys, "features.json top-level keys moved"
    assert len(lists) in (before_n, before_n + 1), "list count moved unexpectedly"
    FEATURES.write_text(json.dumps(feat, ensure_ascii=False, indent=1) + "\n",
                        encoding="utf-8")


def upsert_ways_day(hist, day):
    days = hist.setdefault("days", [])
    if days and str(days[-1].get("date")) == day["date"]:
        days[-1] = day
    else:
        days.append(day)


def upsert_history(path, note, day):
    """Stateful one-record-per-UTC-day file: replace today, keep date order."""
    hist = load(path, {"_note": note, "days": []})
    days = [d for d in (hist.get("days") or [])
            if str(d.get("date"))[:10] != day["date"]]
    days.append(day)
    days.sort(key=lambda d: str(d.get("date")))
    save(path, {"_note": note, "days": days})
    return days


WIRE_NOTE = ("STATEFUL. One record per UTC day: the fresh wire headlines shown "
             "on /today/ and the front brief. URLs and titles are never repeated "
             "on a later day; written by tools/editor.py. Do not regenerate or "
             "delete - the sequence is the record.")
FILE_NOTE = ("STATEFUL. One record per UTC day: the encyclopedia entry shown as "
             "Today's file. An entry is not shown again until the whole "
             "encyclopedia has cycled; written by tools/editor.py. Do not "
             "regenerate or delete - the sequence is the record.")
PRACTICE_NOTE = ("STATEFUL. One record per UTC day: the practice shown in the "
                 "daily know-how. A practice is not shown again until the whole "
                 "bank has cycled; written by tools/editor.py. Do not "
                 "regenerate or delete - the sequence is the record.")


def build(today, refresh=False, dry=False):
    figures = load(FIGURES, {"members": []}).get("members") or []
    themes = load(THEMES, {"themes": []}).get("themes") or []
    feat = load(FEATURES, {"lists": []})
    enc = load(DATA / "encyclopedia.json", {"entries": []})
    tax = load(DATA / "taxonomy.json", {"attachment": []})
    placements = load(DATA / "taxonomy_placements.json",
                      {"assignments": {}})["assignments"]
    stories = load(DATA / "story_placements.json",
                   {"placements": {}})["placements"]
    shop = load(DATA / "shop.json", {"cards": []})
    thoughts = load(PRACTICES, {"practices": []}).get("practices") or []
    image_slugs = {i["slug"] for i in
                   (load(DATA / "images.json", {"items": []}).get("items") or [])
                   if i.get("local")}
    days = history_days(TOP8_HISTORY)
    pdays = history_days(PSOTD_HISTORY)
    wdays = history_days(WAYS_HISTORY)
    kdays = history_days(KNOWLEDGE_HISTORY)
    prdays = history_days(PRACTICE_HISTORY)
    wiredays = history_days(WIRE_HISTORY)

    existing = load(EDITORIAL, {})
    if not refresh and str(existing.get("date")) == today.isoformat():
        print(f"editor: {today} already has an edition; use --refresh to "
              f"rebuild it")
        return 0
    if not thoughts:
        raise SystemExit("editor: data/practices.json has no practices")

    news, source = gather_news()
    # A refresh of today's edition must be stable: the day being replaced is
    # not "the past" and must not push the chooser away from the selection it
    # made earlier today. Previous days still count.
    before_today = lambda rows: [d for d in rows
                                 if str(d.get("date"))[:10] != today.isoformat()]
    wire = choose_wire(news, before_today(wiredays), feat.get("lists") or [],
                       today)
    theme, theme_from_news = choose_theme(themes, news, before_today(days),
                                          today, enc["entries"], placements)
    figure = choose_figure(figures, news, theme, before_today(pdays), today)
    byid = {e["id"]: e for e in enc["entries"]}
    fe = byid.get(figure.get("entry") or "")
    figure["tell"] = (best_detail((fe or {}).get("significance"), 240)
                      or best_detail((fe or {}).get("summary"), 240))
    entries, enough = choose_entries(enc["entries"], theme, placements,
                                     before_today(days), today, 8)
    if len(entries) < 8:
        raise SystemExit("editor: could not assemble eight entries")

    items = [entry_item(e, theme, i) for i, e in enumerate(entries)]
    slug = f"top8-{today.isoformat()}-{theme['id']}"
    matched_news = [n for n in news
                    if any(kw_hit(k, n["title"])
                           for k in (theme.get("keywords") or []) +
                           (theme.get("tags") or [])
                           if str(k).lower() not in NEWS_AMBIGUOUS)][:3]
    new_list = {
        "slug": slug,
        "title": theme["title"],
        "home_title": theme["home_title"],
        "home_hook": theme["home_hook"],
        "dek": theme["dek"],
        "kicker": (f"Daily edition · {fmt_date(today.isoformat())}"
                   + (f" · {theme['domain']}" if theme.get("domain") else "")),
        "image": None,
        "law": theme.get("law", 6),
        "standfirst": theme["standfirst"],
        "frame_note": ("The eight are drawn from entries already in the record; "
                       "each links to its own page and that page's sources. "
                       "{blank} of the {total} have no photograph, so their "
                       "entries carry text only. The absence is part of the "
                       "record."),
        "entries": items,
        "theme": theme["id"],
        "released": today.isoformat(),
        "generated_by": "tools/editor.py",
        "news": [{"title": n["title"], "url": n["url"],
                  "publisher": n.get("publisher", ""),
                  "at": n.get("at", "")} for n in matched_news],
        "stage_doc": ("A list is released whole, one per UTC day. The list "
                      "dated today is the show; every earlier list is archived "
                      "at /top8/archive/ and is never shown again."),
        "pool_note": ("Generated from the encyclopedia by tools/editor.py. "
                      "The eight are ranked by relevance to the theme and the "
                      "day, then by a stable tie-break; the numeral on the page "
                      "is the position in this list."),
    }
    ways = choose_ways(tax, enc["entries"], shop.get("cards") or [],
                       placements, stories, news, theme, before_today(wdays),
                       today, figure, {e["id"] for e in entries},
                       image_slugs)
    if len(ways) != len(tax.get("attachment") or []):
        raise SystemExit(f"editor: ways produced {len(ways)} of "
                         f"{len(tax.get('attachment') or [])} categories")

    exclude = {e["id"] for e in entries}
    if figure.get("entry"):
        exclude.add(figure["entry"])
    k_entry = choose_knowledge_entry(enc["entries"], before_today(kdays),
                                     today, exclude, theme=theme,
                                     placements=placements)
    practice = choose_practice(thoughts, before_today(prdays), today,
                               theme=theme, entries_by_id=byid,
                               placements=placements)
    k_what = (clip_sentences(k_entry.get("summary"), 240)
              or plain(k_entry.get("title")))
    k_detail = (best_detail(k_entry.get("significance"), 240)
                or clip_sentences(k_entry.get("significance"), 240)
                or k_what)
    pe = byid.get(practice.get("entry")) or {}
    entry_of_day = {
        "id": k_entry["id"],
        "name": plain(k_entry.get("title")),
        "show": entry_show(k_entry),
        "what": k_what,
        "detail": k_detail,
    }
    practice_out = {
        "id": practice["id"],
        "title": practice["title"],
        "body": practice["body"],
        "try": practice.get("try", ""),
        "entry": practice["entry"],
        "entry_title": plain(pe.get("title") or practice["entry"]),
    }

    edition = {
        "_note": ("GENERATED by tools/editor.py. Today's wire, figure, top 8, "
                  "today's file (entry of the day), the eight way picks and "
                  "today's practice. The wire items are fresh links from real "
                  "publishers; the figure is a real person or a fictional "
                  "character; the top 8 is eight existing encyclopedia entries "
                  "under a hand-written theme; the file and the practice come "
                  "from banks that do not repeat until they have cycled. "
                  "Rebuilt only when the date changes or --refresh is passed, "
                  "so a day has one edition."),
        "date": today.isoformat(),
        "news_source": source,
        "news": [{"title": n["title"], "url": n["url"],
                  "publisher": n.get("publisher", ""),
                  "at": n.get("at", "")} for n in news[:12]],
        "wire": wire,
        "theme": {"id": theme["id"], "title": theme["title"],
                  "home_title": theme["home_title"],
                  "domain": theme.get("domain", ""),
                  "from_news": theme_from_news},
        "figure": figure,
        "top8": {"slug": slug, "title": theme["title"],
                 "entries": [e["id"] for e in entries]},
        "entry_of_day": entry_of_day,
        "practice": practice_out,
        "ways": ways,
    }
    way_day = {"date": today.isoformat(), "picks": ways}

    print(f"editor: {today} · theme {theme['id']} "
          f"({'news' if theme_from_news else 'rotation'}) · "
          f"figure {figure['name']} ({figure['kind']}) · "
          f"{len(ways)} ways · wire {len(wire)} fresh · file {k_entry['id']} · "
          f"practice {practice['id']} · news {source} ({len(news)})")
    if dry:
        for i, it in enumerate(items, 1):
            print(f"  {i}. {it['name']} — {it['show']}")
        print(f"  why today: {figure.get('why_today')}")
        print("  wire:")
        for w in wire:
            print(f"    [{w['group']}] {w['title'][:90]} ({w['publisher']})")
        print(f"  file: {k_entry['id']} — {entry_of_day['name']}")
        print(f"  practice: {practice['id']} — {practice['title']}")
        return 0

    upsert_feature_list(feat, new_list, today.isoformat())
    save(EDITORIAL, edition)
    hist = load(WAYS_HISTORY, {"_note": ("STATEFUL. One record per UTC day: "
                                         "the top 8 theme and the eight way "
                                         "picks as they were shown. Written by "
                                         "tools/editor.py; do not regenerate "
                                         "or delete - the sequence is the "
                                         "record."), "days": []})
    hist.setdefault("days", [])
    upsert_ways_day(hist, way_day)
    save(WAYS_HISTORY,
         {"_note": "STATEFUL. One record per UTC day: the top 8 theme and the "
                   "eight way picks as they were shown. Written by "
                   "tools/editor.py; do not regenerate or delete - the "
                   "sequence is the record.",
          "days": hist["days"]})
    upsert_history(WIRE_HISTORY, WIRE_NOTE,
                   {"date": today.isoformat(), "items": wire})
    upsert_history(KNOWLEDGE_HISTORY, FILE_NOTE,
                   {"date": today.isoformat(), "entry": k_entry["id"]})
    upsert_history(PRACTICE_HISTORY, PRACTICE_NOTE,
                   {"date": today.isoformat(), "practice": practice["id"]})
    print(f"editor: wrote {EDITORIAL.relative_to(ROOT).as_posix()}, "
          f"{new_list['slug']}, {WAYS_HISTORY.relative_to(ROOT).as_posix()}, "
          f"{WIRE_HISTORY.name}, {KNOWLEDGE_HISTORY.name}, "
          f"{PRACTICE_HISTORY.name}")
    return 0


def check(today) -> int:
    ed = load(EDITORIAL, {})
    feat = load(FEATURES, {"lists": []})
    figures = {m["id"]: m for m in
               (load(FIGURES, {"members": []}).get("members") or [])}
    enc = {e["id"]: e for e in
           (load(DATA / "encyclopedia.json", {"entries": []}).get("entries") or [])}
    tax = load(DATA / "taxonomy.json", {"attachment": []})
    placements = load(DATA / "taxonomy_placements.json",
                      {"assignments": {}})["assignments"]
    stories = load(DATA / "story_placements.json",
                   {"placements": {}})["placements"]
    bad = []
    if str(ed.get("date")) != today.isoformat():
        bad.append(f"editorial_today.json is dated {ed.get('date')}, not "
                   f"{today.isoformat()}")
    fig = ed.get("figure") or {}
    bank = figures.get(fig.get("id"))
    if not bank:
        bad.append(f"today's figure {fig.get('id')!r} is not in the bank")
    else:
        if not bank.get("selectable"):
            bad.append(f"today's figure {fig.get('id')!r} is not selectable")
        if bank.get("kind") not in ("real", "fictional"):
            bad.append(f"today's figure {fig.get('id')!r} is a "
                       f"{bank.get('kind')!r}, not a real or fictional figure")
        if not bank.get("entry") or bank["entry"] not in enc:
            bad.append(f"{fig.get('id')!r} links to no encyclopedia entry")

    pushed = [L for L in feat.get("lists") or []
              if str(L.get("released") or "")[:10] == today.isoformat()]
    if len(pushed) != 1:
        bad.append(f"features.json holds {len(pushed)} lists dated today, "
                   f"expected 1")
    else:
        L = pushed[0]
        entries = L.get("entries") or []
        if len(entries) != 8:
            bad.append(f"today's list carries {len(entries)} entries, expected 8")
        if len({e.get("entry") for e in entries}) != len(entries):
            bad.append("today's list repeats an entry")
        for e in entries:
            if e.get("entry") not in enc:
                bad.append(f"list entry {e.get('name')!r} has no encyclopedia "
                           f"page ({e.get('entry')!r})")
            if not e.get("what") or not e.get("why"):
                bad.append(f"list entry {e.get('name')!r} has no what/why")
            if "**" in str(e.get("what")) + str(e.get("why")):
                bad.append(f"list entry {e.get('name')!r} still carries markdown")
        if not L.get("theme"):
            bad.append("today's list names no theme")
        if not L.get("kicker", "").startswith("Daily edition"):
            bad.append("today's list is not marked as a daily edition")
        news = L.get("news") or []
        for n in news:
            if not str(n.get("url", "")).startswith("http"):
                bad.append(f"list news item {n.get('title')!r} has no live URL")

    ways = ed.get("ways") or {}
    cats = [c["id"] for c in tax.get("attachment") or []]
    for cid in cats:
        p = ways.get(cid)
        if not p:
            bad.append(f"no way pick for {cid}")
            continue
        if p.get("kind") == "entry" and p.get("id") not in placements:
            bad.append(f"way {cid}: entry {p.get('id')!r} is not placed")
        elif p.get("kind") == "entry" and placements[p["id"]].get("cat") != cid:
            bad.append(f"way {cid}: entry {p.get('id')!r} is filed under "
                       f"{placements[p['id']].get('cat')}")
        elif p.get("kind") == "story" and p.get("id") not in stories:
            bad.append(f"way {cid}: story {p.get('id')!r} is not placed")
        elif p.get("kind") == "story" and stories[p["id"]].get("cat") != cid:
            bad.append(f"way {cid}: story {p.get('id')!r} is filed under "
                       f"{stories[p['id']].get('cat')}")

    wh = load(WAYS_HISTORY, {"days": []}).get("days") or []
    today_way = [d for d in wh if str(d.get("date")) == today.isoformat()]
    if len(today_way) != 1:
        bad.append(f"ways_history.json holds {len(today_way)} records for "
                   f"today, expected 1")
    else:
        rec = today_way[0].get("picks") or {}
        if len(rec) != len(cats):
            bad.append(f"ways_history today holds {len(rec)} picks, expected "
                       f"{len(cats)}")
        for cid in cats:
            if (rec.get(cid) or {}).get("id") != (ways.get(cid) or {}).get("id"):
                bad.append(f"ways_history disagrees with editorial_today for "
                           f"{cid}")

    # ---- the daily wire ---------------------------------------------------
    wire = ed.get("wire")
    if not isinstance(wire, list):
        bad.append("editorial_today.json has no `wire` list")
        wire = []
    seen_urls, seen_titles = set(), set()
    for w in wire:
        url = str(w.get("url") or "")
        title = str(w.get("title") or "").strip()
        if not url.startswith("http"):
            bad.append(f"wire item {title!r} has no live URL")
        if not title:
            bad.append("wire item has no title")
        if not str(w.get("group") or "").strip():
            bad.append(f"wire item {title!r} has no group label")
        if url in seen_urls or _norm_title(title) in seen_titles:
            bad.append(f"wire repeats within today: {title!r}")
        seen_urls.add(url)
        seen_titles.add(_norm_title(title))
    wire_hist = load(WIRE_HISTORY, {"days": []}).get("days") or []
    tw = [d for d in wire_hist if str(d.get("date"))[:10] == today.isoformat()]
    if len(tw) != 1:
        bad.append(f"wire_history.json holds {len(tw)} records for today, expected 1")
    else:
        hist_urls = [str(x.get("url")) for x in tw[0].get("items") or []]
        if hist_urls != [str(x.get("url")) for x in wire]:
            bad.append("wire_history today disagrees with editorial_today wire")
    used_urls, used_titles = set(), set()
    for d in wire_hist:
        for it in d.get("items") or []:
            u, t = str(it.get("url")), _norm_title(it.get("title"))
            if u in used_urls or (t and t in used_titles):
                bad.append(f"wire_history repeats a wire item on {d.get('date')}: "
                           f"{str(it.get('title'))[:70]!r}")
            used_urls.add(u)
            used_titles.add(t)

    # ---- today's file (entry of the day) ----------------------------------
    eod = ed.get("entry_of_day") or {}
    if eod.get("id") not in enc:
        bad.append(f"today's file {eod.get('id')!r} is not an encyclopedia entry")
    if not eod.get("what") or not eod.get("detail"):
        bad.append("today's file has no what/detail")
    if pushed and eod.get("id") in {e.get("entry") for e in pushed[0].get("entries") or []}:
        bad.append("today's file repeats an entry from today's top 8")
    k_hist = load(KNOWLEDGE_HISTORY, {"days": []}).get("days") or []
    tk = [d for d in k_hist if str(d.get("date"))[:10] == today.isoformat()]
    if len(tk) != 1:
        bad.append(f"knowledge_history.json holds {len(tk)} records for today, "
                   f"expected 1")
    elif tk[0].get("entry") != eod.get("id"):
        bad.append("knowledge_history today disagrees with editorial_today file")
    k_seen = set()
    for d in k_hist:
        eid = d.get("entry")
        if eid in k_seen and len(k_hist) <= len(enc):
            bad.append(f"knowledge_history repeats entry {eid!r} before the "
                       f"encyclopedia has cycled ({len(k_hist)} days of {len(enc)} entries)")
        k_seen.add(eid)

    # ---- today's practice (know-how) --------------------------------------
    prac = ed.get("practice") or {}
    pbank = {p["id"]: p for p in
             (load(PRACTICES, {"practices": []}).get("practices") or [])}
    bp = pbank.get(prac.get("id"))
    if not bp:
        bad.append(f"today's practice {prac.get('id')!r} is not in the practices bank")
    else:
        for k in ("title", "body", "try", "entry"):
            if str(prac.get(k) or "") != str(bp.get(k) or ""):
                bad.append(f"today's practice {k} disagrees with the bank")
        if bp.get("entry") not in enc:
            bad.append(f"today's practice links to unknown entry {bp.get('entry')!r}")
    p_hist = load(PRACTICE_HISTORY, {"days": []}).get("days") or []
    tp = [d for d in p_hist if str(d.get("date"))[:10] == today.isoformat()]
    if len(tp) != 1:
        bad.append(f"practice_history.json holds {len(tp)} records for today, "
                   f"expected 1")
    elif tp[0].get("practice") != prac.get("id"):
        bad.append("practice_history today disagrees with editorial_today practice")
    p_seen = set()
    for d in p_hist:
        pid = d.get("practice")
        if pid in p_seen and len(p_hist) <= len(pbank):
            bad.append(f"practice_history repeats practice {pid!r} before the "
                       f"bank has cycled ({len(p_hist)} days of {len(pbank)})")
        p_seen.add(pid)

    # ---- no recent repetition of the top 8 ---------------------------------
    if pushed:
        past_days = [d for d in history_days(TOP8_HISTORY)
                     if str(d.get("date"))[:10] != today.isoformat()]
        recent = used_entries(past_days, 21, today)
        today_ids = [e.get("entry") for e in pushed[0].get("entries") or []]
        overlap = [x for x in today_ids if x in recent]
        if overlap:
            bad.append(f"today's top 8 repeats {len(overlap)} read recently "
                       f"(within 21 days): {overlap}")

    # The page's own selector must name this list. This is the one check that
    # connects the generated data to what a reader will actually see.
    try:
        import build_cards as bc
        shown = bc.show_list(feat, today.isoformat())
        if pushed and shown.get("slug") != pushed[0].get("slug"):
            bad.append(f"show_list returns {shown.get('slug')!r}, not today's "
                       f"{pushed[0].get('slug')!r}")
    except Exception as exc:  # noqa: BLE001 - the message is the diagnosis
        bad.append(f"show_list cannot name today's list: {exc}")

    for b in bad:
        print(f"FAIL {b}")
    if bad:
        print(f"\neditor: RED ({len(bad)} problem(s))")
        return 1
    print(f"editor: green · {today} · figure {fig.get('name')} "
          f"({bank.get('kind') if bank else '?'}) · "
          f"{len(pushed[0].get('entries') or [])} ranked entries · "
          f"{len(ways)} ways · wire {len(wire)} fresh · "
          f"file {eod.get('id')} · practice {prac.get('id')}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    today = utc_today()
    if a.check:
        return check(today)
    return build(today, refresh=a.refresh, dry=a.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
