# -*- coding: utf-8 -*-
"""check_automation.py - the desk queue and story shelf obey their contract.

Catches the 2026-12-20 failure mode where the queue looked alive but was a
60-row dead end: decided rows stayed in the live queue, new drafts were sliced
off the end, and `seen.json` recorded candidates that never reached the desk.
It checks structural invariants only; freshness is reported as a warning until
the desk produces stories again, so a known backlog does not silently block the
daily build forever.
"""
import datetime
import json
import pathlib
import sys
from urllib.parse import urlparse

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CAP = 60


def load(name, default):
    try:
        return json.loads((DATA / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def main() -> int:
    queue = load("queue.json", [])
    reviewed = load("queue_reviewed.json", {"items": []})
    shop = load("shop.json", {"cards": []})
    placements = load("story_placements.json", {"placements": {}})
    sweep = load("sweep.json", {})
    bad, warn = [], []

    if not isinstance(queue, list):
        bad.append("data/queue.json is not a list")
        queue = []
    if not isinstance(reviewed, dict) or not isinstance(reviewed.get("items"), list):
        bad.append("data/queue_reviewed.json has no items list")
        reviewed = {"items": []}
    if len(queue) > CAP:
        bad.append(f"live queue has {len(queue)} rows, over the {CAP}-row cap")
    ids = [str(d.get("id")) for d in queue]
    if len(ids) != len(set(ids)):
        bad.append("live queue has duplicate ids")
    for d in queue:
        did = d.get("id")
        if d.get("decision"):
            bad.append(f"decided row {did!r} is still in the live queue ({d.get('decision')!r})")
        if d.get("state") not in ("awaiting", "awaiting_lens"):
            bad.append(f"{did!r} has non-live state {d.get('state')!r} in the live queue")
        if not d.get("headline"):
            bad.append(f"{did!r} has no headline")
        u = str(d.get("url") or "")
        if not u.startswith(("http://", "https://")):
            bad.append(f"{did!r} has no source URL")
        if urlparse(u).netloc.lower() == "news.google.com":
            bad.append(f"{did!r} still points at a news.google.com redirect")
    rq = [d for d in reviewed.get("items", []) if isinstance(d, dict)]
    rid = [str(d.get("id")) for d in rq]
    if len(rid) != len(set(rid)):
        bad.append("reviewed archive has duplicate ids")
    if set(ids) & set(rid):
        bad.append(f"draft id(s) in both live queue and reviewed archive: {sorted(set(ids) & set(rid))[:4]}")
    for d in rq:
        if not d.get("decision"):
            bad.append(f"reviewed row {d.get('id')!r} has no decision")
            break
    if shop.get("queue"):
        bad.append("data/shop.json still carries a duplicate queue list")
    if not isinstance(sweep.get("queued", 0), int) or sweep.get("queued", 0) < 0:
        bad.append("sweep.queued is not a non-negative integer")
    cards = shop.get("cards") or []
    slugs = [c.get("slug") for c in cards]
    if len(slugs) != len(set(slugs)):
        bad.append("shop cards have duplicate slugs")
    for c in cards:
        cid = c.get("slug")
        if not c.get("signed"):
            bad.append(f"card {cid!r} is not signed")
        if not any(str(s.get("url") or "").startswith(("http://", "https://"))
                   for s in (c.get("sources") or [])):
            bad.append(f"card {cid!r} has no source URL")
        if cid not in (placements.get("placements") or {}):
            bad.append(f"card {cid!r} has no story placement")

    latest = None
    for c in cards:
        try:
            day = datetime.date.fromisoformat(str(c.get("filed"))[:10])
        except ValueError:
            continue
        if latest is None or day > latest:
            latest = day
    if latest is not None:
        age = (datetime.datetime.now(datetime.timezone.utc).date() - latest).days
        if age > 14:
            warn.append(f"newest story card was filed {latest.isoformat()} ({age} days ago); sign a new draft or run a sweep")
    if any(d.get("state") == "awaiting_lens" for d in queue):
        warn.append(f"{sum(1 for d in queue if d.get('state') == 'awaiting_lens')} raw draft(s) wait on a lens or model classification")

    # Today's grounded brief: every stored ok brief must pass the same
    # quote/number/entry checks the publisher enforced.
    brief = load("brief_today.json", {})
    if brief:
        try:
            import daily_brief
            enc = load("encyclopedia.json", {"entries": []})["entries"]
            byid = {e["id"]: e for e in enc}
            for e in daily_brief.validate_stored(brief, byid):
                bad.append(f"brief_today.json: {e}")
            bday = str(brief.get("date") or "")[:10]
            today_iso = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
            if bday and bday != today_iso:
                warn.append(f"brief_today.json is dated {bday}, not {today_iso}")
            elif brief.get("status") != "ok":
                warn.append(f"today's grounded brief is {brief.get('status')!r}: "
                            f"{str(brief.get('reason') or '')[:120]}")
        except Exception as ex:
            bad.append(f"brief_today.json could not be validated: {str(ex)[:120]}")

    # Research queue: a pending agent-drafted entry must pass expand.validate;
    # applied entries are ignored here (they are already in the encyclopedia).
    rqdoc = load("research_queue.json", {})
    if rqdoc:
        rent = [e for e in (rqdoc.get("entries") or []) if isinstance(e, dict)]
        try:
            import expand
            enc_doc = load("encyclopedia.json", {"entries": []})
            tax_doc = load("taxonomy.json", {})
            have = {e.get("id") for e in enc_doc.get("entries") or []}
            pending = [e for e in rent if e.get("id") not in have]
            if pending:
                # Drafts wait unsigned (fits_verified=false) for a person to read
                # the shelf test and not; validate structure against a signed probe.
                probe = [dict(e, fits_verified=True) for e in pending]
                probs = expand.validate({"entries": probe}, enc_doc, tax_doc)
                for p in probs:
                    bad.append(f"research_queue.json: {p}")
                if not probs:
                    unsigned = [e.get("id") for e in pending
                                if not e.get("fits_verified")]
                    if unsigned:
                        warn.append(f"research_queue.json has {len(pending)} "
                                    f"pending draft(s) awaiting shelf sign-off: "
                                    f"{', '.join(str(x) for x in unsigned)}")
                    else:
                        warn.append(f"research_queue.json has {len(pending)} "
                                    f"pending research draft(s) ready to apply: "
                                    f"{rqdoc.get('topic', '')}")
        except Exception as ex:
            bad.append(f"research_queue.json could not be validated: {str(ex)[:120]}")

    # Locator queue: agent proposals must point at a still-missing source record
    # and carry a DOI/Open Library URL; pending proposals are surfaced.
    lq = load("locator_queue.json", {})
    if lq:
        try:
            props = lq.get("proposals") or []
            acc = lq.get("accepted") or []
            if not isinstance(props, list) or not isinstance(acc, list):
                bad.append("locator_queue.json proposals/accepted must be lists")
            else:
                enc_doc = load("encyclopedia.json", {"entries": []})
                by_e = {e.get("id"): e for e in enc_doc.get("entries") or []}
                locator_bad = False
                for p in props:
                    fp = p.get("fingerprint")
                    url = str(p.get("url") or "")
                    eid = p.get("entry")
                    if not fp or not eid or not p.get("citation"):
                        bad.append(f"locator proposal malformed: {str(p)[:80]}")
                        locator_bad = True
                        continue
                    if not url.startswith(("https://doi.org/", "https://openlibrary.org/")):
                        bad.append(f"locator proposal {fp} has unexpected url {url!r}")
                        locator_bad = True
                    ent = by_e.get(eid) or {}
                    still = any(
                        (not str(r.get("url") or "").strip())
                        and r.get("citation") == p.get("citation")
                        and r.get("claim") == p.get("claim")
                        for r in ent.get("sources") or [])
                    if not still:
                        bad.append(f"locator proposal {fp} no longer matches a missing source on {eid}")
                        locator_bad = True
                if props and not locator_bad:
                    warn.append(f"locator_queue.json has {len(props)} locator "
                                f"proposal(s) awaiting review ({len(acc)} accepted)")
        except Exception as ex:
            bad.append(f"locator_queue.json could not be validated: {str(ex)[:120]}")

    # Shared news candidate store: structural checks and mirror consistency.
    ns = load("news_candidates.json", {})
    if ns:
        try:
            items = ns.get("items") if isinstance(ns, dict) else None
            if not isinstance(items, dict):
                bad.append("news_candidates.json has no items map")
            else:
                seen_canon = set()
                for key, it in items.items():
                    if not isinstance(it, dict):
                        bad.append(f"news store item {key!r} is not an object")
                        continue
                    for field in ("url", "canonical_url", "title", "source",
                                  "first_seen", "last_seen"):
                        if not it.get(field):
                            bad.append(f"news store item {key!r} missing {field}")
                            break
                    st = it.get("desk_state")
                    if st not in ("", "queued", "rejected", "evicted", None):
                        bad.append(f"news store item {key!r} has unknown desk_state {st!r}")
                    fs = it.get("fetch_status")
                    if fs not in ("", "ok", "failed", None):
                        bad.append(f"news store item {key!r} has unknown fetch_status {fs!r}")
                    can = it.get("canonical_url")
                    if can:
                        if can in seen_canon:
                            bad.append(f"news store duplicate canonical_url {can!r}")
                        seen_canon.add(can)
                if not items:
                    warn.append("news_candidates.json is empty")
        except Exception as ex:
            bad.append(f"news_candidates.json could not be validated: {str(ex)[:120]}")

    for w in warn:
        print(f"  warn {w}")
    if bad:
        for b in bad:
            print(f"  FAIL {b}")
        print(f"\nautomation: RED ({len(bad)} problem(s))")
        return 1
    print(f"  ok   queue: {len(queue)} live undecided, {len(rq)} reviewed; "
          f"{len(cards)} signed cards, all placed")
    print("automation: green")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
