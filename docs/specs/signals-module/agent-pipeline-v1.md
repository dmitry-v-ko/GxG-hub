# Signals module: agent-run pipeline on the VDS

**Implementation:** repository `gxg-signals-service` (private). Hub tool names have
exactly three parts, so the lease tools are `signals.lease.acquire` and
`signals.lease.release`.

**Status:** accepted by the owner on 2026-12-19, with the corrections recorded
below; development of the first version is authorized. Not authorized: live
collection, paid runs, writing real data to the CRM. Open owner questions stay
open where marked. The old collection (`signal-source-collection-v12`) stays
paused. Hexagonal architecture is a mandatory requirement of the owner (section 13).

**Owner request (2026-12-19).** Rebuild signal search on the VDS as a modular
pipeline with one contract for every source (Apify, own parsers, Google and
others); profiles and scoring set in plain language through an LLM; evaluate
MCP through Hub; a replaceable agent runs the pipeline itself (start, slow
down, stop, resume) by queue, processing speed and worker load; question the
need for an admin panel and dashboards; hexagonal architecture, one source of
truth; reuse `signal_v12`.

**Builds on.** [`concept.md`](concept.md) (owner decisions A1–A3 of
2026-12-11) and [`old-code-review.md`](old-code-review.md). This document keeps
the card, store, retention, tenants and budgets of the concept and changes
three things (section 9): who runs the pipeline, whether Mastra is needed in
the first version, and that there is no UI.

---

## 1. Decision in one paragraph

The pipeline is a small service on the VDS with one Postgres schema as the
only source of truth. Sources plug in through one port; adding a source adds a
folder, not a core change. Work moves through queues in that same database.
**Code enforces hard limits** (budget, queue size, concurrency, error breaker)
and never lets the system overload, even with no agent at all. **The agent
decides** inside those limits: which source runs, how fast, when to pause and
when to resume. The agent reaches the pipeline only through `signals.*` MCP
tools published through Hub, so any agent with the grant (Claude and Codex both,
another one tomorrow) can run it. The owner talks to the agent; there is no
admin panel.

## 2. Scheme

```text
 owner (voice / Telegram / Claude Desktop)
            │ plain language
            ▼
   ┌────────────────────┐   signals.* MCP tools    ┌───────────────── GxG Hub (VDS) ─────────────────┐
   │ pipeline agent      │ ───────────────────────► │ access, grants, approvals, audit, routing       │
   │ (Claude or Codex)    │ ◄─────────────────────── └───────────────┬───────────────────▲─────────────┘
   └────────────────────┘                                          │                   │ signals.cards.*
                                                                    ▼                   │
   ┌────────────────────────── signals service (VDS, own container) ─────────────────────┴───────┐
   │  inbound adapter: MCP server (tools)            inbound adapter: scheduler tick (1 min)      │
   │        │                                               │                                     │
   │        ▼                                               ▼                                     │
   │  ┌──────────────────────────── core (no I/O) ─────────────────────────────┐                  │
   │  │ source registry · governor (limits) · card normalizer · dedupe         │                  │
   │  │ budget ledger · profile versions · score policy                        │                  │
   │  └───────┬───────────────┬──────────────────┬──────────────┬──────────────┘                  │
   │   SourcePort       QueuePort          StorePort      ScoringPort                             │
   │   ├ apify          (Postgres          (Postgres      ├ llm (OpenRouter, structured output)   │
   │   ├ own parser      SKIP LOCKED)       schema        └ embeddings pre-filter (later)         │
   │   ├ google                               signals)                                            │
   │   └ telegram via Hub                                                                         │
   │                                                                                              │
   │  workers: fetch ×N  ─►  normalize  ─►  score ×M          (each takes jobs from QueuePort)    │
   └──────────────────────────────────────────────────────────────────────────────────────────────┘
                          │
                          ▼ Postgres `signals` on VDS: sources, runs, jobs, cards, scores,
                            profiles, ledger, pipeline_state, events   ← one source of truth
```

- **Hexagonal.** The core is pure code: it decides, it does not call the
  network. Everything that does I/O is an adapter behind a port. MCP is an
  inbound adapter, like the scheduler tick; replacing MCP with HTTP or a CLI
  changes no core code.
- **One source of truth.** Pipeline state (mode and rate of every source),
  queue, cards, profiles, budgets and the event log live in the one schema.
  The agent keeps no state of its own; it reads `signals.pipeline.status` every
  time. A new agent starts from the same facts as the old one.
- **Placement.** One container next to Hub on `hermes-eu-01` (8 cores, 24 GB;
  Hub takes 4–6 GB). The service is capped at 2 GB of memory and 2 cores so a
  failure cannot take Hub or Hermes down (the reason behind A2 of the concept).

## 3. One contract for every source

> Refined by sections 12–13: the source contract below is split into a
> capability (public input, card output), bindings (data: provider target,
> mappings, limits, price) and the `CollectionTransport` port with the
> `apify-mcp` and `http` adapters. Sections 12–13 win where they differ.

A source is one folder with a manifest and two functions. The core knows only
this contract.

```ts
// port: SourcePort (core/ports/source.ts)
export interface SourceAdapter {
  manifest: {
    id: string;                     // "google.search", "reddit.posts", "vcru.rss"
    kind: 'apify' | 'parser' | 'api' | 'hub';
    inputSchema: JSONSchema;        // what a collection request may ask
    limits: {
      maxConcurrentRuns: number;    // hard, enforced by the governor
      maxItemsPerRun: number;
      maxRunsPerHour: number;
      costPerItemUsd: number;       // upper bound for the budget ledger
    };
    requestMetadataFields: string[]; // never stored on the shared card
  };
  fetch(req: FetchRequest, ctx: FetchContext): AsyncIterable<RawRecord>; // pages, cancellable
  normalize(raw: RawRecord): CardDraft | null;                            // pure
}
```

- `fetch` hides how the source works: an Apify run (start, poll, read dataset),
  an own parser over HTTP, a search API, or a Hub tool such as
  `telegram.messages.collect`.
