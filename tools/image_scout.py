#!/usr/bin/env python3
"""image_scout.py - agentic sourcing of real, freely licensed pictures.

The encyclopedia layer has a policy: a photograph of the actual subject, from
Wikimedia Commons with a licence, author and file page, or nothing. The queue
that was supposed to feed it was hand-curated queries one entry at a time, so
255 entries trickled in a handful a month.

This is the machine half of the sourcing agent. It does not decide what a
picture shows; it finds candidates, enforces the licence and must-term gate,
downloads them to a non-deployed staging folder and records where each came
from. An agent (or a person) opens the staged files, writes what the frame
shows, and only then does `--accept` put one into `data/images.json` as
`unchecked`; `tools/look.py` is still the only thing that can mark it
`illustrative` or `exact`.

    python tools\\image_scout.py --status
    python tools\\image_scout.py --search dickens --query "Charles Dickens portrait" --must dickens --limit 4
    python tools\\image_scout.py --show dickens
    python tools\\image_scout.py --accept dickens 1 --caption "A black-and-white portrait of a bearded man in a dark coat."
    python tools\\look.py dickens illustrative "Sepia studio portrait of a bearded man in a dark coat, looking at the camera." --note "Identity and year rest on the Commons record." --apply
    python tools\\image_scout.py --reject dickens 0 --reason "engraving of a different sitter"

Only free licences pass (public domain, CC0, CC BY, CC BY-SA); anything with
NC or ND is refused. Staged files live in research-cache/image-scout/, which
is excluded from the deploy. Accepted files copy to img/editorial/, which
build_deploy.py optimises to WebP like every other sourced photograph.

IMPORTANT: an accepted record is `unchecked` and promises nothing until
look.py has opened it and written a finding. Do not skip that step.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import html
import io
import json
import pathlib
import re
import sys
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
MAN = ROOT / "data" / "images.json"
ENC = ROOT / "data" / "encyclopedia.json"
QUEUE = ROOT / "data" / "image_scout.json"
CACHE = ROOT / "img" / "editorial"
STAGE = ROOT / "research-cache" / "image-scout"
COMMONS = "https://commons.wikimedia.org/w/api.php"
UA = ("Parasocialize/2.0 (https://www.parasocialize.com; "
      "counter@parasocialize.com)")
ALLOWED_MIME = {"image/jpeg", "image/png", "image/webp"}
BAD_TITLE = ("logo", "icon", "coat of arms", "flag of", "signature", "chart",
             "graph", "diagram", "map of", "locator", "plaque", "stamp",
             "coin", "banknote", "poster", "title page", "frontispiece",
             "screenshot", "screen shot")
BAD_EXT = (".svg", ".gif", ".tif", ".tiff", ".webm", ".ogv", ".pdf", ".djvu",
           ".xcf")

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

NOTE = ("Agentic image-scout queue written by tools/image_scout.py. Candidate "
        "files are staged in research-cache/image-scout/ (not deployed) and "
        "were found through the Wikimedia Commons search API with free-licence "
        "and must-term filters. A candidate is not an encyclopedia image until "
        "--accept copies it into img/editorial/ as `unchecked`, and it is not "
        "`illustrative` or `exact` until tools/look.py records what the frame "
        "showed.")


def strip_html(s):
    s = re.sub(r"<[^>]+>", " ", str(s or ""))
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def lic_ok(name):
    s = (name or "").strip().lower()
    if not s:
        return False
    if re.search(r"(^|[^a-z])(nc|nd)([^a-z]|$)", s) or "noncommercial" in s \
            or "no derivative" in s or "fair use" in s:
        return False
    if any(k in s for k in ("public domain", "cc0", "cc zero", "cc-zero",
                            "pd-", "pd ")):
        return True
    return s.startswith("cc by") or "cc-by" in s or "attribution" in s


def http_json(url, timeout=30):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def http_bytes(url, timeout=45):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept-Encoding": "identity",
        "Accept": "image/jpeg, image/png, image/webp, image/*;q=0.8"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def load_json(p, default):
    try:
        return json.loads(pathlib.Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save_json(p, obj, indent=1):
    pathlib.Path(p).parent.mkdir(parents=True, exist_ok=True)
    pathlib.Path(p).write_text(
        json.dumps(obj, ensure_ascii=False, indent=indent) + "\n",
        encoding="utf-8")


def load_queue():
    q = load_json(QUEUE, {"_note": NOTE, "entries": {}})
    q.setdefault("_note", NOTE)
    q.setdefault("entries", {})
    return q


def entry_by_id():
    enc = load_json(ENC, {"entries": []})
    return {e["id"]: e for e in enc.get("entries", [])}


def local_entries(man, eid):
    return [i for i in man.get("items", [])
            if i.get("for") == "encyclopedia" and i.get("slug") == eid
            and i.get("local")]


def cmd_status():
    man = load_json(MAN, {"items": []})
    q = load_queue()
    enc = entry_by_id()
    with_local = {i["slug"] for i in man["items"]
                  if i.get("for") == "encyclopedia" and i.get("local")}
    queued = [e for e, v in q["entries"].items()
              if any(c.get("status") == "open" for c in v.get("candidates", []))]
    print(f"encyclopedia entries: {len(enc)}")
    print(f"  with a local image: {len(with_local)} "
          f"({100 * len(with_local) / max(1, len(enc)):.0f}%)")
    print(f"  without one:        {len(enc) - len(with_local)}")
    print(f"  in the scout queue: {len(q['entries'])} searched, "
          f"{len(queued)} with open candidates")
    for eid in sorted(q["entries"]):
        v = q["entries"][eid]
        if eid in with_local:
            continue
        op = [c for c in v.get("candidates", []) if c.get("status") == "open"]
        if op:
            print(f"    {eid}: {len(op)} open ({v.get('query')})")
    return 0


def cmd_search(eid, query, must, limit):
    entries = entry_by_id()
    if eid not in entries:
        sys.exit(f"unknown entry id {eid!r}")
    man = load_json(MAN, {"items": []})
    if local_entries(man, eid):
        sys.exit(f"{eid} already has a local image; refusing to scout another")
    must = [m.strip().lower() for m in (must if must is not None
                                        else [eid.replace("-", " ")])
            if m and m.strip()]
    if not query:
        e = entries[eid]
        query = f"{str(e.get('title') or eid)}"
    # Wikimedia's CirrusSearch API is regularly "too busy" for anonymous
    # callers; the REST search endpoint is served by the same index and does
    # not return that error. It gives titles only, so imageinfo is fetched in
    # batches afterwards, still in search order.
    search_url = ("https://commons.wikimedia.org/w/rest.php/v1/search/page?"
                  + urllib.parse.urlencode({"q": query, "limit": "50"}))
    found = http_json(search_url, 40)
    titles, seen_t = [], set()
    for p in found.get("pages") or []:
        t = str(p.get("title") or "")
        if not t.startswith("File:") or t in seen_t:
            continue
        seen_t.add(t)
        titles.append(t)
    keep = []
    for raw_title in titles:
        low = raw_title.lower()
        if any(low.endswith(x) for x in BAD_EXT):
            continue
        if any(b in low for b in BAD_TITLE):
            continue
        if must and not all(t in low for t in must):
            continue
        keep.append(raw_title)
    info = {}
    for k in range(0, len(keep), 20):
        batch = keep[k:k + 20]
        data = http_json(COMMONS + "?" + urllib.parse.urlencode({
            "action": "query", "format": "json",
            "titles": "|".join(batch), "prop": "imageinfo",
            "iiprop": "url|size|mime|extmetadata", "iiurlwidth": "1600",
        }), 40)
        for p in ((data.get("query") or {}).get("pages") or {}).values():
            title = p.get("title")
            ii = (p.get("imageinfo") or [None])[0]
            if title and ii:
                info[title] = ii
    info_low = {t.lower(): ii for t, ii in info.items()}
    picked = []
    seen_pages = set()
    for raw_title in keep:
        ii = info.get(raw_title) or info_low.get(raw_title.lower())
        if not ii:
            continue
        low = raw_title.lower()
        mime = str(ii.get("mime") or "").lower()
        if mime and mime not in ALLOWED_MIME:
            continue
        try:
            w, h = int(ii.get("width") or 0), int(ii.get("height") or 0)
        except Exception:
            w = h = 0
        if max(w, h) < 800 or min(w, h) < 350:
            continue
        if h and (w / h > 3.2 or w / h < 0.2):
            continue
        em = ii.get("extmetadata") or {}
        licence = (strip_html((em.get("LicenseShortName") or {}).get("value"))
                   or strip_html((em.get("UsageTerms") or {}).get("value")))
        if not lic_ok(licence):
            continue
        page_url = (ii.get("descriptionurl") or
                    "https://commons.wikimedia.org/wiki/" +
                    urllib.parse.quote(raw_title.replace(" ", "_")))
        if page_url in seen_pages:
            continue
        seen_pages.add(page_url)
        url = ii.get("thumburl") or ii.get("url")
        if not url:
            continue
        author = strip_html((em.get("Artist") or {}).get("value"))
        if len(author) > 90:
            author = author[:87].rstrip() + "..."
        desc = strip_html((em.get("ImageDescription") or {}).get("value"))
        picked.append({
            "title": raw_title.replace("File:", ""),
            "page": page_url, "url": url,
            "author": author or "Wikimedia Commons contributor",
            "licence": licence, "mime": mime or "image/jpeg",
            "w": w, "h": h, "description": desc[:240],
        })
        if len(picked) >= max(1, limit):
            break
    if not picked:
        print(f"{eid}: no candidates passed the free-licence, must and size "
              f"filters for query {query!r} (must={must})")
        return 1
    out_dir = STAGE / eid
    out_dir.mkdir(parents=True, exist_ok=True)
    cands = []
    for i, c in enumerate(picked):
        try:
            blob = http_bytes(c["url"], 45)
        except Exception as exc:
            print(f"  {eid} candidate {i}: download failed: {exc}")
            continue
        if len(blob) < 4000 or len(blob) > 20 * 1024 * 1024:
            print(f"  {eid} candidate {i}: implausible size {len(blob)}")
            continue
        if blob[:3] == b"\xff\xd8\xff":
            ext = "jpg"
        elif blob[:8] == b"\x89PNG\r\n\x1a\n":
            ext = "png"
        elif blob[:4] == b"RIFF" and blob[8:12] == b"WEBP":
            ext = "webp"
        else:
            print(f"  {eid} candidate {i}: not a JPEG, PNG or WebP")
            continue
        try:
            from PIL import Image
            im = Image.open(io.BytesIO(blob))
            im.load()
            iw, ih = im.size
        except Exception as exc:
            print(f"  {eid} candidate {i}: unreadable image ({exc})")
            continue
        digest = hashlib.sha256(blob).hexdigest()[:12]
        name = f"{i:02d}_{digest}.{ext}"
        dest = out_dir / name
        dest.write_bytes(blob)
        cands.append({
            "n": len(cands), "file": dest.relative_to(ROOT).as_posix(),
            "title": c["title"], "page": c["page"], "url": c["url"],
            "author": c["author"], "licence": c["licence"],
            "w": iw, "h": ih, "bytes": len(blob), "status": "open",
            "note": "",
            "description": c["description"],
        })
    if not cands:
        print(f"{eid}: candidates passed the filters but none downloaded")
        return 1
    q = load_queue()
    q["entries"][eid] = {
        "query": query, "must": must, "searched": datetime.date.today().isoformat(),
        "entry_title": str(entries[eid].get("title") or ""),
        "candidates": cands,
    }
    q["updated"] = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")
    save_json(QUEUE, q)
    print(f"{eid}: {len(cands)} candidate(s) for {query!r} (must={must})")
    for c in cands:
        print(f"  [{c['n']}] {c['file']}  {c['w']}x{c['h']}  "
              f"{c['licence']}  {c['title'][:70]}")
    return 0


def cmd_show(eid=None):
    q = load_queue()
    if not q["entries"]:
        print("scout queue is empty")
        return 0
    ids = [eid] if eid else sorted(q["entries"])
    for e in ids:
        v = q["entries"].get(e)
        if not v:
            print(f"{e}: not searched")
            continue
        print(f"{e}  ({v.get('query')!r}, must={v.get('must')}, {v.get('searched')})")
        for c in v.get("candidates", []):
            print(f"  [{c['n']}] {c.get('status'):<8} {c.get('file')}  "
                  f"{c.get('w')}x{c.get('h')}  {c.get('licence')}  "
                  f"{c.get('title', '')[:64]}")
    return 0


def cmd_accept(eid, n, caption):
    entries = entry_by_id()
    if eid not in entries:
        sys.exit(f"unknown entry id {eid!r}")
    if not caption or len(caption.strip()) < 15:
        sys.exit("refusing: an accepted image needs a caption describing the "
                 "frame (at least 15 characters). Pass --caption.")
    q = load_queue()
    v = q["entries"].get(eid)
    if not v:
        sys.exit(f"{eid}: not in the scout queue")
    cand = next((c for c in v.get("candidates", [])
                 if c.get("n") == n and c.get("status") == "open"), None)
    if cand is None:
        sys.exit(f"{eid}: no open candidate {n}")
    src_file = ROOT / cand["file"]
    if not src_file.exists():
        sys.exit(f"{eid}: staged file is missing: {cand['file']}")
    if hashlib.sha256(src_file.read_bytes()).hexdigest()[:12] not in src_file.name:
        sys.exit(f"{eid}: staged file hash does not match its name")
    if not lic_ok(cand.get("licence")):
        sys.exit(f"{eid}: licence {cand.get('licence')!r} is not accepted")
    man = load_json(MAN, {"items": []})
    before_keys = set(man)
    n_before = len(man["items"])
    dup = [i for i in man["items"] if i.get("slug") == eid
           and i.get("for") == "encyclopedia"]
    # A withheld generated frame has no file and was refused on review; a
    # real, licensed photograph replaces that placeholder record. Anything
    # else - a live image, a real withheld photo - is a decision already made,
    # so it is refused rather than overwritten.
    replaceable = [i for i in dup
                   if i.get("kind") == "withheld" and not i.get("local")
                   and i.get("generation")]
    if dup and len(replaceable) != len(dup):
        sys.exit(f"{eid}: an encyclopedia image record already exists "
                 f"(kind={dup[0].get('kind')}, local={dup[0].get('local')})")
    # Refuse a byte-identical picture already serving another entry.
    blob = src_file.read_bytes()
    digest = hashlib.sha256(blob).hexdigest()
    for i in man["items"]:
        loc = i.get("local")
        if loc and (ROOT / loc).exists() and \
                hashlib.sha256((ROOT / loc).read_bytes()).hexdigest() == digest:
            sys.exit(f"{eid}: identical file already used by {i.get('slug')!r}")
    CACHE.mkdir(parents=True, exist_ok=True)
    ext = src_file.suffix.lower()
    dest = CACHE / f"{eid}-{digest[:12]}{ext}"
    dest.write_bytes(blob)
    rec = {
        "slug": eid,
        "for": "encyclopedia",
        "caption": caption.strip(),
        "q": v.get("query") or "",
        "must": v.get("must") or [],
        "kind": "unchecked",
        "note": ("Scouted from Wikimedia Commons by tools/image_scout.py; "
                 "accepted only after review of the staged file. Not yet "
                 "opened for kind - run look.py."),
        "local": dest.relative_to(ROOT).as_posix(),
        "src": {
            "title": cand.get("title") or "",
            "author": cand.get("author") or "Wikimedia Commons contributor",
            "licence": cand.get("licence") or "",
            "credit": "Wikimedia Commons",
            "page": cand.get("page") or "",
        },
        "cached": datetime.date.today().isoformat(),
    }
    if replaceable:
        man["items"] = [i for i in man["items"] if i not in replaceable]
    man["items"].append(rec)
    if set(man) != before_keys or \
            len(man["items"]) != n_before - len(replaceable) + 1:
        sys.exit("refusing to write: images.json top-level keys or count moved")
    save_json(MAN, man, indent=1)
    cand["status"] = "accepted"
    cand["accepted_local"] = rec["local"]
    q["updated"] = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")
    save_json(QUEUE, q)
    if replaceable:
        print(f"{eid}: replaced {len(replaceable)} withheld generated frame "
              f"record(s) with the sourced photograph")
    print(f"{eid}: accepted candidate {n} -> {rec['local']} (unchecked)")
    print(f"  next: python tools\\look.py {eid} illustrative \"<what the frame "
          f"shows>\" --note \"Identity rests on the Commons record.\" --apply")
    return 0


def cmd_reject(eid, n, reason):
    q = load_queue()
    v = q["entries"].get(eid)
    if not v:
        sys.exit(f"{eid}: not in the scout queue")
    cand = next((c for c in v.get("candidates", []) if c.get("n") == n), None)
    if cand is None:
        sys.exit(f"{eid}: no candidate {n}")
    cand["status"] = "rejected"
    cand["note"] = reason or "rejected on review"
    q["updated"] = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")
    save_json(QUEUE, q)
    print(f"{eid}: candidate {n} rejected ({cand['note']})")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--search", metavar="ENTRY_ID")
    ap.add_argument("--query")
    ap.add_argument("--must", default=None,
                    help="comma-separated filename terms; default is the entry "
                         "id with dashes as spaces; pass '' to disable")
    ap.add_argument("--limit", type=int, default=4)
    ap.add_argument("--show", nargs="?", const="*", metavar="ENTRY_ID")
    ap.add_argument("--accept", nargs=2, metavar=("ENTRY_ID", "N"))
    ap.add_argument("--caption", default="")
    ap.add_argument("--reject", nargs=2, metavar=("ENTRY_ID", "N"))
    ap.add_argument("--reason", default="")
    a = ap.parse_args()
    if a.status:
        return cmd_status()
    if a.show:
        return cmd_show(None if a.show == "*" else a.show)
    if a.search:
        must = None if a.must is None else [m for m in a.must.split(",")]
        return cmd_search(a.search, a.query or "", must, a.limit)
    if a.accept:
        return cmd_accept(a.accept[0], int(a.accept[1]), a.caption)
    if a.reject:
        return cmd_reject(a.reject[0], int(a.reject[1]), a.reason)
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
