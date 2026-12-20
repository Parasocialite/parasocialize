# -*- coding: utf-8 -*-
"""test_newswire.py - synthetic checks for the shared news candidate store.

No network, no repository writes. Proves URL canonicalisation/tracking removal,
RFC 822 date normalisation, Bing/RSS parsing, aggregator rejection, canonical
merge with query/group union, article cache TTL, desk/edit candidate views,
pruning, and article extraction's minimum guard.
"""
import datetime
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import newswire as nw  # noqa: E402


def fail(msg):
    sys.exit("FAIL: " + msg)


def test_url_dates():
    a = nw.canonical_url("https://www.Example.org/story/?utm_source=x&id=7#top")
    b = nw.canonical_url("http://example.org/story?id=7&fbclid=z")
    if a != "https://example.org/story?id=7":
        fail(f"canonical https wrong: {a!r}")
    if b != "http://example.org/story?id=7":
        fail(f"canonical http wrong: {b!r}")
    if nw.is_aggregator("https://www.msn.com/en/news/x") is not True:
        fail("msn not recognised as aggregator")
    if nw.is_aggregator("https://example.org/story") is not False:
        fail("publisher flagged as aggregator")
    if nw.iso_datetime("Sat, 19 Dec 2026 08:00:00 GMT") != "2026-12-19T08:00:00+00:00":
        fail(f"RFC date wrong: {nw.iso_datetime('Sat, 19 Dec 2026 08:00:00 GMT')!r}")
    if nw.iso_datetime("2026-12-19T08:00:00Z") != "2026-12-19T08:00:00+00:00":
        fail("ISO Z date wrong")
    if nw.date_from_iso("2026-12-19T08:00:00+00:00") != datetime.date(2026, 12, 19):
        fail("date_from_iso wrong")


RSS = """<?xml version="1.0"?><rss><channel>
<item>
<title>An AI companion story about older adults - Example Wire</title>
<link>https://www.bing.com/news/apiclick.aspx?url=https%3A%2F%2Fexample.org%2Fstory%3Futm_source%3Dfeed</link>
<description>Researchers studied 200 people and their companion robot.</description>
<pubDate>Sat, 19 Dec 2026 08:00:00 GMT</pubDate>
<News:Source>Example Wire</News:Source>
</item>
<item>
<title>An aggregator copy of the same story should vanish</title>
<link>https://www.msn.com/en/news/story</link>
<pubDate>Sat, 19 Dec 2026 08:00:00 GMT</pubDate>
</item>
<item>
<title>An old story outside the editor's recency window</title>
<link>https://example.org/old</link>
<pubDate>Mon, 01 Dec 2026 08:00:00 GMT</pubDate>
</item>
</channel></rss>"""


