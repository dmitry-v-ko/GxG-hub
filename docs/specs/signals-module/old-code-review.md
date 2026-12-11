# Signals module: review of the old code (keep | drop)

**Status:** draft for owner review, 2026-12-11. Read-only review; nothing is
moved or deleted by it.

**What was read.** `dmitry-v-ko/gxg_agents_v2` `origin/main` at `41d9c271`
(2026-12-11), which already includes the merged M12 work (`gxg-hub/*`
adapters). `SI` = `mastra/src/mastra/domains/signal-intelligence`,
`CH` = `mastra/src/mastra/platform/capability-hub`. Every file of the `SI`
domain has its own line, tests and fixtures included; files outside the domain
are listed where the new module needs a decision on them.

**How "current use" was judged.**

1. Is the file wired into the running runtime today? At `41d9c271`
   `mastra/src/mastra/index.ts` wires the domain through `composition.ts`, the
   admin and webhook routes, and the six signal workflows of
   `workflows/signal-intelligence/signal-workers.ts` (five poll on a schedule:
   every minute, the tenant-workflow one every second when the Hub action
   backend is on). Almost the whole domain is wired, so "wired" alone decides
   little.
2. Does the new module still have that job under the 2026-12-11 decisions
   ([concept](concept.md), A1–A3)? Collection, one card, a 14-day store,
   scoring against plain-text profiles, workers take cards; Hub does access,
   audit and approvals; actions belong to workers.
3. Is the code smaller to take and simplify than to rewrite?

Not checked: which Sources are active and which providers they use. That needs
a read of `signal_v12.sources` with database credentials, which this review
does not use. It is the first build task (as AC-3-02 of
[step 3](../mastra-extraction/step-3-signals.md)); lines marked *if used*
depend on it.

"keep" means: copy into the new repository and simplify; nothing is moved as
is and the new repository never imports from `gxg_agents_v2`.

**Totals.** Domain (`SI`, every one of its 162 files at `41d9c271`, tests and fixtures included): 60 keep, 102 drop. Related files outside the domain: 10 keep, 11 drop.

## Collection: transport, Apify, budgets

```text
keep  SI/adapters/apify-http-driver.ts — Apify start with maxItems/maxTotalChargeUsd/timeout, status, dataset paging, cancel, pinning: core of the Apify binding
keep  SI/adapters/paid-provider-driver.ts — resume of a started paid run and safe retry; prevents double payment after a crash
keep  SI/core/source.ts — admitPaidRun and query allocation: budget admission in code, pure functions with tests
keep  SI/ports/sources.ts — PaidProviderTransport and SourceDriver.normalize are close to the new CollectionBinding port
keep  SI/catalog/connectors.ts — connector registration with pricing and actor policy: base of the capability registry
keep  SI/adapters/production-collection-connectors.ts — normalizeWebSearchRecord gives the first Google capability; drop its Telegram-session helpers
keep  CH/connectors/apify-onboarding.ts — actor input schema reading, validation and declarative mapping: the agentic Apify setup step
keep  CH/connectors/apify-onboarding-service.ts — orchestrates the onboarding steps above; trim to the module's control tools
keep  CH/connectors/apify-draft-test.ts — probe of a draft config on a small limit with captured cost
keep  CH/providers/apify/apify-onboarding-client.ts — actor metadata and input-schema client for the onboarding step
keep  CH/providers/apify/*.contract.json and fixtures — Reddit and LinkedIn contracts and recorded samples: ready test data for the first capabilities
keep  CH/connectors/fixtures/*.json — actor input schemas of LinkedIn, Reddit, X and YouTube actors (and a legacy schema case) used by the onboarding tests
keep  supabase/migrations/20260924016000_signal_v12_provider_start_journal.sql — the start-journal table idea behind safe paid-run resume; rewritten into the new schema
drop  SI/application/collect-source.ts — 1,098 lines bound to old Sources, revisions, previews and lease fences; rewritten smaller around capability + binding
drop  SI/application/collect-source-worker.ts — wraps the old collect-source; the new collection workflow replaces it
drop  SI/adapters/postgres-collection.ts — persistence for the old source/inbox model, not the card model
drop  SI/adapters/hub-collection-driver.ts — collects through the old Capability Hub, which GxG Hub replaces
drop  SI/adapters/capability-hub.ts — client of the old Capability Hub
drop  SI/adapters/hub-source-connector-availability.ts — availability check against the old Capability Hub
drop  SI/ports/source-connector-availability.ts — port for the check above
drop  SI/adapters/fixture-source.ts — dev fixture source of the old runtime
drop  SI/adapters/preview-samples.ts — preview samples for the old admin configuration screens
```

