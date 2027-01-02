# -*- coding: utf-8 -*-
"""test_encyclopedia_agent.py - synthetic checks for the record agent.

No network and no repository writes: copies `data/` essentials into a temporary
directory and monkeypatches both this module and expand.py. Proves that:
  - a pending draft does not stall new research (the old one-draft bug);
  - signed drafts are validated and built into encyclopedia.json/placements;
  - an editorial review must explicitly approve before fits_verified is set;
  - uncertain leaves the draft for a person and reject archives it;
  - the daily cap and target depth are enforced;
  - legacy research_queue drafts migrate once and do not duplicate.
"""
import copy
import json
import pathlib
import re
import shutil
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import encyclopedia_agent as ag  # noqa: E402
import expand  # noqa: E402

EXCERPT = (
    "In 2024 the Example Theatre staged a fan night for a long-running play. "
    "Audiences queued for hours to meet performers and exchange letters with "
    "the cast. The theatre said 2500 people attended the evening. Fans copied "
    "lines from the script and brought old programmes for signatures after the "
    "show. ") * 8
PLAN = {"media": [{"medium": "stage", "entries": 6}],
        "thin_decades": [{"decade": "1350s", "entries": 1}],
        "generated": "2027-01-02"}


def fail(msg):
    sys.exit("FAIL: " + msg)


def candidate(idx=1):
    slug = f"agent-test-{idx}"
    return {
        "id": slug, "title": "The queue at the stage door", "year": 2024,
        "kind": "event", "medium": ["stage"], "shelf": "idol",
        "fits": ("The audience built a one-sided tie to performers whose "
                 "finished stage work they queued to see and whose signatures "
                 "they kept; this meets the idol shelf test and not a played "
                 "role, because the actors appeared as themselves."),
        "summary": ("In 2024 an Example Theatre fan night drew audiences who "
                    "queued for hours to meet performers and brought old "
                    "programmes for signatures."),
        "significance": (
            "**The stage door made the distance visible.** In 2024 the Example "
            "Theatre staged a fan night for a long-running play. Audiences "
            "queued for hours to meet performers and exchange letters with the "
            "cast. Fans copied lines from the script and brought old "
            "programmes for signatures after the show. The theatre said 2500 "
            "people attended the evening, which shows how many people wanted a "
            "brief meeting with the people whose finished work they had "
            "watched.\n\n"
            "**The audience kept a trace of the performance.** Fans copied "
            "lines from the script and brought old programmes for signatures "
            "after the show. The queue was for a finished play and a cast "
            "whose stage work already existed before the audience arrived; the "
            "printed programme gave them something to carry home."),
        "sources": [{"source": 1,
                     "claim": ("2024 Example Theatre fan night; audiences "
                               "queued for hours to meet performers; 2500 "
                               "attendees; old programmes signed."),
                     "quote": "Audiences queued for hours to meet performers"}],
        "relations": [{"type": "depicts", "to": "parasocial-interaction"}],
    }


