# -*- coding: utf-8 -*-
"""test_locator_agent.py - synthetic checks for citation locator proposals.

No network, no repository writes. Proves strict title/author/year matching,
refusals of ambiguous metadata, resumable queue scanning, network errors not
cached as no-match, and --accept attaching a URL without changing status.
"""
import json
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import locator_agent as la  # noqa: E402


def fail(msg):
    sys.exit("FAIL: " + msg)


CIT = ("Cuddy, L., & Ellithorpe, M. E. (2025). 'I was Absolutely Devastated "
       "at This Death': Refining the Conceptualization and Processes of "
       "Parasocial Breakup Distress.")


def cr(title="I was Absolutely Devastated at This Death: Refining the "
              "Conceptualization and Processes of Parasocial Breakup Distress",
       family="Cuddy", year=2025, doi="10.1080/15213269.2025.2554102",
       kind="journal-article", authors=None):
    return {
        "DOI": doi, "title": [title], "type": kind,
        "author": authors if authors is not None else [
            {"given": "L.", "family": family},
            {"given": "M. E.", "family": "Ellithorpe"}],
        "issued": {"date-parts": [[year]]},
    }


def test_matching():
    m = la.match_crossref(CIT, cr())
    if not m or m["provider"] != "crossref":
        fail("valid Crossref match refused")
    if m["url"] != "https://doi.org/10.1080/15213269.2025.2554102":
        fail(f"wrong DOI URL {m['url']!r}")
    if not la.author_matches("de Vries & Gilovich (2015)", "de Vries"):
        fail("particle surname did not match")
    if la.match_crossref(CIT, cr(family="Nobody")) is not None:
        fail("wrong first author accepted")
    if la.match_crossref(CIT, cr(year=2024)) is not None:
        fail("wrong year accepted")
    if la.match_crossref(CIT, cr(title="A different paper entirely about fans")) is not None:
        fail("wrong title accepted")
    if la.match_crossref(CIT, cr(kind="dataset")) is not None:
        fail("dataset accepted as a work")
    if la.match_crossref("Rubin, A. M., McVoy, S. M., & Brannan, D. (1985).",
                         cr(title="Loneliness, parasocial interaction, and local "
                                 "television news viewing", family="Rubin", year=1985,
                            doi="10.1111/j.1468-2958.1985.tb00071.x")) is not None:
        fail("author-year citation without a title was matched")
    if la.match_crossref(CIT, cr(doi="not-a-doi")) is not None:
        fail("invalid DOI accepted")
    m2 = la.match_openlibrary(
        "Jenkins, H. (2006). Convergence Culture: Where Old and New Media Collide.",
        {"key": "/works/OL4292067W", "title": "Convergence Culture",
         "author_name": ["Henry Jenkins"], "first_publish_year": 2006})
    if not m2 or m2["url"] != "https://openlibrary.org/works/OL4292067W":
        fail("valid Open Library match refused")
    if la.match_openlibrary(
            "Jenkins, H. (2006). Convergence Culture.",
            {"key": "/works/OL1W", "title": "Convergence Culture",
             "author_name": ["Henry Jenkins"], "first_publish_year": 2005}) is not None:
        fail("Open Library wrong year accepted")
    if la.match_openlibrary(
            "Jenkins, H. (2006). Convergence Culture.",
            {"key": "/works/OL1W", "title": "Summary of Convergence Culture",
             "author_name": ["Henry Jenkins"], "first_publish_year": 2006}) is not None:
        fail("study guide accepted as the work")
    if la.match_openlibrary(
            "Jenkins, H. (2006). Convergence Culture.",
            {"key": "/works/OL1W", "title": "Convergence Culture",
             "author_name": ["Someone Else"], "first_publish_year": 2006}) is not None:
        fail("wrong book author accepted")