- `normalize` turns one provider record into the card of
  [concept §3.2](concept.md#32-card): hard core, `payload`, raw original,
  dedupe key.
- Apify sources share one generic adapter: a new Apify source is a manifest
  with an actor id, an input template and a field map, with no new code.

### Example: adding a new source

Goal: add the vc.ru RSS feed as an own parser. (Illustration of the contract
only; the first version's sources are Reddit and LinkedIn, section 12. In
section 12 terms a folder like this is one binding of a capability.)

1. Create `sources/vcru-rss/manifest.json`:
   `{ "id": "vcru.rss", "kind": "parser", "inputSchema": {"query": "string"},
   "limits": {"maxConcurrentRuns": 1, "maxItemsPerRun": 200,
   "maxRunsPerHour": 4, "costPerItemUsd": 0} }`.
2. Create `sources/vcru-rss/adapter.ts`: `fetch` reads the RSS URL and yields
   items; `normalize` maps title, link, author, date and text.
3. Add a fixture with three real items and run the shared source test suite:
   it checks the manifest against the schema, that `normalize` gives valid
   cards and that `fetch` stops on cancel.
4. Deploy. The registry picks the folder up and the source appears in
   `signals.sources.list` as `paused`.
5. The owner tells the agent "подключи vc.ru для профиля GxG"; the agent calls
   `signals.pipeline.set(source="vcru.rss", mode="run", rate="normal")`.

No core file, queue, store schema or other source changes. An Apify source
(for example LinkedIn posts) is step 1 only: a manifest with `kind: "apify"`,
the actor id and the field map.

## 4. Profiles and scoring in plain language

- A profile is plain text per tenant, as in the concept: "Ищем руководителей
  продаж B2B SaaS в Европе, которые жалуются на долгий цикл сделки". Every
  change is a new version with author and reason.
- The owner changes a profile by talking to the agent. The agent calls
  `signals.profile.propose(text, reason)`; the service stores a draft, shows a
  diff and a dry run on the last 50 cards (how scores would change). The new
  version applies after the owner's "да". The agent never edits a live profile
  silently.
- Scoring is one LLM call per (card, profile) with structured output
  `{score 1..10, reason}`, validated in code, through `ScoringPort`. The model
  is a setting; the prompt is fixed in code, the profile is the only free text.
- Embedding pre-filter (concept §3.4) is added only when scoring cost shows it
  is needed.

## 5. MCP through Hub

Recommended: **yes**. The service is one more Hub connector under the
[MCP connector contract](../mcp-connector-contract-v1.md).

| Gives | Costs |
| --- | --- |
| The agent is replaceable: any agent with the grant gets the same tools | One more connector registration and grant profile |
| Access, audit and approvals come from Hub; the module builds none | A Hub outage stops agent control (the code limits keep running) |
| Workers such as Marketer take cards through the same Hub | — |

Tools of the first version:

| Tool | Who | What |
| --- | --- | --- |
| `signals.pipeline.status()` | agent, owner | Per source: mode, rate, queue depth, jobs/min in and out, errors, worker load, budget left; plus the hard limits |
| `signals.pipeline.set(source, mode, rate?, reason)` | agent | `run` / `slow` / `pause` for one source or `all`; refused if it breaks a hard limit |
| `signals.sources.list()` | agent | Sources with manifest and state |
| `signals.profile.get/propose(...)` | agent, owner | Read, propose a new version (applies after owner approval) |
| `signals.cards.query(profile, min_score?, since?, cursor)` | workers (Marketer) | Scored cards, each delivered once per worker |
| `signals.stats.get(period)` | agent, owner | Counts, costs, score distribution, what workers took |

Budget changes and new paid sources go through Hub approval, as any effect
does.

## 6. Who decides what: system limits and agent decisions

| The system enforces in code (the agent cannot change) | The agent decides (inside the limits) |
| --- | --- |
| Monthly budget per tenant and category; a paid run must reserve its cost first | Which sources run and in what order |
| Queue high-water mark: above 5,000 unscored cards no fetch job is started | When to slow a source down or pause it |
| Concurrency: at most N fetch and M score workers; per-source run limits from the manifest | When to resume and how fast to ramp back up |
| Error breaker: 5 failures in a row of one source → that source `paused_by_system` | Whether to report a problem to the owner and what to propose |
| No agent heartbeat for 2 hours → all sources keep their last mode but cannot go above `slow` | Schedules between the allowed minimum and maximum |
| Every `set` is written to `events` with the agent's reason | — |

The agent runs every 15 minutes and also when the service raises an event
(high-water mark, breaker, budget at 80 %). It reads status, decides, calls
`set` with a reason, and writes one line to the owner only when something
needs the owner.

### Example: overload and recovery

Setup: score workers handle 60 cards/min. Apify LinkedIn and Google return big
batches at 09:00.

| Time | Facts in `pipeline.status` | Who acts | Action |
| --- | --- | --- | --- |
| 09:00 | Queue 400, in 300/min, out 60/min | — | Normal start |
| 09:10 | Queue 2,800, growing 240/min; score workers at 100 % | Agent | `set(linkedin, slow)`, `set(google, pause)`, reason "очередь растёт в 4 раза быстрее обработки" |
| 09:12 | Queue 3,100, in 90/min | — | Queue still grows slowly |
| 09:15 | OpenRouter answers 429; 5 scoring errors in a row | System | Breaker stops scoring for 5 min, retries later; fetch already limited |
| 09:20 | Queue hits 5,000 | System | High-water mark: no new fetch jobs, whatever the agent says. Event raised |
| 09:21 | Event | Agent | Reads status, sees the 429 cause; keeps sources paused; tells the owner: "Оценка упёрлась в лимит модели, сбор на паузе, данные не теряются" |
| 09:25 | 429 gone, out 60/min, queue falling | — | Backlog drains |
| 10:30 | Queue 800, falling 50/min | Agent | `set(linkedin, slow)` — resume one source first |
| 11:00 | Queue 300, stable | Agent | `set(linkedin, run)`, `set(google, slow)` |
| 11:30 | Queue 250, stable | Agent | `set(google, run)`. Recovery done, 0 cards lost |

What it shows: the agent smooths the flow and explains it; the code makes
overload impossible even if the agent is wrong, slow or absent.

## 7. No admin panel

- The owner gets answers by asking the agent ("что с поиском сигналов?") or
  from one daily Telegram summary built from `signals.stats.get`.
- Every change goes through tools with a reason in `events`, so the log
  answers "who changed what and why".
- A read-only status page is the only UI worth adding later, and only if the
  owner asks for it. Editors for profiles, sources and schedules are not built.

## 8. Minimal first version

Goal: one real profile gets scored cards from two sources, Marketer takes
them, the agent runs the flow, all on the VDS.

| In | Out (later) |
| --- | --- |
| One container `signals` on the VDS, schema `signals` in the VDS Postgres, capped at 2 GB / 2 cores | Embedding pre-filter |
| Two capabilities (owner, question 4): Reddit search and LinkedIn search, through Apify MCP in Hub, with capability + bindings (section 12) | Google, YouTube, Telegram; non-Apify bindings (the contract is ready for them, none is built now) |
| Queue on Postgres (`SKIP LOCKED`), 2 fetch and 2 score workers | Enrichment |
| Scoring through the Mastra adapter (pre-check, one model call, post-check, tracing) against plain-text profiles | Profile auto-refinement from reactions |
| Six tools from section 5, registered in Hub | Status page |
| Hard limits from section 6 in code, with tests for each | Per-tenant scoring budget split |
| Claude and Codex as pipeline agents (question 1, section 15): one shared skill, one Hub grant, one controller at a time; runs every 15 min and on events | Other agents |
| Marketer reads `signals.cards.query` for its profile | Other workers |
| One tenant (GXG) | Reverse, Epstein |

Done when: a fixture overload test reproduces the section 6 example (high-water
mark stops fetch with no agent; the agent's `set` calls are refused above
limits); one live day on the VDS with the old collection still paused.

### Reuse of `signal_v12`

Taken from `gxg_agents_v2`, `mastra/src/mastra/domains/signal-intelligence`
(details per file in [`old-code-review.md`](old-code-review.md)):

- `ports/sources.ts` → `SourcePort`: `SourceDriver.normalize` and
  `PaidProviderTransport` (start, status, dataset page, usage, cancel) are
  already the shape of `fetch` for Apify.
- `adapters/apify-http-driver.ts`, `adapters/paid-provider-driver.ts` and the
  Apify onboarding code of the Capability Hub → the generic Apify adapter with
  safe resume (no double payment after a crash); recorded Reddit, LinkedIn and
  Google samples → source tests.
- `adapters/production-collection-connectors.ts` (`normalizeWebSearchRecord`)
  → the first Google source.
- `core/source.ts` (`admitPaidRun`) → the budget ledger.
- `adapters/postgres-workers.ts` (lease with expiry) → the Postgres queue.
- `adapters/mastra-scoring.ts` and `ports/scoring.ts` → `ScoringPort`: the
  structured output and cost hook are kept, the call goes straight to the model.
- `adapters/gxg-hub/client.ts` and the Telegram binding → Telegram through Hub
  later.

Not taken: Mastra schedules (`manage-automation.ts`) and the Supabase
storage (replaced by the governor, the queue and the VDS schema), action
candidates and the inbox (workers own actions), the UI. Mastra is used for scoring from the first version (owner, question 3;
section 11.4); `adapters/mastra-scoring.ts` and the scoring agent are
reused. The queue and schedules stay outside Mastra.

## 9. What this changes in the concept

- [Concept §3.1](concept.md#31-components) "Settings agent" and Mastra
  scheduler: replaced by the pipeline agent outside the module plus the code
  governor inside it.
- Concept A2 "Mastra inside the module": kept for scoring only (owner,
  question 3); schedules and the queue are not on Mastra.
- Concept §3.5 control tools: narrowed to the six tools of section 5 for the
  first version.

Everything else in the concept stands: card, 14-day store, tenants, budgets,
personal data rule.

## 10. Owner questions

1. **Who runs the pipeline first?** **Decided by the owner, 2026-12-19:**
   no choice between Claude and Codex. Both work through one set of GxG Hub
   MCP tools, with shared instructions for running the search, and all state
   lives in the system so either can take over from the other (section 15).
   The earlier approval of Hermes stays revoked. This authorizes no build,
   deployment or collection start.
2. **Does the agent pause and resume sources on its own inside the limits?**
   **Decided by the owner, 2026-12-19:** yes, the agent pauses and resumes
   collection on its own within the limits of section 6. Profile and budget
   changes need the owner's prior consent. This is an architecture decision
   only: current collection stays paused, nothing is built or started.
3. **Mastra in the first version?** **Decided by the owner, 2026-12-19:**
   yes, Mastra for scoring: input processors (pre-check before the model),
   output processors (post-check and refinement) and tracing. The rules stay
   core functions; Mastra processors only call them (section 11.4). The owner
   also adds a second area, **actions**; its boundaries are still being
   settled (section 16).
4. **First two sources?** **Decided by the owner, 2026-12-19:** Google +
   RSS is rejected; Reddit search and LinkedIn search are mandatory in the
   first version. Apify through its official MCP in Hub is the main provider;
   the module stays independent of Apify through capability + bindings, so
   another Apify actor, a third-party service or an own parser can serve the
   same capability with no change to the core or the agent. No extra parsers
   are built now. Details and reuse in section 12.
5. **Start the new store empty** (concept Q-S2)? **Decided by the owner,
   2026-12-19:** yes. The old signal data is not needed at all: no transfer
   and no archive or dump (this replaces the dump in concept Q-S2). The
   existing `signal_v12` tables are not deleted now; this is a design
   decision with no change to the running system. Code reuse stands.

## 11. Mastra or a direct OpenRouter call for scoring

Owner request (2026-12-19): assess Mastra already for one-step scoring:
input processors to filter in code before any LLM cost, output processors to
check and refine the score, and tracing. Both options are adapters behind
`ScoringPort`; nothing here is built. Mastra facts are from the Mastra docs
(`@mastra/core` 1.x, the version `gxg_agents_v2` uses, `^1.71`).

### One example

Profile GXG: "руководители продаж B2B SaaS, которым мешает долгий цикл
сделки". Two cards arrive:

- **A**, Reddit: "Our B2B deal cycle is 6 months, any CRM that helps?",
  collected today, posted 40 days ago.
- **B**, Reddit: "Buy 10k followers cheap, DM me".

| Stage | Rule (ours, written in both options) | A | B |
| --- | --- | --- | --- |
| 1. Pre-check, before the LLM | spam patterns, language in {ru, en}, text ≥ 80 chars, duplicate of an already scored card, author blocklist | pass | **cut**: `spam_pattern`, cost 0 |
| 2. LLM | structured output `{score 1..10, reason}` | raw 7, "B2B, pain = long deal cycle, asks for a tool" | — |
| 3. Post-check | schema valid; score in range; reason non-empty and ≤ 500 chars; **stale cap**: posted > 30 days ago → at most 5 | final **5**, adjustment `stale_cap 7→5` | — |
| Record | one row in `scores` | raw 7, final 5, adjustments, model, profile version, cost | stage `pre_check`, reason `spam_pattern`, no model, cost 0 |

The `scores` row is the source of truth for "why this score" and "why this
card was cut", in both options. Traces are a debugging aid next to it, not a
second record.

### Comparison

| Question | Mastra adapter | Direct OpenRouter adapter |
| --- | --- | --- |
| **Ready out of the box** | Agent with `inputProcessors` (`processInput` can `abort(reason, {metadata})` before the model is called; `generate()` then returns `result.tripwire` with the reason and `finishReason: 'other'`); `outputProcessors` (`processOutputResult` sees text and token usage, can `abort` or `abort({retry: true})` with `maxProcessorRetries`); structured output with a schema and `errorStrategy`; model routing string `openrouter/...`; tracing through `@mastra/observability` (storage exporter, Langfuse, OpenTelemetry; `tracingOptions.metadata` carries card and profile ids); Studio to view traces | `fetch` to OpenRouter with a JSON schema response format and token usage in the answer; nothing else |
| **Rules we still write** | All rules of the example: spam patterns, language, length, duplicates, blocklist, stale cap, range and reason checks, the budget ledger, the `scores` row. Mastra gives the hooks, not the rules | The same rules, plus ~30 lines: schema validation (zod), one retry on invalid output, timeout |
| **Source and final score, cut reason** | Raw score is the structured output; final score and adjustments must be written by our post-check into `scores`, because an output processor refines messages, not our typed record. Cut reason comes from `result.tripwire.payload` and is copied into `scores`. The trace shows the same in Studio | Our pre-check and post-check return the cut reason and adjustments directly; written into `scores` in one place |
| **Where the rules live** | Risk: rules written as Mastra processors stay inside the adapter, so swapping the adapter loses them | Rules are pure core functions; any adapter gets them |
| **Dependencies** | `@mastra/core`, `@mastra/observability`, a storage for traces (`@mastra/pg`), and their tree; frequent releases (the old system followed 1.x upgrades) | `zod` only |
| **Running cost** | Same model cost. More memory per process; trace storage of about 3–5 spans per card, about 30–50 thousand rows a day at 10,000 cards, needs its own retention | Same model cost; no trace storage beyond `scores` |
| **Reuse of v12** | `adapters/mastra-scoring.ts` is a Mastra adapter already (structured output, strict schema, cost hook, checks of returned ids) | Its prompt, schema and checks move over as is; only the call changes |

### Recommendation (before the owner's decision)

1. **Rules in the core, in both options.** The pre-check (stage 1) and
   post-check (stage 3) are pure functions in the core, run around any
   `ScoringPort` adapter, and write the `scores` row with raw score, final
   score, adjustments and cut reason. This keeps the agent and the adapter
   replaceable and keeps one source of truth.
2. **First adapter: direct OpenRouter.** For one model call with a fixed
   schema, Mastra's processors would only wrap rules we write anyway, and its
   tracing duplicates the `scores` row. Fewer dependencies, less memory, no
   second store.
3. **Mastra adapter later, by a clear trigger:** the owner wants traces and
   evals in Studio, or scoring grows into several steps (for example
   enrichment before scoring). Then `mastra-scoring.ts` becomes the adapter,
   Mastra input and output processors only call the core rules, and nothing
   else in the module changes.

### 11.4 Owner decision: Mastra for scoring

Decided 2026-12-19: scoring runs on Mastra from the first version.

- **Adapter.** `mastra-scoring` implements `ScoringPort`, built from the
  reused `adapters/mastra-scoring.ts` and the scoring agent: one model call
  through OpenRouter with structured output and a cost hook.
- **Input processor** calls the core pre-check (stage 1 of the example). A cut
  card ends with `abort(reason, {metadata})`; the adapter turns the tripwire
  into a `pre_check` result with the reason, cost 0.
- **Output processor** calls the core post-check (stage 3): schema, range,
  reason, stale cap. A broken answer gets one retry (`maxProcessorRetries:
  1`); refinements come back as adjustments.
- **Record.** The adapter returns raw score, final score, adjustments or cut
  reason; the application writes the `scores` row. That row stays the source
  of truth.
- **Tracing.** `@mastra/observability` with traces in the module's Postgres
  (`@mastra/pg`), card, profile and plan ids in `tracingOptions.metadata`,
  kept 14 days like the cards. Studio is used to read traces.
- **Hexagonal check.** The rules are core functions; Mastra only hosts the
  call. The pre-check and post-check are unit-tested without Mastra, and an
  architecture test forbids importing Mastra outside the adapter.

## 12. Reddit and LinkedIn: Apify MCP, capability + bindings

Owner requirements (2026-12-19): Reddit and LinkedIn search in the first
version; the official Apify MCP through Hub as the main provider, used as far
as it goes; independence from Apify; one agent command per source with several
interchangeable connections behind it; reuse the old code as much as possible.
Assessment only: nothing is connected, no paid run is made.

Old code checked: `gxg_agents_v2` main `0553768` (2026-12-19), the Capability
Hub (`mastra/src/mastra/platform/capability-hub`), `signal_v12`
(`mastra/src/mastra/domains/signal-intelligence`) and the Apify connector spec
`docs/specs/platform/capability-hub/connectors/apify.md` v2.2. Apify MCP facts
are from the Apify docs (`sources/platform/agents/mcp.md`).

### 12.1 What the official Apify MCP gives

| Need | Apify MCP tool | Enough alone? |
| --- | --- | --- |
| Find an actor for a source | `search-actors` | Yes, for onboarding |
| Read its input and output schema and pricing | `fetch-actor-details` | Yes, for onboarding |
| Start a run with hard caps | `call-actor` with `callOptions` `maxItems`, `maxTotalChargeUsd`, `timeout`, `memory`; returns run status and storage ids, waits at most 45 s | Caps per run only; `maxTotalChargeUsd` binds pay-per-event actors, `maxItems` the others |
| Watch and stop a run | `get-actor-run`, `get-actor-run-log`, `abort-actor-run` | Yes |
| Read results | `get-dataset-items` (paged), `get-dataset-schema` | Yes, but in each actor's own format |
| Limit which tools a client sees | server URL `?tools=` (categories or named actors; a named actor becomes its own tool `user--actor-name`) | Coarse; `call-actor` can start any actor |

What MCP alone does **not** give, measured against the requirements:

- **Transparent swap.** If the agent calls Apify MCP directly, it picks the
  actor and reads its raw fields; a new actor changes the agent's call and
  its parsing. A preloaded actor tool is named after the actor, so a swap
  renames the tool.
- **One format.** Every actor returns its own fields (section 12.3).
- **Rights.** One Apify token runs any actor in the store; `call-actor` has no
  allow-list.
- **Budget across runs.** Caps are per run; there is no monthly or
  per-tenant ledger.
- **Non-Apify providers.** Out of its scope by definition.

So Apify MCP is the right **transport and discovery** layer, and a thin
capability layer in the signals module gives swap, format, rights and budget.

### 12.2 How it fits together

```text
 pipeline agent (Claude or Codex)
   │ signals.collection.order("linkedin.posts.search", {query, period, limit})   ← the only command
   ▼
 Hub ──► signals module
           capability linkedin.posts.search  (public input + card output, versioned)
             ├─ binding L1  apify-mcp  actor yMNWUCINasvKFmMED  priority 1   ┐ route choice:
             ├─ binding L2  apify-mcp  another LinkedIn actor   priority 2   │ policy, health,
             └─ binding L3  http       non-Apify provider       priority 3   ┘ preference, priority
                   │ apify-mcp bindings call, through Hub:
                   ▼
 Hub virtual server "apify-signals" (Apify MCP gateway): call-actor, get-actor-run,
   abort-actor-run, get-dataset-items — granted to the signals module principal only
 Hub virtual server "apify-discovery": search-actors, fetch-actor-details —
   granted to the pipeline agent, read-only, never starts a run
```

- **Agent side.** The agent knows capabilities, never actors, providers or
  tokens. It can use `apify-discovery` to *propose* a new binding; publishing
  it and any paid probe need the owner's "да" (question 2).
- **Module side.** A binding pins the provider, actor id and build, the input
  mapping, the output mapping to the card, the per-run caps and its price.
  The module refuses an actor id that is not pinned in a published binding,
  so the wide `call-actor` is narrowed in code; Hub grants only the four run
  tools, as it already does for Gmail (virtual server with exactly the
  allowed tools).
- **Binding kinds.** `apify-mcp` (main), `http` (a third-party scraping API or
  an own parser behind one small HTTP contract: `POST /search` with the
  capability's public input, answers pages of records). Both kinds feed the
  same declarative output mapping into the same card. Only `apify-mcp` is
  built in the first version.
- **Budget and limits.** Every run reserves its cost upper bound in the
  module's ledger (section 6) before `call-actor`, then passes the same
  bound as `maxTotalChargeUsd` and `maxItems`. The account-level Apify spend
  limit is a third, outer guard.

### 12.3 Example: LinkedIn through Apify MCP and through another provider

The agent always sends the same command:

```text
signals.collection.order(capability="linkedin.posts.search",
                         input={query: "long B2B sales cycle", period: "week", limit: 50})
```

Three bindings serve it. Field names of L1 are from the recorded contract
`linkedin-post-search.contract.json`; L2 and L3 are illustrations, their
real fields come from the onboarding probe.

| | L1: Apify MCP, actor `yMNWUCINasvKFmMED` | L2: Apify MCP, another actor | L3: non-Apify provider (`http`) |
| --- | --- | --- | --- |
| Input mapping | `query → searchQuery`, `period → datePosted` (`week → last-week`), `limit → callOptions.maxItems` | `query → keywords[0]`, `period → postedLimit`, `limit → maxPosts` | `query → q`, `period → since`, `limit → size` |
| Output mapping to the card | `postUrl → link`, `postId → native id`, `authorName → author`, `publishedAt → date`, `description → text` | `url → link`, `urn → native id`, `author.name → author`, `postedAt → date`, `content → text` | `permalink → link`, `id → native id`, `author → author`, `created → date`, `body → text` |
| Card | `source=linkedin`, same hard core, provider fields in `payload` | same | same |

Swap scenarios, none changes the agent's command or the core:

1. **L1 fails** (breaker of section 6 marks it unhealthy): the route choice
   takes L2 on the next run. The agent sees the same capability, slower or
   costlier if L2 is, in `signals.pipeline.status`.
2. **The owner prefers L3** for one tenant: a tenant preference puts L3 first;
   other tenants stay on L1.
3. **Same post from two bindings:** the dedupe key is `linkedin` + native post
   id, so it is one card.

Reddit is the same pattern: capability `reddit.posts.search`, binding R1 is
the recorded Apify actor `TjBf9oHTaIDOjCaxh` (`reddit-search.contract.json`:
`id`, `title`, `author`, `subreddit`, `createdAt`, `permalink`, `bodyText`,
...), R2 another Reddit actor or a non-Apify source behind `http`, with its
own mappings.

Adding a binding (for example R2): the agent finds the actor through
`apify-discovery` and proposes it; the module reads its schemas, proposes the
input and output mapping from a sample, the owner approves one small paid
probe, the probe proves the mapping, the owner approves publication. A
non-Apify provider is the same steps with an `http` binding. No deployment is
needed when the mapping is declarative.

### 12.4 Reuse and what has to be written

Reuse (all on `gxg_agents_v2` main, with tests):

| What | Where | Tests |
| --- | --- | --- |
| Route choice between bindings: policy, grant, health, tenant preference, priority, `route_unhealthy` | `platform/capability-hub/admit-capability.ts` | 33 |
| Declarative input and output mapping: validate, apply, preview, sample → card; input field classification; mapping proposal from a sample | `platform/capability-hub/connectors/apify-onboarding.ts` | 44 |
| Paid probe bound to a confirmed fingerprint | `platform/capability-hub/connectors/apify-draft-test.ts` | 18 |
| Actor metadata and schema client | `platform/capability-hub/providers/apify/apify-onboarding-client.ts` | yes |
| Recorded Reddit and LinkedIn actor contracts, Reddit recovery sample, LinkedIn/Reddit/X/YouTube input schemas | `providers/apify/*.contract.json`, `connectors/fixtures/*.json` | data |
| Published binding → running driver with pinned actor and build | `domains/signal-intelligence/composition.ts` (`createDynamicApifySourceDriver`) | 13 |
| Connector registration with pricing and actor policy | `domains/signal-intelligence/catalog/connectors.ts` | yes |
| Paid-run admission and safe resume after a crash | `core/source.ts` (`admitPaidRun`), `adapters/paid-provider-driver.ts` | yes |
| Hub MCP client with retry handling | `adapters/gxg-hub/client.ts` | yes |
| Binding model and run lifecycle rules | `docs/specs/platform/capability-hub/connectors/apify.md` v2.2 | — |

Has to be written:

1. **Port, not invent:** move the pieces above out of the Mastra monolith into
   the module, onto the VDS `signals` schema (capabilities, bindings, binding
   versions, health) instead of the Supabase tables.
2. **`apify-mcp` transport:** the same five operations as the REST driver
   (start, status, dataset page, cancel, usage) over the Hub Apify gateway,
   with the start journal so a lost `call-actor` answer is found again by
   `get-actor-run-list` and never started twice.
3. **Health from the breaker:** the section 6 breaker writes binding health,
   which the reused route choice already reads.
4. **Two published capabilities** (`reddit.posts.search`,
   `linkedin.posts.search`) with one Apify binding each, re-verified against
   today's actors; their probes are paid and wait for the owner's "да".
5. **Tools instead of the old admin UI:** `signals.bindings.propose / test /
   publish` for the agent and the owner, replacing the Binding editor screen.
6. **Hub config:** the two Apify virtual servers and grants.

Not written now: `http` bindings, own parsers, more Apify actors. The `http`
binding kind is specified above so they can be added later without touching
the core or the agent.

## 13. Hexagonal boundaries (mandatory)

Owner requirement (2026-12-19): the whole pipeline is hexagonal. Acceptance
criterion: **changing the LinkedIn provider changes no business logic and no
pipeline agent.**

### 13.1 Map

```text
                       driving (inbound) adapters
   ┌───────────────────────────────────────────────────────────────────┐
   │ MCP server through Hub      scheduler tick (1 min)      workers    │
   │ signals.* tools             governor + job loop          fetch/score│
   └──────────────┬──────────────────────┬────────────────────┬─────────┘
                  ▼                      ▼                    ▼
           ┌──────────── application (use cases, inbound ports) ────────────┐
           │ OrderCollection · RunCollectionJob · ScoreCard · SetPipelineMode│
           │ ProposeProfile · QueryCards · ProposeBinding/Test/Publish       │
           ├──────────────────────────── core (pure) ───────────────────────┤
           │ capability · binding route choice · declarative mapping → card │
           │ dedupe · governor limits · budget ledger · pre/post-check rules│
           │ profile versions · score record                                │
           └───┬─────────────┬─────────────┬─────────────┬────────────┬─────┘
     outbound  │ Collection  │ Scoring     │ Store       │ Queue      │ Clock, Events
     ports     │ Transport   │ Port        │ Port        │ Port       │
               ▼             ▼             ▼             ▼            ▼
   driven   apify-mcp      mastra        postgres      postgres     system clock,
   adapters (Hub gateway)  (direct;      (VDS schema   (SKIP LOCKED) events table
            http (later)   (OpenRouter)  signals)
```

| Layer | Owns | Knows nothing about |
| --- | --- | --- |
| **Core** | Card, capability and its public input, binding route choice, declarative mapping, dedupe, governor limits, budget ledger, pre/post-check rules, profile versions, score record | Apify, actor ids, MCP, HTTP, SQL, the LLM vendor, Mastra, Hub, the agent |
| **Application** | Use cases that load state through ports, call the core, save the result | Which adapter is behind a port |
| **Outbound ports** | `CollectionTransport` (start, status, page, cancel, usage), `ScoringPort`, `StorePort`, `QueuePort`, `Clock`, `EventLog` | — |
| **Driven adapters** | `apify-mcp` (calls the Apify MCP gateway through Hub), `http` (later), `mastra-scoring` (model through OpenRouter), `postgres-store`, `postgres-queue` | Business rules |
| **Driving adapters** | Hub MCP server (`signals.*` tools), scheduler tick, worker loops | Business rules; they only map a call to a use case |

Rules enforced by an architecture test (the old `signal_v12` already has
`architecture.test.ts` for this; it is ported): core imports nothing outside
the core; application imports only core and ports; no adapter imports another
adapter; only the composition root wires adapters to ports.

### 13.2 Where each concern sits

| Concern | Core | Port | Adapter |
| --- | --- | --- | --- |
| LinkedIn and Reddit search | capability `linkedin.posts.search` / `reddit.posts.search`, route choice, mapping to card, dedupe | `CollectionTransport` | `apify-mcp` with a binding per actor; `http` for a non-Apify provider |
| Scoring | pre-check and post-check rules, score record | `ScoringPort` | `mastra-scoring` (section 11.4) |
| Storage | card, retention rule, score record shape | `StorePort` | `postgres-store` on the VDS |
| Load control | governor limits, modes, breaker | `QueuePort`, `EventLog` | `postgres-queue`, events table |
| Control through Hub | use cases and their checks | inbound use cases | Hub MCP server; Hub owns access, grants, approvals and audit |
| Pipeline agent | — (outside the module) | the `signals.*` tools | Claude or Codex, through Hub |

Bindings are **data**, not code: a binding row names the transport adapter
kind (`apify-mcp` or `http`), the provider target (actor id and build, or URL),
the input and output mapping, limits and price.

### 13.3 Checking the criterion: switch LinkedIn from L1 to L3

| Part | Changes? |
| --- | --- |
| Pipeline agent and its skill | No: it still calls `signals.collection.order("linkedin.posts.search", ...)` |
| `signals.*` tools in Hub | No |
| Core and application | No: route choice and mapping are generic |
| Card, store, scoring | No: L3 maps into the same card |
| Bindings data | Yes: add L3 (kind `http`, its mapping, limits, price), set its priority or a tenant preference; L1 stays or is disabled |
| Adapters | Only if L3 is the first `http` provider ever: the `http` transport adapter is added once; after that, every next `http` provider is data only |
| Hub config | Only for a new outbound network target or secret |

Switching between two Apify actors (L1 → L2) is a bindings-data change only.

## 14. Feedback from scoring to search settings

Owner requirement (2026-12-19): from the start, scoring results tune the
search on their own. The agent changes keywords, depth and the other
parameters a binding allows, for Apify actors and other providers, without
manual tuning by the owner. Main metric per profile, source, provider and
settings version: **the share of scored cards that pass the score threshold**.
Inside the approved profile and budget the agent tunes alone; changes to the
profile, the scoring criteria (including the threshold) or the budget need the
owner's approval. Design only.

### 14.1 What can be tuned and by whom

- **Search plan:** one versioned record per (tenant, profile, capability):
  keywords, period, depth (`limit`), and the extra public inputs the
  capability exposes (for example language or subreddit list). It is written
  in capability terms, so it survives a provider swap (section 13).
- **Tunable ranges are data on the binding:** each binding declares which
  public inputs it accepts and their bounds (for example `limit` 10–200,
  `period` day/week/month, at most 20 keywords). The core refuses a plan
  outside them, or whose projected cost does not fit the budget.

| Agent alone | Owner approval |
| --- | --- |
| Propose and test a new plan variant; promote a winner; roll back a loser | Profile text, scoring criteria, score threshold, budgets |
| Choose binding preference between already published bindings | Publishing a new binding, any paid probe |

The agent never sees or changes scoring, so it cannot raise the share by
loosening the judge.

### 14.2 Metrics

**Decided by the owner, 2026-12-19:** the three tuning metrics are pass
rate, useful unique cards and cost per useful card. Volume is kept only as a
supporting number.

Computed by the core from the `scores` and runs records, keyed by profile
version, scorer version, capability, binding and plan version (a change of
profile or scorer version starts fresh numbers):

| Metric | Meaning |
| --- | --- |
| **Pass rate** (main) | passed ÷ scored, threshold fixed by the owner |
| **Useful unique** | passed cards that were new to the warehouse (dedupe across all bindings and plans), per day |
| **Cost per useful** | collection + scoring cost ÷ useful unique |
| **Volume** | scored cards per day |

### 14.3 Comparing variants (champion and challenger)

1. The current plan is the **champion**. The agent proposes one
   **challenger** that differs in one thing (for example two keywords).
2. Runs alternate between them on the same schedule, so both see the same
   days. The challenger takes at most half the runs and fits in the budget.
3. **Enough sample:** a decision is allowed only when each has at least 300
   scored cards and 30 passed cards, or after 21 days; an inconclusive test
   keeps the champion.
4. **Promote** only if all hold:
   - pass rate is better with 95 % confidence (two-proportion test);
   - useful unique per day is not lower by more than 10 %;
   - cost per useful is not higher by more than 20 %.
5. The thresholds above are code constants of the module, changed only with
   the owner's approval.

Rule 4 is what keeps the share from rising by losing volume: a narrower query
with a higher rate but fewer useful cards is rejected.

### 14.4 Rollback

- After a promotion the previous champion is kept. If over the next 7 days the
  new plan's pass rate falls below the lower confidence bound it was promoted
  with, or useful unique per day falls more than 20 % under the old
  champion's, the code restores the previous plan by itself and writes an
  event; the agent is told and must not retry the same change for 14 days.
- At most one running test and two promotions per week per (profile,
  capability), so changes stay readable.
- Every plan version, test and decision is a row with the agent's reason;
  "why did LinkedIn search change" is answered from the log.

### 14.5 Example: LinkedIn, profile GXG

Champion v3: keywords "long sales cycle", "B2B CRM"; period week; limit 50;
binding L1 (Apify MCP).

| Week | Plan | Scored | Passed | Pass rate | Useful unique | Cost per useful | Decision |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1–2 | v3 | 700 | 84 | 12 % | 78 | $0.054 | baseline |
| 3 | v3 (champion) | 350 | 42 | 12 % | 40 | $0.053 | — |
| 3 | v4 (challenger: "B2B CRM" → "deal velocity", "sales cycle too long") | 330 | 66 | 20 % | 61 | $0.035 | **promote**: rate better (p < 0.01), more useful, cheaper |
| 5 | v5 (challenger: only "9 month sales cycle") | 90 | 31 | 34 % | 19 | $0.070 | **reject**: rate higher, but useful −69 % and cost +100 % |
| 6 | v4 after promotion | 320 | 26 | 8 % | 24 | $0.090 | **auto rollback** to v3: rate under v4's lower bound |

Changing the provider during this (L1 → L2) keeps the plan v3/v4; metrics for
L2 start fresh because they are keyed by binding.

### 14.6 Hexagonal placement

| Part | Layer |
| --- | --- |
| Search plan, tunable ranges check, metrics, sample-size rule, promotion and rollback rules | Core (pure functions) |
| `ProposeVariant`, `EvaluateTests` (run by the scheduler tick), `RollBackPlan` | Application use cases |
| Plans, tests, metric reads | `StorePort` (Postgres views over `scores` and runs) |
| Plan → provider input | existing binding input mapping in the `apify-mcp` / `http` adapter |
| `signals.search_plan.get / propose_variant / tests.status` | Hub MCP tools for the agent |
| Choosing what to try next (keywords from passed cards' text, depth) | Pipeline agent (Claude or Codex) |

No adapter knows about tests or metrics; no core rule knows about Apify.

## 15. Claude and Codex on one set of tools

Owner decision (2026-12-19): both Claude and Codex run the pipeline, through
one set of GxG Hub MCP tools, with shared instructions, and the state stays in
the system when the agent changes. Design only.

### 15.1 Same tools, same instructions

- **Tools:** both use only the `signals.*` tools in Hub (sections 5, 12, 14)
  and the read-only `apify-discovery` server. There is no Claude-only or
  Codex-only tool.
- **Access:** two Hub principals, `signals-agent-claude` and
  `signals-agent-codex`, with one shared grant role `signals-pipeline-operator`.
  Same rights; the audit shows which agent did what.
- **Instructions:** one skill, written for any LLM (no product names),
  installed for both agents. It lives in the module repository
  (`skills/signals-pipeline-operator/SKILL.md` in `gxg-signals-service`), not in
  the skills warehouse: the warehouse only takes skills proven across projects. It says: read
  `signals.pipeline.status` and the latest events first; act only through the
  tools; give a reason on every change; never change profile, criteria,
  threshold or budget (owner approval); what to do on overload, breaker,
  budget at 80 %, and test results.

### 15.2 State in the system, not in the agent

Everything an agent needs to continue is in the module's database and read
through the tools: source modes and rates, queue and load, search plans and
running tests (section 14), bindings and health, budget, and the event log
with each action's reason and author. An agent keeps no memory between runs;
each run starts from `signals.pipeline.status` and the last events. So a
switch loses nothing.

### 15.3 One controller at a time

Two agents acting at once could fight (one pauses, the other resumes). The
module holds a **controller lease**:

- `signals.lease.acquire()` gives the lease to the caller if it is
  free or expired; the lease lasts 30 minutes and is renewed on every run.
- Every changing tool requires the current lease and the state version the
  agent read; a stale version or a missing lease is refused. Read tools work
  without the lease.
- The **primary** agent is a setting, default Claude; the other is
  **standby**. The standby runs on the same schedule but only reads, and
  takes the lease when it has expired (the primary is down, signed out or at
  its usage limit). The primary takes it back when it is free again.
- The owner can switch the primary by saying so ("пусть поиском управляет
  Codex"); the change is an event in the log.
- With no lease holder at all, the code limits of section 6 keep the pipeline
  safe, and after 2 hours without a heartbeat sources cannot go above `slow`.

### 15.4 Hexagonal placement

The lease, state versions and the event log are core and application rules
behind `StorePort`; the agents are outside the module and are interchangeable
callers of the same driving adapter (the Hub MCP server). Adding a third agent
is one more principal with the same grant role and the same skill.

## 16. Second area: actions (boundaries open)

Owner decision (2026-12-19): besides scoring, the module gets a second area,
**actions**: what happens with a card that passed the threshold. Its
boundaries are still being settled; nothing here authorizes executing any
action.

### 16.1 Fixed already

- **Hexagonal.** Actions are a separate area of the core with its own inbound
  use cases and an outbound `ActionPort`; scoring and collection do not know
  about it. An action adapter never contains business rules.
- **Effects go through Hub.** Anything that changes the outside world (CRM
  record, message, content draft) is a Hub `propose`, decided by the owner or
  an approval policy, executed by the Hub Effect Executor
  ([effects and approval](../effects-and-approval-v1.md)). The module only
  proposes; it holds no credentials for effects.
- **State in the system.** Action candidates, attempts and outcomes are rows
  in the module's database with their reason and author, the same as the rest
  of the pipeline (section 15.2).
- **Reuse.** The old `signal_v12` action model (Action catalog → tenant
  workflow → action candidate → attempt → outcome; `core/actions.ts`,
  `catalog/actions.ts`, `adapters/gxg-hub/action-handler.ts`, spec
  `docs/specs/domains/signal-intelligence/actions.md` v0.4) is the starting
  point; the old code review marked most of it "drop", so it is re-checked
  once the boundaries are set.

### 16.2 Fishbone flow (owner, 2026-12-19)

One warehouse per tenant, one flow, many independent branches:

```text
 Reddit ─┐                                                    ┌─ branch: Marketer
 LinkedIn┼─► collection ─► tenant warehouse ═══ spine ════════╪══►  profile "ICP pain" ≥ 7 ─► Marketer pulls ─► actions: post idea, reply draft
 Telegram┘   (bindings)    (one card per item, dedupe)        ├─ branch: Sales
                                                              │      profile "buying intent" ≥ 8 ─► Sales pulls ─► actions: CRM lead (Hub propose)
                                                              └─ branch: Research
                                                                     profile "market trend" ≥ 6 ─► Research pulls ─► actions: weekly digest
```

- **Spine.** Cards from all sources of the tenant enter one warehouse and one
  flow.
- **Scoring, independent per profile.** Each card is scored separately for
  every profile of every consumer of the tenant: one job and one `scores` row
  per (card, profile). One profile's failure or slowness does not block the
  others.
- **Branches.** A consumer (worker such as Marketer) subscribes with its
  profile and threshold. A card that passes enters that consumer's branch;
  the same card can enter several branches.
- **Pull.** Each consumer takes its branch through
  `signals.cards.query(profile, cursor)`; the cursor delivers each card once
  per consumer. Nobody pushes cards into a consumer.
- **Actions per branch.** Each consumer has its own actions; an action in one
  branch never affects another. Effects go through Hub `propose` (16.1).

### 16.3 Boundaries: scoring, delivery, actions, and where Mastra sits

| Area | Owns | Lives in | Mastra |
| --- | --- | --- | --- |
| **Scoring** | (card, profile) jobs, pre-check, model call, post-check, `scores` row | signals module: core rules + `ScoringPort` | **Yes**: `mastra-scoring` adapter only (section 11.4) |
| **Delivery** | subscriptions (consumer, profile, threshold), branch items, per-consumer cursor, `signals.cards.query`, reactions | signals module: core + application, Hub tool | No |
| **Actions** | what a consumer does with its card: which actions, their order, retries, outcome | the consumer (its own module or Mastra workflow); the module stores only action candidates and outcomes reported back | **Yes, on the consumer side**: an action workflow per consumer, effects only through Hub |

The module's core decides only "this card passed this profile's threshold for
this consumer". It does not know what an action does; a consumer does not
know how scoring works. Hexagonal check: delivery reads scores through
`StorePort`; actions reach the module only through Hub tools.

### 16.4 Matching the first version (`signal_v12`) and reuse

The fishbone is the mechanism v12 runs in production today (five workers
every minute, section "Reuse"): profile worker → profile workflow projector →
tenant workflow worker. Reused as is, renamed to the new terms:

| v12 piece (`gxg_agents_v2` main `0553768`) | What it does | Becomes |
| --- | --- | --- |
| `application/profile-worker.ts` (`ProfileWorker`) | claims source items and evaluates them per profile with a lease | scoring job per (card, profile) |
| `application/profile-workflow-projector-worker.ts`, `application/project-actions.ts` (`ProjectActions`, eligibility rules) | after a score, projects one idempotent action candidate per selected published tenant workflow | projection of a passed card into each subscribed consumer's branch |
| `application/tenant-workflow-worker.ts`, `application/run-action-workflow.ts` | claims an action candidate with lease and fencing token, runs its handler with an idempotency key, records deferred / failed / done | action execution inside a consumer branch, with outcome reported back |
| `core/actions.ts` (`evaluateWorkflowEligibility`, `projectActionCandidates`) | pure eligibility and projection rules | core rules of delivery |
| `adapters/postgres-workers.ts` | leases for all of the above | `QueuePort` adapter |
| `workflows/signal-intelligence/signal-workers.ts` | Mastra schedules for the workers | replaced by the module's scheduler tick |

Not taken: the target "scoring workflows" model of
`docs/specs/domains/signal-intelligence/scoring-workflows.md` v0.4 (weighted
filters, percentage ranges); its own status says it was never implemented,
and the fishbone keeps one profile = one score. The old old-code review marked
the profile/projector/tenant-workflow workers "drop"; this section reverses
that for the three workers above, because the owner's fishbone is exactly
their model.

### 16.5 Open questions for the owner

1. ~~Which actions are in scope first?~~ Decided by the owner, 2026-12-19:
   saving a content seed (16.6); then selecting interesting people (16.7).
2. ~~Does the module create action candidates itself?~~ Settled by the
   fishbone (16.2): the module puts passed cards into each consumer's
   branch; the consumer pulls and decides its own actions.
3. Which actions may run without the owner's approval, if any?
4. Is an outcome fed back into the search tuning of section 14 as a fourth
   metric (for example "taken into work")?

### 16.6 First action: save a content seed (owner, 2026-12-19)

The only action of the first version: an interesting card taken by the
content branch is saved as a **seed** for future material.

```text
 card passes "content idea" profile ─► content branch pulls it
   ─► content agent decides "worth a seed"
   ─► SaveSeed: one file per seed in an S3 bucket
        key  seeds/<tenant>/<yyyy-mm-dd>/<card id>.json
        body card core (link, source, author, date, text), score and reason,
             profile version, the agent's note why it is a seed, saved_at
   ─► outcome "seeded" reported back (feeds reactions, section 14)
```

- **Storage is plain S3 with files.** No seed service or seed database is
  built in this task. Any S3-compatible bucket; which bucket is chosen at
  build time.
- **Hexagonal.** `SeedStorePort` (`save(seed)`, `exists(card id)`) in the
  content consumer, with one `s3-files` adapter. The old
  `adapters/blob-artifact-store.ts` and `artifact-store-config.ts` of
  `signal_v12` (S3 or local files, integrity check) are the base of that
  adapter. Changing the store later changes only the adapter.
- **Idempotent.** The key is the card id, so a repeated save of the same card
  overwrites nothing new and creates no duplicate.
- **Kept indefinitely (owner, 2026-12-19).** Seeds in S3 have no expiry
  and no automatic deletion. The seed file is the consumer's own copy, so the
  14-day deletion of the source signal does not touch it (section 19).
- **Not in the first scenario:** writing a post from the seed, and assessing
  the author as a venue (the enrichment example of section 18 stays a
  design, not a first-version action).
- Saving a seed writes only to our own storage, changes nothing outside and
  costs nothing per call, so it runs without a per-item approval; it is still
  logged as an action outcome.

### 16.7 Second action: select interesting people (owner, 2026-12-19)

Next to content seeds (16.6), the first version selects interesting **people
profiles**, for two separate goals, each with its own criteria:

| Branch | Goal | Profile (selection criteria, plain text, owner-approved) | Needs enrichment |
| --- | --- | --- | --- |
| **Potential client** | A person who may buy | Target role (for example head of sales, CRO, founder) **and** target industry (for example B2B SaaS), plus signs of the problem we solve | Person card: role, company, industry (section 18), ordered by the agent when the card looks promising |
| **Blogger** | An author worth commenting on | Large **and** relevant audience: followers above a threshold, topics that match ours, regular posting | Person card: followers, topics, post rate |

- Each goal is its own branch with its own profile and threshold (section 16):
  the two are scored independently and never mixed into one score.
- **One card, several branches.** The same post can at the same time be a
  content seed (16.6), point to its author as a potential client, and point
  to its author as a blogger. Each branch works on its own; none waits for
  another.
- **Two-step selection inside a person branch.** First the post is scored for
  the branch's profile from what the card already holds; if it passes, the
  agent orders enrichment of the author (section 18, within budget, no
  per-call approval); then the person is assessed against the full criteria
  as a new evaluation that records the enrichment version.
- **Result now:** a "selected person" outcome with the person card reference,
  the criteria version, score and reason, reported back like any action
  outcome (feeds section 14).
- **Out of scope:** publishing comments, sending messages or any other
  contact with people. Later such steps are effects through Hub `propose` and
  approval (16.1).
- **Storage, decided by the owner 2026-12-19:** both kinds of selected
  profiles are saved in **Twenty CRM** as People, with the label
  **«Потенциальный клиент»** or **«Блогер»**. Design only; nothing is written
  to the CRM now.
  - One person can carry both labels; a person already in the CRM gets the
    label added, not a duplicate record (match by profile link first, then
    by name and company; details below).
  - The record holds the profile link, the source post link, role, company,
    industry or audience size and topics from the person card, and the
    selection reason with score and criteria version.
  - The write goes through Hub to the CRM connector as an effect (`propose`,
    then the approval policy, then the Executor, 16.1); the consumer holds no
    CRM credentials. Hexagonal: `SelectedPeoplePort` in the consumer with a
    `twenty-via-hub` adapter.
  - **Decided by the owner, 2026-12-19: no prior approval.** Selected
    profiles are saved to Twenty automatically. In Hub this is an
    auto-approve rule of the approval policy for exactly this effect (create
    or label a Person from the signals consumer); the call still goes
    through Hub and is audited, and any other CRM write keeps its normal
    approval.
  - **Source as a tag (owner, 2026-12-19).** The tag **«Поиск сигналов»** is
    added once to every Person the search selects, next to the label, so the
    CRM can filter everything the search found.
  - **Existing contact (owner, 2026-12-19).** If the person is already in
    Twenty, the search enriches that record: no duplicate, and no separate
    history entry per finding. The existing source and tags stay as they
    are; «Поиск сигналов» and the label are added once if missing. Example:
    a contact with «Добавлен вручную» gets «Поиск сигналов» as well, so both
    ways of discovery are visible.
  - **Conflicting values (owner, 2026-12-19; replaces the architect's
    "fill only empty fields" rule).** When the search has a different value
    for a standard field (role, company, links and others), the value with
    the later **date of the information** wins and replaces the old one
    automatically, with no CRM-agent check. The search's date is when the
    fact was observed (post date or enrichment fetch date); the CRM value's
    date is the time that field was last changed in Twenty (from its change
    history; if not available, the record's last update time).
    Information without a direct date: the agent judges its freshness from
    indirect signs and decides itself whether to update (owner's final
    decision, 16.9; replaces the earlier "undated keeps the current value"
    rule). Source tags
    are never replaced: earlier tags stay, new ones are added. The search's
    own evidence stays in the «Поиск сигналов: …» fields (latest selection,
    below).
  - **Audit after the signal is gone.** The source signal is deleted after 14
    days (section 19), so the CRM record is self-contained. Since there is no
    history entry per finding, the record keeps the **latest selection** in
    the «Поиск сигналов: …» fields, overwritten by each new selection: post
    link and a short excerpt, first and latest selection dates, number of
    selections, source, provider and binding, search plan version, profile
    (criteria) version, scorer version, score and reason, and the enrichment
    data used with its version. The module keeps its aggregated statistics
    per version for 4 months.
  - **CRM agent, after the fact.** A CRM agent later reviews the quality of
    search and scoring from these records and cleans up (relabels or removes
    wrong people) inside the CRM with its own grants. Its verdicts are sent
    back with `signals.reactions.report`, keyed by the stored profile, plan
    and binding versions, so they feed the tuning of section 14 even after
    the card is deleted. Cleanup in the CRM is outside the signals module.

### 16.8 Direct write to Twenty or an intermediate store (owner request, 2026-12-19)

The owner leans to writing selected people straight into our Twenty on the
VDS and asked whether an intermediate store saves anything real. Assessment
only.

**Facts.** Our Twenty is `twentycrm/twenty:v2.65.0` on `hermes-eu-01`
(moved from Railway 2026-12-19; 123 tables, about 12,000 rows). Twenty's API
limits, per its current docs (not re-checked against v2.65.0): 100 requests
per minute per workspace, at most 200 records per batch create or upsert;
self-hosted instances can raise them with `API_RATE_LIMITING_*` settings.

**Expected load.** Of up to 10,000 cards a day, people branches pass a share,
then enrichment and the full criteria narrow it further: tens, at most a few
hundred selected people a day. Each write is one lookup and one create or
label update: at most about 1,000 requests a day, against a limit of 144,000.

| Question | Direct write | Intermediate store (table or files, later flushed to CRM) |
| --- | --- | --- |
| Load on Twenty | Tens to hundreds of small writes a day, about 1 % of the limit | Same writes, only later and in batches; no real saving at this volume |
| Duplicates | Lookup by profile link, then name + company, before each write; one writer at a time, so two branches cannot create the same person twice | The same lookup is still needed at flush time against the CRM, plus dedupe inside the store: double work |
| Maintenance | One adapter and one write path | A second store, a flush job, retry and reconciliation between two places |
| Source of truth | The CRM alone | Two places that can disagree |
| CRM agent | Audits and cleans in one place, filtered by «Поиск сигналов» | Has to look in the store and in the CRM, or wait for the flush |
| CRM unavailable | Pending writes wait in a small retry queue in the module (see below) | Same need, solved the same way |
| Junk in the CRM | Limited by the selection criteria; isolated by the source filter; cleaned by the CRM agent | Avoided only if someone reviews the store before flushing, which the owner ruled out (no prior approval) |

**When an intermediate store would pay off:** volume near the API limit
(thousands of people a day), a review step before the CRM, or a CRM that
cannot take writes for long periods. None applies now.

**Recommendation: direct write**, with three small safeguards that are not a
second store:

1. **Outbox for retries.** A pending write is a row in the module's queue
   (section 6) until Twenty confirms it, then removed. If Twenty is down or
   answers 429, the row waits and retries with back-off; nothing is lost and
   nothing is kept after success.
2. **One writer, rate-capped.** One CRM-write worker at a time, at most 30
   requests a minute (well under 100), so branches never race and never hit
   the limit.
3. **Idempotent.** The write key is the person key (profile link); a repeat
   adds a missing label or updates the evidence, never creates a duplicate.

Hexagonal: unchanged. `SelectedPeoplePort` with the `twenty-via-hub` adapter;
the outbox is the existing `QueuePort`. Moving to an intermediate store later
would change only the adapter.

### 16.9 Freshness of undated information (owner request, 2026-12-19)

Many facts come without a date: for example a LinkedIn role with no start
date, while the author posted a week ago. Three different times are kept
apart for every field value the search delivers:

| Time | Meaning | Example |
| --- | --- | --- |
| **Event date** | When the fact became true | Started as Head of Sales on 2026-03-01 |
| **Field confirmation** | When a source showed **this field with this value** | Profile page fetched today shows "Head of Sales"; the author headline in a post of 2026-12-12 shows "Head of Sales" |
| **Profile activity** | When the person was last active at all | Posted a week ago, commented yesterday |

A fresh post is profile activity, not an event date and not a confirmation
of the role, unless the post itself carries the field (the author headline
shown with the post is a confirmation as of the post date).

**Confidence rule (proposal).** Each delivered value gets a level, stored in
the «Поиск сигналов: …» fields with its times and source:

| Level | When | Date used for "later wins" |
| --- | --- | --- |
| **A. Dated** | Event date known | Event date |
| **B. Confirmed** | The field itself was seen at a known time (profile fetched by enrichment, headline on a dated post) | Confirmation time |
| **C. Indirect** | No date and no confirmation of the field, but the profile is active (activity in the last 30 days) | none: activity only raises confidence |
| **D. Undated** | No date, no confirmation, no recent activity | none |

A numeric confidence for the record (for the CRM agent and statistics):
source weight × freshness. Source weight: official profile page 1.0, author
headline on a post 0.8, third-party aggregator 0.6. Freshness from the date
used: 1.0 up to 30 days, 0.7 up to 180 days, 0.4 older; level C gets 0.3 by
activity alone, level D 0.

**Replacement (owner's final decision, 2026-12-19).** Fresher information
replaces older. For undated information the **agent** judges which is more
current, using the indirect signs above, and decides itself whether to
update the field; no separate approval. This replaces the earlier hard rule
"undated information keeps the current Twenty value". The levels and the
confidence number above are the agent's guide, not a hard gate; every
decision is written with the level, confidence and the agent's reason into
the «Поиск сигналов: …» fields, so the CRM agent can audit it later.

## 17. Earlier descriptions of signal search (found and used)

Owner request (2026-12-19): find the earlier description of the signal search
(the "version 2 or 3"), by mechanics: one item, independent scoring profiles,
handling by several workers. Found: the **Signal Intelligence** domain spec
**v1.3** and its implementation **v1.2** (`signal_v12`) in `gxg_agents_v2`.
They describe exactly the fishbone of section 16 and are its source.

### 17.1 Documents

| Document | Link (exact section) | What it says | Documented or implemented |
| --- | --- | --- | --- |
| Domain spec v1.3, 2026-10-14 (current) | [README.md → Core Model](https://github.com/dmitry-v-ko/gxg_agents_v2/blob/0553768beb/docs/specs/domains/signal-intelligence/README.md#core-model); also [Worker And Delivery Semantics](https://github.com/dmitry-v-ko/gxg_agents_v2/blob/0553768beb/docs/specs/domains/signal-intelligence/README.md#worker-and-delivery-semantics), [Actions, Workflows And Candidates](https://github.com/dmitry-v-ko/gxg_agents_v2/blob/0553768beb/docs/specs/domains/signal-intelligence/README.md#actions-workflows-and-candidates), [Feedback Loop](https://github.com/dmitry-v-ko/gxg_agents_v2/blob/0553768beb/docs/specs/domains/signal-intelligence/README.md#feedback-loop), [Hexagonal Boundary](https://github.com/dmitry-v-ko/gxg_agents_v2/blob/0553768beb/docs/specs/domains/signal-intelligence/README.md#hexagonal-boundary) | Collector → immutable Source Inbox item → Profile Worker → Evaluation Attempt → Scored Signal per profile → projector fans out one Action Candidate per selected tenant Workflow → Workflow → Outcome → Feedback. "A Collector does not know which profile will consume its items; a Profile Worker does not know whether the resulting signal becomes a content seed, application, CRM record, or no action" | Spec; status line: "partial — `signal_v12` schema, runtime, Mastra workflows, Admin APIs and six Signals screens exist" |
| Actions spec v0.4 | [actions.md → Decision, The three objects](https://github.com/dmitry-v-ko/gxg_agents_v2/blob/0553768beb/docs/specs/domains/signal-intelligence/actions.md#decision) | Action (platform contract) → Tenant Workflow (tenant's way to do it) → Action Candidate (one per qualified signal and workflow) | Partial: catalog, versioned workflows, candidates and attempts exist |
| Scoring Workflows v0.4 | [scoring-workflows.md](https://github.com/dmitry-v-ko/gxg_agents_v2/blob/0553768beb/docs/specs/domains/signal-intelligence/scoring-workflows.md) | Weighted filters and percentage ranges per workflow | **Not implemented** (its own status line); not taken (16.4) |
| Implementation plan v1.2, 2026-09-25 (deleted 2026-09-30) | [signal-intelligence-v12.md → Scope, File and ownership map](https://github.com/dmitry-v-ko/gxg_agents_v2/blob/b728bc2082/docs/goals/signal-intelligence-v12.md) | Fresh `signal_v12` schema, framework-free core, ports, Mastra as adapter; fan-out zero/one/many (SI-ACT-01/02) | Implemented in code (the reused files of 16.4) |
| Worker boundaries plan, 2026-09-28 (deleted 2026-09-30) | [signal-intelligence-worker-boundaries.md → Delivery sequence](https://github.com/dmitry-v-ko/gxg_agents_v2/blob/b728bc2082/docs/goals/signal-intelligence-worker-boundaries.md) | Five independent workers: collection, semantic index, profile worker, profile projector, tenant workflow worker; leases, idempotency, polling recovery | Implemented ("Steps 1–5 implemented", 2026-09-27); in production the five workers run every minute, collection paused since 2026-11-07 (read-only check of the migration lead, 2026-12-19) |
| Domain spec v0.8 (deleted 2026-09-06) | [signal-intelligence.md → Core Model, Decision Pipeline](https://github.com/dmitry-v-ko/gxg_agents_v2/blob/b7c2a7662e/docs/specs/domains/signal-intelligence.md) | Earlier form of the same model: Action Policy Projector creates Action Candidates; Inbox projector and action workers consume them independently | Superseded by v1.3 |
| Pipeline design, 2026-07-20 (deleted 2026-09-15) | [2026-07-20-signal-intelligence-pipeline-design.md → Target Model, Stage Contracts](https://github.com/dmitry-v-ko/gxg_agents_v2/blob/c9885ae1cf/docs/superpowers/specs/2026-07-20-signal-intelligence-pipeline-design.md) | First split into independently retryable stages: ingest → canonical Source Inbox → profile evaluation → inbox projection | Superseded |
| Post-ingest stage separation, 2026-07-22 (deleted 2026-09-15) | [2026-07-22-signal-post-ingest-stage-separation-design.md → Component Boundaries](https://github.com/dmitry-v-ko/gxg_agents_v2/blob/c9885ae1cf/docs/superpowers/specs/2026-07-22-signal-post-ingest-stage-separation-design.md) | Profile evaluation, action policy projector, inbox projector, action workers as separate consumers | Superseded |
| Earliest implementation (Feb 2026, archived repo `HighTouchAi/gxg-agents` at `aa40122707`) | `supabase/migrations/012_trend_signals.sql`, `013_trend_signal_evaluation.sql` | One `trend_signals` table with a single relevance and reputation score per item; no independent profiles, no fan-out | Implemented then, archived; not reused |
| Opportunity Engine (GxG-hub `system-architecture/opportunity-engine/CURRENT_ARCHITECTURE.md`) | section 7, row "Сигналы рынка" | Signals only as an input of the hypothesis system; no pipeline mechanics | Docs only |

### 17.2 Where it was checked

- `gxg_agents_v2`: all branches and history of `docs/**` with "signal",
  "opportunit"; current `docs/specs/domains/signal-intelligence/`; the code on
  main `0553768`.
- Archived `HighTouchAi/gxg-agents` (local `_archive-GxG-Agents-Mastra`):
  history and files with "signal".
- GxG-hub: main and all branches (concept PR #52, Opportunity Engine docs,
  branches with "signals").
- home-base, Multica, GxG Content Framework, GxG RevOps Skill Discovery
  Engine: history with "signal" (no pipeline design found).
- Orca session history: "Signal Intelligence", "Opportunity Engine",
  "модуль сигналов", "поиск сигналов".

No document named "Signals v2" or "v3" exists; the versions found are domain
spec 0.8 → 1.3 and implementation 1.2 (`signal_v12`).

### 17.3 What the project takes from them

- The fishbone of section 16 **is** the v1.3 Core Model: Source Inbox item =
  card in the tenant warehouse; Profile Worker = scoring job per (card,
  profile); Profile Workflow Projector = projection into consumer branches;
  Tenant Workflow + Action Candidate = actions per branch; Feedback =
  reactions into section 14.
- The v1.3 worker rules carry over unchanged: narrow inputs and outputs,
  leases, idempotency keys from source, profile, workflow or candidate
  identity, replay without recollecting.
- The project's changes against v1.3: no Admin UI (tools and the agent
  instead), Mastra only for scoring and consumer action workflows (not for
  schedules), capability + bindings for collection through Apify MCP, and the
  automatic tuning of section 14.

## 18. Parallel enrichment inside one branch

Owner request (2026-12-19): find the earlier description of parallel
enrichment and show it on the owner's example: one post is at the same time
material for social media (branch A) and a reason to assess its author as a
venue (branch B). Branch B requests enrichment of the author (followers,
topics and more); branch A goes on independently. Design only.

### 18.1 Earlier descriptions and what is implemented

| Source | Link | What it says | Status |
| --- | --- | --- | --- |
| Draft concept, decision **D6** "Enrichment is a side station" (gxg_agents_v2 PR #396, closed, head `efc8a534`) | [signal-search-module-concept.md → D6](https://github.com/dmitry-v-ko/gxg_agents_v2/blob/efc8a5341ffb0003d5bf32bde110239dbcf13c67/docs/plans/signal-search-module-concept.md#d6-enrichment-is-a-side-station); scheme in section 3 of the same file; budget Q13 | On-demand, called by any worker or by scoring; one trip for one entity; result in a shared entity card with its fetch date; same connector limits as collection; price cap per call; 10 USD a month; article research is not enrichment | Docs only |
| Concept of 2026-12-11 (GxG-hub, merged PR #52) | [`concept.md`](concept.md) §3.1 "Enrichment", §3.4 item 5, §3.5 `signals.enrichment.request` | D6 carried over: side station, shared entity card, scoring may request enrichment, tool for workers | Docs only |
| Signal Intelligence v1.3 | [README.md → Extensible structured data](https://github.com/dmitry-v-ko/gxg_agents_v2/blob/0553768beb/docs/specs/domains/signal-intelligence/README.md#extensible-structured-data) | A new attribute comes as a **versioned enrichment projection** of the item; history stays immutable; evaluation records which enrichment version it used; `unknown` is never zero | Spec; storage hook implemented (below) |
| `signal_v12` code | migration `20260924010000_signal_v12_target_architecture.sql` (columns `enrichment_schema_id`, `_version`, `_model_version`, `_evidence_ref` on Source Inbox items); `adapters/postgres-collection.ts`, `adapters/postgres-evaluation.ts` (evidence pinned into each evaluation) | Only the record of which enrichment an item and an evaluation used | **Implemented: evidence fields only.** No enrichment station, queue, worker or tool exists in signals |
| CRM domain (`gxg_agents_v2`) | `domains/crm/application.ts` (`CrmEnrichmentService`, public-web research of a CRM person), `workflows/crm/telegram-account-enrichment.ts` (Mastra workflow) | Enrichment of CRM people, run by the operator | Implemented, outside signals; a candidate adapter for "person" enrichment |

Parallel enrichment between branches is **not implemented anywhere**; it is
described only as D6 and in the concept.

### 18.2 The owner's example

```text
 card: LinkedIn post by author X
   ├─ branch A  Marketer, profile "content idea" ≥ 7 ─► pulls ─► action: post idea ─► done
   │                                                   (never waits for B)
   └─ branch B  Partnerships, profile "venue fit" ≥ 6 ─► pulls ─► needs author data
                   │ signals.enrichment.request(entity="linkedin:author:X",
                   │                            kind="profile_stats", max_cost=$0.05)
                   ▼
             enrichment job (own queue, own budget) ─► binding through Apify MCP
                   ▼
             entity card "linkedin:author:X": followers, topics, post rate, fetched_at
                   ▼
             event "entity ready" ─► branch B continues: scores the author as a venue,
                                     its own action (for example a CRM lead through Hub propose)
```

Enrichment is ordered **by an agent, for one person, when it judges the
person promising** (a blogger as a venue, an author as a possible client).
It is never run for all cards and never on a schedule (owner, 2026-12-19).

1. Both branches get the card at the same time (section 16).
2. Branch A finishes its action; it does not know branch B exists.
3. Branch B asks for enrichment and waits only for itself. Its candidate is
   `waiting_enrichment`, not failed.
4. The module runs the trip as a separate job: its own queue and workers, the
   enrichment budget (10 USD a month, price cap per call, D6), the same
   governor limits as collection.
5. The result is a shared **entity card** with its fetch date (D6), stored as a
   versioned enrichment projection (v1.3). Any later branch that needs the same
   author gets it without a new paid trip: the job key is entity + kind.
   Enrichment already fetched is reused as is and never refreshed on a
   schedule (owner, section 19).
6. Branch B is told "entity ready" (event, and the entity shows in its next
   `signals.cards.query`), then scores the author for its own profile as a new
   evaluation that records the enrichment version used.
7. If the enrichment fails or the budget is out, only branch B's candidate
   waits or fails; A and the flow are untouched.

### 18.3 Hexagonal placement

| Part | Layer |
| --- | --- |
| Entity card, reuse rule (no refresh), job key, price cap, `waiting_enrichment` state | Core |
| `RequestEnrichment`, `RunEnrichmentJob` | Application |
| Enrichment capabilities (`linkedin.author.profile`, `reddit.user.about`) with bindings | Same capability + bindings model as collection (section 12); transport `apify-mcp` or `http` |
| `signals.enrichment.request`, event "entity ready" | Hub MCP tool and event for consumers |
| What to do with the enriched author | The consumer of branch B (its Mastra workflow) |

Article research for content stays inside the content consumer and is not
enrichment (D6); the boundary is in 18.5.

### 18.4 General rule: enrichment of any object, on request (owner, 2026-12-19)

- An agent may order enrichment of **any** object it found, whatever its
  type. Person (author, blogger, possible client), topic and publication are
  examples only; the list of kinds is open.
- A new kind is data, not code: an entity kind name, a key rule (how to
  identify the object) and an enrichment capability with its bindings
  (section 12). The core, the tools and the agents do not change.
- Always on an agent's request, for one object at a time; never in bulk for
  all cards and never refreshed automatically or on a schedule.
- Every result is a shared entity card, reused by all branches, under the
  same budget, price cap and retention rules (sections 18–19).
- **Decided by the owner, 2026-12-19:** the result of enriching any object
  is saved in that object's shared card and reused, with no new request, by
  other agents **of the same client (tenant)** that have the matching right.
  The card is tenant-scoped: another tenant does not see it and gets its own
  enrichment if it asks. Read access is a Hub grant on
  `signals.entities.get` (and on the enrichment kind), checked per call;
  a reuse is logged like any other read.

- **Decided by the owner, 2026-12-19:** agents order paid enrichment on
  their own, without approval of each call, inside the approved enrichment
  budget. The module reserves each call's price cap in the ledger before the
  trip and refuses a call that does not fit; going over the limit is
  impossible by code, not by instruction. Changing the budget or the per-call
  cap needs the owner's consent (section 10, question 2).

### 18.5 Examples: persons and topics

An agent may also order enrichment of a **topic** it found, on request, the
same way as for a person. Entity kinds:

| Kind | Example | Enrichment gives |
| --- | --- | --- |
| `person` (author, blogger, possible client) | `linkedin:author:X` | followers, topics, post rate, role, company |
| `topic` | `topic:long-b2b-sales-cycle` | how much it is discussed and where (sources, communities), trend over recent weeks, leading authors, related topics, sample links |

- A topic card is a shared entity in the warehouse, keyed by a normalized
  topic name, created when an agent orders it, reused by every branch, not
  refreshed, the same rules as a person card (section 19).
- Cards link to topics the same way they link to authors, so a branch can ask
  "what else is said on this topic" without new collection.
- Enrichment capabilities for topics (for example
  `topic.discussion.stats`) use the same capability + bindings model; their
  first bindings are searches through Apify MCP.

**Boundary with research for one publication (content agent):**

| | Topic enrichment (module) | Research for a publication (content agent) |
| --- | --- | --- |
| Question | "Is this topic a market signal, how big, who drives it?" | "What do I write in this post about it?" |
| Result | Shared topic card in the warehouse, reused by all branches | Notes, facts, quotes, draft for one piece |
| Ordered by | Any agent or branch, through `signals.enrichment.request(kind="topic")` | The content agent inside its own branch |
| Stored | In the module, under the rules of section 19 | In the content agent's own storage, never in the warehouse |
| Budget | Enrichment budget (D6, price cap per call) | The content agent's own budget |

For a publication as an object (for example its full comment thread), the
key is the card's own source id and the result attaches to that card.

The content agent may read the topic card as an input to its research, but
its research never writes back into the warehouse.

## 19. Retention and refresh (owner decision)

Decided by the owner, 2026-12-19. Design only; no data is deleted now.

- **Signals live 14 days.** A card and everything that hangs on it (raw
  original, scores, branch items, traces) is deleted automatically 14 days
  after collection, by dropping whole day partitions (concept §3.3). The flow
  is kept full by new collection, not by keeping old cards.
- **No refresh of old cards.** The module never collects again to update an
  existing card (new likes, comments, edits). A newer copy of the same item
  that arrives in normal collection is a duplicate by its dedupe key and does
  not extend the card's life.
- **Enrichment only on request, reused, not refreshed.** An agent orders
  enrichment of one person itself when it sees a promising blogger or an
  author who may be a client, or of one topic it found (section 18). There is no bulk enrichment of all
  cards and no periodic re-fetch. An entity card is fetched once and reused by
  every branch that needs it.
- **Retention of author and topic cards is not agreed yet.** The 14 days apply to
  signals only. Until the owner decides, entity cards (authors and topics) are not deleted
  by the retention job and are not refreshed; the decision is open
  (open question at the end of this section).
- **General rule for all branches (owner, 2026-12-19, wording corrected).**
  Responsibility is split by **domain**, not by actor:
  - **Signal search domain** owns the source finding: it lives **14 days**
    there, then is deleted.
  - **An actor** (a consumer's agent or worker) only **hands the material
    over** to a target domain. It sets no retention and owns no storage.
  - **The receiving domain** sets the retention of what it received,
    whatever actor delivered it. Deleting the source finding in the signal
    search domain never deletes anything in a receiving domain, and one
    finding can live for different times in different domains:

  | Receiving domain | Retention set by that domain |
  | --- | --- |
  | Content (seeds in S3, 16.6) | Indefinite |
  | CRM (People in Twenty, 16.7) | The CRM's rules (CRM agent cleanup) |
  | Any future domain | Its own rule |

  The signal search domain never reaches into another domain's storage to
  delete; what it hands over carries everything needed to stand alone after
  the source is gone.
- **What survives deletion:** only the aggregated statistics of section 14
  (counts, rates, costs per profile, source, binding and plan version), kept
  4 months, with no card content.

### Open owner question

- **How long are author and topic cards kept?** Signals live 14 days; author and topic cards
  from enrichment have no agreed term yet. Options: same 14 days after the
  last card that points to them; a longer fixed term (for example 90 days);
  or until a consumer takes the person into its own system (for example the
  CRM), after which the module deletes its copy.

## 20. Next architecture steps after the first deploy (owner request, 2026-12-20)

**State.** The first version runs on `hermes-eu-01` with collection, paid runs
and CRM writes off. Built and merged: several profiles per tenant with
independent scores and exclusions (16.2), on-request enrichment (18), search
tuning (14), the three branch consumers behind their own ports (16.6, 16.7) and
an end-to-end tracer test. Nothing in this section enables collection, paid
runs or CRM writes; each still needs its own owner "да".

### 20.1 Money held by jobs the queue gave up on

Every paid trip reserves its ceiling before it starts: a fetch job under its job
id, an enrichment under its run key. A job that dies in the queue (3 lease
expiries or 3 thrown errors) never settles, so its money stays reserved until
the month ends and an enrichment card stays `pending`.

- **Done (gxg-signals-service #23).** The next enrichment request for a card
  whose job died marks it `failed`, keeps the reserved ceiling as spent and
  starts a new attempt; a request that meets a failed card gets
  `enrichment_failed` instead of waiting forever.
- **R1. Reservation sweeper in the tick.** Once an hour the scheduler closes
  every open reservation whose job is `failed`, with or without a new request.
  Amount: 0 when the start journal has no provider run for the key; the run's
  usage when the provider reports it; otherwise the ceiling. A dead enrichment
  card becomes `failed`; each close is an event with the reason.
- **R2. Settle by the start journal in the workers too.** A trip that failed
  before any start was recorded settles at 0, not at the ceiling.
- **R3. The lease outlives the trip.** A trip can poll for about 23 minutes
  (40 polls of 15 s plus Hub timeouts) under a 15-minute lease, so a slow run
  can be taken by a second worker. The worker renews its lease while it polls;
  the start journal already stops a second provider start.

### 20.2 Parallel scoring

Now one score job per card scores the active profiles one after another, and a
failure of one profile retries the whole job (finished profiles are skipped).

- **Fan-out.** One score job per (card, active profile version), created in
  the same transaction as the card. The score workers then work on profiles in
  parallel, a failure retries only its own profile, and cost stays per
  profile. A unique key on (tenant, card, profile version) prevents duplicates.
  Exclusions stay a pre-check without a model call.
- **Load.** 3 profiles and 10,000 cards a day give 30,000 small jobs a day;
  the Postgres queue (`SKIP LOCKED`) handles this. The high-water mark keeps
  counting unscored cards, so the overload rules (section 6) do not change.

### 20.3 Rescoring for a new profile or a new version

Now a newly activated profile scores only cards collected after it.

- **Backfill on activation.** Activation queues score jobs for the tenant's
  cards of the last 7 days (inside the 14-day retention), newest first, at
  most 2,000 per activation, behind fresh cards in the queue.
- **Cost before approval.** The activation preview shows the number of cards
  and the expected cost (count × the average cost of one score over the last
  7 days), so the owner approves the profile and its backfill cost together.
  Scoring gets its own budget line (`scoring`); a backfill that does not fit
  is cut to what fits, and the cut is shown.
- **Reuse.** A new version that changes only the threshold reuses the stored
  raw scores (exact dry run, 16.2): no model call, no cost.
- **Delivery.** Backfilled passes reach the profile's branch once, like fresh
  ones, with the card's own date, so freshness (16.9) still applies.

### 20.4 Storage and CRM

The consumers already have their ports (`ObjectStorePort`,
`SelectedPeoplePort`); only adapters and a place to run are missing.

- **Seed storage.** One `s3-files` adapter (16.6). No bucket exists yet.
  Recommendation: a self-hosted S3-compatible store on `hermes-eu-01`, covered
  by the server backups, with no external cost. The bucket is the owner's
  choice; changing it later changes only the adapter.
- **CRM.** Hub has no Twenty connector yet. Needed: (a) a Hub connector `crm`
  for our Twenty with `crm.person.find` (read) and
  `crm.person.upsert_selection` (effect, auto-approved only for the signals
  consumer, 16.7); (b) the `twenty-via-hub` adapter with the outbox and one
  rate-capped writer (16.8). The consumer holds no CRM credentials.
- **Where the consumers run.** One container `signals-consumers` on the VDS
  runs the three branches on a schedule; the person judge is one model call
  through the Mastra adapter; enrichment goes through the module's tools.
  Consumers import nothing from the module (enforced by the architecture test).
- **Personal data.** The CRM record holds public profile facts and the
  selection evidence; the consumer keeps no copy of people. Seeds hold post
  text, author and link and are kept indefinitely (16.6).

### 20.5 Order

1. **Money safety (R1–R3).** The only step that prevents a real loss; it must
   be in place before any paid run is switched on.
2. **Parallel scoring (20.2).** Rescoring builds on per-profile jobs.
3. **Rescoring with the cost preview (20.3).**
4. **Seed storage (20.4).** After the owner picks the bucket; no personal data.
5. **CRM connector and consumer runtime (20.4).** Writes stay off until the
   owner says "да".

### 20.6 First step and its done criterion

**First step:** R1 (reservation sweeper in the tick) and R3 (lease renewal
while polling), with R2 as part of R1.

**Done when**, on Postgres in `npm run check`:
- a fetch job and an enrichment job that die in the queue, one before the
  provider start and one after it, have their reservations closed within one
  scheduler tick: 0 for the one never started, the run's usage or the ceiling
  for the started one;
- the dead enrichment card is `failed` and can be ordered again; every close is
  an event with its reason;
- a trip longer than the lease keeps its lease and is never started twice;
- the check is green on the head commit, and the version is deployed with
  collection still off.