## Telegram through Hub

```text
keep  SI/adapters/gxg-hub/client.ts — Hub MCP tool client with Retry-After handling; the module's way to call the Telegram service
keep  SI/adapters/gxg-hub/collection-driver.ts — strict schemas for telegram.messages.collect pages and cursors: the Telegram binding
keep  SI/adapters/gxg-hub/collection-config.ts — Telegram connector registration (free, actorless): example entry for the capability registry
keep  SI/adapters/gxg-hub/webhook.ts — signed Hub webhook receiver for telegram.message.created hints
keep  SI/adapters/gxg-hub/postgres-webhooks.ts — idempotent hint delivery claims; schema renamed into the module
keep  SI/application/process-signal-hint.ts — hint → one normal collect, duplicates ignored; small and already reviewed
keep  SI/adapters/gxg-hub/runtime-hints.ts — keep only the active-Telegram-source lookup; its action-hint half is dropped
keep  SI/adapters/telegram-pool-driver.ts — normalizeTelegramSignal maps a Telegram message to the card
keep  mastra/src/mastra/server/signal-hub-webhook-routes.ts — HTTP route for the hint receiver
drop  SI/adapters/gxg-hub/config.ts — internal|gxg backend switch; the new module has only the Hub path
drop  SI/adapters/gxg-hub/participants-driver.ts — bulk chat-participant collection is not part of the card flow; take it again if an enrichment worker needs it
drop  SI/application/guided-participants-start.ts — admin-guided participants start, tied to the driver above
drop  SI/adapters/gxg-hub/action-handler.ts — propose/receipt of Telegram actions: actions belong to workers and Hub approvals
drop  SI/adapters/telegram-chat-folders-driver.ts — direct Telegram sessions inside Mastra; the Telegram service owns sessions
drop  SI/adapters/telegram-account-pool.ts — same: direct Telegram account pool
drop  mastra/src/mastra/connectors/telegram/signal-search.ts — direct Telegram search inside Mastra
```

## Store, workers, artifacts

```text
keep  SI/adapters/postgres-workers.ts — lease-with-expiry for claimed work; keeps collection and scoring safe under retries
keep  SI/ports/artifacts.ts — artifact port, only with the blob store below
keep  SI/adapters/blob-artifact-store.ts — content-addressed raw storage with integrity check; if raw originals go to object storage (concept Q-S6)
keep  SI/adapters/artifact-store-config.ts — S3/local config with production guard; with the blob store only
drop  SI/adapters/local-blob-store.ts — local dev store of the old runtime
drop  SI/ports/persistence.ts — repository interfaces of the old source/evaluation model
drop  SI/core/types.ts — 544 lines of the old domain types; the card type is new and small
drop  SI/application/workers.ts — wiring of the old worker set
drop  SI/application/worker-types.ts — types of the old worker set
drop  SI/application/queries.ts — explore/action/profile query shapes for the old admin pages; replaced by signals.cards.query
drop  SI/adapters/postgres-queries.ts — SQL behind the old admin queries
drop  SI/composition.ts — 799 lines of old runtime wiring; only createDynamicApifySourceDriver is read as input for the Apify binding
drop  supabase/migrations/*signal* (54 files) — old schema; the new card model starts a fresh schema (old data question: concept Q-S2)
```

## Scoring and profiles

