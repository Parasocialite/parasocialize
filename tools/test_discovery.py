# -*- coding: utf-8 -*-
"""test_discovery.py - synthetic checks for archive, hubs, metadata and lastmod.

No network, no repository writes. Uses temporary directories for the stateful
files so the tests prove the persistent behaviour without touching tracked data.
"""
import datetime
import json
import pathlib
import re
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import discovery as d  # noqa: E402


def fail(msg):
    sys.exit("FAIL: " + msg)


def test_brief_history():
    okdoc = {
        "date": "2026-12-20", "status": "ok", "generated_at": "2026-12-20T08:00:00+00:00",
        "model": "m/n", "attempts": 1,
        "sources": [{"id": 1, "title": "Source A", "url": "https://example.org/a",
                     "publisher": "A", "at": "2026-12-19", "chars": 500,
                     "excerpt": "x" * 500}],
        "entries": ["e1"],
        "brief": {"title": "A brief", "paragraphs": [
            {"text": "Sentence.", "quote": "Quote here.", "source": 1, "entries": ["e1"]}]},
    }
    baddoc = {"date": "2026-12-19", "status": "skipped",
              "reason": "no model key", "generated_at": "2026-12-19T08:00:00+00:00"}
    with tempfile.TemporaryDirectory() as tmp:
        p = pathlib.Path(tmp) / "brief_history.json"
        r1 = d.add_brief_history(okdoc, p)
        r2 = d.add_brief_history(baddoc, p)
        if not r1 or not r2:
            fail("brief history refused a valid/clear doc")
        if "excerpt" in r1.get("sources", [{}])[0]:
            fail("history duplicated source excerpts")
        # Refresh replaces same date, does not duplicate.
        d.add_brief_history(dict(okdoc, generated_at="2026-12-20T09:00:00+00:00"), p)
        days = d.load_brief_days(p)
        if len(days) != 2:
            fail(f"history expected 2 unique days, got {len(days)}")
        if [x["date"] for x in d.ok_brief_days(days)] != ["2026-12-20"]:
            fail("ok_brief_days filter/order wrong")
        if days[-1].get("source_excerpt") or days[-1]["paragraphs"][0]["quote"] != "Quote here.":
            fail("compacted paragraph missing")


def test_hubs_and_coverage():
    entries = [
        {"id": "ai-companion", "title": "The companion", "year": 2017,
         "summary": "A chatbot companion app.", "significance": "mentions grief",
         "sections": ["companion"]},
        {"id": "other", "title": "Other", "year": 1900,
         "summary": "Unrelated.",
         "significance": "Every companion app is an analogy. replika.",
         "sections": ["grief"]},
    ]
    cards = [{"slug": "story-ai", "headline": "An AI companion arrives",
              "one_line": "It answers.", "take": "A take about chatbots.",
              "section": "companion", "filed": "2026-12-20", "res": 80,
              "sources": [{"title": "Report", "publisher": "Pub"}]}]
    briefs = [{"date": "2026-12-20", "status": "ok", "title": "A brief",
               "paragraphs": [{"text": "About the entry.", "quote": "q",
                               "source": 1, "entries": ["ai-companion"]}],
               "sources": [], "entries": ["ai-companion"]}]
    hub = {"slug": "ai", "title": "AI", "blurb": "blurb",
           "entry_keywords": ["companion app"], "story_keywords": ["chatbot"],
           "brief_keywords": ["chatbot"]}
    mem = d.match_hubs([hub], entries, cards, briefs)["ai"]
    eids = [e["id"] for e in mem["entries"]]
    if eids != ["ai-companion"]:
        fail(f"hub keyword matched significance/anology entry: {eids}")
    if [c["slug"] for c in mem["cards"]] != ["story-ai"]:
        fail("hub story keyword match failed")
    if len(mem["briefs"]) != 1:
        fail("hub brief match by entry failed")
    cov = d.entry_coverage(entries, cards, briefs, {"ai": mem},
                           {"story-ai": ["ai-companion"]})
    c = cov["ai-companion"]
    if not c["briefs"] or c["briefs"][0]["anchor"] != "brief-p1":
        fail("entry brief backlink anchor missing")
    if not c["stories"] or c["stories"][0]["slug"] != "story-ai":
        fail("entry story backlink missing")
    if not c["hubs"] or c["hubs"][0]["slug"] != "ai":
        fail("entry hub backlink missing")


