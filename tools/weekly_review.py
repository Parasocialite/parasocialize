#!/usr/bin/env python3
"""
weekly_review.py - privacy-first measurement and weekly planner feedback.

Runs inside the daily loop before plan_next.py. It reads only aggregate,
repository-local signals (brief history, signed stories, source backlog,
research/locator queues, sweep output, Commons snapshot) plus, when explicitly
configured, aggregate Cloudflare Web Analytics RUM totals/top paths. No cookies,
no user identifiers, no query capture, and no secret is written to disk or to
the log. Without credentials or an imported aggregate export, the analytics
section records an honest `skipped` status; it never fabricates a number.

Output: data/weekly_review.json with:
  - trailing 7-day production/supply metrics and an honest analytics block;
  - prioritised `recommendations` consumed by plan_next.py as measurable work
    items (e.g. follow up the section whose story drew the week's traffic,
    verify a high-traffic entry whose sources are still unverified or missing a
    locator, keep the brief pipeline reliable).

Optional analytics inputs:
  PARASOCIALIZE_ANALYTICS_TAG      Cloudflare Web Analytics site tag (also used
                                   by build_cards for the cookieless beacon)
  PARASOCIALIZE_ANALYTICS_TOKEN    read-only Account Analytics token
  PARASOCIALIZE_ANALYTICS_ACCOUNT  account id (fallback: CLOUDFLARE_ACCOUNT_ID,
                                   CF_ACCOUNT_ID)
  data/analytics_weekly.json       pre-aggregated export
                                   {"status":"ok","pageviews":N,"visits":N,
                                    "top_pages":[{"path":..,"pageviews":N}]}
                                   used when no API credentials are present.

Usage:
    python tools/weekly_review.py
    python tools/weekly_review.py --refresh --today 2026-12-20
    python tools/weekly_review.py --no-analytics
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import pathlib
import re
import ssl
import sys
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUT = DATA / "weekly_review.json"
EXPORT = DATA / "analytics_weekly.json"
NOTE = ("Weekly measurement and planner feedback written by "
        "tools/weekly_review.py. Repository metrics are measured aggregates; "
        "analytics is Cloudflare Web Analytics RUM (cookieless aggregate "
        "counts) only when configured, otherwise an honest skipped/failed "
        "status. No cookies, user ids or search queries are collected here. "
        "Recommendations are evidence-backed work items, not published claims.")


def load(path, default):
    try:
        return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save(path, obj):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n",
                    encoding="utf-8")


def _date(s):
    try:
        return datetime.date.fromisoformat(str(s or "")[:10])
    except ValueError:
        return None


def _age_days(iso, today):
    d = _date(iso)
    return (today - d).days if d else None


def _brief_days():
    hist = load(DATA / "brief_history.json", {"days": []})
    days = [d for d in (hist.get("days") or []) if isinstance(d, dict)]
    cur = load(DATA / "brief_today.json", {})
    if isinstance(cur, dict) and cur.get("date") and all(
            d.get("date") != str(cur.get("date"))[:10] for d in days):
        days.append({"date": str(cur.get("date"))[:10],
                     "status": cur.get("status"),
                     "title": (cur.get("brief") or {}).get("title", "")})
    return days


def analytics_from_export():
    doc = load(EXPORT, None)
    if not isinstance(doc, dict):
        return None
    pages = []
    for p in doc.get("top_pages") or []:
        if not isinstance(p, dict) or not p.get("path"):
            continue
        pages.append({
            "path": str(p.get("path")),
            "pageviews": int(p.get("pageviews") or p.get("count") or 0),
            "visits": int(p.get("visits") or 0),
        })
    return {
        "status": "ok",
        "source": "analytics_weekly.json export",
        "period": doc.get("period") or {},
        "pageviews": int(doc.get("pageviews") or 0),
        "visits": int(doc.get("visits") or 0),
        "top_pages": pages[:25],
    }


def analytics_from_cloudflare(start, end, prev_start, prev_end):
    tag = os.environ.get("PARASOCIALIZE_ANALYTICS_TAG", "").strip()
    token = (os.environ.get("PARASOCIALIZE_ANALYTICS_TOKEN", "").strip()
             or os.environ.get("CLOUDFLARE_ANALYTICS_TOKEN", "").strip())
    account = (os.environ.get("PARASOCIALIZE_ANALYTICS_ACCOUNT", "").strip()
               or os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
               or os.environ.get("CF_ACCOUNT_ID", "").strip())
    if not tag:
        return {"status": "skipped",
                "reason": "no PARASOCIALIZE_ANALYTICS_TAG configured"}
    if not token or not account:
        return {"status": "skipped",
                "reason": "analytics site tag present but read token/account missing"}
    query = """
