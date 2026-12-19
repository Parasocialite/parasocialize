#!/usr/bin/env python3
"""visuals.py - the generated visual grammar for the daily surfaces.

Every function here is deterministic: the same entry, date and list produce the
same SVG on every build, so the three-hourly rebuild does not churn the pages.
Nothing is photographic and nothing is a claim of likeness. The marks are drawn
from the record's own fields - lane, medium, kind, year, rank - and the text
they sit beside stays as HTML, so the imagery adds a face to the data rather
than replacing it.

Four families:
  moment_mark(en, rank)      a 54px tile for one Top 8 moment
  edition_cover(entries...)  a 1200x220 field with the day's eight on a year axis
  figure_sigil(eid)          a 640x480 field behind an affiliation mark
  way_field(way, pick, day)  a 640x480 field for a way page's lead art

All are inline SVG: no files, no requests, no raster budget. Generated art on
this site is illustrative, never exact. These are abstract fields, not images
of people, works or events.
"""
from __future__ import annotations

import hashlib
import html
import json
import math
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
_ENC = None

# Muted on purpose. The site's one hot accent is the interface orange; the
# generated art is a quiet register behind it. The saturated lane/way colours
# this module shipped with read as a rainbow across the archive index and the
# eight-way ribbons - too far for a dark, warm room - so the ids keep their
# meaning but the fills are desaturated earth/ink tones.
LANE = {"application": "#3b8f86", "consideration": "#b08a4a",
        "manipulation": "#a24b61"}
MEDIUM = {
    "literature": "#b8a17c", "film": "#b8603a", "television_scripted": "#4f6f9e",
    "television_unscripted": "#4f6f9e", "music": "#7b5fa0", "radio": "#a88445",
    "games": "#3b8f86", "comics": "#9c5577", "technology": "#6b86a0",
    "ai": "#6b86a0", "history": "#8d9a5a", "theology": "#b8a074",
    "sport": "#8d9a5a", "stage": "#b8603a", "visual_art": "#b8a17c",
    "brand": "#b8603a", "television": "#4f6f9e",
}
WAY = {"persona": "#c46a45", "character": "#7b5fa0", "companion": "#3b8f86",
       "divine": "#b8a074", "institution": "#9c5577", "cosmology": "#56749c",
       "officer": "#8d9a5a", "predator": "#a34d55"}
WARM = "#ff5a1f"
INK = "#120d0a"


def way_colour(way_id):
    """The muted colour used for a way in generated art and rules."""
    return WAY.get(way_id, WARM)


def _enc():
    global _ENC
    if _ENC is None:
        try:
            doc = json.loads((ROOT / "data" / "encyclopedia.json")
                             .read_text(encoding="utf-8"))
            _ENC = {e["id"]: e for e in doc.get("entries") or []}
        except (OSError, ValueError):
            _ENC = {}
    return _ENC


def _h(*parts):
    s = "|".join(str(p) for p in parts)
    return int(hashlib.sha256(s.encode("utf-8")).hexdigest()[:16], 16)


def _r(seed, i, lo=0.0, hi=1.0):
    v = (seed >> ((i * 7) % 48)) & 4095
    return lo + (hi - lo) * (v / 4095.0)


def _esc(s):
    return html.escape(str(s or ""), quote=True)


def _palette(eid):
    e = _enc().get(eid) or {}
    lanes = e.get("lanes") or []
    accent = LANE.get(lanes[0], WARM) if lanes else WARM
    med = next((m for m in (e.get("medium") or []) if m in MEDIUM), None)
    secondary = MEDIUM.get(med, WARM)
    if secondary.lower() == accent.lower():
        secondary = WARM if accent.lower() != WARM else "#e8c98a"
    return accent, secondary, e


def _defs(sid, accent, secondary):
    return (
        f'<defs>'
        f'<radialGradient id="{sid}" cx="50%" cy="46%" r="74%">'
        f'<stop offset="0" stop-color="{accent}" stop-opacity=".20"/>'
        f'<stop offset=".5" stop-color="{secondary}" stop-opacity=".08"/>'
        f'<stop offset="1" stop-color="{INK}" stop-opacity="0"/>'
        f'</radialGradient>'
        f'<linearGradient id="{sid}l" x1="0" y1="0" x2="1" y2="1">'
        f'<stop offset="0" stop-color="{accent}" stop-opacity=".14"/>'
        f'<stop offset=".55" stop-color="{secondary}" stop-opacity=".03"/>'
        f'<stop offset="1" stop-color="{INK}" stop-opacity="0"/>'
        f'</linearGradient>'
        f'</defs>')


