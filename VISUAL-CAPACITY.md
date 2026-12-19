# Visual capacity audit

Status: **analysis only. Nothing in this document has been implemented.**
Measured 5 December 2026 from the working tree and `dist/`.

## 1. The diagnosis is narrower than "the site has only text"

The archive is illustrated. The **daily machine** is typographic.

| Surface | Records | With real art | What the reader sees |
|---|---:|---:|---|
| Stories (`radar/`) | 48 | 46 | sourced photographs |
| Section fronts | 10 | 10 | sourced photographs |
| Encyclopedia entries | 255 | **13** | 255 generated title plates, 13 photographs |
| Series plates | 24 | 24 | author-owned WebP posters |
| Top 8 archive pages | 34 | 8 | mostly text; the 8 images are all from two old pools |
| Daily Top 8 since 31 Oct | 9 editions | **0** | rank, title, year, one sentence |
| Parasocialite | 1/day | 13 of 255 entries | photograph if one exists, otherwise a domain mark |
| Ways | 8 pages | mixed | story photo, entry photo, or domain mark |
| Timeline | 355 entries | **0** | year, title, analysis |
| Literature | 223 entries | **0** | headings and text |

There are 1,038 `<img>` tags across 413 pages, but one per page is the logo, and 255 are title plates. The actual photographic layer is **53 local records**:

- 46 story photographs
- 10 section photographs
- 13 encyclopedia photographs
- 8 top-8 images from the retired cartoon/reply lists

The daily edition that a returning reader sees — hero, figure, eight Top 8 cards — has no photograph in it. That is the gap.

## 2. What the automation actually produces

The editor runs every three hours and writes one edition per UTC day.

| Slot | Cadence | Current art | Correlative data available |
|---|---|---:|---|
| Front-page hero | 1/day | type only | tagline, date, theme |
| Parasocialite | 1/day | photo or domain mark | name, year, kind, medium, entry, valence, "why today" |
| Top 8 cards (front) | 8/day | **none** | rank, title, show, year, entry, theme |
| Top 8 page | 8/day | none | theme, hook, law, eight entries |
| Top 8 archive | 1/day | none | frozen list, date |
| Ways lead | 8/day | photo or domain mark | category, pick, meta, wires |
| Story cards | on publish | photo | section, year, subject |
| Timeline | static | none | phase, domain, era, year, tags |
| Literature | static | none | part, entry, heading |

**Content-linked visual slots: 17 per day** (8 Top 8 + 1 figure + 8 ways), plus one edition cover and one archive page. That number drives every capacity calculation below.

## 3. Hard constraints

| Constraint | Measured | Consequence |
|---|---|---|
| Deploy file budget | **848 files, 152 headroom** (limit 1,000) | 17 raster files/day reaches the cap in **9 days**; 8/day in 19; 1/day in 152 |
| Deploy weight | 24.69 MB (images 13.23 MB, HTML 9.45 MB) | 8 images/day at 120 KB adds ~1 MB/day, ~30 MB/month |
| GPU | **No NVIDIA adapter visible**; AMD iGPU only; `torch` is CPU-only | local FLUX generation is offline; ComfyUI weights (16 GB FLUX, 19.5 GB MiniMax) are present but unusable |
| CI | GitHub Actions, Linux, no GPU | AI generation cannot run in the daily job |
| Build time | `build_cards.py` 0.5 s; `build_deploy.py --no-build` 23.1 s | build-time procedural art is effectively free; rasterisation is the only cost |
| Determinism | site rebuilds every 3 h | a visual must be seeded by date/entry, or it churns every build |
| Source honesty | generated = `illustrative`, never `exact`; no real people; `looked` review | AI art cannot depict the subject; every raster needs a written finding |
| Licensing | Commons/author-owned only | no stock library, no unlicensed stills |
| Visual identity | Fraunces + Plex Mono, dark warm ground, orange accent, grain | stock photography or generic AI art would fight it |
| Accessibility | contrast, alt text, reduced motion | text baked into images is a loss; keep type as HTML |

**The binding constraint is the file budget, not storage.** The machine has 1 TB free; the deploy does not. Any plan that writes one file per image is a plan with a nine-day life at full cadence.

## 4. Capacity by method

### A. Inline procedural SVG (the zero-file backbone)

Generate SVG at build time and inline it, or emit one sprite and reference symbols with `<use>`.

