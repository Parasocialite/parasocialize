#!/usr/bin/env python3
"""
locator_agent.py - propose locators for source records that have none.

The encyclopedia carries source records with citation text but no URL. Doing
nothing leaves a reader with a citation they cannot open; guessing a URL from
an author-year pair is exactly how a citation becomes false. This agent only
proposes a locator when public metadata confirms the identity:

  - the citation itself carries a DOI -> use https://doi.org/<doi>;
  - otherwise query Crossref by the citation text and require that the returned
    work's title is almost entirely present in the citation, its first author
    matches a surname in the citation, and its issued year is one of the years
    written in the citation;
  - otherwise query Open Library with the same title/author/year requirements.

No model is used and no factual claim is written. A proposal carries the
matched metadata and the fields that agreed. It is stored in
data/locator_queue.json, never in encyclopedia.json. Proposals stay pending
until a person reads them and runs:

    python tools/locator_agent.py --accept <fingerprint>

--accept attaches the URL, records locator_from/identity_verified and leaves
the record's status unchanged (identity is not the same as having read the
work). Unknown stays unknown: records whose identity cannot be confirmed are
marked checked/no_match and are not guessed at.

Coverage is resumable: each record is fingerprinted from entry id + citation +
claim. A normal run looks up at most --limit new records and skips checked
ones; --refresh clears the memory and rechecks all current gaps; --limit 0
checks every pending gap. No model key is required. Network errors are not
cached as no_match, so a later run retries them.

Usage:
    python tools/locator_agent.py --limit 30
    python tools/locator_agent.py --limit 0
    python tools/locator_agent.py --dry-run
    python tools/locator_agent.py --accept <fingerprint>
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime
import hashlib
import html
import json
import pathlib
import re
import ssl
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
ENC = ROOT / "data" / "encyclopedia.json"
QUEUE = ROOT / "data" / "locator_queue.json"
UA = "ParasocializeLocator/1.0 (https://www.parasocialize.com; editorial research) python-urllib"
NOTE = ("Locator proposals from tools/locator_agent.py. A proposal is metadata "
        "evidence only, never a verified reading. Pending items are reviewed "
        "by a person; --accept attaches the URL to the matching encyclopedia "
        "record and keeps its status unchanged.")
YEAR_RE = re.compile(r"\b(1[5-9]\d{2}|20\d{2})\b")
DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\"'<>]+")
STOP = set(
    "a an the of and or in on for to with from by at as is are was were be "
    "been being its their this that these those into about after before over "
    "under between through during not no more most other some such only own "
    "same so than too very can will just should now".split()
)
AUTHOR_PARTICLES = {"de", "van", "von", "der", "la", "le", "di", "da", "del"}
EXCLUDED_CROSSREF_TYPES = {"dataset", "component", "peer-review"}
VAGUE_STARTS = (
    "no source identified", "no single source", "standard ", "see ",
    "companion-ai safety literature", "company release history",
    "classic studies", "various ", "temporary ",
)


def now():
    return datetime.datetime.now(datetime.timezone.utc)


def load(path, default):
    try:
        return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save(path, obj):
    pathlib.Path(path).write_text(
        json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def norm_words(s) -> list[str]:
    s = unicodedata.normalize("NFKD", html.unescape(str(s or "")))
    s = s.encode("ascii", "ignore").decode("ascii").lower()
    return re.findall(r"[a-z0-9]+", s)


def citation_years(citation) -> set[int]:
    return {int(y) for y in YEAR_RE.findall(str(citation or ""))}


def title_coverage(citation, title) -> tuple[float, bool, list[str]]:
    """How much of a candidate title appears in the citation text.

    A title is only accepted when at least 80% of its distinct content words
    occur in the citation (or, for a single-word title, the whole word appears
    in the citation). This is deliberately conservative: a partial title alone
    never identifies a work.
    """
    ctoks = norm_words(citation)
    cset = set(ctoks)
    ttoks = norm_words(title)
    tset = {w for w in ttoks if w not in STOP}
    if not tset:
        return 0.0, False, []
    phrase = " ".join(ttoks)
    ctext = " ".join(ctoks)
    exact = len(phrase) >= 4 and phrase in ctext
    if len(tset) == 1:
        word = next(iter(tset))
        return (1.0, exact, [word]) if exact and len(word) >= 4 else (0.0, False, [])
    present = sorted(tset & cset)
    cov = len(present) / len(tset)
    return cov, cov >= 0.8, present


def author_matches(citation, family) -> bool:
    if not family:
        return False
    toks = [w for w in norm_words(family) if w not in AUTHOR_PARTICLES]
    if not toks:
        toks = norm_words(family)
    cset = set(norm_words(citation))
    return bool(toks) and any(w in cset for w in toks)


def year_in_citation(citation, year) -> bool:
    try:
        return int(year) in citation_years(citation)
    except (TypeError, ValueError):
        return False


def match_crossref(citation, item) -> dict | None:
    if not isinstance(item, dict):
        return None
    if item.get("type") in EXCLUDED_CROSSREF_TYPES:
        return None
    titles = item.get("title") or []
    title = str(titles[0]) if titles else ""
    cov, ok, present = title_coverage(citation, title)
    if not ok:
        return None
    authors = item.get("author") or []
    first = authors[0] if authors and isinstance(authors[0], dict) else {}
    family = first.get("family") or ""
    if not author_matches(citation, family):
        return None
    issued = (item.get("issued") or {}).get("date-parts") or []
    year = issued[0][0] if issued and issued[0] else None
    if not year_in_citation(citation, year):
        return None
    doi = str(item.get("DOI") or "").strip()
    if not doi or not re.match(r"^10\.\d{4,9}/\S+$", doi):
        return None
    names = [
        " ".join(x for x in (a.get("given"), a.get("family")) if x).strip()
        for a in authors[:5] if isinstance(a, dict)
    ]
    return {
        "provider": "crossref",
        "url": f"https://doi.org/{doi}",
        "identifier": doi,
        "matched_title": title,
        "matched_authors": names,
        "matched_year": year,
        "type": item.get("type") or "",
        "score": round(0.7 * cov + 0.2 + 0.1, 2),
        "evidence": (
            f"title words {len(present)}/{len(set(norm_words(title)) - STOP)} "
            f"present in citation; first author {family!r} present; "
            f"issued year {year} present in citation"
        ),
    }


def match_openlibrary(citation, doc) -> dict | None:
    if not isinstance(doc, dict):
        return None
    title = str(doc.get("title") or "")
    low = title.lower()
    if any(x in low for x in ("summary of", "study guide", "analysis of")):
        return None
    cov, ok, present = title_coverage(citation, title)
    if not ok:
        return None
    names = [str(x) for x in (doc.get("author_name") or []) if str(x).strip()]
    if not names:
        return None
    first_last = norm_words(names[0])[-1] if norm_words(names[0]) else ""
    if not author_matches(citation, first_last):
        return None
    year = doc.get("first_publish_year")
    if not year_in_citation(citation, year):
        return None
    key = str(doc.get("key") or "")
    if not key.startswith("/works/"):
        return None
    return {
        "provider": "openlibrary",
        "url": "https://openlibrary.org" + key,
        "identifier": key,
        "matched_title": title,
        "matched_authors": names[:5],
        "matched_year": year,
        "type": "book",
        "score": round(0.7 * cov + 0.2 + 0.1, 2),
        "evidence": (
            f"title words {len(present)}/{len(set(norm_words(title)) - STOP)} "
            f"present in citation; author {first_last!r} present; "
            f"first_publish_year {year} present in citation"
        ),
    }


def _get_json(url, timeout=20, retries=2):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "application/json",
    })
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout,
                                        context=ssl.create_default_context()) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as ex:
            if ex.code not in (429, 500, 502, 503, 504) or attempt >= retries:
                raise
            wait = 2.0 + attempt * 3.0
            try:
                ra = ex.headers.get("Retry-After")
                if ra and ra.isdigit():
                    wait = min(15.0, max(wait, float(ra)))
            except Exception:
                pass
            time.sleep(wait)


def _title_from_suffix(s: str) -> str:
    s = html.unescape(str(s or "")).strip(" .,:;\"'")
    s = re.sub(r"\.\s+.*$", "", s)
    return s.strip(" .,:;\"'")


def openlibrary_queries(citation) -> list[dict]:
    """Title/author query variants from common citation shapes.

    Open Library's free-text search ignores punctuation badly; title+author
    fields are far more reliable. Every variant is still matched by
    match_openlibrary(), so a loose query never becomes a loose match.
    """
    cit = " ".join(str(citation or "").split())
    out = []
    title, author = "", ""
    m = re.search(r"\(\s*(?:1[5-9]\d{2}|20\d{2})\s*\)", cit)
    if m:
        before = cit[:m.start()].strip(" ,.;")
        after = cit[m.end():].strip(" .,;")
        after_clean = _title_from_suffix(after)
        if len(after_clean) >= 4:
            title = after_clean
            author = before.split(",")[0].strip() if before else ""
        elif "," in before:
            head, rest = before.split(",", 1)
            author = head.strip()
            title = _title_from_suffix(
                re.sub(r"\b(?:1[5-9]\d{2}|20\d{2})\b", "", rest))
    if not title:
        # Unparenthesised year: try text after the year, and before it.
        ym = re.search(r"\b(?:1[5-9]\d{2}|20\d{2})\b", cit)
        if ym:
            before = cit[:ym.start()].strip(" ,.;")
            after = _title_from_suffix(cit[ym.end():])
            if len(after) >= 4:
                title = after
                author = before.split(",")[0].strip() if before else ""
            elif "," in before:
                head, rest = before.split(",", 1)
                author = head.strip()
                title = _title_from_suffix(rest)
    if title:
        main = title.split(":")[0].strip() or title
        authors = []
        if author:
            authors.append(author)
            last = norm_words(author)[-1] if norm_words(author) else ""
            if last and last.lower() != author.lower():
                authors.append(last)
        for a in authors:
            out.append({"title": main, "author": a})
            if title != main:
                out.append({"title": title, "author": a})
        out.append({"q": f"{author} {main}".strip()[:260]})
    out.append({"q": cit[:260]})
    seen, uniq = set(), []
    for p in out:
        key = tuple(sorted(p.items()))
        if len(p) >= 1 and key not in seen:
            seen.add(key)
            uniq.append(p)
    return uniq


def lookup_record(citation) -> dict:
    """Try direct DOI, Crossref, then Open Library. Never raises."""
    errors, tried = [], []
    m = DOI_RE.search(str(citation or ""))
    if m:
        doi = m.group(0).rstrip(".,;)]}")
        return {
            "proposal": {
                "provider": "doi-in-citation",
                "url": f"https://doi.org/{doi}",
                "identifier": doi,
                "matched_title": "",
                "matched_authors": [],
                "matched_year": None,
                "type": "doi",
                "score": 1.0,
                "evidence": "DOI written in the citation text",
            },
            "errors": [],
            "tried": ["doi-in-citation"],
        }
    cit = " ".join(str(citation or "").split())[:260]
    try:
        tried.append("crossref")
        params = urllib.parse.urlencode({
            "query.bibliographic": cit,
            "rows": "5",
            "select": "DOI,title,author,issued,container-title,type",
        })
        data = _get_json("https://api.crossref.org/works?" + params)
        items = ((data or {}).get("message") or {}).get("items") or []
        matches = [m for m in (match_crossref(citation, it) for it in items) if m]
        if matches:
            matches.sort(key=lambda x: (-x["score"], -len(x["matched_title"])))
            return {"proposal": matches[0], "errors": [], "tried": tried}
    except Exception as ex:
        errors.append(f"crossref: {str(ex)[:120]}")
    try:
        tried.append("openlibrary")
        fields = "key,title,author_name,first_publish_year"
        for params in openlibrary_queries(citation):
            p = dict(params)
            p.update({"limit": "5", "fields": fields})
            data = _get_json("https://openlibrary.org/search.json?"
                             + urllib.parse.urlencode(p))
            docs = (data or {}).get("docs") or []
            matches = [x for x in (match_openlibrary(citation, d) for d in docs) if x]
            if matches:
                matches.sort(key=lambda x: (-x["score"], -len(x["matched_title"])))
                return {"proposal": matches[0], "errors": errors, "tried": tried}
    except Exception as ex:
        errors.append(f"openlibrary: {str(ex)[:120]}")
    return {"proposal": None, "errors": errors, "tried": tried}


def fingerprint(eid, rec) -> str:
    blob = f"{eid}\n{rec.get('citation', '')}\n{rec.get('claim', '')}"
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()[:16]


def eligible(citation) -> bool:
    cit = " ".join(str(citation or "").split())
    low = cit.lower()
    if any(low.startswith(v) for v in VAGUE_STARTS):
        return False
    if not citation_years(cit):
        return False
    return len(cit) >= 18


def missing_records(enc) -> list[dict]:
    out = []
    for e in enc.get("entries") or []:
        for idx, rec in enumerate(e.get("sources") or []):
            if not str(rec.get("url") or "").strip():
                out.append({
                    "entry": e["id"],
                    "source_index": idx,
                    "record": rec,
                    "fingerprint": fingerprint(e["id"], rec),
                })
    return out


def scan(enc, queue_doc, lookup_fn, *, limit=30, workers=4, day=None, stamp=None):
    """Pure-ish scan: no file writes. Returns (new_queue_doc, stats)."""
    stamp = stamp or now().isoformat()
    day = day or stamp[:10]
    gaps = missing_records(enc)
    gap_fps = {g["fingerprint"] for g in gaps}
    proposals = [p for p in (queue_doc.get("proposals") or [])
                 if p.get("fingerprint") in gap_fps]
    accepted = list(queue_doc.get("accepted") or [])
    checked = {k: v for k, v in (queue_doc.get("checked") or {}).items()
               if k in gap_fps}
    have_prop = {p.get("fingerprint") for p in proposals}
    have_accept = {a.get("fingerprint") for a in accepted}
    pending = [g for g in gaps
               if g["fingerprint"] not in checked
               and g["fingerprint"] not in have_prop
               and g["fingerprint"] not in have_accept
               and eligible(g["record"].get("citation"))]
    batch = pending if not limit else pending[:limit]
    errors = 0
    looked = 0
    found = 0
    failures = []
    if batch:
        with concurrent.futures.ThreadPoolExecutor(
                max_workers=max(1, min(int(workers), len(batch)))) as ex:
            results = list(ex.map(
                lambda g: lookup_fn(g["record"].get("citation")), batch))
        for g, res in zip(batch, results):
            looked += 1
            rec = g["record"]
            prop = (res or {}).get("proposal")
            errs = list((res or {}).get("errors") or [])
            if prop:
                found += 1
                entry = {
                    "fingerprint": g["fingerprint"],
                    "entry": g["entry"],
                    "source_index": g["source_index"],
                    "citation": rec.get("citation", ""),
                    "claim": rec.get("claim", ""),
                    "status": rec.get("status", ""),
                    "proposed_at": stamp,
                    **prop,
                    "verification": (
                        "Metadata identity match only (" + prop["provider"] +
                        "); the work's text was not read and the record's "
                        "status was not changed. Review before --accept."
                    ),
                }
                proposals.append(entry)
                checked[g["fingerprint"]] = {
                    "entry": g["entry"],
                    "citation": str(rec.get("citation", ""))[:180],
                    "at": stamp,
                    "result": "proposed",
                    "provider": prop["provider"],
                    "url": prop["url"],
                }
            elif errs:
                # Do not remember a network failure as a permanent no-match.
                errors += 1
                failures.append({
                    "entry": g["entry"],
                    "citation": str(rec.get("citation", ""))[:160],
                    "errors": errs[:3],
                })
            else:
                checked[g["fingerprint"]] = {
                    "entry": g["entry"],
                    "citation": str(rec.get("citation", ""))[:180],
                    "at": stamp,
                    "result": "no_match",
                    "tried": (res or {}).get("tried") or [],
                }
    doc = {
        "_note": NOTE,
        "generated": day,
        "updated": stamp,
        "missing": len(gaps),
        "checked": checked,
        "pending_lookup": max(0, len(pending) - looked + errors),
        "proposals": proposals,
        "accepted": accepted,
    }
    if failures:
        doc["errors_sample"] = failures[:12]
    stats = {
        "missing": len(gaps),
        "eligible_pending": len(pending),
        "looked_up": looked,
        "proposed": found,
        "errors": errors,
        "pending_lookup": doc["pending_lookup"],
        "pending_review": len(proposals),
        "accepted": len(accepted),
    }
    return doc, stats


def accept_proposals(fps, enc_path=ENC, queue_path=QUEUE):
    """Attach reviewed proposal URLs to matching records, status unchanged."""
    enc_path = pathlib.Path(enc_path)
    queue_path = pathlib.Path(queue_path)
    enc = load(enc_path, None)
    doc = load(queue_path, {"proposals": [], "accepted": [], "checked": {}})
    if not isinstance(enc, dict) or not isinstance(enc.get("entries"), list):
        sys.exit("locator_agent: encyclopedia.json has no entries list")
    before_entries = len(enc["entries"])
    before_records = sum(len(e.get("sources") or []) for e in enc["entries"])
    keys_before = sorted(enc)
    for fp in fps:
        prop = next((p for p in (doc.get("proposals") or [])
                     if p.get("fingerprint") == fp), None)
        if not prop:
            sys.exit(f"locator_agent: no pending proposal {fp!r}")
        entry = next((e for e in enc["entries"]
                      if e.get("id") == prop.get("entry")), None)
        if not entry:
            sys.exit(f"locator_agent: entry {prop.get('entry')!r} not found")
        target = None
        for rec in entry.get("sources") or []:
            if (not str(rec.get("url") or "").strip()
                    and rec.get("citation") == prop.get("citation")
                    and rec.get("claim") == prop.get("claim")
                    and fingerprint(entry["id"], rec) == fp):
                target = rec
                break
        if target is None:
            sys.exit(f"locator_agent: matching source record for {fp!r} no longer exists")
        if not str(prop.get("url") or "").startswith(("https://doi.org/",
                                                      "https://openlibrary.org/")):
            sys.exit(f"locator_agent: refusing unexpected URL {prop.get('url')!r}")
        target["url"] = prop["url"]
        target["locator_from"] = f"locator-agent:{prop.get('provider')}"
        target["identity_verified"] = (
            f"Metadata identity match from {prop.get('provider')}: "
            f"{prop.get('evidence')}. Attached after proposal review; "
            f"the work text was not read and status was not changed."
        )
        doc.setdefault("proposals", []).remove(prop)
        prop = dict(prop)
        prop["accepted_at"] = now().isoformat()
        doc.setdefault("accepted", []).append(prop)
        doc.setdefault("checked", {})[fp] = {
            "entry": entry["id"], "citation": str(prop.get("citation", ""))[:180],
            "at": prop["accepted_at"], "result": "accepted",
            "provider": prop.get("provider"), "url": target["url"],
        }
        print(f"locator_agent: accepted {fp} -> {entry['id']} {target['url']}")
    after_entries = len(enc["entries"])
    after_records = sum(len(e.get("sources") or []) for e in enc["entries"])
    if after_entries != before_entries or after_records != before_records:
        sys.exit("locator_agent: refusing to change entry or record counts")
    if sorted(enc) != keys_before:
        sys.exit("locator_agent: refusing to change encyclopedia top-level keys")
    doc["updated"] = now().isoformat()
    save(enc_path, enc)
    save(queue_path, doc)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1].strip())
    ap.add_argument("--limit", type=int, default=30,
                    help="max new records to look up (0 = all pending)")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--refresh", action="store_true",
                    help="forget checked/no_match state and rescan gaps")
    ap.add_argument("--dry-run", action="store_true", help="report, write nothing")
    ap.add_argument("--accept", action="append", nargs="+", default=[],
                    metavar="FINGERPRINT", help="attach one or more reviewed proposals")
    a = ap.parse_args(argv)
    if a.accept:
        return accept_proposals([x for group in a.accept for x in group])
    enc = load(ENC, {"entries": []})
    qdoc = load(QUEUE, {"proposals": [], "accepted": [], "checked": {}})
    if a.refresh:
        qdoc = {"proposals": [], "accepted": [], "checked": {}}
    gaps = missing_records(enc)
    pending = [g for g in gaps
               if g["fingerprint"] not in (qdoc.get("checked") or {})
               and g["fingerprint"] not in {p.get("fingerprint") for p in qdoc.get("proposals") or []}
               and eligible(g["record"].get("citation"))]
    if a.dry_run:
        print(f"locator_agent: {len(gaps)} missing locators, {len(pending)} "
              f"eligible pending lookup, {len(qdoc.get('proposals') or [])} "
              f"proposals awaiting review")
        return 0
    doc, stats = scan(enc, qdoc, lookup_record, limit=max(0, a.limit),
                      workers=a.workers, day=now().date().isoformat())
    save(QUEUE, doc)
    print(f"locator_agent: {stats['missing']} missing, "
          f"{stats['looked_up']} looked up, {stats['proposed']} proposed, "
          f"{stats['errors']} provider error(s), "
          f"{stats['pending_review']} awaiting review, "
          f"{stats['pending_lookup']} eligible still pending")
    for r in (doc.get("errors_sample") or [])[:3]:
        print(f"  error {r['entry']}: {r['citation'][:70]} -> {r['errors'][0][:100]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
