# Automation / agent audit — 20 December 2026

Scope: the scheduled workflows, the daily editor, the sweeper/desk pipeline,
the planner, the image and source backlog, and what a reader actually gets on
`/today/` and the front page. No site code or data was changed by this audit.

## Verdict

The daily page is mostly a **rotation of pre-written banks**, and the one agent
desk built to produce new stories is **dormant and jammed**.

On 20 December 2026 the daily edition contains exactly one newly written
sentence (30 words), six external links, and roughly 1,000 words clipped from
banks written on earlier days. The story shelf has not received a new card since
**6 October 2026** (75 days). The sweeper has seen **323 candidate URLs since 1 November**
(180 Nov, 143 Dec) and put **none** in front of a human.

The finite banks are not the main problem. Rotation is a reasonable reading
path through an encyclopedia. The missing piece is a fresh daily layer produced
by agents that actually read sources, plus a working review-to-publish path.

## 1. What is actually fresh each day

Measured from `data/editorial_today.json` and today's feature list
(`2026-12-20`, theme `ai-companions`):

| Surface | Source | Words | Fresh? |
| --- | --- | ---: | --- |
| Wire | 6 links from Google News RSS, titles/publishers only | 82 | External headlines only; no summaries or article reading |
| Top-8 theme copy | one of 42 pre-written themes in `data/top8_themes.json` | 101 | No |
| Top-8 entry `what` / `why` | clipped from existing encyclopedia entries | 468 | No |
| Top-8 selection | 8 of 265 entries, unseen-first then LRU | — | Selection only; no new claim |
| Figure | Fred Rogers, from 71 selectable figures | — | Selection only |
| Figure `why_today` | one template sentence built from the theme and a wire headline | 30 | **Yes — the only new site-authored prose** |
| Today's file | `the-aten-that-was-removed` (ancient Egypt), 1 of 265 entries | 55 | No; unrelated to the AI-companion theme |
| Practice | `notice-the-manufactured-reply`, 1 of 60 pre-written practices | 51 | No |
| Eight way picks | clipped from entries/stories/placements | 315 | No |

The only news-reactive parts of the edition are the wire list and the theme
choice. The figure, daily file and practice are blind rotations; the figure
even says so on the page ("The figure is the day's separate turn"). Today's
file and theme are unrelated.

The wire is also not reading news in any depth:

- All six wire URLs in the 20 December edition point at `news.google.com`
  redirect URLs, not publisher URLs, although the page note says "Each opens
  the publisher."
- Matching is keyword-only. The 20 December "Sport & crowds" item is
  "NFL Fans Are Screaming 'Rigged' After Refs Make Brutal Phantom Call…" —
  a refereeing complaint admitted because the title contains "fans".

## 2. The agent desk is built, but dead

`tools/counter.py` is a real sweeper/classifier/drafter with Anthropic and
OpenAI-compatible paths, budget limits, a binned-title memory, and a voiced
prompt. `tools/feeds.json` has 11 Bing News queries (one per section) plus four
RSS feeds. `refresh-hourly.yml` runs it.

What is actually happening:

1. **No model credentials exist.** `gh secret list` shows only the Cloudflare
   account/token; `gh variable list` shows only the Pages project. There is no
   `PARASOCIALIZE_KEY`, provider, model or budget. The 04:43 UTC sweep on
   20 December reports `model: "none (raw filing only)"`, 28 candidates,
   **4 fresh, 4 filed raw, 0 drafted, 0 rejected** — and `seen.json` grows
   461 -> 465 while `queue.json` still starts with the same 60 old records.
   Under the current configuration the model path cannot run, and the four
   new raw drafts are lost on arrival.
2. **The queue is a 60-item dead end.** `data/queue.json` holds 60 records:
   57 `awaiting_lens`, 3 `awaiting`. **59 of the 60 already have a `decision`**
   (decisions dated 4–6 October 2026); only one lacks one. `counter.py` keeps
   every entry whose `state` is `awaiting`/`awaiting_lens` even when it has
   been decided, then appends new drafts at the end and slices the result to
   60. The existing 60 therefore evict every new draft before it can be shown.