- **Output:** per-card marks, edition covers, figure sigils, era bands, data diagrams.
- **Correlation:** exact — seed from entry id, year, medium, kind, lane, rank.
- **Files/day:** 0 inline; 1 sprite total.
- **Weight:** 1–4 KB per mark; 8 marks ≈ 16–32 KB per page.
- **Compute:** milliseconds; `build_cards.py` is already 0.5 s.
- **Review:** visual QA only; no `looked` record because it is not evidence.
- **Automation:** ideal for CI.
- **Risk:** repetition and decoration without meaning. Needs a grammar, not random shapes.
- **Verdict:** the only method that can run at 17 slots/day indefinitely.

### B. Data diagrams (also zero-file)

SVG charts generated from the corpus: the day's eight entries on a year axis, a figure's citation/relation counts, timeline density by era, literature parts by entry count.

- **Correlation:** exact by construction.
- **Files/day:** 0.
- **Weight:** 2–6 KB each.
- **Compute:** trivial.
- **Review:** low.
- **Risk:** a chart that says nothing, or a number that is wrong. Every value must be computed, never typed.
- **Verdict:** strong complement; especially for the timeline and the Top 8 cover.

### C. Raster procedural cards (Pillow or headless Chrome)

Render an HTML/SVG card to PNG/WebP for social or for `<img>` use.

- **Output:** 1200×630 OG cards, 800×450 moment cards.
- **Correlation:** exact; text and data are the design.
- **Files/day:** 1 (cover) to 8 (moments).
- **Weight:** 100–250 KB each.
- **Compute:** Pillow ~0.2–1 s; headless Chrome ~1–3 s per card.
- **Review:** low for typographic cards; higher if imagery is involved.
- **Automation:** CI-capable (Chrome and Pillow are present locally; Chrome is on the GitHub runner).
- **Risk:** file cap. 8/day = 19 days; 1/day = 152 days.
- **Verdict:** use for **one** cover/OG per day, or push to a CDN. Not for all 17 slots.

### D. AI atmosphere (FLUX.1-schnell)

The existing `gen_atmosphere.py` pipeline: 1152×560, 4 steps, cfg 1.0, prompt built from year/medium/kind, atmosphere never depiction.

- **Output:** painterly ground/light/texture, not a subject.
- **Correlation:** thematic, not literal. It can set a mood for a theme or era; it cannot show the person or the event.
- **Files/day:** 1–8.
- **Weight:** 150–350 KB WebP each.
- **Compute:** estimated 2–5 s/image on a 4080; **minutes/image on CPU**, so effectively offline now.
- **Review:** 30–60 minutes/day for 8 images, because each needs a `looked` finding.
- **Automation:** not in GitHub Actions; needs the local GPU or a cloud GPU.
- **Risk:** generic AI look; source-honesty confusion if a caption overclaims; file cap.
- **Verdict:** a **small bank** (24–48 theme/era atmospheres) generated once and composed with typography is more valuable than 8 new images/day. If the GPU returns, 1/day for the cover is the realistic cadence.

### E. Sourced photography (Wikimedia Commons)

The existing `images.py` path: Commons API, must-terms, licence/author/page, `looked` review.

- **Output:** real portraits, works, artefacts, places.
- **Correlation:** documentary — the strongest kind, when it exists.
- **Files/week:** 2–5 realistic with review.
- **Weight:** 80–250 KB WebP each.
- **Compute:** API calls; no GPU.
- **Review:** 10–20 minutes per image; licensing and identity checks.
- **Automation:** semi-automatic; the queue is a person's job.
- **Risk:** coverage is uneven. Historical figures often have no free portrait; concepts cannot be photographed.
- **Verdict:** keep expanding in the background. It will never be the daily engine.

### F. Distilled sourced images

The existing `distill_images.py`: halftone/duotone treatment of PD/CC sources.

- **Output:** cohesive archival-looking images.
- **Correlation:** exact source, illustrative treatment.
- **Files/week:** 1–3.
- **Weight:** 80–200 KB.
- **Review:** source review plus a look.
- **Verdict:** the best-looking option for key entries and figures; too slow for daily.

### G. Client-side canvas / WebGL

A single JS module renders a seeded visual per card at runtime.