```text
keep  SI/adapters/mastra-scoring.ts — structured-output Mastra scoring call with a cost hook: base of the scoring workflow; scale 0–100 → 1–10 with one reason
keep  mastra/src/mastra/agents/signal-profile-scorer.ts — Mastra scoring agent; instructions change from a published rubric to a plain-text profile
keep  SI/ports/scoring.ts — scoring port; trim to (card, profile) → score and reason
keep  SI/adapters/openai-embedding.ts — embedding adapter for the cheap pre-filter
keep  SI/adapters/postgres-semantic-index.ts — pgvector index with leased embedding jobs: the pre-filter store
keep  SI/application/index-source-items.ts — leased embedding job loop for new cards
keep  SI/ports/semantic-retrieval.ts — port for the index above
keep  SI/application/process-feedback.ts — feedback event shape: base of signals.reactions.report; Human Inbox link removed
keep  SI/ports/feedback.ts — port for reactions
drop  SI/adapters/keyword-scoring.ts — keyword scorer; the semantic pre-filter replaces it
drop  SI/application/evaluate-signals.ts — evaluation attempts, scan cursors and projections; one score row per (card, profile) is enough for 14-day cards
drop  SI/application/evaluate-scoring-workflow.ts — evaluation through authored scoring workflows
drop  SI/application/replay-evaluation.ts — replay of evaluations; not needed with 14-day cards
drop  SI/core/evaluation.ts — immutable evaluation model
drop  SI/adapters/postgres-evaluation.ts — 884 lines of persistence for the model above
drop  SI/core/scoring-workflows.ts — authored scoring-workflow model and routing
drop  SI/application/manage-scoring-workflows.ts — authoring of those workflows
drop  SI/adapters/postgres-scoring-workflows.ts — persistence of those workflows
drop  SI/application/scoring-workflow-workers.ts — workers for those workflows
drop  SI/application/profile-worker.ts — profile evaluation poll of the old model
drop  SI/application/profile-workflow-projector-worker.ts — projections, dropped by D1
drop  SI/core/configuration.ts — versioned profile/source configuration objects; replaced by plain-text profiles and control tools
drop  SI/application/manage-configuration.ts — lifecycle of those objects
drop  SI/adapters/postgres-configuration.ts — persistence of those objects
drop  SI/application/preview-configuration.ts — preview of draft configurations in the old admin
```

## Actions, inbox, outcomes (belong to workers, not the module)

```text
drop  SI/core/actions.ts — action candidate model; workers own candidates
drop  SI/catalog/actions.ts — action catalog
drop  SI/ports/execution.ts — action execution port
drop  SI/application/project-actions.ts — projects scores into action candidates
drop  SI/application/project-scoring-workflow-actions.ts — same through scoring workflows
drop  SI/application/run-action-workflow.ts — runs actions; effects go through Hub approvals from workers
drop  SI/application/tenant-workflow-worker.ts — per-tenant workflow objects, dropped by D1
drop  SI/adapters/human-inbox.ts — Human Inbox is dropped (decision 7 of 2026-12-10)
drop  SI/adapters/human-inbox-feedback.ts — same
drop  mastra/src/mastra/domains/human-inbox/list-signal-feedback.ts — same
drop  SI/adapters/verified-outcome-feedback.ts — outcomes joined to action candidates; workers own outcomes
```

## Mastra workflows, schedules, runtime glue

```text
keep  SI/application/manage-automation.ts — per-source Mastra schedule create/pause/resume, idempotent; the module's collection schedules run on the Mastra scheduler (A2); admin coupling removed
keep  mastra/src/mastra/workflows/signal-intelligence/signal-workers.ts — keep the collection, provider-resume and semantic-index workflow shapes; drop the profile, projector and tenant-workflow ones
drop  mastra/src/mastra/workflows/signal-intelligence/signal-intelligence.ts — synchronous pipeline workflow that the runtime allows only in tests
drop  SI/application/run-pipeline.ts — the test-only synchronous pipeline behind it
drop  mastra/src/mastra/workflows/signal-intelligence/signal-feedback.ts — feedback workflow tied to Human Inbox
drop  mastra/src/mastra/workflows/signal-intelligence/runtime-boundary.ts — workspace auth middleware on the Mastra server; Hub does access (A1)
drop  mastra/src/mastra/agents/signal-guided-start.ts — guided-start agent for the old admin
keep  SI/application/erase-personal-data.ts — not for new cards (D10), but erasure requests must still reach the frozen signal_v12 tables until they are dropped (step 3 AC-3-16)
```

## Admin UI and routes

```text
drop  mastra/src/mastra/server/signal-admin-routes.ts — routes of the old admin; control is Hub tools
drop  frontend/src/app/(admin-root)/(main)/dashboard/signals/** — old Signals admin pages (sources, profiles, workflows, explore, actions, evaluation)
drop  frontend/src/app/api/signals/[...path] — proxy of the old admin to the routes above
drop  frontend/src/lib/signals-* — client helpers of the old admin pages
```

## Tests and fixtures of the domain