3. **Seen-before-queued loses stories permanently.** `counter.py` writes every
   fresh candidate into `seen.json` before classification and before the queue
   slice, so candidates dropped by the jammed queue are never reconsidered.
   Evidence: `data/seen.json` has 465 URLs (108 in Sept, 34 in Oct, 180 in Nov,
   143 in Dec); the queue has no records newer than October; the Nov–Dec 323
   URLs disappeared without reaching the desk — including four in the
   04:43 sweep that morning.
4. **No publish path exists.** `/desk/` tells the maintainer to set
   `"state":"signed"` in `data/queue.json` and run `build_cards.py`. Nothing
   reads `state: signed`; `build_cards.py` only renders the queue onto the
   noindex desk page, and `data/shop.json` (the public card shelf) is only
   written by the seed/one-off scripts. Following the desk's instruction
   produces no card. There is also a second, stale queue: `data/shop.json` and
   `data/index.json` each carry three old drafts (q-01..q-03) that disagree with
   `data/queue.json`.
5. **The classifier never reads the article.** It receives title + RSS snippet
   (up to 600 chars), not the linked page. That is thin evidence for a site
   whose rule is that every claim has a source that was read.
6. **Monitoring watches liveness, not output.** `sweep.json.last_run` updates
   on every run, so the "sweeper last ran N days ago" warning never fires while
   the sweeper produces zero drafts. `link_audit.py` warns when the queue
   exceeds 40 ("set budget=0 or clear some") but doesn't fail; the queue has
   been at 60 for weeks. The gap is silent.
7. **Cron cadence is not hourly in practice.** `refresh-hourly.yml` is scheduled
   hourly at :07, but the last 12 GitHub runs span 17–20 December and average
   ~4.8 hours apart (range ~3.3–6.1h). GitHub delays scheduled jobs; budgets
   and liveness thresholds should allow for that.
8. **The planner has no executor and emits noise.** `plan_next.py` writes 40
   ranked actions, but **28 of them are Top-8 "one window" warnings for already
   archived daily lists** (every 8-entry list trivially has one window at stride
   8). The queue action counts only `state == "awaiting"` (3), ignoring the 57
   `awaiting_lens`. Nothing turns an action into an agent task with a status.

## 3. Other content/supply automation

- **Stories:** 48 cards total; by month: Jan 2, Jun 1, Jul 2, Aug 2, Sep 40,
  Oct 1. Newest `filed` is 2026-10-06. The front page no longer promises "one a
  day", but there has been no new story for 75 days and no gate notices.
- **Encyclopedia:** 265 entries, up 10 this pass. **84 verified**, 181 not;
  606 source records, 108 with no locator, 46 `needs-source`. Entries with no
  local image: 166 (99 have sourced or generated images).
- **Planner work order:** top real gaps are `divine` (15 entries, 0 stories),
  thin media (`stage` 5, `visual_art` 7, `comics` 8, `sport` 10) and thin
  decades. None is dispatched to an agent.
- **Image pipeline:** `image_scout.py` (Wikimedia search + licence filter +
  staging + `--accept`) and `gen_simulacrum.py` (local FLUX via ComfyUI) exist
  and work, but are manual-only and run when a human starts them. 166 entries
  still show plates. `look.py` is the manual visual check.
- **Entry expansion:** `expand.py` validates and places agent-drafted entries
  (schema, shelf test, chronology, sources) and refuses bad ones. No agent
  feeds it; `data/expand-queue.json` is last batch's leftovers (already
  applied).
- **What does work well:** `daily.py` + `curate-twice-daily.yml` runs the whole
  daily build, gates and package from one command; `watchdog.yml` re-dispatches
  if `main` is stale for 30h; `archive.py` honestly declares gaps; the post,
  visual and source gate tiers are strong enough to let an agent draft into a
  quarantine area safely.

