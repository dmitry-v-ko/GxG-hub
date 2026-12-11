# Signals module: concept

**Status:** draft for owner review, 2026-12-11. Not accepted, not implemented.
No code, deployment, data or access change is authorized by this document.

**Sources of the decisions.**

- Owner decisions of 2026-12-11, given in a live conversation with the
  architect ("Mastra v2 decomposition inventory"), recorded in section 1 as
  A1–A3.
- Owner decisions and answers D1–D11 of the earlier draft concept
  ([gxg_agents_v2 PR #396](https://github.com/dmitry-v-ko/gxg_agents_v2/pull/396),
  `docs/plans/signal-search-module-concept.md`, revision of 2026-12-11), carried
  into sections 3–6 of this document and reconciled with A1–A3.
- [Decision: Mastra v2 decomposition](../../decisions/2026-12-10-mastra-v2-decomposition.md)
  (owner, 2026-12-10) for host, data and the Hub boundary.

**Companion files.** The goal is in the intent
[`intent/signals-module/intent.md`](../../../intent/signals-module/intent.md).
The keep/drop review of the old code is
[`old-code-review.md`](old-code-review.md).

**Where this document wins.** Where it disagrees with an earlier document,
section 7 names the statement it replaces. If this document and the intent
disagree, this document wins and the intent is fixed.

---

## 1. Owner decisions of 2026-12-11

### A1. GxG Hub is the center of the whole system, as a dispatcher only

- Hub stores access (principals, grants, approvals, audit) and routes calls
  between modules. It holds no business logic and no business data.
- Signals, scoring and workers live in their own modules. Each module is
  reached only through Hub, so a module can be replaced or rewritten without
  touching the others.

### A2. Mastra is the center only inside the signals module

- Inside the signals module, the scoring workflow, the collection schedules
  and the module's agents run on Mastra, used as a library.
- Mastra is **not** the center of the whole system, for three reasons the
  owner accepted:
  1. **Blast radius.** The old monolith built around Mastra ran out of memory
     on 2026-12-01 and took every function down at once. One module per
     process limits a failure to that module.
  2. **Missing controls.** Mastra is a library for agents and workflows. It has
     no access control, no approvals and no audit journal; Hub already has all
     three.
  3. **Not every module is on Mastra.** Some modules are written in other
     stacks (for example the Telegram service in Python). They all connect
     through Hub, so the center must be stack-neutral.

### A3. The signals flow

```text
collection ──► one unified card ──► store (14 days) ──► scoring against ──► workers take
Apify + own        hard core +         warehouse,           plain-text        what they need
parsers + TG       payload + raw       one card per item     profiles          through Hub
```

1. **Collection** through Apify and own parsers (and the Telegram service
   through Hub) produces one unified card per item.
2. **Store.** Cards are kept in the module's store for two weeks, then deleted
   with their raw originals.
3. **Scoring.** Cards are scored against plain-text profiles.
4. **Workers** take what they need. What a worker does with a card is outside
   the module.

This answers open question 4 of the
[2026-12-09 decision record](../../decisions/2026-12-09-system-direction-and-mvp1.md)
("Signals: only collection into a store, or also scoring and action
candidates"): **collection, store and scoring** belong to the module; action
candidates, hypotheses and effects belong to workers.

---

## 2. Place in the system

```text
 owner's Claude Desktop      workers (analyst, content, sales, ...)     other modules
          │                         │            ▲                        (Telegram service, KB, ...)
          ▼                         ▼            │                                ▲
   ┌──────────────────────── GxG Hub: access, grants, approvals, audit, routing ─┴──────┐
   └──────────────┬──────────────────────────────────────▲─────────────────────────────┘
                  │ signals.* tools (MCP)                │ telegram.* tools (MCP)
                  ▼                                      │
   ┌──────────── signals module (own repository, own process, own DB schema) ─────────┐
   │  Mastra library: collection schedules, scoring workflow, settings agent         │
   │  collection bindings ─► normalizer ─► warehouse ─► pre-filter ─► scoring        │
   │  Apify │ own parser │ Telegram-through-Hub         budget ledger in code         │
   └──────────────────────────────────────────────────────────────────────────────────┘
```

- Every arrow that crosses the module boundary is a Hub tool call. The module
  publishes its `signals.*` tools through Hub and calls other modules' tools
  (for example `telegram.messages.collect`) through Hub.
- The module has no code dependency on `gxg_agents_v2`, on Hub internals or on
  any worker.
- Workers are separate modules. Our pilot workers are built as Mastra workflow
  masters with processors, as in draft D5, which stands. The Hub tool, not the
  library, is the contract, so a module in another stack (for example the
  Python Telegram service) works with the signals module the same way (A2).
- Paid providers that Hub does not front (Apify, the scoring model, the
  embedding model) are called by the module directly with credentials owned by
  the module, read-only, no external effects (as in
  [step 3 Q-3-2](../mastra-extraction/step-3-signals.md#10-owner-questions)).
  A Hub connector is added only when a second module needs the same provider.

## 3. Inside the module

### 3.1 Components

| Component | Owns | Does not do |
| --- | --- | --- |
| Capability registry | Capabilities ("reddit.posts.by_query", "telegram.messages.by_chat", ...) with input schema and bindings | Fetching |
| Collection | Runs one binding for one request: budget admission, start, wait, read results, record cost | Relevance |
| Binding: Apify | One general connector: actor choice, actor input config, probe on a small limit, run, dataset read | Per-source code |
| Binding: own parser | One small containerized service per source behind the same capability | Anything outside its source |
| Binding: Telegram | `telegram.*` tools of the Telegram service through Hub; webhook hints trigger a normal collect | Telegram sessions |
| Normalizer | Provider record → card: hard core, `payload` JSON, raw original, dedupe key, request metadata split off | Interpretation |
| Warehouse | Cards, raw originals, run and cost records, statistics, retention | Worker state |
| Pre-filter | Embeddings of card text and profile text; cheap similarity gate | Final score |
| Scoring | Mastra workflow; scoring agent gives score 1–10 and a reason per (card, profile) | Actions |
| Profiles | Plain-text profile per tenant customer, change history, reactions | Versioned settings objects, UI editors |
| Settings agent | Mastra agent that changes keywords, sources and schedules only through the module's own tools | Anything a tool does not allow |
| Budget ledger | Admission of every paid call in code | Prompt-level limits |
| Enrichment | Side station: on-demand trip for one entity, called by a worker or by the scoring workflow; result written into a shared entity card with the date it was fetched; same connector limits as collection; price cap per call | Article research (stays inside the content worker, never written to the warehouse) |

Mastra is used for: collection schedules (Mastra scheduler with its own store
in the module's schema), the scoring workflow, the scoring agent and the
settings agent. Ports keep Mastra out of the card, warehouse and ledger code,
so the library can be upgraded or swapped inside the module without touching
the store or the tool contracts.

### 3.2 Card

Hard core (columns): `id`, `type` (`post`, `comment`, `video`, `page`,
`message`, ...), `source` (`reddit`, `linkedin`, `telegram`, `youtube`,
`google`, `threads`, `facebook`, ...), `link`, `author` (source-native, as the
source gives it), `date` (nullable).

Service columns: `collected_at`, `dedupe_key` (source + native id, or a content
hash), `binding`, `collection_run_id`, `text` (title + body as one searchable
text), `expires_at` (`collected_at` + 14 days).

Flexible part: `payload jsonb` holds every other item field the provider
returned. A new source or field needs no migration.

Raw original: the exact provider record, in a sibling table, tenant-scoped,
deleted with the card.

Request metadata (the ordering tenant's query, search terms, actor input
echoes) is never stored on the shared card or in `payload`. It goes into a
tenant-owned link record (`card_id`, `tenant_id`, `keyword`,
`collection_run_id`). Each binding declares which fields are request metadata.

### 3.3 Store and retention

- Postgres, module schema `signals` on the VDS `modules-db`, one owner role and
  one runtime role (decision 2 of 2026-12-10).
- Scale target: 10,000 cards per day without redesign, about 140,000 live
  cards at 14 days.
- `cards` and raw originals are partitioned by day; retention drops whole
  partitions older than 14 days. Scores, vectors and links go with the card.
- Statistics per day, source, keyword and binding (counts, duplicates,
  pre-filter pass rate, score distribution, cost) are rolled up before a
  partition is dropped and kept 4 months. They hold no card content.
- Workers keep their own snapshot of each card they take, so warehouse
  deletion never breaks a worker.
- The module's schema is covered by the nightly off-server VDS backup
  (decision of 2026-12-10, section 2).

### 3.4 Scoring

1. Pre-filter: one embedding per card text and per profile text; cards below a
   per-profile similarity threshold are not sent to the model.
2. Scoring workflow (Mastra): card core, text, selected `payload` fields and
   the profile text → `{ score: 1..10, reason }`, structured output validated in
   code. One row per (card, profile) with model id, profile text hash and cost.
3. Every card newly linked to a tenant is scored for that tenant's profiles,
   whether the card is new or already existed.
4. Reactions reported by workers (taken, rejected, "not about this") are stored
   and feed a profile-refinement step that proposes new profile text. Whether
   it applies automatically or after owner approval is open (Q-S4).
5. The scoring workflow may request enrichment for an entity of a card (draft
   D6), within the enrichment budget.
6. Scoring model: "Jev" through OpenRouter (owner answer Q4 of the draft).
   Price not verified; a paid model whose full cost bound is unknown is refused
   by the ledger until its prices are recorded.

### 3.5 Contract with workers (tools through Hub)

| Tool | Purpose |
| --- | --- |
| `signals.cards.query(profile, tags?, sources?, min_score?, since?, cursor)` | Scored cards for the caller's tenant; a cursor per worker delivers each card once |
| `signals.cards.get(id)` | Full shared card and `payload`; raw original only for the tenant whose run fetched it |
| `signals.collection.order(capability, input, limits)` | Order a collection; results land in the warehouse and are scored as usual |
| `signals.enrichment.request(entity_ref, kind, max_cost)` | One on-demand entity trip; returns and stores the shared entity card with its fetch date (draft D6) |
| `signals.reactions.report(card_id, profile, reaction, note?)` | Worker feedback for profile refinement |

Control tools (owner's Claude Desktop and the settings agent use the same
ones): `signals.keywords.*`, `signals.sources.*`, `signals.bindings.*`,
`signals.schedule.*`, `signals.apify.actor.inspect/configure/test`,
`signals.budget.*`, `signals.stats.get`, `signals.profile.get/propose`.

Hub decides who may call which tool, records the audit and runs approvals. The
module builds no access system and no action log of its own (A1, A2).

### 3.6 Tenants and budgets

- A tenant is one row: id, name, budget limits, status. Tenant identity comes
  from the Hub caller identity, never from tool arguments.
- Pilot tenants: GXG, Reverse, Epstein.
- Cards are shared across tenants; profiles, scores, reactions, keyword links,
  settings, budgets and statistics are per tenant and isolated in code and
  queries.
- A request already covered by a fresh run of the same capability and input
  is answered from the warehouse without a new paid run.
- Every paid call reserves its hard cost upper bound atomically before it
  starts and is refused if it does not fit. Collection and enrichment are
  admitted against the ordering tenant's ledger and the global ledger of the
  category. Scoring is admitted against one global cap only: its split between
  tenants is not set in the pilot (draft D11); per-tenant scoring cost is still
  recorded for statistics. A call with an unknown outcome keeps its
  reservation until reconciled.
- Pilot budgets per month: collection 50 USD in total (GXG 37.50, Reverse
  6.25, Epstein 6.25); scoring at most 30 USD (target about 10); enrichment
  10 USD with a cap on every call. Embeddings and Apify probes are counted.
- First branch (draft D11, Q1): broad collection through Apify across all
  sources (LinkedIn, Reddit, YouTube, Google, Threads, Facebook and others),
  plus Telegram; not limited to Reddit and Google.
- Pilot metric (draft D11, Q2): the share of high-scored cards that workers
  took into work, per tenant. The "high score" threshold (for example 8 of 10
  and above) is fixed in the module spec before the pilot starts.
- Default schedule: Telegram once per hour, other sources once every 6 hours;
  a schedule change is refused if its projected cost exceeds the budget.

### 3.7 Personal data

Pilot rule (draft D10): collected data is stored as it comes; the only
protection for new cards is the 14-day deletion and aggregates-only
statistics. Erasure requests still have to reach the frozen old `signal_v12`
tables that hold personal data until those tables are dropped; the module
carries the old erasure code for that only (step 3 AC-3-16, revised in
section 7). The legal
side is not addressed in the pilot. Hub-side PII grants for Telegram
participants data (`ext:read:pii`) still apply, because they are a Hub access
rule, not module logic.

## 4. Host, repository, deployment

- Own repository (draft Q5; name open, Q-S1). Code is copied from the old
  monolith per [old-code-review.md](old-code-review.md) and simplified; the new
  repository never imports from `gxg_agents_v2`.
- Runs on the VDS `hermes-eu-01` as its own compose stack with a memory cap
  (decisions 1 and 8 of 2026-12-10). This replaces the draft's "Railway or VDS,
  chosen later".
- Registered in Hub as an MCP connector; deployment recorded in the home-coding
  registry `data/deployments.json` when first deployed.
- Step 3 gates of the extraction specs still apply (G-0: the Railway-to-VDS
  migration finished and stable; capacity measured first).

## 5. Why this shape

| Choice | Reason |
| --- | --- |
| Hub as dispatcher only | One place for access and audit; modules stay replaceable (A1) |
| Mastra inside the module only | Failure stays inside one module; Hub keeps the controls Mastra lacks; non-Mastra modules plug in the same way (A2) |
| Scoring in the module | The owner's flow ends with scored cards; workers should not each re-score the warehouse (A3) |
| One card with core + JSON + raw | New sources need no migration; raw kept for re-normalization within 14 days |
| 14-day store, workers keep snapshots | Store stays small and cheap; workers own what they keep |
| Budgets in code | A prompt cannot overspend |

## 6. Open questions

| # | Question | Default until answered |
| --- | --- | --- |
| Q-S1 | Module repository name | `gxg-signals-service`, following `gxg-kb-service` and `gxg-telegram-service` |
| Q-S2 | Migrate old `signal_v12` collection data, or start empty | Start empty: with 14-day retention old cards expire at once; the old schema is frozen and dumped, nothing is deleted |
| Q-S3 | Is an own parser part of the pilot, or Apify and Telegram first | Apify and Telegram first; the first own parser follows the binding statistics |
| Q-S4 | Profile refinement from reactions: automatic or owner-approved | Agent proposes, owner approves through a Hub tool |
| Q-S5 | Retention of enrichment entity cards | 14 days, as cards |
| Q-S6 | Raw originals in Postgres or object storage | Postgres; object storage if raw records turn out large |
| Q-S7 | Pilot window and success target for the metric "share of high-scored cards taken into work" | 4 weeks; target set by the owner after two weeks of data |
| Q-S8 | Old scoring and action workers when collection moves (step 3 Q-3-1) | Stop at the step 3 cutover; the new module scores from then on |
| Q-S9 | Rollback after cutover with the new card model (the step 3 reverse copy needs the old table shape) | Design requirement for the module spec. Default: the old runtime stays frozen with schedules paused; rollback pauses the new schedules and resumes the old ones; cards collected by the new module are not copied back (they expire in 14 days); the owner confirms this loss is acceptable |

## 7. What this document changes in earlier documents

| Earlier statement | Where | Now |
| --- | --- | --- |
| "Signals is a narrow pipe … Scoring … belong[s] to the analyst role (step 4)" | [step-3-signals.md](../mastra-extraction/step-3-signals.md), role paragraph; [extraction README](../mastra-extraction/README.md#signals-role-resolution-of-the-conflict) | Scoring belongs to the signals module (A3). Hypotheses, action candidates, dispatch and outcomes stay with workers (analyst role) |
| Row 8: "collect → store; analyst role owns scoring/hypotheses" | [2026-12-10 decision record](../../decisions/2026-12-10-mastra-v2-decomposition.md#3-per-part-targets) | Collect → store → score in the module; analyst owns hypotheses |
| Step 3 "not carried": `mastra-scoring`, scoring workflows, `keyword-scoring`, `evaluate-*` | step-3-signals.md §2 | `mastra-scoring` and the profile scorer agent are taken as the base of the new scoring workflow; the old evaluation and scoring-workflow machinery stays dropped (see the review) |
| Step 3 carries collection code and migrates `signal_v12` collection tables | step-3-signals.md §2, §3 | Open (Q-S2); default: start empty, new card model, freeze and dump the old schema |
| Open question 4: Signals only collects, or also scores and makes candidates | [2026-12-09 decision record](../../decisions/2026-12-09-system-direction-and-mvp1.md) | Answered by A3: collects, stores and scores; no candidates |
| Host "Railway or the Hermes VDS, chosen later"; concept lives in the Mastra v2 repository | gxg_agents_v2 PRs #396, #397 (drafts, not merged) | VDS (2026-12-10 decisions); this document and the intent live in GxG-hub until the module repository exists, then move there. PRs #396 and #397 are superseded by this PR |
| Workers are "Mastra workflow masters with processors" (D5) | gxg_agents_v2 PR #396 | Unchanged for our pilot workers; A2 only adds that the Hub tool is the contract, so non-Mastra modules work the same way |
| Feedback and outcomes outside the module | step-3-signals.md role paragraph and "not carried" list (`process-feedback`) | Worker reactions are stored in the module to refine profiles (draft D4); outcomes stay with workers |
| Read facade `signals.items.search/get`, results filtered by the `pii` group, no consumer grants in step 3 | step-3-signals.md §3 "Read facade", §4, AC-3-09 | Replaced by the `signals.cards.*` and other tools of section 3.5; workers of the pilot tenants get grants. AC-3-09 is replaced by tenant-isolation tests in the module spec. The participants driver that produced `phone`/`photo_refs` is not carried, so no new card holds those fields |
| Erasure after cutover runs against `signals` and the frozen tables | step-3-signals.md §3 "Personal data", AC-3-16 | Revised: against the frozen `signal_v12` tables only, with the same dedicated legacy role; new cards follow D10 and the 14-day deletion |
| Migration tool `migrate_from_signal_v12.ts`, count reconciliation | step-3-signals.md §3, §5.2 step 4, AC-3-06, AC-3-07 | Suspended until Q-S2 is answered; with the default (start empty) the backup and freeze of step 4 stay, the copy does not run |
| Rollback by `--reverse` copy into `signal_v12` | step-3-signals.md §6, AC-3-14 | Not usable with the new card model; replaced by open design requirement Q-S9 |
| Collect writes `source_inbox_items` with the old dedupe keys; post-cutover runs write `source_inbox_items` | step-3-signals.md AC-3-03, AC-3-17 | Revised: writes cards with the card `dedupe_key` (section 3.2); otherwise unchanged |
| `move_schedules.ts` export/import of old per-Source schedules | step-3-signals.md §3 "Scheduling", AC-3-05 | Revised: the never-both rule and the per-source lease stay; the import maps old Sources to the module's capability requests, defined in the module spec |
| New repository "contains none of the not-carried modules" | step-3-signals.md AC-3-01 | Revised to the keep list of [old-code-review.md](old-code-review.md) |

What the table does not list in the step 3 spec stands: gates G-0 and
G-3a–G-3c, capacity (§5.1), the freeze and backup of §5.2 steps 3–4, the
never-both-schedulers rule, Hub grants for Telegram collection and the
`ext:read:pii` widening path, AC-3-02, AC-3-08, AC-3-10 to AC-3-13 and AC-3-15.
The acceptance criteria named in the table are rewritten in the module spec.

---

REVIEW: independent review of this document is required before any merge
question. Merge only on the owner's explicit yes.