```text
drop  SI/adapters/action-attempt-trace-migration.test.ts — tests the action-attempt trace migration; actions belong to workers
keep  SI/adapters/apify-dynamic-driver.test.ts — covers actor-input classification and mapping on LinkedIn, Reddit, X and YouTube samples; re-pointed at the new Apify binding
keep  SI/adapters/apify-http-driver.test.ts — test of apify-http-driver.ts, follows it
keep  SI/adapters/artifact-store-config.test.ts — test of artifact-store-config.ts, follows it
keep  SI/adapters/blob-artifact-store.test.ts — test of blob-artifact-store.ts, follows it
drop  SI/adapters/capability-hub.test.ts — test of capability-hub.ts, follows it
drop  SI/adapters/fixture-source.test.ts — test of fixture-source.ts, follows it
keep  SI/adapters/fixtures/apify-google-search-2026-09-29.json — recorded Google search sample for the web-search normalizer
drop  SI/adapters/gxg-hub/action-candidate.fixture.ts — action-candidate fixture; actions belong to workers
drop  SI/adapters/gxg-hub/action-handler.test.ts — test of action-handler.ts, follows it
drop  SI/adapters/gxg-hub/action-persistence.integration.test.ts — persistence of Hub action proposals; actions belong to workers
keep  SI/adapters/gxg-hub/client-proxy.test.ts — proxy behaviour of the kept Hub client
keep  SI/adapters/gxg-hub/client.test.ts — test of client.ts, follows it
keep  SI/adapters/gxg-hub/collection-config.test.ts — test of collection-config.ts, follows it
keep  SI/adapters/gxg-hub/collection-driver.test.ts — test of collection-driver.ts, follows it
keep  SI/adapters/gxg-hub/collection-ingestion.fixture.ts — recorded Telegram collection pages for the kept Telegram binding
keep  SI/adapters/gxg-hub/collection-ingestion.test.ts — Telegram page → stored item path; rewritten to produce cards
keep  SI/adapters/gxg-hub/collection-retry.integration.test.ts — retry and cursor safety of Telegram collection through Hub
drop  SI/adapters/gxg-hub/config.test.ts — test of config.ts, follows it
keep  SI/adapters/gxg-hub/fake-mcp.fixture.ts — fake Hub MCP server for tests of the Telegram binding
drop  SI/adapters/gxg-hub/participants-driver.test.ts — test of participants-driver.ts, follows it
keep  SI/adapters/gxg-hub/postgres-webhooks.integration.test.ts — test of postgres-webhooks.ts, follows it
keep  SI/adapters/gxg-hub/postgres-webhooks.test.ts — test of postgres-webhooks.ts, follows it
keep  SI/adapters/gxg-hub/runtime-hints.integration.test.ts — test of runtime-hints.ts, follows it
keep  SI/adapters/gxg-hub/runtime-hints.test.ts — test of runtime-hints.ts, follows it
keep  SI/adapters/gxg-hub/webhook.test.ts — test of webhook.ts, follows it
drop  SI/adapters/hub-collection-driver.test.ts — test of hub-collection-driver.ts, follows it
drop  SI/adapters/hub-source-connector-availability.test.ts — test of hub-source-connector-availability.ts, follows it
drop  SI/adapters/human-inbox-feedback.test.ts — test of human-inbox-feedback.ts, follows it
drop  SI/adapters/human-inbox.test.ts — test of human-inbox.ts, follows it
drop  SI/adapters/keyword-scoring.test.ts — test of keyword-scoring.ts, follows it
drop  SI/adapters/local-blob-store.test.ts — test of local-blob-store.ts, follows it
keep  SI/adapters/mastra-scoring.test.ts — test of mastra-scoring.ts, follows it
keep  SI/adapters/openai-embedding.test.ts — test of openai-embedding.ts, follows it
keep  SI/adapters/paid-provider-driver.test.ts — test of paid-provider-driver.ts, follows it
drop  SI/adapters/postgres-collection-resume.integration.test.ts — resume on the old collection tables; the resume idea is kept through paid-provider-driver and its new tests
drop  SI/adapters/postgres-collection.test.ts — test of postgres-collection.ts, follows it
drop  SI/adapters/postgres-configuration.test.ts — test of postgres-configuration.ts, follows it
drop  SI/adapters/postgres-evaluation.test.ts — test of postgres-evaluation.ts, follows it
keep  SI/adapters/postgres-person-pii.integration.test.ts — PII table behaviour that the legacy erasure on frozen tables relies on
drop  SI/adapters/postgres-queries.test.ts — test of postgres-queries.ts, follows it
drop  SI/adapters/postgres-scoring-workflows.test.ts — test of postgres-scoring-workflows.ts, follows it
keep  SI/adapters/postgres-semantic-index.test.ts — test of postgres-semantic-index.ts, follows it
keep  SI/adapters/postgres-workers.test.ts — test of postgres-workers.ts, follows it
drop  SI/adapters/preview-samples.test.ts — test of preview-samples.ts, follows it
keep  SI/adapters/production-collection-connectors.test.ts — test of production-collection-connectors.ts, follows it
drop  SI/adapters/production-source-acceptance.test.ts — acceptance of the old CollectSource + configuration stack; replaced by acceptance tests of the new binding
drop  SI/adapters/telegram-account-pool.test.ts — test of telegram-account-pool.ts, follows it
drop  SI/adapters/telegram-chat-folders-driver.test.ts — test of telegram-chat-folders-driver.ts, follows it
keep  SI/adapters/telegram-pool-driver.test.ts — test of telegram-pool-driver.ts, follows it
drop  SI/adapters/verified-outcome-feedback.test.ts — test of verified-outcome-feedback.ts, follows it
drop  SI/application/collect-source.test.ts — test of collect-source.ts, follows it
keep  SI/application/erase-personal-data.test.ts — test of erase-personal-data.ts, follows it
drop  SI/application/evaluate-scoring-workflow.test.ts — test of evaluate-scoring-workflow.ts, follows it
drop  SI/application/evaluate-signals.test.ts — test of evaluate-signals.ts, follows it
drop  SI/application/guided-participants-start.test.ts — test of guided-participants-start.ts, follows it
keep  SI/application/index-source-items.test.ts — test of index-source-items.ts, follows it
keep  SI/application/manage-automation.test.ts — test of manage-automation.ts, follows it
drop  SI/application/manage-configuration.test.ts — test of manage-configuration.ts, follows it
drop  SI/application/manage-scoring-workflows.test.ts — test of manage-scoring-workflows.ts, follows it
drop  SI/application/preview-configuration.test.ts — test of preview-configuration.ts, follows it
keep  SI/application/process-feedback.test.ts — test of process-feedback.ts, follows it
drop  SI/application/project-actions.test.ts — test of project-actions.ts, follows it
drop  SI/application/project-scoring-workflow-actions.test.ts — test of project-scoring-workflow-actions.ts, follows it
drop  SI/application/queries.test.ts — test of queries.ts, follows it
drop  SI/application/replay-evaluation.test.ts — test of replay-evaluation.ts, follows it
drop  SI/application/run-action-workflow.test.ts — test of run-action-workflow.ts, follows it
drop  SI/application/run-pipeline.test.ts — test of run-pipeline.ts, follows it
drop  SI/application/scoring-workflow-workers.test.ts — test of scoring-workflow-workers.ts, follows it
drop  SI/application/workers.test.ts — test of workers.ts, follows it
drop  SI/architecture.test.ts — enforces the old layering and profile/pipeline types; the new repository gets its own architecture test for its ports
drop  SI/catalog/actions.test.ts — test of actions.ts, follows it
keep  SI/catalog/connectors.test.ts — test of connectors.ts, follows it
drop  SI/composition-gxg.test.ts — wiring test of the old runtime
drop  SI/composition.test.ts — test of composition.ts, follows it
drop  SI/core/actions.test.ts — test of actions.ts, follows it
drop  SI/core/configuration.test.ts — test of configuration.ts, follows it
drop  SI/core/evaluation.test.ts — test of evaluation.ts, follows it
drop  SI/core/scoring-workflows.test.ts — test of scoring-workflows.ts, follows it
keep  SI/core/source.test.ts — test of source.ts, follows it
drop  SI/production-hub-availability-acceptance.test.ts — acceptance against the old Capability Hub
drop  SI/signal-intelligence.e2e.test.ts — end-to-end test of the old pipeline
drop  SI/testing/native-cancellation-fixtures.ts — test seam exporting the old collection adapter; the new binding needs its own
drop  SI/testing/production-collection-fixtures.ts — test seam used only by the dropped configuration tests
```

## Note on memory

The old runtime starts five signal workflows that poll every minute (one of them every second with the Hub action backend)
(`signal-workers.ts`) in the same process as every other function. This
review does not claim they caused the 2026-12-01 out-of-memory stop; it notes
that the new module runs them, if kept, in its own capped process (A2).

REVIEW: independent review required before any merge question. Merge only on
the owner's explicit yes.
