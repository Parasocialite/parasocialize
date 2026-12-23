#!/usr/bin/env python3
"""test_visual_agent.py - the visual-gap planner and Commons candidate filter.

No network calls: these tests exercise query generation, title/licence/size/
person filtering, scoring invariants and the curated query table against the
real repository data.
"""
from __future__ import annotations

import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import visual_agent as va  # noqa: E402


def ii(**kw):
    """Build a minimal Commons imageinfo payload."""
    em = {}
    if kw.get("licence"):
        em["LicenseShortName"] = {"value": kw["licence"]}
    if kw.get("author"):
        em["Artist"] = {"value": kw["author"]}
    if kw.get("desc"):
        em["ImageDescription"] = {"value": kw["desc"]}
    out = {
        "mime": kw.get("mime", "image/jpeg"),
        "width": kw.get("w", 1600), "height": kw.get("h", 1000),
        "url": kw.get("url", "https://upload.wikimedia.org/example.jpg"),
        "thumburl": kw.get("thumb", "https://upload.wikimedia.org/thumb.jpg"),
        "descriptionurl": kw.get("page", "https://commons.wikimedia.org/wiki/File:Example.jpg"),
        "extmetadata": em,
    }
    return out


def main():
    # --- queries ---------------------------------------------------------
    e = {"id": "the-answer-machine", "title": "The machine that answered back",
         "summary": "A telephone answering machine on a side table."}
    qs = va.generate_queries(e, ["answering machine"])
    assert qs[0] == "answering machine", qs
    assert "answer machine" in qs, qs
    assert len(qs) == len({q.lower() for q in qs}), "queries must be deduped"
    assert va.core_terms(e)[:2] == ["answer", "machine"], va.core_terms(e)

    # --- title / license / person filters --------------------------------
    terms = ["green", "shield", "stamps"]
    assert va.bad_title("File:Green Shield stamps shop.jpg", terms) is False, \
        "needed subject word 'stamps' must be allowed through BAD_TITLE"
    assert va.bad_title("File:Green Shield Bug nymph.jpg", ["green", "shield"]) is True
    assert va.bad_title("File:Example logo.svg", ["example"]) is True
    assert va.bad_title("File:Flag of Somewhere.svg", ["flag"]) is True
    assert va.person_risk("Official portrait of a singer") != []
    assert va.person_risk("A beige answering machine on a side table") == []
    assert va.licence_ok("CC BY-SA 4.0") and va.licence_ok("Public domain")
    assert not va.licence_ok("CC BY-NC 4.0") and not va.licence_ok("Fair use")

    # --- candidate ranking and gates -------------------------------------
    good = va.candidate_from_info(
        "File:Answering machine device.jpg",
        ii(licence="CC BY-SA 4.0", author="A Photographer",
           desc="A beige telephone answering machine on a wooden table."),
        "commons-rest", "answering machine", ["answering", "machine"],
        allow_person=False, strict=["answering", "machine"],
        focus=["answering", "machine"])
    assert good and good["score"] > 0, good
    assert good["licence"] == "CC BY-SA 4.0"
    assert good["source"] == "commons-rest"

    # Wikipedia lead images get a source bonus over an otherwise equal hit.
    wiki = va.candidate_from_info(
        "File:Answering machine device.jpg",
        ii(licence="CC BY-SA 4.0", author="A Photographer",
           desc="A beige telephone answering machine on a wooden table."),
        "wikipedia-pageimage", "answering machine", ["answering", "machine"],
        allow_person=False, strict=["answering", "machine"])
    assert wiki and wiki["score"] > good["score"]

    # Non-free licence and tiny images are refused.
    assert va.candidate_from_info(
        "File:Answering machine.jpg",
        ii(licence="CC BY-NC 4.0", desc="answering machine device"),
        "commons-rest", "answering machine", ["answering", "machine"],
        False) is None
    assert va.candidate_from_info(
        "File:Answering machine.jpg",
        ii(licence="CC BY-SA 4.0", w=320, h=240, desc="answering machine"),
        "commons-rest", "answering machine", ["answering", "machine"],
        False) is None

    # Real-person cue blocks by default; the deliberate override still works.
    portrait = ii(licence="CC BY-SA 4.0",
                  desc="Official portrait of a singer at a microphone")
    assert va.candidate_from_info(
        "File:Singer portrait.jpg", portrait, "commons-rest",
        "singer", ["singer", "portrait"], False) is None
    assert va.candidate_from_info(
        "File:Singer portrait.jpg", portrait, "commons-rest",
        "singer", ["singer", "portrait"], True) is not None

    # A curated must-match must be complete; a focus term must be present.
    assert va.candidate_from_info(
        "File:Shop with Green Shield sign.jpg",
        ii(licence="CC BY-SA 4.0", desc="A shop window with a green shield sign"),
        "commons-rest", "green shield stamps", ["green", "shield", "stamp"],
        False, strict=["green", "shield", "stamp"]) is None, \
        "strict must-terms must all appear in title+description"
    assert va.candidate_from_info(
        "File:River landscape.jpg",
        ii(licence="CC BY-SA 4.0", desc="A quiet river and green fields"),
        "commons-rest", "paleolithic figures", ["paleolithic", "figures", "carved"],
        False, focus=["paleolithic", "figures"]) is None, \
        "a generic title-word match without an entry-id term is refused"

    # --- routes and curated query table ----------------------------------
    assert va.route_for({"id": "x", "kind": "mechanism"}) == "simulacrum"
    assert va.route_for({"id": "some-work", "kind": "work"}) == "photo"
    assert va.route_for({"id": "reality-celebrity", "kind": "person"}) == "simulacrum"

    enc = va.load_enc()
    overrides = va.load_json(va.QUERIES, {})
    assert isinstance(overrides.get("entries"), dict) and overrides["entries"]
    for eid, spec in overrides["entries"].items():
        assert eid in enc, f"visual_queries entry {eid!r} is not in the encyclopedia"
        assert spec.get("queries") and all(isinstance(q, str) and q.strip()
                                           for q in spec["queries"]), eid
        if "must" in spec:
            assert all(isinstance(m, str) and m == m.lower()
                       for m in spec["must"]), eid

    # The queue, when present, is structurally sound.
    q = va.load_json(va.QUEUE, None)
    if q is not None:
        assert isinstance(q.get("entries"), dict), "queue entries must be an object"
        for eid, rec in q["entries"].items():
            assert eid in enc, f"queue entry {eid!r} is not in the encyclopedia"
            for c in rec.get("candidates") or []:
                assert c.get("status") in ("open", "accepted", "rejected"), c
                assert c.get("n") is not None and c.get("file"), c
                if c.get("status") == "accepted":
                    assert c.get("accepted_local"), c

    print("  ok   visual agent: queries, licence/person/size filters, ranking, "
          "curated query table and queue structure hold")
    return 0


if __name__ == "__main__":
    sys.exit(main())
