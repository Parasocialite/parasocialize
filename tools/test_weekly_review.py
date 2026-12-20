# -*- coding: utf-8 -*-
"""test_weekly_review.py - synthetic tests for privacy-first weekly feedback.

No network and no repository writes: temporary data directory and monkeypatched
module paths. Proves metrics, recommendation rules, analytics-export parsing,
classification of top paths, and honest skipped analytics without credentials.
"""
import datetime
import json
import os
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import weekly_review as wr  # noqa: E402


def fail(msg):
    sys.exit("FAIL: " + msg)


def jw(p, obj):
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def make_data(tmp):
    tmp = pathlib.Path(tmp)
    entries = [
        {"id": "e1", "title": "Entry One", "verified": True,
         "sources": [{"url": "https://doi.org/10.1/x", "status": "retrievable"}]},
        {"id": "e2", "title": "Entry Two", "verified": False,
         "sources": [{"url": "", "status": "needs-source"}]},
    ]
    cards = [
        {"slug": "s1", "headline": "Story One", "section": "companion",
         "filed": "2026-12-20", "one_line": "One.", "take": "Take."},
        {"slug": "s0", "headline": "Old story", "section": "companion",
         "filed": "2026-11-01", "one_line": "Old.", "take": "Old."},
    ]
    jw(tmp / "encyclopedia.json", {"entries": entries})
    jw(tmp / "shop.json", {"cards": cards})
    jw(tmp / "brief_history.json", {"days": [
        {"date": "2026-12-20", "status": "ok", "title": "Today brief", "paragraphs": []},
        {"date": "2026-12-19", "status": "failed", "reason": "timeout", "title": ""},
        {"date": "2026-12-10", "status": "ok", "title": "Older", "paragraphs": []},
    ]})
    jw(tmp / "queue.json", [{"id": "raw-1", "state": "awaiting_lens",
                             "created": "2026-12-18T00:00:00+00:00"}])
    jw(tmp / "research_queue.json", {"status": "draft", "topic": "Topic X",
                                     "entries": [{"id": "new-entry"}]})
    jw(tmp / "locator_queue.json", {"accepted": [{"accepted_at": "2026-12-20T00:00:00+00:00"}],
                                    "proposals": [{"fingerprint": "p"}], "missing": 2})
    jw(tmp / "sweep.json", {"last_run": "2026-12-20T12:00:00+00:00", "fresh": 5,
                            "drafted": 1, "filed_raw": 0, "rejected": 4,
                            "news_store_items": 20})
    jw(tmp / "commons.json", {"total_threads": 5, "fetched": "2026-12-20T00:00:00Z"})
    jw(tmp / "topic_hubs.json", {"hubs": [{"slug": "ai-companions", "title": "AI"}]})
    return tmp


def test_metrics_and_recs():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = make_data(tmp)
        old = (wr.DATA, wr.OUT, wr.EXPORT)
        try:
            wr.DATA = tmp
            wr.OUT = tmp / "weekly_review.json"
            wr.EXPORT = tmp / "analytics_weekly.json"
            today = datetime.date(2026, 12, 20)
            m = wr.collect_metrics(today, {"status": "skipped", "reason": "none"})
            if m["brief"]["ok_days"] != 1 or m["brief"]["failed_or_skipped_days"] != 1:
                fail(f"brief window wrong: {m['brief']}")
            if m["stories"]["filed_in_window"] != 1:
                fail(f"stories window wrong: {m['stories']}")
            if m["entries"]["unverified"] != 1 or m["sources"]["without_url"] != 1:
                fail(f"entry/source counts wrong: {m['entries']} {m['sources']}")
            if m["queue"]["raw_awaiting_lens"] != 1 or m["research"]["pending_drafts"] != 1:
                fail("queue/research counts wrong")
            recs = wr.make_recommendations(m, [
                {"id": "e1", "title": "Entry One", "verified": True, "sources": [{"url": "x"}]},
                {"id": "e2", "title": "Entry Two", "verified": False,
                 "sources": [{"url": "", "status": "needs-source"}]},
                {"id": "e3", "title": "Entry Three", "verified": True, "sources": []},
            ], [{"slug": "s1", "headline": "Story One", "section": "companion", "filed": "2026-12-20"}])
            targets = " | ".join(r["target"] for r in recs)
            if "daily brief" not in targets or "without a locator" not in targets:
                fail(f"planned production feedback missing: {targets}")
            if "research draft" not in targets:
                fail("research feedback missing")
            # Analytics export is preferred and classified when present.
            jw(wr.EXPORT, {"pageviews": 120, "visits": 80,
                           "top_pages": [{"path": "/encyclopedia/e2.html", "pageviews": 50},
                                         {"path": "/radar/s1.html", "pageviews": 30}]})
            exp = wr.analytics_from_export()
            if not exp or exp["status"] != "ok" or exp["pageviews"] != 120:
                fail("analytics export parse wrong")
            m2 = wr.collect_metrics(today, exp)
            recs2 = wr.make_recommendations(m2, None, None)
            tg = " | ".join(r["target"] for r in recs2)
            if "source check Entry Two" not in tg:
                fail(f"analytics-driven entry check missing: {tg}")
            # Remove the export and clear env: missing tag must honestly skip.
            (tmp / "analytics_weekly.json").unlink()
            for k in ("PARASOCIALIZE_ANALYTICS_TAG", "PARASOCIALIZE_ANALYTICS_TOKEN",
                      "CLOUDFLARE_ANALYTICS_TOKEN", "PARASOCIALIZE_ANALYTICS_ACCOUNT"):
                os.environ.pop(k, None)
            if wr.get_analytics(today)["status"] != "skipped":
                fail("analytics did not honestly skip without configuration")
            if wr.get_analytics(today, enabled=False)["status"] != "skipped":
                fail("--no-analytics did not skip")
        finally:
            wr.DATA, wr.OUT, wr.EXPORT = old


def test_classify_paths():
    info = wr.classify_path("/encyclopedia/e1.html", {"e1": {"title": "One"}}, {}, {}, set())
    if info["kind"] != "entry" or info["title"] != "One":
        fail(f"entry path classify wrong: {info}")
    info = wr.classify_path("/radar/s1.html", {}, {"s1": {"headline": "Story"}}, {}, set())
    if info["kind"] != "story" or info["id"] != "s1":
        fail("story path classify wrong")
    info = wr.classify_path("/brief/2026-12-20/", {}, {}, {"2026-12-20": "Brief"}, set())
    if info["kind"] != "brief":
        fail("brief path classify wrong")
    info = wr.classify_path("/topics/ai-companions/", {}, {}, {}, {"ai-companions"})
    if info["kind"] != "topic":
        fail("topic path classify wrong")


def main():
    test_metrics_and_recs()
    test_classify_paths()
    print("  ok   metrics: trailing-week briefs/stories/backlog/source counts")
    print("  ok   feedback: brief/no-url/research actions; analytics export top-entry action")
    print("  ok   analytics: honest skip without config; --no-analytics respected")
    print("\nweekly review tests hold")


if __name__ == "__main__":
    main()