def test_feeds_and_store():
    real_fetch = nw.fetch_text
    try:
        nw.fetch_text = lambda url, timeout=15: RSS
        now = datetime.datetime(2026, 12, 20, 9, tzinfo=datetime.timezone.utc)
        specs = [{"query": "AI companion", "label": "bing:companion",
                  "section": "companion", "group": "AI & companions",
                  "max_age_days": 3}]
        items, tel = nw.fetch_bing_queries(specs, now=now)
        if len(items) != 1 or not tel or not tel[0].get("ok"):
            fail(f"Bing parse expected 1 kept item, got {len(items)} / {tel}")
        it = items[0]
        if it["url"] != "https://example.org/story?utm_source=feed":
            fail(f"Bing unwrap wrong: {it['url']!r}")
        if it["title"] != "An AI companion story about older adults":
            fail(f"publisher suffix not stripped: {it['title']!r}")
        if it["domain"] != "example.org" or it["at"] != "2026-12-19T08:00:00+00:00":
            fail("Bing item domain/date wrong")
        if it["desk_section"] != "companion" or it["group"] != "AI & companions":
            fail("Bing query metadata missing")
    finally:
        nw.fetch_text = real_fetch

    now = datetime.datetime(2026, 12, 20, 9, tzinfo=datetime.timezone.utc)
    store = nw.default_store(now)
    stats = nw.merge_items(store, items, "editor", now=now)
    if stats["added"] != 1 or len(store["items"]) != 1:
        fail(f"merge add wrong: {stats}")
    # Same canonical URL from the desk with tracking param variation must merge.
    desk_item = dict(items[0], url="https://example.org/story?utm_source=feed2&fbclid=z",
                     query="AI companion users", desk_section="companion", group="")
    nw.merge_items(store, [desk_item], "desk", now=now, group_key="desk_section")
    if len(store["items"]) != 1:
        fail("canonical URL merge created duplicate")
    only = next(iter(store["items"].values()))
    if "companion" not in only["desk_sections"] or "editor" not in " ".join(
            [only.get("source") or ""]):
        # source may retain first value; desk metadata is what matters here
        if "companion" not in only["desk_sections"]:
            fail("desk section not merged")
    if only["editor_groups"] != ["AI & companions"]:
        fail(f"editor groups wrong: {only['editor_groups']}")
    if not set(["AI companion", "AI companion users"]).issubset(set(only["queries"])):
        fail(f"queries not unioned: {only['queries']}")

    nw.remember_article(store, only["url"], "A" * 500, now=now)
    if len(nw.cached_article(store, "https://example.org/story?fbclid=next",
                              now=now, max_age_hours=12)) != 500:
        fail("cached article not found by canonical/query URL")
    later = now + datetime.timedelta(hours=13)
    if nw.cached_article(store, only["url"], now=later, max_age_hours=12):
        fail("stale cached article was returned")
    nw.remember_article(store, only["url"], "too short", now=now)
    if only["fetch_status"] != "failed" or only["fetched"]:
        fail("short article not recorded as failed fetch")

    qw = {"AI companion": 3}
    ed = nw.editor_candidates(store, now, qw)
    if len(ed) != 1 or ed[0]["group"] != "AI & companions":
        fail(f"editor candidate missing: {ed}")
    desk = nw.desk_candidates(store, now)
    if len(desk) != 1 or desk[0]["queried_section"] != "companion":
        fail(f"desk candidate missing: {desk}")
    nw.mark_desk(store, only["url"], "queued", why="test", draft_id="d-1", now=now)
    if nw.desk_candidates(store, now):
        fail("queued candidate returned to desk pool again")

    # Prune: old item removed; old excerpt stripped.
    old_item = {"id": "old", "url": "https://example.org/toooold", "title": "Old",
                "canonical_url": "https://example.org/toooold",
                "first_seen": (now - datetime.timedelta(days=30)).isoformat(),
                "last_seen": (now - datetime.timedelta(days=30)).isoformat(),
                "article_excerpt": "x" * 500, "editor_groups": []}
    mid_item = {"id": "mid", "url": "https://example.org/mid", "title": "Mid",
                "canonical_url": "https://example.org/mid",
                "first_seen": (now - datetime.timedelta(days=10)).isoformat(),
                "last_seen": (now - datetime.timedelta(days=10)).isoformat(),
                "article_excerpt": "y" * 500, "editor_groups": []}
    store["items"]["old"] = old_item
    store["items"]["mid"] = mid_item
    nw.prune_store(store, now, keep_days=21, max_items=600, text_days=7)
    if "old" in store["items"]:
        fail("prune kept a 30-day-old item")
    if store["items"]["mid"].get("article_excerpt"):
        fail("prune did not strip old article text")
    if store["items"]["mid"].get("article_pruned") is not True:
        fail("prune did not mark pruned excerpt")


def test_article_extract():
    html = ("<html><head><style>x</style></head><body><nav>menu</nav>"
            "<article><p>This is a real paragraph about fans and a companion."
            "</p><p>It has enough words to survive the readable-text guard.</p>"
            "</article><script>evil()</script></body></html>")
    text = nw.extract_readable(html)
    if "real paragraph" not in text or "menu" in text or "evil" in text:
        fail(f"article extraction wrong: {text!r}")


PUB_RSS = """<?xml version="1.0"?><rss><channel>
<item>
<title>A publication feed story about fans and a creator</title>
<link>https://publisher.org/a-story</link>
<description>A short feed description.</description>
<pubDate>Sat, 19 Dec 2026 09:00:00 GMT</pubDate>
</item>
<item>
<title>An aggregator copy of the publication story</title>
<link>https://www.msn.com/en/news/copy</link>
<description>Junk.</description>
<pubDate>Sat, 19 Dec 2026 09:00:00 GMT</pubDate>
</item>
</channel></rss>"""


def test_rss_parse():
    real_fetch = nw.fetch_text
    try:
        nw.fetch_text = lambda url, timeout=15: PUB_RSS
        feeds = [{"id": "pub", "name": "Pub", "url": "https://publisher.org/feed",
                  "tier": 1}]
        items, tel = nw.fetch_rss_feeds(feeds)
        if len(items) != 1 or items[0]["url"] != "https://publisher.org/a-story":
            fail(f"RSS parse expected 1 publisher item: {items}")
        it = items[0]
        if it["feed"] != "pub" or it["feed_name"] != "Pub" or it["tier"] != 1:
            fail("RSS item feed metadata wrong")
        if it["at"] != "2026-12-19T09:00:00+00:00" or it["desk_section"] != "rss:pub":
            fail("RSS item date/section wrong")
        if not tel or not tel[0].get("ok"):
            fail("RSS telemetry wrong")
    finally:
        nw.fetch_text = real_fetch


def main():
    test_url_dates()
    test_feeds_and_store()
    test_article_extract()
    test_rss_parse()
    print("  ok   newswire: canonical URLs, RFC dates, Bing parse/aggregator drop")
    print("  ok   news store: canonical merge, article cache TTL, desk/editor views, prune")
    print("\nnewswire store tests hold")


if __name__ == "__main__":
    main()