## 4. Where agents can genuinely improve this

Ranked by impact per unit of work, with the constraints that matter on this
site (never invent a citation, a quote, a date or an activity; keep human
sign-off for published prose unless the text is purely quoted/linked).

### P0 — Repair the existing agent desk (small, mechanical, unlocks everything)

1. **Fix queue lifecycle in `counter.py`.**
   - Keep only undecided drafts in the live queue (or move decided rows to a
     `reviewed.json` archive); never let decided/old rows consume the 60 cap.
   - Append new drafts, do not truncate from the tail; cap by dropping oldest
     undecided only after explicit review state.
   - Record a candidate in `seen.json` only when it is queued or explicitly
     binned/rejected, never when it is merely seen.
   - Remove the duplicate stale queue from `data/shop.json` / `index.json` or
     make one source of truth.
2. **Build the missing sign-off bridge.** A tool (e.g. `tools/sign_draft.py`)
   that takes a queue id, validates section/law/shelf/source URL/placement,
   writes a complete card into `data/shop.json`, updates story placements and
   removes it from the queue; or have `counter.py` write a signed flag only
   through that command. Replace the desk's false "set state signed" note with
   the real command. Keep human sign-off as the gate.
3. **Turn the model on deliberately.** Add `PARASOCIALIZE_KEY` and
   `PARASOCIALIZE_PROVIDER` / `PARASOCIALIZE_MODEL` / `PARASOCIALIZE_BUDGET` /
   `PARASOCIALIZE_MAX_CALLS` / `PARASOCIALIZE_RECENCY_DAYS` to repo
   secrets/variables. Start at a low budget (e.g. 3–6 drafts per run, daily
   cap) and log calls/cost per sweep.
4. **Read the article before classifying.** Fetch the resolved publisher page
   for each fresh candidate (title, date, first N chars of body), pass the
   title/date/excerpt to the model, record the fetched text/URL, and reject
   when the fetch fails or the page does not support the snippet. Treat page
   text as untrusted data (prompt-injection boundary); never let fetched text
   issue instructions.
5. **Resolve links before display/storage.** Google News RSS links are
   `news.google.com` redirects; resolve them to the publisher URL (the Bing
   path already exists for this reason) or store both, and verify with HEAD/GET
   before a card can be signed.
6. **Replace liveness checks with output checks.** `daily --check` /
   `link_audit` should fail or warn when: fresh candidates exist and none were
   drafted or binned; queue has decided items or is full while new items are
   being seen; `sweep.filed_raw` is nonzero without a key; newest story is
   older than N days. `plan_next.py` should stop counting `awaiting_lens` as
   zero and should not emit "top-8 window" actions for archived dated lists.
7. **Consolidate the two news ingesters.** `editor.py` (Google News RSS, wire)
   and `counter.py` (Bing News + RSS, desk) currently fetch, dedupe and store
   news independently. One candidate store (URL, resolved publisher URL, title,
   fetched text, date, group, status, decision, timestamps) should feed the
   wire, the sweeper and the desk.

### P1 — Add a genuinely fresh daily layer (the actual answer to "just cycling")

Do **not** try to auto-write eight new encyclopedia entries a day; the source
standard will not survive it. Keep Top 8 as a curated path through a growing
record, and add a separate daily fresh product:

8. **Daily grounded brief — "The wire and the record".** Each day an agent
   reads 3–6 of the day's wire articles (full fetched text), writes a short
   edition intro (e.g. 250–500 words) that (a) states what each linked piece
   says with attribution, (b) connects it to 2–4 existing encyclopedia entries,
   and (c) marks the paragraphs' sources inline. Every factual sentence must
   quote or paraphrase a recorded excerpt; no excerpt = no sentence. Publish
   only after a deterministic source-match gate (or human sign-off at first).
   This gives every day original, relevant prose tied to today's news and the
   record.