- **Files/day:** 0.
- **Weight:** one JS file; no image payload.
- **Correlation:** exact seed from entry id/date.
- **Automation:** trivial.
- **Risk:** no static image for social; JS dependency; accessibility; screenshots may differ; performance on low-end phones.
- **Verdict:** optional progressive enhancement, not the core.

### H. Motion and video loops

The repo already has a video pipeline (`backdrop.py`, `iyi.py`, `episode.py`) and MiniMax/Wan weights.

- **Output:** 3–6 s loops, animated backdrops.
- **Weight:** 2–10 MB each; hosting outside the page deploy.
- **Compute:** GPU; currently offline.
- **Verdict:** a later layer. Not compatible with a 1,000-file, 25 MB deploy.

### I. External image CDN / OG worker

Cloudflare R2/Images or a Worker that renders OG cards on demand.

- **Capacity:** effectively unlimited files.
- **Cost:** storage/requests; needs account setup and secrets.
- **Risk:** an external dependency; cache invalidation; the site stops being a self-contained folder.
- **Verdict:** the clean answer if the user wants many raster images. Otherwise stay inline.

## 5. What "correlative" should mean

A hierarchy, strongest to weakest:

1. **Exact metadata** — rank, year, medium, kind, lane, category, date. The visual is generated from the same fields the page prints.
2. **Thematic** — the edition's title, hook, or era. The visual sets a mood but asserts nothing.
3. **Documentary** — a licensed photograph of the actual person/work. Strongest, scarcest, slowest.
4. **Abstract atmosphere** — texture, light, terrain. Valid as a background; never as evidence.

No image should imply it is the person or the event unless it is a sourced photograph with a caption. Generated art is `illustrative` by policy, and the page should not need to say so on every card.

## 6. Recommended portfolio (for discussion)

**Backbone, now, CPU-only, zero new files:**

- A small **visual grammar** module: 24–32 motifs, palette from lane/category, seed from the entry id.
- **Top 8 edition cover** as HTML type over an inline SVG field, plus the eight entries plotted on a year axis.
- **Eight moment marks**: rank numeral, year, category glyph, one procedural motif — inline, 1–3 KB each.
- **Parasocialite sigil**: the domain mark plus a year ring and a seeded field, replacing the generic icon.
- **Ways header band**: category colour, date, pick, a small eight-cell matrix of the day's picks.
- **Timeline era bands**: density and phase, inline SVG on `/timeline/`.
- **Literature part cards**: a 24-cell grid with entry counts.

**Small raster layer:**

- **One 1200×630 OG cover per day**, generated from the same data. Either 1 file/day (152 days of headroom) or a Worker/CDN.
- **1–2 sourced photographs per week** for entries/figures where a real image exists.
- **1 AI atmosphere per week** when the GPU returns, reviewed and banked; reuse it by era/theme rather than generating 8/day.

**Later:**

- Motion loops for the hero or a feature, hosted off the page deploy.
- A CDN if the raster layer grows beyond the file budget.

## 7. Phasing and effort (estimates)

| Phase | Work | Output | Risk |
|---|---|---|---|
| 0 | Grammar + 3 prototypes: cover, moment mark, figure sigil | no deploy; review the look | taste, repetition |
| 1 | Top 8 + front page + figure | 1 cover, 8 marks, 1 sigil per day; 0 files | visual noise |
| 2 | Ways + timeline + literature | bands, grids, era art; 0 files | page weight |
| 3 | OG cover + sourced/AI layer | 1 raster/day, 1–2 photos/week | file cap, review |

Phase 0 is the decision point. If the grammar does not look good on three real surfaces, generating more of it will not help.

## 8. What I have not measured

- FLUX throughput on the 4080 (the card is not in the machine; the 2–5 s/image figure is an estimate).
- Cloud GPU and CDN costs.
- Commons hit rate for the remaining 242 entries; the 13/255 coverage is not a ceiling, but the ceiling is unknown.
- Reader response to abstract versus photographic visuals.

## 9. Decisions needed

1. **GPU:** is the 4080 back, or should the plan assume CPU-only for now?
2. **File budget:** raise the 1,000-file cap, add a CDN, or keep all new visuals zero-file (inline SVG/CSS)?
3. **Direction:** typographic/procedural, documentary photography, AI atmosphere, or a mix — and in what ratio?
4. **Granularity:** one cover per day, or a unique visual for each of the eight moments?
5. **AI policy:** are AI images allowed on the daily surfaces (illustrative only, no people), or should they stay a small atmospheric bank?
6. **Review:** who signs off `looked`, and is 10–20 minutes/day acceptable?
7. **Social:** do you want a daily OG/share image, and is external hosting acceptable?
8. **Motion:** stills only, or loops/animation later?

