# -*- coding: utf-8 -*-
"""test_automation.py - synthetic tests for the desk queue and sign-off bridge.

No network and no writes outside a temp directory. Guards the 2026-12-20
failures: decided rows jamming the live queue, new drafts sliced off at the
cap, seen written before a draft is actually queued, and a sign-off path that
did not add a card/placement.
"""
import contextlib
import datetime
import io
import json
import pathlib
import shutil
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import counter  # noqa: E402
import sign_draft  # noqa: E402


def fail(msg):
    sys.exit("FAIL: " + msg)


def jwrite(p, obj):
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def jread(p):
    return json.loads(p.read_text(encoding="utf-8"))


WORDS = ("amber", "birch", "cedar", "dune", "ember", "flint", "grove",
         "heron", "ivory", "juniper", "kelp", "larch")


def candidate(i, title=None):
    return {
        "id": f"x{i:02x}feedbeef0000",
        "title": title or f"{WORDS[i % len(WORDS)]} parasocial story number {i}",
        "snippet": f"Snippet for story {i} about fans and a parasocial bond.",
        "url": f"https://example.org/story-{i}", "at": datetime.date.today().isoformat(),
        "feed": "stub", "feed_name": "Example News", "tier": 1,
        "domain": "example.org", "unresolved": False,
    }


def run_counter(tmp, queue, fresh, *, cap=60, key="", classify_fn=None):
    tmp = pathlib.Path(tmp)
    files = {name: tmp / name for name in
             ("queue.json", "reviewed.json", "seen.json", "binned.json",
              "sweep.json", "shop.json", "feeds.json", "news_candidates.json")}
    jwrite(files["queue.json"], queue)
    jwrite(files["reviewed.json"], {"_note": "test", "items": []})
    jwrite(files["seen.json"], {"ids": {}})
    jwrite(files["binned.json"], {"titles": {}})
    jwrite(files["shop.json"], {"cards": [], "shelf": [{"id": "athp"}]})
    jwrite(files["feeds.json"], {})
    old = (counter.DESK, counter.REVIEWED, counter.SEEN, counter.BINNED,
           counter.SWEEP, counter.SHOP, counter.FEEDS, counter.QUEUE_CAP,
           counter.KEY, counter.PROVIDER, counter.DRYRUN, counter.MODEL,
           counter.sweep_bing, counter.sweeper, counter.fetch_article,
           counter.classify, counter.NEWS_STORE)
    try:
        counter.DESK = files["queue.json"]
        counter.REVIEWED = files["reviewed.json"]
        counter.SEEN = files["seen.json"]
        counter.BINNED = files["binned.json"]
        counter.SWEEP = files["sweep.json"]
        counter.SHOP = files["shop.json"]
        counter.FEEDS = files["feeds.json"]
        counter.NEWS_STORE = files["news_candidates.json"]
        counter.QUEUE_CAP = cap
        counter.KEY = key
        counter.PROVIDER = "anthropic" if key else "none"
        counter.DRYRUN = False
        counter.MODEL = "test-model"
        counter.sweep_bing = lambda cfg, budget=160: (fresh, [{"feed": "bing:test", "ok": True, "items": len(fresh), "ms": 1}])
        counter.sweeper = lambda cfg: ([], [])
        counter.fetch_article = lambda url, timeout=12, limit=6000: "Fetched article body about a fan."
        counter.classify = classify_fn or (lambda it, shelf, article="": None)
        with contextlib.redirect_stdout(io.StringIO()):
            counter.main()
        return {n: jread(p) for n, p in files.items()}
    finally:
        (counter.DESK, counter.REVIEWED, counter.SEEN, counter.BINNED,
         counter.SWEEP, counter.SHOP, counter.FEEDS, counter.QUEUE_CAP,
         counter.KEY, counter.PROVIDER, counter.DRYRUN, counter.MODEL,
         counter.sweep_bing, counter.sweeper, counter.fetch_article,
         counter.classify, counter.NEWS_STORE) = old