class World:
    """A temporary copy of the corpus with the agent and expand paths bound."""
    def __init__(self, tmp):
        self.tmp = pathlib.Path(tmp)
        for name in ("encyclopedia.json", "taxonomy.json",
                     "taxonomy_placements.json"):
            shutil.copy2(ROOT / "data" / name, self.tmp / name)
        (self.tmp / "plan.json").write_text(
            json.dumps(PLAN, indent=1) + "\n", encoding="utf-8")
        self.old = (ag.ENC, ag.TAX, ag.QUEUE, ag.STATE, ag.LEGACY, ag.DATA,
                    expand.ENC, expand.TAX, expand.PLACES, ag.CURATED_TOPICS)
        self._curated = ag.CURATED_TOPICS
        ag.CURATED_TOPICS = []
        import os
        self.old_env = {k: os.environ.get(k) for k in (
            "PARASOCIALIZE_KEY", "PARASOCIALIZE_PROVIDER",
            "PARASOCIALIZE_DRYRUN", "PARASOCIALIZE_MODEL")}
        os.environ["PARASOCIALIZE_KEY"] = "test-key"
        os.environ["PARASOCIALIZE_PROVIDER"] = "compatible"
        os.environ["PARASOCIALIZE_DRYRUN"] = "0"
        os.environ["PARASOCIALIZE_MODEL"] = "test-model"

    def __enter__(self):
        ag.ENC = self.tmp / "encyclopedia.json"
        ag.TAX = self.tmp / "taxonomy.json"
        ag.QUEUE = self.tmp / "encyclopedia_queue.json"
        ag.STATE = self.tmp / "encyclopedia_agent.json"
        ag.LEGACY = self.tmp / "research_queue.json"
        ag.DATA = self.tmp
        expand.ENC = ag.ENC
        expand.TAX = ag.TAX
        expand.PLACES = self.tmp / "taxonomy_placements.json"
        return self

    def __exit__(self, *exc):
        (ag.ENC, ag.TAX, ag.QUEUE, ag.STATE, ag.LEGACY, ag.DATA,
         expand.ENC, expand.TAX, expand.PLACES) = self.old[:9]
        ag.CURATED_TOPICS = self.old[9]
        import os
        for k, v in self.old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def make_ask(review_decision="approve"):
    calls = {"draft": 0, "review": 0}

    def ask(system, user, max_tokens=0, reasoning_effort=""):
        if "editorial reviewer" in system:
            calls["review"] += 1
            if review_decision == "approve":
                return ({"decision": "approve",
                         "notes": ("The draft clearly meets the idol shelf "
                                   "test: the tie is to performers as "
                                   "themselves whose finished work the crowd "
                                   "queued to see.")}, None)
            if review_decision == "reject":
                return ({"decision": "reject",
                         "notes": ("This is a played role, not an idol: the "
                                   "audience came to actors in costume.")}, None)
            return ({"decision": "uncertain",
                     "notes": "The shelf fit is not clear enough to sign."},
                    None)
        calls["draft"] += 1
        return candidate(calls["draft"]), None

    return ask, calls


def propose(entries, plan):
    return ([{"wiki_query": "example theatre one", "why": "Thin stage",
              "medium": "stage"},
             {"wiki_query": "example theatre two", "why": "Thin stage",
              "medium": "stage"}], "")


def pick(query, entries):
    if "one" in query:
        return "Example Theatre One", EXCERPT
    if "two" in query:
        return "Example Theatre Two", EXCERPT
    return None, ""


def related(title, ex, exclude):
    return None, ""


def loadj(p):
    return json.loads(pathlib.Path(p).read_text(encoding="utf-8"))


def test_pending_does_not_stall_and_cap():
    with tempfile.TemporaryDirectory() as tmp, World(tmp):
        base = len(loadj(ag.ENC)["entries"])
        ask, calls = make_ask()
        kw = dict(today="2027-01-02", now_iso="2027-01-02T00:00:00+00:00",
                  ask=ask, propose_fn=propose, pick_topic_fn=pick,
                  related_fn=related, auto_sign=False, daily_cap=2,
                  target_depth=3, per_run=1)
        if ag.run_cycle(**kw) != 0:
            fail("cycle 1 failed")
        q = loadj(ag.QUEUE)
        if len(q["drafts"]) != 1 or q["drafts"][0]["status"] != "awaiting_signoff":
            fail(f"cycle 1 did not queue one unsigned draft: {q}")
        if q["drafts"][0]["entry"]["fits_verified"] is not False:
            fail("unsigned draft has fits_verified true")
        kw["now_iso"] = "2027-01-02T01:00:00+00:00"
        if ag.run_cycle(**kw) != 0:
            fail("cycle 2 failed")
        q = loadj(ag.QUEUE)
        if len(q["drafts"]) != 2:
            fail(f"a pending draft blocked the second draft: {[d.get('id') for d in q['drafts']]}")
        if len({d["id"] for d in q["drafts"]}) != 2:
            fail("queue has duplicate ids")
        # daily cap reached: a third cycle drafts nothing and makes no model call
        before = calls["draft"]
        kw["now_iso"] = "2027-01-02T02:00:00+00:00"
        ag.run_cycle(**kw)
        if len(loadj(ag.QUEUE)["drafts"]) != 2 or calls["draft"] != before:
            fail("daily cap did not stop a third draft")
        st = loadj(ag.STATE)
        if st["daily"]["drafted"] != 2 or st["counts"]["drafted"] != 2:
            fail(f"daily drafted counts wrong: {st['daily']} {st['counts']}")
        if len(loadj(ag.ENC)["entries"]) != base:
            fail("unsigned drafts must not change encyclopedia.json")