The answers to 1–4 change the architecture. 5–8 change the cadence.

## 10. Status, 19 December 2026

- **GPU is back:** RTX 5070 Ti 16 GB (not the 4080), CUDA torch 2.12.1; FLUX.1-schnell at 3-6 s per 1152x560 frame.
- **Built:** the zero-file visual grammar (`tools/visuals.py`) is live on the Top 8 cards, the edition cover on the front page, `/top8/` and archive days, the figure card, and way pages.
- **Generated:** 64 FLUX frames attempted for 64 entries; 34 kept, reviewed and promoted to `illustrative`; 30 withheld (people, clocks, birds, dogs, detailed rooms, marks). Encyclopedia coverage is 47 of 255 entries with a real image; 40 generated WebP files are deployed.
- **Deploy:** 918 files, 26.3 MB, 449 pages, 82 files under the 1,000 cap.
- **Not done:** the raster OG cover, the timeline era bands, the literature grid and motion loops from the plan above.

## 11. Status, 19 December 2026 (second pass)

- Archive index tiles and by-list cards carry the lane stripe; `/top8/record/` and `/top8/` record rows carry it too.
- All eight way pages carry the daily eight-ways ribbon (`way_mark`, current outlined).
- `tools/verify_visuals.py` in the post tier asserts covers, 8 marks per list, 39 archive/record stripes, 8 ribbons, and the determinism/variation of the functions.
- Still open: raster OG covers, timeline era bands, literature grid, motion loops.

## 12. Vitality pass, 20 December 2026 (UTC still 19 December)

- Slow CSS motion on cover nodes, dashed link, mark motifs and sigil orbit; paused under `prefers-reduced-motion`.
- `js/vitality.js` links hover/focus on Top 8 cards and `/top8/` items to their node on the cover (verified in browser).
- Front-page eight-ways tiles now show the day's editorial pick (`hub-today`), read from `editorial_today.json` when its date matches UTC today.
- `verify_visuals.py` extended to cover motion rules, JS hook, interactive nodes and daily picks; red/green tested.

## 13. Commons pass, 20 December 2026 (UTC still 19 December)

- /commons/ renders a real GitHub Discussions snapshot (`data/commons.json`, 5 seed threads, 0 replies) with rules, categories, open/start links and the fetch time.
- Front page band (latest 3 threads + total + time), hero door, footer link, and an entry-page CTA on all 255 entries.
- `tools/commons.py --fetch` runs in the daily workflow with `discussions: read` and is allowed to fail without stopping the daily edition.
- `tools/verify_commons.py` (post tier) compares the built page, band and entry links to the snapshot; red/green confirmed. No new raster files.

## 14. Image engines built in, 20 December 2026

- **Sourced layer:** `tools/image_scout.py` searches Commons (REST search + batched imageinfo), enforces free licences and must-terms, stages candidates in gitignored `research-cache/image-scout/`, queues metadata in `data/image_scout.json`, and accepts only into `unchecked` + `look.py`. 25 entries gained real sourced photographs.
- **Generative layer:** `tools/gen_simulacrum.py` + `data/simulacrum_prompts.json` render agent-written, entry-specific scenes on local FLUX.1-schnell (ComfyUI, RTX 5070 Ti, ~3 s/frame). 31 generated illustrations accepted after review; frames with people, animals, clocks, lettering, logos or marks were withdrawn and re-prompted. Generated records are always `illustrative` (never `exact`) and say "Generated illustration, not a photograph" in the caption.
- **Coverage:** encyclopedia entries with a local image 47 -> **99 of 255** (32 sourced, 67 generated). Daily Top 8 cards on the front, `/top8/` and archive now resolve entry images; all eight live cards and the Parasocialite photo are images.
- **Gate:** `tools/check_image_pipeline.py` (source tier) plus extended `test_front_copy.py`; `image_audit.py` green; `gates.py --all` green.
- **Budget:** deploy 972 files / 31.9 MB; 28 files headroom under the 1,000 cap, so the next batch needs cleanup or a cap decision. ComfyUI stopped.