def test_queue():
    with tempfile.TemporaryDirectory() as tmp:
        decided = [{"id": f"old-decided-{i}", "state": "awaiting", "decision": "retire",
                    "headline": "Old", "url": "https://example.org/old"} for i in range(5)]
        live = [{"id": "old-live-1", "state": "awaiting_lens", "headline": "Old live",
                 "url": "https://example.org/live", "why": "raw"}]
        fresh = [candidate(1), candidate(2), candidate(3)]
        out = run_counter(tmp, decided + live, fresh)
        q = out["queue.json"]
        rev = out["reviewed.json"]
        ids = [d["id"] for d in q]
        if len(q) != 4:
            fail(f"queue expected 1 live + 3 fresh = 4, got {len(q)}")
        if any(d.get("decision") for d in q):
            fail("decided row remained in live queue")
        if not all(f"raw-{c['id'][:8]}" in ids for c in fresh):
            fail("fresh raw draft missing from queue")
        if len(rev["items"]) != 5:
            fail(f"decided rows archived: expected 5, got {len(rev['items'])}")
        if not all(c["id"] in out["seen.json"]["ids"] for c in fresh):
            fail("queued fresh candidates not recorded as seen")
        if out["sweep.json"].get("queued") != 3:
            fail(f"sweep.queued expected 3, got {out['sweep.json'].get('queued')}")
        st = (out.get("news_candidates.json") or {}).get("items") or {}
        if len(st) != 3:
            fail(f"shared news store expected 3 queued rows, got {len(st)}")
        if not all(it.get("desk_state") == "queued" for it in st.values()):
            fail("queued candidates not marked queued in shared news store")

    with tempfile.TemporaryDirectory() as tmp:
        # Cap: 4 old live + 3 fresh with cap=4 -> preserve the 3 fresh, evict
        # older live rows to reviewed, never slice the fresh tail.
        live = [{"id": f"old-{i}", "state": "awaiting_lens", "headline": "Old",
                 "url": f"https://example.org/old-{i}"} for i in range(4)]
        fresh = [candidate(11), candidate(12), candidate(13)]
        out = run_counter(tmp, live, fresh, cap=4)
        q = out["queue.json"]
        ids = [d["id"] for d in q]
        if len(q) != 4:
            fail(f"cap queue expected 4, got {len(q)}")
        if not all(f"raw-{c['id'][:8]}" in ids for c in fresh):
            fail("cap evicted fresh drafts instead of old live rows")
        ev = [d for d in out["reviewed.json"]["items"] if d.get("decision") == "evicted_queue_limit"]
        if len(ev) != 3:
            fail(f"evicted rows expected 3 archived, got {len(ev)}")
        if out["sweep.json"].get("evicted") != 3:
            fail("sweep.evicted wrong")

    with tempfile.TemporaryDirectory() as tmp:
        # Model path: drafted draft carries source metadata + article excerpt.
        def fake_classify(it, shelf, article=""):
            return {"ok": True, "out": {"is_one_sided": True, "section": "idol",
                    "law": 5, "shelf": "athp", "confidence": 0.8,
                    "headline": "A drafted headline", "one_line": "One line.",
                    "take": "A take."}}
        cand = candidate(21)
        out = run_counter(tmp, [], [cand], key="test-key",
                          classify_fn=fake_classify)
        q = out["queue.json"]
        if len(q) != 1 or q[0].get("state") != "awaiting":
            fail("model draft did not reach live queue")
        if not q[0].get("fetched") or not q[0].get("source_excerpt"):
            fail("model draft lost fetched article metadata")
        if out["sweep.json"].get("articles_fetched") != 1:
            fail("articles_fetched not recorded")
        if cand["id"] not in out["seen.json"]["ids"]:
            fail("model draft not recorded as seen")