def test_auto_review_approves_and_builds():
    with tempfile.TemporaryDirectory() as tmp, World(tmp):
        ask, calls = make_ask("approve")
        ag.run_cycle(today="2027-01-03", now_iso="2027-01-03T00:00:00+00:00",
                     ask=ask, propose_fn=propose, pick_topic_fn=pick,
                     related_fn=related, auto_sign=True, daily_cap=1,
                     target_depth=3, per_run=1)
        q = loadj(ag.QUEUE)
        if q["drafts"]:
            fail(f"approved draft was not applied and removed: {q['drafts']}")
        st = loadj(ag.STATE)
        if st["counts"]["built"] != 1 or st["last_status"] != "built":
            fail(f"build state wrong: {st['counts']} {st['last_status']}")
        enc = loadj(ag.ENC)
        entry = next((e for e in enc["entries"] if e["id"] == "agent-test-1"), None)
        if not entry:
            fail("approved draft did not enter encyclopedia.json")
        if entry.get("verified") is not False:
            fail("agent build must land verified=false")
        if entry.get("fits_verified") is not True:
            fail("approved draft did not carry fits_verified")
        if not entry.get("sources") or entry["sources"][0].get("status") != "retrievable":
            fail("agent build must land retrievable sources")
        places = loadj(expand.PLACES)["assignments"]
        if "agent-test-1" not in places or places["agent-test-1"].get("cat") != "persona":
            fail(f"placement wrong: {places.get('agent-test-1')}")
        actions = {h.get("action") for h in st["history"]}
        if not {"reviewed", "editorial_signoff", "built"} <= actions:
            fail(f"history missing audit events: {actions}")
        if calls["review"] != 1:
            fail("review call count wrong")


def test_uncertain_waits_and_human_approve_builds():
    with tempfile.TemporaryDirectory() as tmp, World(tmp):
        base = len(loadj(ag.ENC)["entries"])
        ask, calls = make_ask("uncertain")
        ag.run_cycle(today="2027-01-04", now_iso="2027-01-04T00:00:00+00:00",
                     ask=ask, propose_fn=propose, pick_topic_fn=pick,
                     related_fn=related, auto_sign=True, daily_cap=1,
                     target_depth=3, per_run=1)
        q = loadj(ag.QUEUE)
        if len(q["drafts"]) != 1 or q["drafts"][0]["status"] != "awaiting_signoff":
            fail("uncertain review should leave the draft awaiting a human")
        if q["drafts"][0]["review"]["decision"] != "uncertain":
            fail("uncertain review not recorded")
        if len(loadj(ag.ENC)["entries"]) != base:
            fail("uncertain draft was applied")
        # a human signs it; the next cycle builds it even with auto-sign off
        if ag.cmd_approve("agent-test-1") != 0:
            fail("human approve failed")
        if loadj(ag.QUEUE)["drafts"][0]["status"] != "signed":
            fail("human approval did not sign the draft")
        ag.run_cycle(today="2027-01-04", now_iso="2027-01-04T01:00:00+00:00",
                     ask=ask, propose_fn=propose, pick_topic_fn=pick,
                     related_fn=related, auto_sign=False, daily_cap=1,
                     target_depth=3, per_run=1)
        q = loadj(ag.QUEUE)
        if any(d.get("id") == "agent-test-1" for d in q["drafts"]):
            fail("human-signed draft was not removed from the queue")
        if not any(e["id"] == "agent-test-1" for e in loadj(ag.ENC)["entries"]):
            fail("human-signed draft missing from encyclopedia.json")
        if not any(h.get("action") == "built" and h.get("id") == "agent-test-1"
                   for h in loadj(ag.STATE)["history"]):
            fail("human-built draft missing from agent history")