def test_lastmod_tracking():
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        (root / "radar").mkdir()
        page = root / "radar" / "one.html"
        page.write_text("<p>Filed \u00b7 today</p>", encoding="utf-8")
        lm = root / "page_lastmod.json"
        day1 = datetime.datetime(2026, 12, 20, 9, tzinfo=datetime.timezone.utc)
        pages = d.update_page_lastmod(root, now=day1, seed={"radar/one.html": "2026-12-01"},
                                      path=lm)
        if pages["radar/one.html"]["lastmod"] != "2026-12-01":
            fail(f"seed lastmod not used on first record: {pages}")
        # Relative age label changes: content-hash must ignore it.
        page.write_text("<p>Filed \u00b7 1d ago</p>", encoding="utf-8")
        day2 = datetime.datetime(2026, 12, 21, 9, tzinfo=datetime.timezone.utc)
        pages = d.update_page_lastmod(root, now=day2, path=lm)
        if pages["radar/one.html"]["lastmod"] != "2026-12-01":
            fail("relative age label moved lastmod")
        # Real content change: lastmod moves to today.
        page.write_text("<p>Real new content.</p>", encoding="utf-8")
        day3 = datetime.datetime(2026, 12, 22, 9, tzinfo=datetime.timezone.utc)
        pages = d.update_page_lastmod(root, now=day3, path=lm)
        if pages["radar/one.html"]["lastmod"] != "2026-12-22":
            fail(f"changed page kept old lastmod: {pages}")
        if d.sitemap_lastmod("https://www.parasocialize.com/radar/one.html", pages, "x") != "2026-12-22":
            fail("sitemap_lastmod mapping failed")


def test_enhance_site():
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        (root / "radar").mkdir()
        (root / "radar" / "story.html").write_text(
            '<!doctype html><html><head><title>Story</title>'
            '<meta name="description" content="Desc"><link rel="canonical" href="https://www.parasocialize.com/radar/story.html">'
            '</head><body><p>x</p></body></html>', encoding="utf-8")
        (root / "index.html").write_text(
            '<!doctype html><html><head><title>Home</title>'
            '<meta name="description" content="Home desc"><link rel="canonical" href="https://www.parasocialize.com/">'
            '</head><body>x</body></html>', encoding="utf-8")
        data = {"cards": [{"slug": "story", "headline": "Story", "one_line": "Desc",
                           "take": "Take", "filed": "2026-12-20",
                           "section": "companion", "sources": [{"url": "https://ex.org/a"}]}]}
        enc = {"entries": []}
        manifest = {"items": []}
        days = [{"date": "2026-12-20", "status": "ok", "title": "Brief",
                 "paragraphs": [], "sources": [], "entries": []}]
        changed = d.enhance_site(data, enc, manifest, days, {},
                                 analytics_tag="site-tag-123", today="2026-12-20",
                                 root=root)
        if changed < 2:
            fail(f"enhance did not touch pages: {changed}")
        s = (root / "radar" / "story.html").read_text(encoding="utf-8")
        if 'property="og:url"' not in s or 'name="twitter:card"' not in s:
            fail("social meta not added")
        if 'brief/feed.xml' not in s:
            fail("brief feed alternate link missing")
        if 'cloudflareinsights.com/beacon.min.js' not in s or 'site-tag-123' not in s:
            fail("analytics beacon not injected")
        lds = [json.loads(x) for x in re.findall(
            r'<script type="application/ld\+json">(.*?)</script>', s, re.S)]
        if not lds or lds[0].get("@type") != "NewsArticle":
            fail(f"story JSON-LD wrong: {lds}")
        home = (root / "index.html").read_text(encoding="utf-8")
        hld = json.loads(re.search(
            r'<script type="application/ld\+json">(.*?)</script>', home, re.S).group(1))
        if [x.get("@type") for x in hld.get("@graph", [])] != ["WebSite", "Organization"]:
            fail("home JSON-LD graph wrong")
        # Idempotent: second run writes nothing.
        again = d.enhance_site(data, enc, manifest, days, {},
                               analytics_tag="site-tag-123", today="2026-12-20",
                               root=root)
        if again != 0:
            fail(f"enhance_site not idempotent: changed={again}")
        # Turning analytics off removes the beacon.
        d.enhance_site(data, enc, manifest, days, {}, analytics_tag="",
                       today="2026-12-20", root=root)
        if 'cloudflareinsights.com' in (root / "radar" / "story.html").read_text(encoding="utf-8"):
            fail("analytics beacon remained after tag removed")


def main():
    test_brief_history()
    test_hubs_and_coverage()
    test_lastmod_tracking()
    test_enhance_site()
    print("  ok   brief history: compact per-day records, refresh replaces, failed excluded from ok")
    print("  ok   topic hubs/coverage: keyword/section matching, brief/story/hub backlinks")
    print("  ok   lastmod: seeded dates, relative-age label ignored, real edit moves date")
    print("  ok   enhance_site: OG/Twitter, brief feed link, JSON-LD, optional beacon, idempotent")
    print("\ndiscovery tests hold")


if __name__ == "__main__":
    main()
