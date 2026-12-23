#!/usr/bin/env python3
"""record_hosted_image.py - turn a hosted generated frame into a manifest record.

Local ComfyUI is the preferred engine for the simulacrum layer (see
gen_simulacrum.py). When the local GPU is occupied, the same agent-written
prompt in data/simulacrum_prompts.json can be rendered with the hosted
opencode/muse-image-2.0 tool. This script crops that output to the 1152x560
banner, stores it under img/generated/ as PNG, and records the provenance
honestly: model opencode/muse-image-2.0, tool opencode.generate_image, no
invented seed/steps, and the exact prompt/caption from the prompt queue.

It writes an `unchecked` record only; tools/look.py is still what marks the
frame illustrative after opening it and writing what the frame showed.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import pathlib
import struct
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import gen_atmosphere as ga  # noqa: E402  crop_to_banner, OUT_W, OUT_H

PROMPTS = ROOT / "data" / "simulacrum_prompts.json"
MAN = ROOT / "data" / "images.json"
GEN = ROOT / "img" / "generated"
MODEL = "opencode/muse-image-2.0"
NOTE = (
    "GENERATED with opencode/muse-image-2.0 via the opencode.generate_image "
    "tool from an agent-written prompt in data/simulacrum_prompts.json. "
    "Author-owned by construction. Never EXACT. No seed or sampler settings "
    "are claimed: the hosted tool does not expose them. A visible person, "
    "animal, clock, lettering or brand mark is a reject; review with "
    "tools/look.py before it renders."
)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--eid", required=True)
    ap.add_argument("--source", required=True, help="generated file path")
    a = ap.parse_args()
    prompts = json.loads(PROMPTS.read_text(encoding="utf-8")).get("entries") or {}
    spec = prompts.get(a.eid)
    if not spec:
        sys.exit(f"{a.eid}: no prompt in data/simulacrum_prompts.json")
    prompt = str(spec.get("prompt") or "").strip()
    caption = str(spec.get("caption") or "").strip()
    if len(prompt) < 60 or len(caption) < 15:
        sys.exit(f"{a.eid}: prompt or caption is too short")
    src = pathlib.Path(a.source)
    if not src.is_absolute():
        src = ROOT / src
    if not src.exists():
        sys.exit(f"{a.eid}: source image missing: {src}")
    man = json.loads(MAN.read_text(encoding="utf-8"))
    existing = [i for i in man.get("items", [])
                if i.get("for") == "encyclopedia" and i.get("slug") == a.eid
                and i.get("local")]
    if existing:
        sys.exit(f"{a.eid}: already has a local image; refusing to overwrite")
    from PIL import Image
    im = Image.open(src).convert("RGB")
    ow, oh = im.size
    GEN.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha1(src.read_bytes()).hexdigest()[:12]
    dest = GEN / f"{a.eid}-{digest}.png"
    ga.crop_to_banner(src, dest)
    raw = dest.read_bytes()
    if raw[:8] != b"\x89PNG\r\n\x1a\n":
        sys.exit(f"{a.eid}: cropped file is not PNG")
    fw, fh = struct.unpack(">II", raw[16:24])
    rec = {
        "slug": a.eid,
        "for": "encyclopedia",
        "caption": caption,
        "q": "generated simulacrum",
        "must": [],
        "kind": "unchecked",
        "note": NOTE,
        "local": f"img/generated/{dest.name}",
        "src": {
            "title": "Generated on this site: hosted illustration",
            "author": "Generated on this site",
            "licence": "Author-owned. Generated, not a third-party work.",
            "credit": "Generated on this site · Author-owned",
            "page": f"https://www.parasocialize.com/encyclopedia/{a.eid}.html",
        },
        "cached": datetime.date.today().isoformat(),
        "generation": {
            "model": MODEL,
            "tool": "opencode.generate_image",
            "seed": None,
            "steps": None,
            "cfg": None,
            "sampler": "hosted",
            "size": f"{ow}x{oh}",
            "final": f"{fw}x{fh}",
            "prompt": prompt,
            "source": "data/simulacrum_prompts.json",
        },
    }
    before = len(man["items"])
    man["items"].append(rec)
    if len(man["items"]) != before + 1:
        sys.exit("refusing to write: item count moved")
    MAN.write_text(json.dumps(man, ensure_ascii=False, indent=1) + "\n",
                   encoding="utf-8")
    print(f"{a.eid}: recorded {rec['local']} ({ow}x{oh} -> {fw}x{fh}) unchecked")
    print(f"  next: python tools\\look.py {a.eid} illustrative \"<what the frame "
          f"showed>\" --note \"Generated illustration; no people, animals, "
          f"clocks, lettering or marks.\" --apply")
    return 0


if __name__ == "__main__":
    sys.exit(main())
