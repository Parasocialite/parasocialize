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
import re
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
    # The shelf must point only at direct, verified places a work exists. A
    # store search URL is not a product link: it can land on a different book
    # or an empty result. Every door must have its own direct URL.
    for work in shop.get("shelf") or []:
        if not isinstance(work, dict):
            bad.append("shelf item is not an object")
            continue
        wid = work.get("id")
        href = str(work.get("href") or "")
        if not href.startswith(("http://", "https://")):
            bad.append(f"shelf work {wid!r} has no direct http(s) href")
        doors = work.get("doors") or []
        urls = work.get("door_urls") if isinstance(work.get("door_urls"), dict) else {}
        if not isinstance(doors, list) or not doors:
            bad.append(f"shelf work {wid!r} has no direct door")
        for d in doors if isinstance(doors, list) else []:
            u = str(urls.get(d) or "")
            if not u.startswith(("http://", "https://")):
                bad.append(f"shelf work {wid!r} door {d!r} has no direct door_urls entry")
            if any(x in u.lower() for x in (
                    "/search?", "search_query", "amazon.com/s?", "bookshop.org/search",
                    "kobo.com/search", "books.apple.com/au/search",
                    "podcasts.apple.com/au/search", "barnesandnoble.com/s/",
                    "bandcamp.com/search")):
                bad.append(f"shelf work {wid!r} door {d!r} points at a search URL, not the work")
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

    # Record agent queue: active drafts must be structurally valid; signed
    # drafts must pass signed expand.validate; awaiting drafts must only pass
    # the signed probe (they are honest unsigned work). Warnings never fail the
    # build; malformed files do.
    agent_state = load("encyclopedia_agent.json", {})
    agent_queue = load("encyclopedia_queue.json", {})
    try:
        import expand
        if agent_state and not isinstance(agent_state, dict):
            bad.append("encyclopedia_agent.json is not an object")
        if agent_queue and not isinstance(agent_queue, dict):
            bad.append("encyclopedia_queue.json is not an object")
        adrafts = agent_queue.get("drafts") if isinstance(agent_queue, dict) else []
        if adrafts is None:
            adrafts = []
        if not isinstance(adrafts, list):
            bad.append("encyclopedia_queue.json drafts must be a list")
            adrafts = []
        aids = [str(d.get("id")) for d in adrafts if isinstance(d, dict)]
        if len(aids) != len(set(aids)):
            bad.append("encyclopedia_queue.json has duplicate draft ids")
        if agent_state:
            aurg = agent_state.get("last_run")
            if aurg:
                try:
                    import datetime as _dt
                    _when = _dt.datetime.fromisoformat(str(aurg).replace("Z", "+00:00"))
                    if _when.tzinfo is None:
                        _when = _when.replace(tzinfo=_dt.timezone.utc)
                    _age = (_dt.datetime.now(_dt.timezone.utc) - _when).days
                    if _age > 3:
                        warn.append(f"encyclopedia_agent.json last run was {_age} days ago")
                except ValueError:
                    bad.append("encyclopedia_agent.json last_run is not ISO time")
        awaiting_ids, signed_ids = [], []
        enc_doc = load("encyclopedia.json", {"entries": []})
        tax_doc = load("taxonomy.json", {})
        have = {e.get("id") for e in enc_doc.get("entries") or []}
        for d in adrafts:
            if not isinstance(d, dict):
                bad.append("encyclopedia_queue.json draft is not an object")
                continue
            did = d.get("id")
            status = d.get("status")
            ent = d.get("entry")
            if not did or not isinstance(ent, dict):
                bad.append(f"encyclopedia_queue.json draft {did!r} has no id/entry")
                continue
            if did in have:
                bad.append(f"encyclopedia_queue.json draft {did!r} is already in encyclopedia.json")
            if status not in ("awaiting_signoff", "signed"):
                bad.append(f"encyclopedia_queue.json draft {did!r} has unknown status {status!r}")
                continue
            if status == "signed":
                if not ent.get("fits_verified"):
                    bad.append(f"encyclopedia_queue.json signed draft {did!r} lacks fits_verified")
                probs = expand.validate({"entries": [ent]}, enc_doc, tax_doc)
                for p in probs:
                    bad.append(f"encyclopedia_queue.json signed draft {did!r}: {p}")
                signed_ids.append(did)
            else:
                probe = dict(ent, fits_verified=True)
                probs = expand.validate({"entries": [probe]}, enc_doc, tax_doc)
                for p in probs:
                    bad.append(f"encyclopedia_queue.json awaiting draft {did!r}: {p}")
                awaiting_ids.append(did)
        if awaiting_ids:
            warn.append(f"record agent queue has {len(awaiting_ids)} draft(s) awaiting sign-off: "
                        f"{', '.join(awaiting_ids[:4])}")
        if signed_ids:
            warn.append(f"record agent queue has {len(signed_ids)} signed draft(s) ready to build: "
                        f"{', '.join(signed_ids[:4])}")
    except Exception as ex:
        bad.append(f"encyclopedia_agent.json/encyclopedia_queue.json could not be validated: {str(ex)[:120]}")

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

    # Brief archive history and weekly measurement feedback: structural checks.
    bh = load("brief_history.json", {})
    if bh:
        try:
            days = bh.get("days") if isinstance(bh, dict) else None
            if not isinstance(days, list) or not days:
                bad.append("brief_history.json has no days list")
            else:
                seen_d = set()
                for d in days:
                    dt = str((d or {}).get("date") or "")[:10]
                    if not re.match(r"^\d{4}-\d{2}-\d{2}$", dt):
                        bad.append(f"brief_history invalid date {dt!r}")
                    if dt in seen_d:
                        bad.append(f"brief_history duplicate date {dt}")
                    seen_d.add(dt)
                    st = (d or {}).get("status")
                    if st not in ("ok", "skipped", "failed"):
                        bad.append(f"brief_history {dt} has invalid status {st!r}")
                    if st == "ok" and not (str((d or {}).get("title") or "").strip()
                                           and isinstance((d or {}).get("paragraphs"), list)):
                        bad.append(f"brief_history {dt} ok record has no title/paragraphs")
        except Exception as ex:
            bad.append(f"brief_history.json could not be validated: {str(ex)[:120]}")
    wr = load("weekly_review.json", {})
    if wr:
        try:
            if not re.match(r"^\d{4}-\d{2}-\d{2}$", str(wr.get("generated") or "")):
                bad.append("weekly_review.json has no YYYY-MM-DD generated date")
            if not isinstance(wr.get("metrics"), dict):
                bad.append("weekly_review.json has no metrics object")
            an = wr.get("analytics")
            if not isinstance(an, dict) or an.get("status") not in ("ok", "skipped", "failed"):
                bad.append("weekly_review.json analytics status invalid")
            elif an.get("status") in ("skipped", "failed") and not an.get("reason"):
                bad.append("weekly_review skipped/failed analytics has no reason")
            recs = wr.get("recommendations")
            if not isinstance(recs, list):
                bad.append("weekly_review.json recommendations is not a list")
            else:
                for rec in recs:
                    if not (isinstance(rec, dict) and rec.get("target")
                            and rec.get("why") and rec.get("command")):
                        bad.append("weekly_review recommendation lacks target/why/command")
                        break
        except Exception as ex:
            bad.append(f"weekly_review.json could not be validated: {str(ex)[:120]}")
    th = load("topic_hubs.json", {"hubs": []})
    try:
        hs = th.get("hubs") if isinstance(th, dict) else None
        if not isinstance(hs, list) or not hs:
            bad.append("topic_hubs.json has no hubs list")
        else:
            slugs = [h.get("slug") for h in hs if isinstance(h, dict)]
            if len(slugs) != len(set(slugs)) or not all(
                    re.match(r"^[a-z0-9]+(?:-[a-z0-9]+)*$", str(s or ""))
                    for s in slugs):
                bad.append("topic_hubs.json slugs are missing, duplicate or invalid")
            for h in hs:
                if not (h.get("title") and h.get("blurb")):
                    bad.append(f"topic_hubs.json {h.get('slug')!r} lacks title/blurb")
                    break
    except Exception as ex:
        bad.append(f"topic_hubs.json could not be validated: {str(ex)[:120]}")

    # Visual sourcing queue and curated query table: structure and ids.
    enc_ids = {e.get("id") for e in
               (load("encyclopedia.json", {"entries": []}).get("entries") or [])}
    vq = load("visual_queries.json", {})
    if vq:
        try:
            ve = vq.get("entries")
            if not isinstance(ve, dict):
                bad.append("visual_queries.json has no entries object")
            else:
                for eid, spec in ve.items():
                    if eid not in enc_ids:
                        bad.append(f"visual_queries.json unknown entry {eid!r}")
                    if not isinstance(spec, dict) or not isinstance(spec.get("queries"), list) \
                            or not all(isinstance(q, str) and q.strip() for q in spec.get("queries") or []):
                        bad.append(f"visual_queries.json {eid!r} needs non-empty queries list")
                    for m in (spec.get("must") or []) if isinstance(spec, dict) else []:
                        if not isinstance(m, str) or m != m.lower():
                            bad.append(f"visual_queries.json {eid!r} must terms must be lowercase")
                            break
                    for c in (spec.get("categories") or []) if isinstance(spec, dict) else []:
                        if not isinstance(c, str) or not c.startswith("Category:"):
                            bad.append(f"visual_queries.json {eid!r} categories must start with Category:")
                            break
        except Exception as ex:
            bad.append(f"visual_queries.json could not be validated: {str(ex)[:120]}")
    vqu = load("visual_queue.json", {})
    if vqu:
        try:
            qe = vqu.get("entries")
            if not isinstance(qe, dict):
                bad.append("visual_queue.json has no entries object")
            else:
                for eid, rec in qe.items():
                    if eid not in enc_ids:
                        bad.append(f"visual_queue.json unknown entry {eid!r}")
                    if not isinstance(rec, dict):
                        bad.append(f"visual_queue.json {eid!r} record is not an object")
                        continue
                    for c in rec.get("candidates") or []:
                        if not isinstance(c, dict):
                            bad.append(f"visual_queue.json {eid!r} candidate is not an object")
                            break
                        if c.get("status") not in ("open", "accepted", "rejected"):
                            bad.append(f"visual_queue.json {eid!r} bad candidate status {c.get('status')!r}")
                        if c.get("file") and ".." in pathlib.PurePosixPath(str(c["file"])).parts:
                            bad.append(f"visual_queue.json {eid!r} candidate path escapes")
                        if c.get("status") == "accepted" and not c.get("accepted_local"):
                            bad.append(f"visual_queue.json {eid!r} accepted candidate lacks accepted_local")
        except Exception as ex:
            bad.append(f"visual_queue.json could not be validated: {str(ex)[:120]}")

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