def _motif(seed, accent, secondary):
    """One of seven abstract marks in a 100x100 box, seeded by the record."""
    kind = seed % 7
    a, b = accent, secondary
    if kind == 0:  # orbits
        g = [f'<g fill="none" stroke="{a}" stroke-width="1" opacity=".85">']
        for i in range(3):
            rx = _r(seed, i + 1, 24, 42)
            ry = _r(seed, i + 4, 7, 17)
            ang = _r(seed, i + 8, -40, 40)
            g.append(f'<ellipse cx="50" cy="50" rx="{rx:.1f}" ry="{ry:.1f}" '
                     f'transform="rotate({ang:.1f} 50 50)"/>')
        g.append('</g>')
        for i in range(3):
            g.append(f'<circle cx="{_r(seed, i + 11, 20, 80):.1f}" '
                     f'cy="{_r(seed, i + 14, 25, 75):.1f}" r="{_r(seed, i + 17, 1.2, 2.8):.1f}" '
                     f'fill="{b}"/>')
        return "".join(g)
    if kind == 1:  # signal bars
        n = 11
        g = [f'<g stroke="{a}" stroke-width="2.4" stroke-linecap="round" opacity=".85">']
        for i in range(n):
            h = _r(seed, i + 1, 8, 58)
            x = 12 + i * 7.6
            g.append(f'<line x1="{x:.1f}" y1="{74:.0f}" x2="{x:.1f}" y2="{74 - h:.1f}"/>')
        g.append('</g>')
        g.append(f'<line x1="8" y1="78" x2="92" y2="78" stroke="{b}" stroke-width="1" opacity=".5"/>')
        return "".join(g)
    if kind == 2:  # lattice
        g = [f'<g fill="{a}" opacity=".8">']
        for iy in range(5):
            for ix in range(5):
                if _r(seed, iy * 5 + ix, 0, 1) > 0.28:
                    g.append(f'<circle cx="{18 + ix * 16:.0f}" cy="{18 + iy * 16:.0f}" '
                             f'r="{_r(seed, iy + ix + 30, 1.2, 2.6):.1f}"/>')
        g.append('</g>')
        x = _r(seed, 21, 18, 50)
        g.append(f'<path d="M{x:.0f} 14 V86" stroke="{b}" stroke-width="1" opacity=".55"/>')
        return "".join(g)
    if kind == 3:  # arcs
        g = [f'<g fill="none" stroke="{a}" stroke-width="1.4" opacity=".85">']
        for i in range(5):
            r = 18 + i * 15
            g.append(f'<circle cx="18" cy="82" r="{r}" '
                     f'stroke-dasharray="{_r(seed, i + 1, 40, 110):.0f} '
                     f'{_r(seed, i + 6, 120, 220):.0f}"/>')
        g.append('</g>')
        g.append(f'<circle cx="18" cy="82" r="4" fill="{b}"/>')
        return "".join(g)
    if kind == 4:  # echo
        dx = _r(seed, 1, 2.5, 6.5)
        dy = _r(seed, 2, 2.5, 6.5)
        g = []
        for i in range(6):
            x = 16 + i * dx
            y = 16 + i * dy
            g.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="52" height="52" rx="8" '
                     f'fill="none" stroke="{a if i < 4 else b}" stroke-width="1" '
                     f'opacity="{0.75 - i * 0.1:.2f}"/>')
        return "".join(g)
    if kind == 5:  # waves
        g = [f'<g fill="none" stroke="{a}" stroke-width="1.4" opacity=".8">']
        for k in range(3):
            amp = _r(seed, k + 1, 5, 16)
            y0 = 36 + k * 14
            pts = " ".join(f"{x},{(y0 + math.sin(x / 9.0 + k * 1.7 + seed % 7) * amp):.1f}"
                           for x in range(0, 101, 4))
            g.append(f'<polyline points="{pts}"/>')
        g.append('</g>')
        g.append(f'<circle cx="50" cy="{36 + 14:.0f}" r="2" fill="{b}"/>')
        return "".join(g)
    # aperture
    g = [f'<g stroke="{a}" stroke-width="1" opacity=".8">']
    for i in range(16):
        ang = i * math.pi / 8
        x1, y1 = 50 + 22 * math.cos(ang), 50 + 22 * math.sin(ang)
        x2, y2 = 50 + 40 * math.cos(ang), 50 + 40 * math.sin(ang)
        g.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}"/>')
    g.append('</g>')
    g.append(f'<circle cx="50" cy="50" r="18" fill="none" stroke="{b}" stroke-width="1.4" opacity=".8"/>')
    g.append(f'<circle cx="50" cy="50" r="4" fill="{b}"/>')
    return "".join(g)


