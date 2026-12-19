# Signals module: agent-run pipeline on the VDS

**Status:** architect's proposal for discussion with the owner, 2026-12-19.
Section 10: question 2 is decided by the owner; question 1 is narrowed to Claude or Codex; questions 1, 3–5 are open.
Not accepted as a whole, not implemented. No code, deployment, data or access change is
authorized by this document. Old collection (`signal-source-collection-v12`)
stays paused.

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
tools published through Hub, so any agent with the grant (Claude or Codex first,
another one tomorrow) can run it. The owner talks to the agent; there is no
admin panel.

## 2. Scheme

```text
 owner (voice / Telegram / Claude Desktop)
            │ plain language
            ▼
   ┌────────────────────┐   signals.* MCP tools    ┌───────────────── GxG Hub (VDS) ─────────────────┐
   │ pipeline agent      │ ───────────────────────► │ access, grants, approvals, audit, routing       │
   │ (Claude; replaceable)│ ◄─────────────────────── └───────────────┬───────────────────▲─────────────┘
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

Goal: add the vc.ru RSS feed as an own parser.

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
| Two sources: Google search through the generic Apify adapter, one own parser (RSS) | LinkedIn, Reddit, YouTube, Telegram sources (each is a manifest or a folder) |
| Queue on Postgres (`SKIP LOCKED`), 2 fetch and 2 score workers | Enrichment |
| Scoring by one LLM call against plain-text profiles | Profile auto-refinement from reactions |
| Six tools from section 5, registered in Hub | Status page |
| Hard limits from section 6 in code, with tests for each | Per-tenant scoring budget split |
| Claude as the pipeline agent (question 1): one skill, runs every 15 min and on events | A second agent |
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
candidates and the inbox (workers own actions), the UI. Mastra itself is not needed in the first version: the scoring call and
the queue are small enough without it. `ScoringPort` lets a Mastra workflow
come back later with no core change (concept A2 is kept as an option, not a
requirement).

## 9. What this changes in the concept

- [Concept §3.1](concept.md#31-components) "Settings agent" and Mastra
  scheduler: replaced by the pipeline agent outside the module plus the code
  governor inside it.
- Concept A2 "Mastra inside the module": optional in the first version
  (owner question 3).
- Concept §3.5 control tools: narrowed to the six tools of section 5 for the
  first version.

Everything else in the concept stands: card, 14-day store, tenants, budgets,
personal data rule.

## 10. Owner questions

1. **Who runs the pipeline first?** The owner's approval of Hermes
   (2026-12-19) is **revoked**: the first pipeline agent is Claude or Codex,
   the final choice is the owner's. Architect's recommendation: **Claude**.
   - It is already the default signed-in agent of the fleet, so the skill
     reuses the existing setup with no new account or key.
   - Both run headless on a schedule and call Hub MCP tools, so neither has a
     technical edge for six tools and a 15-minute loop; the deciding factor is
     one less thing to set up and watch.
   - Codex stays the drop-in replacement through the same Hub grant: if Claude
     is unavailable (usage limit, sign-out), the same skill runs on Codex. The
     code limits of section 6 keep the pipeline safe in between.
   This authorizes no build, deployment or collection start.
2. **Does the agent pause and resume sources on its own inside the limits?**
   **Decided by the owner, 2026-12-19:** yes, the agent pauses and resumes
   collection on its own within the limits of section 6. Profile and budget
   changes need the owner's prior consent. This is an architecture decision
   only: current collection stays paused, nothing is built or started.
3. **Mastra in the first version?** Recommended: no; return it only if
   scoring grows into a multi-step workflow.
4. **First two sources?** Recommended: Google search through Apify and one
   RSS parser; the owner may name others.
5. **Start the new store empty** (concept Q-S2)? Recommended: yes; the old
   `signal_v12` tables are frozen, not deleted.