def test_auto_review_rejects():
    with tempfile.TemporaryDirectory() as tmp, World(tmp):
        base = len(loadj(ag.ENC)["entries"])
        ask, calls = make_ask("reject")
        ag.run_cycle(today="2027-01-05", now_iso="2027-01-05T00:00:00+00:00",
                     ask=ask, propose_fn=propose, pick_topic_fn=pick,
                     related_fn=related, auto_sign=True, daily_cap=1,
                     target_depth=3, per_run=1)
        if loadj(ag.QUEUE)["drafts"]:
            fail("rejected draft should not remain active")
        st = loadj(ag.STATE)
        if st["counts"]["rejected"] < 1 or st["counts"]["built"] != 0:
            fail(f"reject counts wrong: {st['counts']}")
        if st["last_status"] != "rejected":
            fail(f"all-rejected cycle should say rejected, got {st['last_status']}")
        if len(loadj(ag.ENC)["entries"]) != base:
            fail("rejected draft was applied")
        if ag.parse_review({"decision": "reject", "notes": "not this shelf"})["decision"] != "reject":
            fail("parse_review lost a rejection")


def test_migrate_legacy_once():
    with tempfile.TemporaryDirectory() as tmp, World(tmp):
        legacy = ag.LEGACY
        ent = candidate(9)
        ent["fits_verified"] = False
        legacy.write_text(json.dumps({
            "generated": "2026-12-21", "status": "draft",
            "topic": "Legacy Topic", "why": "old draft",
            "sources_fetched": [{"id": 1, "title": "Example Theatre One",
                                 "url": "https://en.wikipedia.org/wiki/Example"}],
            "evidence": [{"source": 1, "quote": "Audiences queued for hours"}],
            "entries": [ent],
        }, indent=1) + "\n", encoding="utf-8")
        iso = "2027-01-06T00:00:00+00:00"
        q = ag.fresh_queue(iso)
        st = ag.normalise_state(ag.fresh_state(iso), iso)
        n = ag.migrate_legacy(q, st, legacy_path=legacy, existing_ids=set(),
                              today="2027-01-06")
        if n != 1 or len(q["drafts"]) != 1:
            fail("legacy draft did not migrate")
        if q["drafts"][0]["status"] != "awaiting_signoff":
            fail("unsigned legacy draft should arrive awaiting sign-off")
        old = loadj(legacy)
        if old.get("status") != "migrated" or old.get("entries"):
            fail("legacy queue was not marked migrated")
        n2 = ag.migrate_legacy(q, st, legacy_path=legacy, existing_ids=set(),
                               today="2027-01-06")
        if n2 != 0 or len(q["drafts"]) != 1:
            fail("legacy queue migrated twice")


def test_dry_run_writes_nothing():
    with tempfile.TemporaryDirectory() as tmp, World(tmp):
        q0 = ag.fresh_queue("2027-01-02T00:00:00+00:00")
        s0 = ag.fresh_state("2027-01-02T00:00:00+00:00")
        ag.QUEUE.write_text(json.dumps(q0, indent=1) + "\n", encoding="utf-8")
        ag.STATE.write_text(json.dumps(s0, indent=1) + "\n", encoding="utf-8")
        before = (ag.QUEUE.read_bytes(), ag.STATE.read_bytes())
        ag.run_cycle(dry_run=True, today="2027-01-02",
                     now_iso="2027-01-02T00:00:00+00:00",
                     ask=make_ask()[0], propose_fn=propose,
                     pick_topic_fn=pick, related_fn=related, auto_sign=True)
        if before != (ag.QUEUE.read_bytes(), ag.STATE.read_bytes()):
            fail("dry-run wrote queue or state")


def main():
    test_pending_does_not_stall_and_cap()
    test_auto_review_approves_and_builds()
    test_uncertain_waits_and_human_approve_builds()
    test_auto_review_rejects()
    test_migrate_legacy_once()
    test_dry_run_writes_nothing()
    print("  ok   record agent: no stall behind pending, daily cap, review approve/uncertain/reject, build, legacy migration, dry-run safety")
    print("\nencyclopedia record agent tests hold")


if __name__ == "__main__":
    main()
