#!/usr/bin/env python3
"""check_image_pipeline.py - the two image engines are wired to the record.

The site has two image supply lines that did not exist in this form before:

  - tools/image_scout.py stages free Wikimedia Commons candidates and accepts
    one only as an `unchecked` record; tools/look.py is still what turns it
    into `illustrative`/`exact`;
  - tools/gen_simulacrum.py renders agent-written prompts from
    data/simulacrum_prompts.json, and every rendered record keeps the exact
    prompt, seed and caption in data/images.json until look.py reviews it.

image_audit.py holds every image record to what it claims. This gate holds the
two engines to the record: a prompt's rendered record really came from that
prompt, captions in the prompt queue and the manifest agree, accepted scout
candidates point at the file and source page they claim, and no generated
record is ever `exact`. It does not judge the pictures; look.py does.
"""
from __future__ import annotations

import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
PROMPTS = ROOT / "data" / "simulacrum_prompts.json"
MAN = ROOT / "data" / "images.json"
ENC = ROOT / "data" / "encyclopedia.json"
SCOUT = ROOT / "data" / "image_scout.json"
FORBIDDEN = re.compile(r"\b(parasocial|bond|attachment|one-sided)\b", re.I)
sys.stdout.reconfigure(encoding="utf-8")


def load(p):
    try:
        return json.loads(pathlib.Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        sys.exit(f"FAIL: cannot read {p}: {exc}")


def main():
    prompts = load(PROMPTS).get("entries") or {}
    man = load(MAN)
    items = man.get("items") or []
    enc = {e["id"] for e in load(ENC).get("entries") or []}
    scout = load(SCOUT).get("entries") or {}
    failures = []

    by_slug = {}
    for i in items:
        if i.get("for") == "encyclopedia" and i.get("local"):
            by_slug[i["slug"]] = i

    # ---- prompt queue <-> rendered records -------------------------------
    rendered = 0
    for eid, spec in prompts.items():
        if eid not in enc:
            failures.append(f"simulacrum prompt {eid!r} is not an encyclopedia entry")
            continue
        prompt = str(spec.get("prompt") or "").strip()
        caption = str(spec.get("caption") or "").strip()
        if len(prompt) < 60:
            failures.append(f"simulacrum prompt {eid!r} is too short to describe a scene")
        if len(caption) < 15:
            failures.append(f"simulacrum caption {eid!r} is missing or too short")
        if FORBIDDEN.search(caption):
            failures.append(f"simulacrum caption {eid!r} uses story vocabulary instead of describing the frame")
        rec = by_slug.get(eid)
        if not rec:
            continue                    # a prompt waiting to be rendered is a valid queue item
        gen = rec.get("generation") or {}
        if gen.get("source") != "data/simulacrum_prompts.json":
            failures.append(f"{eid}: prompt file has an entry but the manifest image is not from it "
                            f"(source={gen.get('source')!r})")
            continue
        rendered += 1
        if gen.get("prompt") != prompt:
            failures.append(f"{eid}: manifest prompt differs from data/simulacrum_prompts.json")
        if rec.get("caption") != caption:
            failures.append(f"{eid}: manifest caption differs from the prompt queue caption")
        if rec.get("kind") == "exact":
            failures.append(f"{eid}: a generated record claims kind='exact'")
        if not rec.get("local", "").startswith("img/generated/"):
            failures.append(f"{eid}: generated record is not under img/generated/")

    for i in items:
        gen = i.get("generation") or {}
        if gen.get("source") == "data/simulacrum_prompts.json" and i.get("slug") not in prompts:
            failures.append(f"{i.get('slug')}: record cites the prompt queue but has no prompt there")

    # ---- scout queue <-> accepted records --------------------------------
    accepted = 0
    for eid, v in scout.items():
        if not isinstance(v, dict):
            failures.append(f"scout queue {eid!r}: not an object")
            continue
        for c in v.get("candidates") or []:
            if c.get("status") != "accepted":
                continue
            accepted += 1
            rec = by_slug.get(eid)
            if not rec:
                failures.append(f"scout {eid}: accepted candidate {c.get('n')} has no local manifest record")
                continue
            if rec.get("local") != c.get("accepted_local"):
                failures.append(f"scout {eid}: accepted candidate local {c.get('accepted_local')!r} "
                                f"!= manifest local {rec.get('local')!r}")
            src = rec.get("src") or {}
            if src.get("page") != c.get("page"):
                failures.append(f"scout {eid}: manifest source page differs from the accepted candidate")
            if src.get("licence") != c.get("licence"):
                failures.append(f"scout {eid}: manifest licence differs from the accepted candidate")
            if not (ROOT / rec["local"]).exists():
                failures.append(f"scout {eid}: accepted file is missing: {rec['local']}")

    # ---- real-person depiction policy -----------------------------------
    # A sourced photograph whose subject is a real person is marked
    # `depiction: "person"`. It stays on disk as sourced evidence, but the
    # build displaces it from promotional slots and shows it only subdued.
    # Generated art may never carry this mark: no generated people, ever.
    dep_count = 0
    for i in items:
        dep = i.get("depiction")
        if dep is None:
            continue
        slug = i.get("slug")
        if dep != "person":
            failures.append(f"{slug}: unknown depiction {dep!r}")
        if i.get("generation"):
            failures.append(f"{slug}: generated record may not declare a real-person depiction")
        if not i.get("local") or not (ROOT / str(i["local"])).exists():
            failures.append(f"{slug}: real-person record has no local file")
        src = i.get("src")
        if not isinstance(src, dict) or not src.get("page") or not src.get("licence"):
            failures.append(f"{slug}: real-person record lacks a source page/licence")
        dep_count += 1

    # ---- measured coverage -------------------------------------------------
    total = len(enc)
    have = len(by_slug)
    sourced = sum(1 for i in by_slug.values() if not i.get("generation"))
    generated = sum(1 for i in by_slug.values() if i.get("generation"))
    if failures:
        print("FAIL")
        for f in failures:
            print(" ", f)
        return 1
    print(f"ok · image pipeline · {rendered}/{len(prompts)} prompts rendered and matched · "
          f"{accepted} accepted scout candidate(s) matched · "
          f"{dep_count} real-person depiction(s) subdued/displaced · "
          f"encyclopedia {have}/{total} entries with local images "
          f"({sourced} sourced, {generated} generated)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