def moment_mark(en, rank):
    """A 54x54 tile for one Top 8 moment. en is a list entry with `entry`."""
    eid = str(en.get("entry") or en.get("name") or "")
    accent, secondary, _e = _palette(eid)
    seed = _h("mark", eid, en.get("name", ""), rank)
    sid = f"m{seed % 10**10}"
    return (
        f'<svg class="viz-mark" viewBox="0 0 54 54" aria-hidden="true" focusable="false">'
        f'{_defs(sid, accent, secondary)}'
        f'<rect width="54" height="54" rx="10" fill="{INK}"/>'
        f'<rect width="54" height="54" rx="10" fill="url(#{sid}l)"/>'
        f'<g class="viz-motif" style="--d:{seed % 9 * 0.6:.1f}s" '
        f'transform="translate(5 5) scale(.46)" opacity=".68">'
        f'{_motif(seed, accent, secondary)}</g>'
        f'<circle cx="27" cy="27" r="24.5" fill="none" stroke="{accent}" '
        f'stroke-opacity=".20" stroke-width="1"/>'
        f'<rect width="54" height="54" rx="10" fill="none" stroke="{accent}" '
        f'stroke-opacity=".16"/>'
        f'</svg>')


def _shape(x, y, r, accent, lane):
    if lane == "consideration":
        return (f'<path d="M{x:.1f} {y - r:.1f} L{x + r:.1f} {y:.1f} '
                f'L{x:.1f} {y + r:.1f} L{x - r:.1f} {y:.1f} Z" '
                f'fill="{accent}" stroke="{accent}" stroke-width="1"/>')
    if lane == "manipulation":
        s = r * 0.86
        return (f'<rect x="{x - s:.1f}" y="{y - s:.1f}" width="{2 * s:.1f}" '
                f'height="{2 * s:.1f}" rx="1.5" fill="{accent}"/>')
    return (f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" fill="{accent}"/>')


def edition_cover(entries, slug="", date_key="", w=1200, h=220):
    """Wide field with the edition's eight moments on a year axis.

    Nodes are placed by the year of the entry they name when every one of the
    eight has a year; otherwise by rank. Shape is the lane (circle / diamond /
    square), colour the lane colour, so the band is a picture of the same
    fields the list prints.
    """
    entries = list(entries or [])
    if not entries:
        return ""
    seed = _h("cover", slug, date_key, len(entries))
    first_id = str(entries[0].get("entry") or "")
    accent, secondary, _ = _palette(first_id)
    sid = f"c{seed % 10**10}"
    years = []
    for en in entries:
        e = _enc().get(str(en.get("entry") or "")) or {}
        y = e.get("year")
        years.append(y if isinstance(y, (int, float)) else None)
    timed = len(years) > 1 and all(y is not None for y in years)
    if timed:
        lo, hi = min(years), max(years)
        if hi == lo:
            xs = [90 + i * (1020 / max(1, len(entries) - 1)) for i in range(len(entries))]
        else:
            xs = [90 + (y - lo) / (hi - lo) * 1020 for y in years]
    else:
        xs = [90 + i * (1020 / max(1, len(entries) - 1)) for i in range(len(entries))]

    g = [f'<svg class="viz-cover" viewBox="0 0 {w} {h}" preserveAspectRatio="xMidYMid slice" '
         f'role="img" aria-label="A generated band plotting the eight moments by year and lane.">',
         _defs(sid, accent, secondary),
         f'<rect width="{w}" height="{h}" fill="{INK}"/>',
         f'<rect width="{w}" height="{h}" fill="url(#{sid}l)"/>',
         f'<g transform="translate(760 20) scale(1.9)" opacity=".15">'
         f'{_motif(seed, accent, secondary)}</g>',
         f'<g transform="translate(90 40)" opacity=".15">'
         f'{_motif(_h(seed, "bg"), secondary, accent)}</g>']
    # grid
    g.append(f'<g stroke="#fff6ea" stroke-opacity=".07" stroke-width="1">')
    for i in range(1, 12):
        x = 60 + i * 90
        g.append(f'<line x1="{x}" y1="28" x2="{x}" y2="{h - 28}"/>')
    for y in (56, 132, 188):
        g.append(f'<line x1="40" y1="{y}" x2="{w - 40}" y2="{y}"/>')
    g.append('</g>')
    base_y = 132
    # connecting path through the nodes, by x order
    order = sorted(range(len(entries)), key=lambda i: xs[i])
    pts = " ".join(f"{xs[i]:.1f},{base_y - 10 - (_r(_h(seed, i), 1, 0, 26)):.1f}" for i in order)
    g.append(f'<polyline class="viz-link" points="{pts}" fill="none" '
             f'stroke="{secondary}" stroke-opacity=".26" stroke-width="1.2"/>')
    for i, en in enumerate(entries):
        eid = str(en.get("entry") or "")
        e = _enc().get(eid) or {}
        acc = LANE.get((e.get("lanes") or [WARM])[0], WARM)
        if not e.get("lanes"):
            acc = MEDIUM.get((e.get("medium") or [None])[0], WARM)
        x = xs[i]
        lane = (e.get("lanes") or [""])[0]
        r = 7 if i == 0 else 5
        nd = [f'<g class="viz-node" data-node="{i + 1}" '
              f'style="--d:{i * 0.45:.2f}s">']
        nd.append(f'<line x1="{x:.1f}" y1="40" x2="{x:.1f}" y2="{h - 36}" '
                  f'stroke="{acc}" stroke-opacity=".20" stroke-width="1"/>')
        if i == 0:
            nd.append(f'<circle cx="{x:.1f}" cy="{base_y}" r="{r + 10}" fill="none" '
                      f'stroke="{acc}" stroke-opacity=".45" stroke-width="1.2"/>')
            nd.append(f'<circle cx="{x:.1f}" cy="{base_y}" r="{r + 19}" fill="none" '
                      f'stroke="{acc}" stroke-opacity=".13" stroke-width="1"/>')
        nd.append(_shape(x, base_y, r, acc, lane))
        nd.append(f'<circle cx="{x:.1f}" cy="{base_y}" r="{r + 6}" fill="none" '
                  f'stroke="{acc}" stroke-opacity=".16" stroke-width="1"/>')
        nd.append('</g>')
        g.append("".join(nd))
    g.append(f'<text x="40" y="{h - 16}" class="viz-cover-label">'
             f'{len(entries)} MOMENTS &middot; '
             f'{"LEFT TO RIGHT, IN TIME" if timed else "LEFT TO RIGHT, BY RANK"}</text>')
    g.append('</svg>')
    return "".join(g)


def day_stripe(items, day="", w=120, h=12):
    """A thin eight-segment tape: one bar per moment, coloured by its lane.

    `items` may be entry ids or list-entry dicts. Used on the archive index
    and the day record, where a full cover per row would be too heavy.
    """
    seg = []
    for it in items or []:
        eid = it.get("entry") if isinstance(it, dict) else it
        e = _enc().get(str(eid or "")) or {}
        lane = (e.get("lanes") or [""])[0]
        col = LANE.get(lane) or MEDIUM.get((e.get("medium") or [None])[0], WARM)
        seg.append(col)
    if not seg:
        return ""
    n = len(seg)
    gap = 1.5
    bw = (w - gap * (n - 1)) / n
    rects = "".join(
        f'<rect x="{i * (bw + gap):.1f}" y="0" width="{bw:.1f}" height="{h}" '
        f'rx="2" fill="{col}" opacity="{0.72 - i * 0.035:.2f}"/>'
        for i, col in enumerate(seg))
    return (f'<svg class="viz-stripe" viewBox="0 0 {w} {h}" '
            f'preserveAspectRatio="none" aria-hidden="true" focusable="false">'
            f'{rects}</svg>')


def way_mark(way_id, pick=None, day=""):
    """54x54 mark for one of the eight ways: way colour and a seeded motif."""
    accent = WAY.get(way_id, WARM)
    secondary = "#b8a074"
    seed = _h("waymark", way_id, (pick or {}).get("id"), day)
    sid = f"wm{seed % 10**10}"
    return (
        f'<svg class="viz-waymark" viewBox="0 0 54 54" aria-hidden="true" focusable="false">'
        f'{_defs(sid, accent, secondary)}'
        f'<rect width="54" height="54" rx="10" fill="{INK}"/>'
        f'<rect width="54" height="54" rx="10" fill="url(#{sid}l)"/>'
        f'<g class="viz-motif" style="--d:{seed % 9 * 0.6:.1f}s" '
        f'transform="translate(6 6) scale(.42)" opacity=".68">'
        f'{_motif(seed, accent, secondary)}</g>'
        f'<rect width="54" height="54" rx="10" fill="none" stroke="{accent}" '
        f'stroke-opacity=".25"/></svg>')


def figure_sigil(eid, w=640, h=480):
    """640x480 field behind a figure's affiliation mark."""
    accent, secondary, e = _palette(eid)
    seed = _h("sigil", eid)
    sid = f"s{seed % 10**10}"
    cx, cy = w / 2, h / 2
    g = [f'<svg class="viz-sigil" viewBox="0 0 {w} {h}" aria-hidden="true" focusable="false">',
         _defs(sid, accent, secondary),
         f'<rect width="{w}" height="{h}" fill="{INK}"/>',
         f'<rect width="{w}" height="{h}" fill="url(#{sid})"/>',
         f'<g transform="translate({cx - 95} {cy - 95}) scale(1.9)" opacity=".38">'
         f'{_motif(seed, accent, secondary)}</g>',
         f'<g class="viz-orbit" fill="none" stroke="{accent}" stroke-opacity=".24">']
    for r in (150, 172, 194, 216):
        g.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" stroke-width="1"/>')
    for i in range(48):
        ang = i * math.pi / 24
        r1 = 222
        r2 = 232 if i % 4 else 238
        g.append(f'<line x1="{cx + r1 * math.cos(ang):.1f}" y1="{cy + r1 * math.sin(ang):.1f}" '
                 f'x2="{cx + r2 * math.cos(ang):.1f}" y2="{cy + r2 * math.sin(ang):.1f}" '
                 f'stroke-width="1"/>')
    g.append('</g>')
    g.append(f'<circle cx="{cx}" cy="{cy}" r="236" fill="none" stroke="{secondary}" '
             f'stroke-opacity=".18" stroke-width="1"/>')
    g.append(f'<line x1="36" y1="{cy}" x2="{w - 36}" y2="{cy}" stroke="{secondary}" '
             f'stroke-opacity=".09" stroke-width="1"/>')
    g.append('</svg>')
    return "".join(g)


def way_field(way_id, pick=None, day=""):
    """640x480 field behind a way page's lead art when it has no photograph."""
    accent = WAY.get(way_id, WARM)
    secondary = "#e8c98a" if way_id in ("divine", "cosmology") else WARM
    seed = _h("way", way_id, (pick or {}).get("id"), day)
    sid = f"w{seed % 10**10}"
    cx, cy = 320, 240
    g = [f'<svg class="viz-way" viewBox="0 0 640 480" aria-hidden="true" focusable="false">',
         _defs(sid, accent, secondary),
         f'<rect width="640" height="480" fill="{INK}"/>',
         f'<rect width="640" height="480" fill="url(#{sid})"/>',
         f'<g transform="translate(170 120) scale(3.0)" opacity=".55">'
         f'{_motif(seed, accent, secondary)}</g>',
         f'<g fill="none" stroke="{accent}" stroke-opacity=".30">']
    for r in (130, 152, 174):
        g.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" stroke-width="1"/>')
    for i in range(24):
        ang = i * math.pi / 12
        g.append(f'<line x1="{cx + 180 * math.cos(ang):.1f}" y1="{cy + 180 * math.sin(ang):.1f}" '
                 f'x2="{cx + 190 * math.cos(ang):.1f}" y2="{cy + 190 * math.sin(ang):.1f}" '
                 f'stroke-width="1"/>')
    g.append('</g></svg>')
    return "".join(g)
