# -*- coding: utf-8 -*-
"""test_daily_brief.py - deterministic checks for the grounded daily brief.

No network and no writes. Proves the validation gate rejects a quote that is
not in the fetched excerpt, an invented number, an unknown entry and prose
that drifts outside the supplied source/entries, and accepts a grounded brief.
"""
import copy
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import daily_brief as db  # noqa: E402

ENTRIES = {
    "eliza": {"id": "eliza", "title": "ELIZA", "year": 1966,
              "summary": "An early dialogue program answered like a therapist.",
              "significance": "People confided in a program that only matched patterns."},
    "replika": {"id": "replika", "title": "Replika", "year": 2017,
                "summary": "A companion app designed to be a friend.",
                "significance": "The product sells a relationship-shaped conversation."},
}
SOURCES = [{
    "id": 1, "publisher": "Example News", "title": "AI companion story",
    "url": "https://example.org/story",
    "excerpt": ("People are forming attachments to AI companion apps. "
                "Researchers say the bond can feel real even when the app answers "
                "with a script. The company says 2 million users chat daily. "
                "The article adds that the product markets itself as a friend "
                "available at any hour and that critics worry the design keeps "
                "users returning to the conversation."),
}]
GOOD = {
    "title": "The scripted companion",
    "paragraphs": [
        {"text": ("People are forming attachments to AI companion apps, and "
                  "researchers say the bond can feel real even when the app "
                  "answers with a script."),
         "quote": "People are forming attachments to AI companion apps.",
         "source": 1, "entries": ["eliza", "replika"]},
        {"text": ("The company says 2 million users chat daily with the app, "
                  "which echoes earlier companions designed to answer back."),
         "quote": "The company says 2 million users chat daily.",
         "source": 1, "entries": ["replika"]},
    ],
}


def fail(msg):
    sys.exit("FAIL: " + msg)


def expect_error(brief, needle, label):
    errs = db.validate_brief(brief, SOURCES, set(ENTRIES), ENTRIES)
    if not errs:
        fail(f"{label}: unexpected pass")
    if not any(needle in e for e in errs):
        fail(f"{label}: expected {needle!r}, got {errs}")


def main():
    if db.validate_brief(GOOD, SOURCES, set(ENTRIES), ENTRIES):
        fail("grounded synthetic brief failed: "
             + str(db.validate_brief(GOOD, SOURCES, set(ENTRIES), ENTRIES)))

    bad = copy.deepcopy(GOOD)
    bad["paragraphs"][0]["quote"] = "a sentence that is not in the article"
    expect_error(bad, "not in source", "invented quote")

    bad = copy.deepcopy(GOOD)
    bad["paragraphs"][1]["text"] = (
        "The company says 9 million users chat daily with the app, which echoes "
        "earlier companions designed to answer back.")
    bad["paragraphs"][1]["quote"] = "The company says 2 million users chat daily."
    expect_error(bad, "number '9'", "invented number")

    bad = copy.deepcopy(GOOD)
    bad["paragraphs"][0]["entries"] = ["not-an-entry", "replika"]
    expect_error(bad, "not a candidate", "unknown entry")

    bad = copy.deepcopy(GOOD)
    bad["paragraphs"] = [GOOD["paragraphs"][1]]
    expect_error(bad, "2-5 paragraphs", "too few paragraphs")

    bad = copy.deepcopy(GOOD)
    bad["paragraphs"][1]["text"] = (
        "Quantum magnets on Jupiter rewrote medieval shipping calendars and "
        "changed the weather over distant oceans every winter.")
    bad["paragraphs"][1]["quote"] = "The company says 2 million users chat daily."
    expect_error(bad, "outside-source", "ungrounded prose")

    second = dict(SOURCES[0], id=2, url="https://example.org/second",
                  title="Second source")
    good_doc = {"date": "2026-12-20", "status": "ok",
                "sources": SOURCES + [second], "brief": GOOD}
    if db.validate_stored(good_doc, ENTRIES):
        fail("validate_stored rejected a grounded doc: "
             + str(db.validate_stored(good_doc, ENTRIES)))
    if not db.validate_stored({"date": "2026-12-20", "status": "skipped"}, ENTRIES):
        fail("validate_stored accepted a skipped doc with no reason")
    if db.validate_stored({"date": "2026-12-20", "status": "skipped",
                           "reason": "no model key"}, ENTRIES):
        fail("validate_stored rejected a documented skip")
    print("  ok   brief validation: quote/number/entry/overlap checks and stored status")
    print("\ndaily brief tests hold")


if __name__ == "__main__":
    main()