9. **One new sourced entry per day (or 3–5 per week) through `expand.py`.**
   Use the planner's real gaps + today's wire to choose a topic; have an agent
   fetch sources (publisher pages, Wikipedia API, public records), write
   entry + significance + claims + relations + placement into
   `data/expand-queue.json`, run `expand.py --check`, then land with
   `verified: false` until a human promotes it. Start with 1 entry/day so the
   265-entry pool grows alongside demand rather than being consumed by it;
   auto-derive new figures/themes/tags from accepted entries as done this pass.
10. **Make the daily selection relevance-aware.** `choose_knowledge_entry`
    should prefer entries matching today's theme/wire (with a visible fallback
    when none match) instead of random unseen-first rotation; `choose_practice`
    should prefer a practice whose tags/entry match the theme; `choose_figure`
    should either tie to the theme or say plainly there is no match (today's
    "separate turn" reads like a bug). If no bank item matches, the daily brief
    can commission a fresh practice/exercise from the theme.
11. **Restart story production through the repaired desk.** Once steps 1–6
    work, the sweeper's drafts (article-read, source-verified) become the daily
    story queue; the maintainer signs the ones that meet the bar. Target
    1–2 published cards/day or a stated lower cadence the site actually keeps;
    a gate checks the newest card age against that claim.

### P2 — Agent maintenance and backlog

12. **Citation locator / verification agent.** 108 source records have no
    locator, 46 are `needs-source`, 181 entries are not entry-level verified.
    An agent can search for the cited work, confirm identity (DOI/Crossref or
    page match), add URL/DOI, store the fetched evidence and propose
    verification; unknown stays unknown. Human spot-check before flipping
    `verified`.
13. **Image scout batches.** For the 166 entries without a local image, run
    `image_scout.py --search` in small batches, save contact sheets, let the
    agent propose licence-safe candidates, and human `--accept`/`look.py`.
    Use `gen_simulacrum.py` locally only for non-photographable entries (it
    requires ComfyUI/GPU, not CI). Schedule the search/staging half on GitHub;
    keep visual sign-off human.
14. **Planner dispatcher.** Turn each real `plan_next` action into an agent
    task with state (open/drafted/blocked/done), and drop impossible/archived
    actions. Track weekly throughput; otherwise the work order is prose.
15. **Distribution and archive.** Add a daily RSS/JSON feed for `/today/` if
    useful; daily archive pages add one file per day and the deploy is 830/1000
    files (170 headroom ≈ five months at current growth) — plan the 1,000-file
    guard (wrangler supports far more) before adding daily images/entries at
    scale.

## 5. What not to automate

- Do not let an LLM publish a factual claim without a fetched source excerpt
  attached; keep the `retrievable`/`unverified`/`needs-source` vocabulary and
  never promote a record to verified without reading it.
- Do not invent Commons replies, user accounts or activity; Commons is real
  GitHub Discussions and stays human-owned.
- Do not chase "no repeats ever" in the Top 8 by generating eight entries a
  day; keep rotation honest (the 21-day gate already works) and put the
  novelty where it belongs — the daily brief, new sourced entries and the
  story desk.
- Do not ship the desk's advertised `state: signed` workflow until the bridge
  exists.

## 6. Suggested sequence

| Step | Deliverable | Effort |
| --- | --- | --- |
| 0 | Repair queue/seen logic, one queue source, output-based health gates | Small |
| 1 | `sign_draft` / publish bridge + corrected desk instructions | Small |
| 2 | Enable model key/budget + article fetch + publisher URL resolution | Small–medium |
| 3 | Daily grounded brief with quote-anchored sources + gate | Medium |
| 4 | Research agent drafting one sourced entry/day through `expand.py` + human promotion | Medium |
| 5 | Relevance-aware file/practice/figure selection | Small |
| 6 | Image-scout and citation-verification scheduled batches | Medium–large |

The existing code is roughly 70% of an agent desk already: the classifier,
validator, source gate, image pipeline and planner exist. The missing 30% is
the lifecycle, the article reading, the publish bridge and one fresh daily
output.