def make_enc():
    return {
        "_note": "test",
        "entries": [
            {"id": "e1", "sources": [
                {"citation": CIT, "claim": "Grief study claim.", "status": "unverified"},
                {"citation": "No source identified yet.", "claim": "gap", "status": "needs-source"},
            ]},
            {"id": "e2", "sources": [
                {"citation": "Already located.", "claim": "x", "status": "unverified",
                 "url": "https://example.org/ok"},
            ]},
        ],
    }


def test_scan_and_accept():
    enc = make_enc()
    calls = []

    def lookup(cit):
        calls.append(cit)
        if cit.startswith("Cuddy"):
            return {"proposal": {
                "provider": "crossref",
                "url": "https://doi.org/10.1080/15213269.2025.2554102",
                "identifier": "10.1080/15213269.2025.2554102",
                "matched_title": "I was Absolutely Devastated at This Death",
                "matched_authors": ["L. Cuddy", "M. E. Ellithorpe"],
                "matched_year": 2025, "type": "journal-article",
                "score": 1.0, "evidence": "synthetic match"},
                "errors": [], "tried": ["crossref"]}
        return {"proposal": None, "errors": [], "tried": ["crossref", "openlibrary"]}

    doc, stats = la.scan(enc, {"proposals": [], "accepted": [], "checked": {}},
                         lookup, limit=10, workers=1, stamp="2026-12-20T12:00:00+00:00")
    if stats["missing"] != 2 or stats["looked_up"] != 1 or stats["proposed"] != 1:
        fail(f"scan stats wrong: {stats}")
    if len(calls) != 1:
        fail("vague no-year citation was queried")
    if len(doc["proposals"]) != 1 or len(doc["checked"]) != 1:
        fail("proposal/checked not recorded")
    again, stats2 = la.scan(enc, doc, lookup, limit=10, workers=1,
                            stamp="2026-12-20T12:01:00+00:00")
    if stats2["looked_up"] != 0 or len(again["proposals"]) != 1:
        fail("rescan repeated checked work")
    # A provider failure must not be remembered as no_match.
    errdoc, stat3 = la.scan(
        enc, {"proposals": [], "accepted": [], "checked": {}},
        lambda cit: {"proposal": None, "errors": ["crossref: timeout"],
                     "tried": ["crossref"]},
        limit=10, workers=1, stamp="2026-12-20T12:02:00+00:00")
    if stat3["errors"] != 1 or errdoc["checked"]:
        fail("provider error cached as no-match")

    with tempfile.TemporaryDirectory() as td:
        td = pathlib.Path(td)
        encp, qup = td / "enc.json", td / "queue.json"
        encp.write_text(json.dumps(enc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        qup.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        fp = doc["proposals"][0]["fingerprint"]
        rc = la.accept_proposals([fp], encp, qup)
        if rc != 0:
            fail("accept returned nonzero")
        out = json.loads(encp.read_text(encoding="utf-8"))
        rec = out["entries"][0]["sources"][0]
        if rec.get("url") != "https://doi.org/10.1080/15213269.2025.2554102":
            fail("accept did not attach URL")
        if rec.get("status") != "unverified":
            fail("accept changed source status")
        if "locator-agent:crossref" != rec.get("locator_from"):
            fail("locator_from missing")
        if len(out["entries"]) != 2 or sorted(out) != ["_note", "entries"]:
            fail("accept changed encyclopedia shape")
        qout = json.loads(qup.read_text(encoding="utf-8"))
        if qout["proposals"] or len(qout["accepted"]) != 1:
            fail("accepted proposal not moved")
        if qout["accepted"][0].get("accepted_at") is None:
            fail("accepted proposal has no timestamp")
        try:
            la.accept_proposals([fp], encp, qup)
        except SystemExit:
            pass
        else:
            fail("re-accepting a completed proposal did not refuse")


def main():
    test_matching()
    test_scan_and_accept()
    print("  ok   locator matching: title/author/year strict; ambiguous or wrong metadata refused")
    print("  ok   locator queue: resumable, network errors retried, accept attaches URL only")
    print("\nlocator agent tests hold")


if __name__ == "__main__":
    main()
