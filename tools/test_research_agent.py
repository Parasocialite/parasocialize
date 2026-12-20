# -*- coding: utf-8 -*-
"""test_research_agent.py - synthetic checks for the research drafting agent.

No network, no writes. Proves a grounded candidate passes check_candidate and
expand.validate, and that bad quote/number/duplicate id/shelf/relation cases
are refused.
"""
import copy
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import research_agent as ra  # noqa: E402

ENC = json.loads((ROOT / "data" / "encyclopedia.json").read_text(encoding="utf-8"))
TAX = json.loads((ROOT / "data" / "taxonomy.json").read_text(encoding="utf-8"))
SOURCES = [{
    "id": 1, "publisher": "Wikipedia", "title": "Example Theatre",
    "url": "https://en.wikipedia.org/wiki/Example_Theatre",
    "excerpt": ("In 2024 the Example Theatre staged a fan night for a long-running play. "
                "Audiences queued for hours to meet performers and exchange letters with the cast. "
                "The theatre said 2500 people attended the evening. Fans copied lines from the "
                "script and brought old programmes for signatures after the show."),
}]
CAND = {
    "id": "test-research-entry", "title": "The queue at the stage door",
    "year": 2024, "kind": "event", "medium": ["stage"], "shelf": "idol",
    "fits": ("The audience built a one-sided tie to performers whose finished stage work "
             "they queued to see and whose signatures they kept; this meets the idol shelf "
             "test and not a played role, because the actors appeared as themselves."),
    "summary": ("In 2024 an Example Theatre fan night drew audiences who queued for hours "
                "to meet performers and brought old programmes for signatures."),
    "significance": (
        "**The stage door made the distance visible.** In 2024 the Example Theatre staged a "
        "fan night for a long-running play. Audiences queued for hours to meet performers "
        "and exchange letters with the cast. Fans copied lines from the script and brought "
        "old programmes for signatures after the show. The theatre said 2500 people "
        "attended the evening, which shows how many people wanted a brief meeting with the "
        "people whose finished work they had watched.\n\n"
        "**The audience kept a trace of the performance.** Fans copied lines from the script "
        "and brought old programmes for signatures after the show. The queue was for a "
        "finished play and a cast whose stage work already existed before the audience "
        "arrived; the printed programme gave them something to carry home."),
    "sources": [{"source": 1,
                 "claim": ("2024 Example Theatre fan night; audiences queued for hours to "
                           "meet performers; 2500 attendees; old programmes signed."),
                 "quote": "Audiences queued for hours to meet performers"}],
    "relations": [{"type": "depicts", "to": "parasocial-interaction"}],
}


def fail(msg):
    sys.exit("FAIL: " + msg)


def bad(mutate, needle, label):
    c = copy.deepcopy(CAND)
    mutate(c)
    res, errs = ra.check_candidate(c, SOURCES, ENC, TAX)
    if res:
        fail(f"{label}: unexpectedly passed")
    if not any(needle in e for e in errs):
        fail(f"{label}: expected {needle!r}, got {errs}")


def main():
    res, errs = ra.check_candidate(CAND, SOURCES, ENC, TAX)
    if not res:
        fail("valid synthetic candidate failed: " + str(errs))
    if errs:
        fail("valid synthetic candidate returned errors: " + str(errs))
    prepared, evidence = res
    if prepared["fits_verified"] is not False or prepared["sources"][0]["status"] != "retrievable":
        fail("prepared fields wrong")
    import expand
    probs = expand.validate({"entries": [prepared]}, ENC, TAX)
    if not any("fits" in p and "human" in p for p in probs):
        fail("unsigned shelf draft should be refused by expand.validate")
    signed = dict(prepared, fits_verified=True)
    if expand.validate({"entries": [signed]}, ENC, TAX):
        fail("signed draft should pass expand.validate")

    bad(lambda c: c["sources"][0].update(quote="This sentence is not in the fetched source."),
        "not in the fetched excerpt", "invented quote")
    bad(lambda c: c["summary"].update() if False else c.update(
        summary="In 1999 an Example Theatre event drew an audience of 9999 people."),
        "number", "invented number")
    bad(lambda c: c.update(id="ai-companion"), "already exists", "duplicate id")
    bad(lambda c: c.update(shelf="not-a-shelf"), "not a taxonomy", "bad shelf")
    bad(lambda c: c.update(year=2025), "year 2025", "year not in source")
    bad(lambda c: c.update(relations=[{"type": "preceded", "to": "parasocial-interaction"}]),
        "contradicts year", "bad chronology")
    bad(lambda c: c.update(medium=["cooking"]), "medium", "bad medium")
    if not ra.is_covered("Eliza", ENC["entries"]):
        fail("is_covered missed an existing entry")
    if ra.is_covered("A completely new topic title", ENC["entries"]):
        fail("is_covered blocked a new topic")
    print("  ok   research candidate validation: grounded pass; quote/number/id/shelf/year/relation refused")
    print("\nresearch agent tests hold")


if __name__ == "__main__":
    main()
