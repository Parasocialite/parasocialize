#!/usr/bin/env python3
"""gen_simulacrum.py - build the generative simulacrum layer for the encyclopedia.

The visual layer had two holes. Sourced photographs cover the people and works
that have a free, truthful image; they can never cover a mechanism, a term, a
feeling, or an evening in someone's room. The old `gen_atmosphere.py` filled
some of those with empty weather - minimal gradients the review kept because
they asserted nothing - and the result was a front page with almost no pictures.

A simulacrum is the honest answer when there is no photograph: an imagined,
unpeopled scene tied to the entry's own subject, labelled as generated on the
record and never as evidence of a person, place or event. The prompt is
written per entry by the agent and kept in `data/simulacrum_prompts.json` so it
is reviewable, deterministic and reusable - not invented inside the renderer.
This script only renders prompts that already exist.

    python tools\\gen_simulacrum.py --report
    python tools\\gen_simulacrum.py --ids shrlu,dear-kitty --apply

Each frame is rendered locally with FLUX.1-schnell through ComfyUI
(tools\\comfyui.ps1), saved as a PNG under img/generated/, and recorded in
data/images.json as `kind: "unchecked"`. It becomes `illustrative` only when
tools/look.py opens the file and writes what the frame showed. A visible human
figure, animal, clock, lettering or brand mark means the frame is rejected
(withdraw_image.py) or the prompt is revised, never shipped.

Local only, like the old atmosphere script: GitHub Actions has no GPU.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import re
import sys
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
import gen_atmosphere as ga  # graph_for, api, crop_to_banner, OUT_W, OUT_H

PROMPTS = ROOT / "data" / "simulacrum_prompts.json"
ENC = ROOT / "data" / "encyclopedia.json"
MAN = ROOT / "data" / "images.json"
GEN = ROOT / "img" / "generated"
LEGACY_COMFY_OUT = pathlib.Path(
    r"C:\Users\paras\ComfyUI-Installs\ComfyUI (4)\ComfyUI\output")
BASE = "http://127.0.0.1:8188"


def comfy_output_dir():
    """Where ComfyUI writes SaveImage output.

    Comfy Desktop's install path, port-forwarded instance and output folder
    move with each install. The running server reports its own
    `--output-directory` in /system_stats, so ask it first, then try the
    environment override and the known Desktop/legacy folders.
    """
    candidates = []
    env = os.environ.get("PARASOCIALIZE_COMFY_OUTPUT", "").strip()
    if env:
        candidates.append(pathlib.Path(env))
    try:
        stats = ga.api("/system_stats")
        argv = (stats.get("system") or {}).get("argv") or []
        for i, arg in enumerate(argv):
            if arg == "--output-directory" and i + 1 < len(argv):
                candidates.insert(0, pathlib.Path(argv[i + 1]))
    except Exception:
        pass
    candidates.extend([
        pathlib.Path(r"C:\Users\paras\Videos\Comfy\output"),
        LEGACY_COMFY_OUT,
    ])
    for c in candidates:
        if c.is_dir():
            return c
    return candidates[0]
STYLE_NOTE = ("GENERATED with FLUX.1-schnell from an agent-written prompt in "
              "data/simulacrum_prompts.json. Author-owned by construction. "
              "Never EXACT. A visible person, animal, clock or lettering is a "
              "reject; review with tools/look.py before it renders.")
FORBIDDEN_CAPTION = re.compile(r"\b(parasocial|bond|attachment|one-sided)\b",
                               re.I)


def load(p, default):
    try:
        return json.loads(pathlib.Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n",
                    encoding="utf-8")


def seed_for(eid, prompt):
    return 20261220 + int(hashlib.sha1(
        (eid + "|" + prompt).encode()).hexdigest()[:6], 16) % 100000


def target_list(ids=None, limit=None):
    prompts = (load(PROMPTS, {}).get("entries") or {})
    enc = {e["id"]: e for e in load(ENC, {"entries": []}).get("entries", [])}
    man = load(MAN, {"items": []})
    by = {}
    for i in man["items"]:
        if i.get("for") == "encyclopedia":
            by.setdefault(i.get("slug"), []).append(i)
    out, skipped = [], []
    pool = ids if ids else list(prompts)
    for eid in pool:
        spec = prompts.get(eid)
        if eid not in enc:
            skipped.append((eid, "not an encyclopedia entry"))
            continue
        if not spec or not str(spec.get("prompt") or "").strip():
            skipped.append((eid, "no prompt in data/simulacrum_prompts.json"))
            continue
        if FORBIDDEN_CAPTION.search(str(spec.get("caption") or "")):
            skipped.append((eid, "caption uses story vocabulary instead of "
                                 "describing the frame"))
            continue
        recs = by.get(eid, [])
        if any(r.get("local") for r in recs):
            skipped.append((eid, "already has a local image"))
            continue
        replaceable = [r for r in recs
                       if r.get("kind") == "withheld" and not r.get("local")
                       and r.get("generation")]
        if recs and len(replaceable) != len(recs):
            skipped.append((eid, "has a non-generated record; not replacing"))
            continue
        out.append((eid, spec, replaceable))
    if limit is not None:
        out = out[:limit]
    return out, skipped, enc


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--ids", default="")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    ids = [x.strip() for x in a.ids.split(",") if x.strip()]
    if a.report and not a.apply:
        targets, skipped, _ = target_list(ids or None, a.limit)
        print(f"{len(targets)} prompt(s) ready to render")
        for eid, spec, repl in targets:
            print(f"  {eid}  seed={seed_for(eid, spec['prompt'])}  "
                  f"{spec['prompt'][:90]}...")
        for eid, why in skipped:
            print(f"  SKIP {eid}: {why}")
        return 0
    if not a.apply:
        ap.error("pass --apply to render (this starts GPU work and writes "
                 "to data/images.json); use --report to inspect first")
    targets, skipped, enc = target_list(ids or None, a.limit)
    for eid, why in skipped:
        print(f"SKIP {eid}: {why}")
    if not targets:
        print("nothing to render")
        return 1
    try:
        stats = ga.api("/system_stats")
    except Exception as exc:
        sys.exit(f"ComfyUI is not responding at {BASE}: {exc}. "
                 f"Start it with tools\\comfyui.ps1 first.")
    print(f"ComfyUI up; rendering {len(targets)} frame(s)")
    out_root = comfy_output_dir()
    print(f"ComfyUI output directory: {out_root}")
    GEN.mkdir(parents=True, exist_ok=True)
    man = load(MAN, {"items": []})
    made, failed = [], []
    for k, (eid, spec, replaceable) in enumerate(targets, 1):
        prompt = spec["prompt"].strip()
        caption = spec["caption"].strip()
        seed = seed_for(eid, prompt)
        print(f"[{k}/{len(targets)}] {eid}  seed={seed}")
        try:
            r = ga.api("/prompt", {"prompt": ga.graph_for(prompt, seed),
                                   "client_id": "parasocialize-simulacrum"})
        except urllib.error.HTTPError as exc:
            print(f"  REJECTED {exc.code}: {exc.read()[:300]!r}")
            failed.append(eid)
            continue
        pid = r["prompt_id"]
        t0 = time.time()
        got = None
        while time.time() - t0 < 420:
            time.sleep(0.5)
            h = ga.api(f"/history/{pid}")
            if pid in h:
                for _node, o in h[pid].get("outputs", {}).items():
                    for im in o.get("images", []):
                        got = im
                break
        if not got:
            print("  timed out")
            failed.append(eid)
            continue
        local = out_root / got.get("subfolder", "") / got["filename"]
        if not local.exists():
            print(f"  rendered but output missing at {local}")
            failed.append(eid)
            continue
        digest = hashlib.sha1(local.read_bytes()).hexdigest()[:12]
        name = f"{eid}-{digest}.png"
        dest = GEN / name
        ga.crop_to_banner(local, dest)
        try:
            from PIL import Image
            iw, ih = Image.open(dest).size
        except Exception:
            iw, ih = ga.OUT_W, ga.OUT_H
        rec = {
            "slug": eid,
            "for": "encyclopedia",
            "caption": caption,
            "q": "generated simulacrum",
            "must": [],
            "kind": "unchecked",
            "note": STYLE_NOTE,
            "local": f"img/generated/{name}",
            "src": {
                "title": "Generated on this site: FLUX.1-schnell illustration",
                "author": "Generated on this site",
                "licence": "Author-owned. Generated, not a third-party work.",
                "credit": "Generated on this site · Author-owned",
                "page": ("https://www.parasocialize.com/encyclopedia/"
                         + eid + ".html"),
            },
            "generation": {
                "model": "flux1-schnell-fp8.safetensors",
                "seed": seed, "steps": 4, "cfg": 1.0,
                "sampler": "euler/simple",
                "size": f"{ga.OUT_W}x{ga.OUT_H}",
                "final": f"{iw}x{ih}",
                "prompt": prompt,
                "source": "data/simulacrum_prompts.json",
            },
        }
        before_keys = set(man)
        n_before = len(man["items"])
        if replaceable:
            man["items"] = [i for i in man["items"] if i not in replaceable]
        man["items"].append(rec)
        if set(man) != before_keys or \
                len(man["items"]) != n_before - len(replaceable) + 1:
            sys.exit("refusing to write: images.json keys or count moved")
        save(MAN, man)
        made.append((eid, name, dest.stat().st_size // 1024, seed))
        print(f"  -> img/generated/{name}  {dest.stat().st_size // 1024} KB  "
              f"{int(time.time() - t0)}s  ({iw}x{ih}) unchecked")
    print(f"\nrendered {len(made)}, failed {len(failed)}")
    for eid, name, kb, seed in made:
        print(f"  {eid:<30} img/generated/{name}  {kb} KB")
    if failed:
        print("  failed:", ", ".join(failed))
    if made:
        print("\nNext: open the frames, then for each keeper run")
        print("  python tools\\look.py <eid> illustrative \"<what the frame "
              "showed>\" --note \"Generated illustration; no people, animals, "
              "clocks, lettering or marks.\" --apply")
        print("Reject any bad frame with tools\\withdraw_image.py <eid> "
              "\"<reason>\" --apply")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