query WeeklyRum($account: String!, $site: String!, $start: Date!,
                $end: Date!, $pstart: Date!, $pend: Date!) {
  viewer {
    accounts(filter: {accountTag: $account}) {
      current: rumPageloadEventsAdaptiveGroups(
        limit: 1,
        filter: {siteTag: $site, date_geq: $start, date_leq: $end, bot: 0}
      ) { count sum { visits } avg { sampleInterval } }
      previous: rumPageloadEventsAdaptiveGroups(
        limit: 1,
        filter: {siteTag: $site, date_geq: $pstart, date_leq: $pend, bot: 0}
      ) { count sum { visits } }
      pages: rumPageloadEventsAdaptiveGroups(
        limit: 25,
        filter: {siteTag: $site, date_geq: $start, date_leq: $end, bot: 0},
        orderBy: [count_DESC]
      ) { count sum { visits } dimensions { requestPath } }
    }
  }
}"""
    body = {
        "query": query,
        "variables": {"account": account, "site": tag,
                      "start": start.isoformat(), "end": end.isoformat(),
                      "pstart": prev_start.isoformat(),
                      "pend": prev_end.isoformat()},
    }
    req = urllib.request.Request(
        "https://api.cloudflare.com/client/v4/graphql",
        data=json.dumps(body).encode("utf-8"),
        headers={"Authorization": f"Bearer {token}",
                 "Content-Type": "application/json",
                 "User-Agent": "ParasocializeWeekly/1.0 (+https://www.parasocialize.com)"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30,
                                    context=ssl.create_default_context()) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
        if data.get("errors"):
            msg = "; ".join(str(e.get("message", ""))[:100]
                            for e in data["errors"][:2])
            return {"status": "failed", "reason": msg[:240]}
        acc = ((data.get("data") or {}).get("viewer", {})
               .get("accounts") or [{}])[0]
        cur = (acc.get("current") or [{}])[0]
        prev = (acc.get("previous") or [{}])[0]
        pages = []
        for row in acc.get("pages") or []:
            dim = row.get("dimensions") or {}
            pages.append({
                "path": str(dim.get("requestPath") or ""),
                "pageviews": int(row.get("count") or 0),
                "visits": int((row.get("sum") or {}).get("visits") or 0),
            })
        return {
            "status": "ok", "source": "cloudflare-web-analytics-rum",
            "period": {"start": start.isoformat(), "end": end.isoformat()},
            "pageviews": int(cur.get("count") or 0),
            "visits": int((cur.get("sum") or {}).get("visits") or 0),
            "sample_interval": (cur.get("avg") or {}).get("sampleInterval"),
            "previous_pageviews": int(prev.get("count") or 0),
            "previous_visits": int((prev.get("sum") or {}).get("visits") or 0),
            "top_pages": pages,
        }
    except urllib.error.HTTPError as ex:
        return {"status": "failed", "reason": f"Cloudflare GraphQL HTTP {ex.code}"}
    except Exception as ex:
        return {"status": "failed", "reason": str(ex)[:180]}


def get_analytics(today, enabled=True):
    if not enabled:
        return {"status": "skipped", "reason": "disabled by --no-analytics"}
    exp = analytics_from_export()
    if exp:
        return exp
    start = today - datetime.timedelta(days=6)
    prev_end = start - datetime.timedelta(days=1)
    prev_start = prev_end - datetime.timedelta(days=6)
    return analytics_from_cloudflare(start, today, prev_start, prev_end)


def classify_path(path, entries_by_id, cards_by_slug, brief_dates, hub_slugs):
    path = str(path or "").split("#")[0].split("?")[0]
    m = re.match(r"^/encyclopedia/([^/]+?)(?:\.html)?/?$", path)
    if m and m.group(1) in entries_by_id:
        return {"kind": "entry", "id": m.group(1),
                "title": entries_by_id[m.group(1)].get("title", m.group(1))}
    m = re.match(r"^/radar/([^/]+?)\.html$", path)
    if m and m.group(1) in cards_by_slug:
        return {"kind": "story", "id": m.group(1),
                "title": cards_by_slug[m.group(1)].get("headline", m.group(1))}
    m = re.match(r"^/brief/(\d{4}-\d{2}-\d{2})/?$", path)
    if m and m.group(1) in brief_dates:
        return {"kind": "brief", "id": m.group(1),
                "title": brief_dates[m.group(1)]}
    m = re.match(r"^/topics/([^/]+)/?$", path)
    if m and m.group(1) in hub_slugs:
        return {"kind": "topic", "id": m.group(1), "title": m.group(1)}
    return {"kind": "page", "id": path, "title": path}


def collect_metrics(today, analytics=None):
    entries = load(DATA / "encyclopedia.json", {"entries": []}).get("entries") or []
    cards = load(DATA / "shop.json", {"cards": []}).get("cards") or []
    start = today - datetime.timedelta(days=6)
    start_iso = start.isoformat()
    today_iso = today.isoformat()

    briefs = _brief_days()
    in_week = [d for d in briefs if start_iso <= str(d.get("date"))[:10] <= today_iso]
    ok_week = [d for d in in_week if d.get("status") == "ok"]
    brief_failed = [d for d in in_week if d.get("status") != "ok"]
    latest_brief = max((str(d.get("date"))[:10] for d in briefs
                        if d.get("status") == "ok"), default="")

    filed_week = [c for c in cards
                  if start_iso <= str(c.get("filed"))[:10] <= today_iso]
    by_section = {}
    for c in filed_week:
        sec = str(c.get("section") or "")
        by_section[sec] = by_section.get(sec, 0) + 1
    dates = sorted(str(c.get("filed"))[:10] for c in cards
                   if re.match(r"^\d{4}-\d{2}-\d{2}", str(c.get("filed") or "")))
    newest_story = dates[-1] if dates else ""
    newest_story_age = _age_days(newest_story, today)

    all_sources = [s for e in entries for s in (e.get("sources") or [])
                   if isinstance(s, dict)]
    src_with_url = sum(1 for s in all_sources if str(s.get("url") or "").strip())
    src_no_url = len(all_sources) - src_with_url
    src_needs = sum(1 for s in all_sources if s.get("status") == "needs-source")
    unverified = sum(1 for e in entries if not e.get("verified"))

    queue = load(DATA / "queue.json", [])
    queue_live = [q for q in queue if not q.get("decision")]
    q_await = sum(1 for q in queue_live if q.get("state") == "awaiting")
    q_raw = sum(1 for q in queue_live if q.get("state") == "awaiting_lens")
    q_ages = [a for a in (_age_days(q.get("created") or q.get("at"), today)
                          for q in queue_live) if a is not None]

    research = load(DATA / "research_queue.json", {})
    rent = research.get("entries") or []
    have = {e.get("id") for e in entries}
    research_legacy_pending = sum(1 for e in rent if e.get("id") not in have)
    agent_state = load(DATA / "encyclopedia_agent.json", {})
    pipeline = load(DATA / "encyclopedia_queue.json", {})
    adrafts = [d for d in (pipeline.get("drafts") or []) if isinstance(d, dict)]
    active_agent = [d for d in adrafts if d.get("id") not in have
                    and d.get("status") in ("awaiting_signoff", "signed")]
    awaiting_agent = sum(1 for d in active_agent if d.get("status") == "awaiting_signoff")
    signed_agent = sum(1 for d in active_agent if d.get("status") == "signed")
    research_pending = research_legacy_pending + len(active_agent)
    research_topic = (agent_state.get("last_topic")
                      or (active_agent[0].get("topic") if active_agent else "")
                      or research.get("topic") or "")
    locator = load(DATA / "locator_queue.json", {})
    loc_acc = locator.get("accepted") or []
    loc_acc_week = sum(
        1 for a in loc_acc if start_iso <= str(a.get("accepted_at") or "")[:10] <= today_iso)
    sweep = load(DATA / "sweep.json", {})
    commons = load(DATA / "commons.json", {})

    return {
        "window": {"start": start_iso, "end": today_iso},
        "brief": {
            "ok_days": len(ok_week),
            "recorded_days": len(in_week),
            "failed_or_skipped_days": len(brief_failed),
            "latest_ok_date": latest_brief,
            "latest_title": next((d.get("title") or "" for d in briefs
                                  if str(d.get("date"))[:10] == latest_brief), ""),
        },
        "stories": {
            "total": len(cards),
            "filed_in_window": len(filed_week),
            "by_section_in_window": by_section,
            "newest": newest_story,
            "newest_age_days": newest_story_age,
        },
        "entries": {
            "total": len(entries),
            "verified": len(entries) - unverified,
            "unverified": unverified,
        },
        "sources": {
            "total": len(all_sources),
            "with_url": src_with_url,
            "without_url": src_no_url,
            "needs_source": src_needs,
        },
        "queue": {
            "live": len(queue_live),
            "awaiting": q_await,
            "raw_awaiting_lens": q_raw,
            "oldest_draft_age_days": max(q_ages) if q_ages else None,
        },
        "research": {
            "status": agent_state.get("last_status") or research.get("status") or "",
            "topic": research_topic,
            "pending_drafts": research_pending,
            "awaiting_signoff": awaiting_agent,
            "signed_ready": signed_agent,
            "agent_last_run": agent_state.get("last_run") or "",
            "agent_last_reason": agent_state.get("last_reason") or "",
        },
        "locator": {
            "accepted_total": len(loc_acc),
            "accepted_in_window": loc_acc_week,
            "pending_proposals": len(locator.get("proposals") or []),
            "missing_locators": locator.get("missing"),
        },
        "sweep": {
            "last_run": sweep.get("last_run") or "",
            "age_days": _age_days(sweep.get("last_run"), today),
            "fresh": sweep.get("fresh"),
            "drafted": sweep.get("drafted"),
            "filed_raw": sweep.get("filed_raw"),
            "rejected": sweep.get("rejected"),
            "news_store_items": sweep.get("news_store_items"),
        },
        "commons": {
            "total_threads": commons.get("total_threads"),
            "fetched": commons.get("fetched") or "",
        },
        "analytics": analytics or {"status": "skipped",
                                    "reason": "not collected"},
    }


def make_recommendations(metrics, entries=None, cards=None):
    entries = entries if entries is not None else load(
        DATA / "encyclopedia.json", {"entries": []}).get("entries") or []
    cards = cards if cards is not None else load(
        DATA / "shop.json", {"cards": []}).get("cards") or []
    recs = []

    def add(score, target, why, command, evidence=None):
        recs.append({"score": float(score), "kind": "feedback",
                     "target": target, "why": why, "command": command,
                     "evidence": evidence or {}})

    b = metrics.get("brief") or {}
    if b.get("failed_or_skipped_days"):
        add(88, "daily brief reliability",
            f"{b['failed_or_skipped_days']} of {b.get('recorded_days')} recorded day(s) "
            "in the window did not produce a source-checked brief.",
            "check data/brief_today.json reason; python tools/daily_brief.py --refresh",
            {"brief": b})
    s = metrics.get("sources") or {}
    if (s.get("without_url") or 0) > 0:
        add(71, f"{s['without_url']} source records without a locator",
            "A citation without a URL cannot be opened by a reader; the locator "
            "agent only proposes matches it can verify from public metadata.",
            "python tools/locator_agent.py --limit 30",
            {"without_url": s["without_url"], "total": s.get("total")})
    e = metrics.get("entries") or {}
    if e.get("unverified"):
        add(65, f"{e['unverified']} unverified entries",
            f"{e['verified']} of {e['total']} entries are marked verified; the "
            "rest are honest gaps in the reading queue.",
            "python tools/citation_audit.py  # read a sample before marking verified",
            {"verified": e.get("verified"), "unverified": e.get("unverified")})
    r = metrics.get("research") or {}
    if r.get("pending_drafts"):
        cmd = ("python tools/encyclopedia_agent.py --list"
               if r.get("awaiting_signoff") else
               "python tools/encyclopedia_agent.py --status")
        add(76, "research draft awaiting review",
            f"{r.get('pending_drafts')} drafted entry/entries "
            f"({r.get('topic') or 'topic'}) are waiting for review or "
            "sign-off before they enter the record.",
            cmd,
            {"research": r})
    if r.get("agent_last_run") and r.get("status") in ("skipped", "failed"):
        add(79, "encyclopedia record agent needs attention",
            f"The record agent last ended {r.get('status')}: "
            f"{r.get('agent_last_reason') or 'no reason recorded'}.",
            "python tools/encyclopedia_agent.py --status",
            {"research": r})
    q = metrics.get("queue") or {}
    if (q.get("awaiting") or 0) + (q.get("raw_awaiting_lens") or 0) > 0:
        add(58, f"{q.get('live', 0)} queued draft(s) awaiting sign-off",
            "Nothing reaches the story shelf without a person signing it; the "
            "live queue holds undecided drafts.",
            "python tools/sign_draft.py <id> --section ... --apply",
            {"queue": q})

    # Analytics-led recommendations: only if aggregate data was actually read.
    an = metrics.get("analytics") or {}
    if an.get("status") == "ok":
        by_id = {x.get("id"): x for x in entries}
        by_slug = {c.get("slug"): c for c in cards}
        brief_dates = {str(d.get("date"))[:10]: (d.get("title") or "")
                       for d in _brief_days() if d.get("status") == "ok"}
        hubs = {h.get("slug") for h in
                (load(DATA / "topic_hubs.json", {}).get("hubs") or [])}
        pages = []
        for p in (an.get("top_pages") or [])[:25]:
            info = classify_path(p.get("path"), by_id, by_slug, brief_dates, hubs)
            pages.append(dict(p, **info))
        filed_sections = set((metrics.get("stories") or {})
                             .get("by_section_in_window", {}).keys())
        for p in pages[:5]:
            pv = int(p.get("pageviews") or 0)
            if p.get("kind") == "entry" and p.get("id") in by_id:
                ent = by_id[p["id"]]
                no_loc = sum(1 for src in ent.get("sources") or []
                             if not str(src.get("url") or "").strip())
                if (not ent.get("verified")) or no_loc:
                    add(91, f"source check {p.get('title') or p.get('id')}",
                        f"A top-viewed entry this week ({pv} pageviews) is still "
                        f"{'unverified' if not ent.get('verified') else 'missing locators'}"
                        f"{f' ({no_loc} missing locator(s))' if no_loc else ''}.",
                        "python tools/locator_agent.py --limit 30"
                        if no_loc else "python tools/citation_audit.py",
                        {"path": p.get("path"), "pageviews": pv,
                         "entry": p.get("id"), "missing_locators": no_loc})
            elif p.get("kind") == "story" and p.get("id") in by_slug:
                card = by_slug[p["id"]]
                sec = str(card.get("section") or "")
                if sec and sec not in filed_sections:
                    add(84, f"follow-up story in {sec}",
                        f"The top-viewed story this week ({pv} pageviews, "
                        f"{card.get('headline', '')[:60]!r}) sits in {sec}, "
                        f"which has no newly signed story in the window.",
                        "python tools/counter.py  # then review and sign a draft",
                        {"path": p.get("path"), "pageviews": pv,
                         "story": p.get("id"), "section": sec})
            elif p.get("kind") == "topic" and p.get("id") in hubs:
                add(79, f"extend topic hub {p.get('id')}",
                    f"The {p.get('id')} hub drew {pv} pageviews this week; use "
                    "its gaps to choose the next sourced entry or story.",
                    "python tools/research_agent.py --topic <subject>",
                    {"path": p.get("path"), "pageviews": pv,
                     "topic": p.get("id")})
    recs.sort(key=lambda r: (-r["score"], r["target"]))
    return recs[:12]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--today", default="")
    ap.add_argument("--no-analytics", action="store_true")
    a = ap.parse_args(argv)
    today = (_date(a.today) if a.today else
             datetime.datetime.now(datetime.timezone.utc).date())
    existing = load(OUT, {})
    if (not a.refresh and str(existing.get("generated")) == today.isoformat()):
        print(f"weekly review: {today} already measured; keeping it")
        return 0
    analytics = get_analytics(today, enabled=not a.no_analytics)
    metrics = collect_metrics(today, analytics)
    recs = make_recommendations(metrics)
    doc = {
        "_note": NOTE,
        "generated": today.isoformat(),
        "window": metrics["window"],
        "metrics": {k: v for k, v in metrics.items()
                    if k not in ("window", "analytics")},
        "analytics": analytics,
        "recommendations": recs,
    }
    save(OUT, doc)
    an = analytics.get("status")
    print(f"weekly review: {today} · briefs {metrics['brief']['ok_days']}/7 · "
          f"stories filed {metrics['stories']['filed_in_window']} · "
          f"unverified {metrics['entries']['unverified']} · "
          f"no-url sources {metrics['sources']['without_url']} · "
          f"analytics {an} · {len(recs)} feedback item(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