def test_sign():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        paths = {n: tmp / n for n in ("queue.json", "reviewed.json", "shop.json",
                                      "placements.json", "taxonomy.json")}
        qitem = {"id": "raw-abc12345", "state": "awaiting_lens",
                 "headline": "A raw headline about fans",
                 "one_line": "A line.", "take": "", "section": None, "law": None,
                 "shelf": None, "url": "https://example.org/story",
                 "publisher": "Example News", "source_title": "A raw headline about fans",
                 "domain": "example.org", "feed": "Example News"}
        jwrite(paths["queue.json"], [qitem])
        jwrite(paths["reviewed.json"], {"items": []})
        jwrite(paths["shop.json"], {"cards": [], "shelf": [{"id": "athp"}],
                                    "_retired_sources": []})
        jwrite(paths["placements.json"], {"placements": {}})
        shutil.copyfile(ROOT / "data" / "taxonomy.json", paths["taxonomy.json"])
        old = (sign_draft.QUEUE, sign_draft.REVIEWED, sign_draft.SHOP,
               sign_draft.STORY_PLACES, sign_draft.TAXONOMY)
        try:
            (sign_draft.QUEUE, sign_draft.REVIEWED, sign_draft.SHOP,
             sign_draft.STORY_PLACES, sign_draft.TAXONOMY) = (
                paths["queue.json"], paths["reviewed.json"], paths["shop.json"],
                paths["placements.json"], paths["taxonomy.json"])
            args = ["raw-abc12345", "--take", "A considered take.", "--section", "idol",
                    "--law", "5", "--cat", "persona", "--sub", "idol",
                    "--why", "A test placement."]
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = sign_draft.main(args)
            if rc != 0 or jread(paths["shop.json"])["cards"]:
                fail("sign_draft preview wrote or failed")
            with contextlib.redirect_stdout(io.StringIO()):
                rc = sign_draft.main(args + ["--apply", "--slug", "test-signed-card",
                                             "--filed", "2026-12-20"])
            if rc != 0:
                fail("sign_draft apply failed")
            shop = jread(paths["shop.json"])
            if len(shop["cards"]) != 1 or not shop["cards"][0].get("signed"):
                fail("signed card not added")
            if not jread(paths["queue.json"]):
                pass
            else:
                fail("signed draft still in live queue")
            rev = jread(paths["reviewed.json"])["items"]
            if len(rev) != 1 or rev[0].get("decision") != "signed":
                fail("signed draft not moved to reviewed archive")
            if "test-signed-card" not in jread(paths["placements.json"])["placements"]:
                fail("placement not added")
            # Aggregator URL must be refused.
            jwrite(paths["queue.json"], [dict(qitem, id="raw-bad", url="https://www.msn.com/x")])
            with contextlib.redirect_stdout(io.StringIO()):
                rc = sign_draft.main(["raw-bad", "--one-line", "L", "--take", "T",
                                      "--section", "idol", "--law", "5", "--cat", "persona",
                                      "--sub", "idol", "--why", "W"])
            if rc == 0:
                fail("sign_draft accepted an aggregator URL")
        finally:
            (sign_draft.QUEUE, sign_draft.REVIEWED, sign_draft.SHOP,
             sign_draft.STORY_PLACES, sign_draft.TAXONOMY) = old


def test_dates():
    rfc = "Sat, 19 Dec 2026 08:00:00 GMT"
    iso = "2026-12-19T08:00:00Z"
    if counter.feed_date(rfc) != "2026-12-19":
        fail(f"RFC 822 feed date parsed wrong: {counter.feed_date(rfc)!r}")
    if counter.feed_date(iso) != "2026-12-19":
        fail(f"ISO feed date parsed wrong: {counter.feed_date(iso)!r}")
    # Relative to an injected anchor so this test cannot expire when the wall
    # calendar passes 2026-12-19 (it did: the daily workflow failed from
    # 2026-12-28 through 2026-12-31 with "recent rejected a six-day-old date").
    anchor = datetime.date(2026, 12, 23)
    if counter.recent("2026-12-19", 6, today=anchor) is not True:
        fail("recent rejected a six-day-old date")
    if counter.recent("2026-12-16", 6, today=anchor) is not False:
        fail("recent accepted a seven-day-old date")
    if counter.recent("2024-01-01", 6, today=anchor) is not False:
        fail("recent accepted a years-old date")
    if counter.recent(datetime.date.today().isoformat(), 6) is not True:
        fail("recent rejected today's date")


def main():
    if not callable(getattr(counter, "call_model", None)):
        fail("counter.call_model missing (classifier cannot call the model)")
    test_queue()
    test_sign()
    test_dates()
    print("  ok   queue: decided archived, fresh drafts kept, cap safe, seen only on queue")
    print("  ok   sign_draft: preview refuses nothing silently, apply writes card/placement/review")
    print("  ok   feed dates: RFC 822 and ISO parse to YYYY-MM-DD; old dates fail recent")
    print("\nautomation pipeline tests hold")


if __name__ == "__main__":
    main()
