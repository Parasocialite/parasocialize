# -*- coding: utf-8 -*-
"""test_novelty.py - the daily engine does not repeat inside its own cycle.

Exercises the real choosers against copies of the real history, without
writing or using the network:

  * 30 simulated days of top 8: no entry returns within 21 days, eight distinct
    entries every day, title-first themes variety preserved;
  * 30 simulated days of way picks: no pick returns within 7 days in its way;
  * 30 simulated days of today's file and practice: no repeat while the bank
    has not cycled;
  * wire selection: seen URLs/titles are excluded, headlines that do not
    support their group label are dropped, duplicates are dropped.
"""
import collections
import copy
import datetime
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import editor  # noqa: E402


def fail(msg):
    sys.exit("FAIL: " + msg)


def load(name, default):
    try:
        return json.loads((ROOT / "data" / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


enc = load("encyclopedia.json", {"entries": []})["entries"]
byid = {e["id"]: e for e in enc}
themes = load("top8_themes.json", {"themes": []})["themes"]
plac = load("taxonomy_placements.json", {"assignments": {}})["assignments"]
tax = load("taxonomy.json", {"attachment": []})
cards = load("shop.json", {"cards": []})["cards"]
stories = load("story_placements.json", {"placements": {}})["placements"]
practices = load("practices.json", {"practices": []})["practices"]
th = copy.deepcopy(load("top8_history.json", {"days": []})["days"])
wh = copy.deepcopy(load("ways_history.json", {"days": []})["days"])
kh = copy.deepcopy(load("knowledge_history.json", {"days": []})["days"])
ph = copy.deepcopy(load("practice_history.json", {"days": []})["days"])
last_hist = max(str(d.get("date"))[:10] for d in th if d.get("date"))
start = datetime.date.fromisoformat(last_hist) + datetime.timedelta(days=1)
image_slugs = {i["slug"] for i in
               (load("images.json", {"items": []}).get("items") or [])
               if i.get("local")}

entry_last = {}
for d in th:
    for it in d.get("items") or []:
        k = str(it)
        entry_last[k] = max(entry_last.get(k, ""), str(d.get("date"))[:10])


def check_top8():
    reps = []
    theme_seen = {}
    seen_file = {d.get("entry") for d in kh}
    seen_prac = {d.get("practice") for d in ph}
    t_list = list(themes)
    for k in range(30):
        day = start + datetime.timedelta(days=k)
        iso = day.isoformat()
        theme, _ = editor.choose_theme(t_list, [], th, day, enc, plac)
        if not theme:
            fail(f"no theme for simulated {iso}")
        if theme["id"] in theme_seen and (day - theme_seen[theme["id"]]).days < 21 \
                and not theme.get("all"):
            fail(f"theme {theme['id']!r} repeats inside 21 days on {iso}")
        theme_seen[theme["id"]] = day
        entries, _ = editor.choose_entries(enc, theme, plac, th, day, 8)
        if len(entries) != 8 or len({e["id"] for e in entries}) != 8:
            fail(f"{iso}: top 8 is not eight distinct entries")
        cutoff = (day - datetime.timedelta(days=21)).isoformat()
        recent = {i for i, dt in entry_last.items() if dt >= cutoff}
        overlap = [e["id"] for e in entries if e["id"] in recent]
        if overlap:
            fail(f"{iso}: top 8 repeats {overlap} shown in the previous 21 days")
        th.append({"date": iso, "items": [e["id"] for e in entries],
                   "theme": theme["id"]})
        for e in entries:
            entry_last[e["id"]] = iso
        ways = editor.choose_ways(tax, enc, cards, plac, stories, [], theme,
                                  wh, day, None, {e["id"] for e in entries},
                                  image_slugs)
        if len(ways) != len(tax["attachment"]):
            fail(f"{iso}: ways produced {len(ways)} picks")
        wh.append({"date": iso, "picks": ways})
        # no way pick repeated within the prior 7 days in the same category
        for cat in tax["attachment"]:
            cid = cat["id"]
            pid = (ways.get(cid) or {}).get("id")
            for prev in wh[-8:-1]:
                if (prev.get("picks") or {}).get(cid, {}).get("id") == pid:
                    fail(f"{iso}: way {cid} repeats {pid!r} inside 7 days")
        ke = editor.choose_knowledge_entry(enc, kh, day, {e["id"] for e in entries})
        if ke["id"] in seen_file:
            fail(f"{iso}: today's file repeats {ke['id']!r} before the record cycles")
        seen_file.add(ke["id"])
        kh.append({"date": iso, "entry": ke["id"]})
        pr = editor.choose_practice(practices, ph, day)
        if pr["id"] in seen_prac:
            fail(f"{iso}: practice repeats {pr['id']!r} before the bank cycles")
        seen_prac.add(pr["id"])
        ph.append({"date": iso, "practice": pr["id"]})
        reps.append(theme["id"])
    print(f"  ok   30 simulated days: no top-8 repeat within 21 days; "
          f"{len(set(reps))} different themes; file and practice never repeat")


def check_wire():
    news = [
        {"title": "Strictly fans hail the final episode",
         "url": "https://example.test/1", "query": "reality TV fandom",
         "publisher": "A", "at": "2026-12-19T10:00:00+00:00"},
        {"title": "Assistant referee sheltered from the rain by a fan",
         "url": "https://example.test/2", "query": "fan mail",
         "publisher": "B", "at": "2026-12-19T09:00:00+00:00"},
        {"title": "Will the AI companion era help us?",
         "url": "https://example.test/3", "query": "AI companion",
         "publisher": "C", "at": "2026-12-19T08:00:00+00:00"},
        {"title": "Will the AI companion era help us?",
         "url": "https://example.test/4", "query": "AI companion",
         "publisher": "C", "at": "2026-12-19T08:00:00+00:00"},
        {"title": "Old seen wire", "url": "https://example.test/seen",
         "query": "AI companion", "publisher": "D",
         "at": "2026-12-19T07:00:00+00:00"},
    ]
    feat = [{"news": [{"title": "Old seen wire",
                       "url": "https://example.test/seen"}]}]
    out = editor.choose_wire(news, [], feat, start, 6)
    got = [w["title"] for w in out]
    if any("Assistant referee" in t for t in got):
        fail("wire kept a football story under 'fan mail'")
    if any("Old seen wire" in t for t in got):
        fail("wire repeated a headline already shown")
    if got.count("Will the AI companion era help us?") != 1:
        fail("wire kept duplicate titles")
    if not all(w.get("group") for w in out):
        fail("wire item has no group")
    # previous wire day excludes its URL and title
    out2 = editor.choose_wire(news, [{"date": "2026-12-18", "items": out}],
                              [], start, 6)
    if any(w["url"] in {x["url"] for x in out} for w in out2):
        fail("wire repeated a previous day's URL")
    print(f"  ok   wire: {len(out)} relevant fresh items; seen/noise/dupes dropped")


check_top8()
check_wire()
print("\n  daily novelty contract holds")
