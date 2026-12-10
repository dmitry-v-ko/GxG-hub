# Step 3 — Signals module: own repository, `signals` schema on the VDS

**Status:** proposed implementation spec, 2026-12-10. Not implemented. Step 3 of
the [decision record](../../decisions/2026-12-10-mastra-v2-decomposition.md#4-extraction-order),
rows 8 and 21 of its inventory. Contains a **CUTOVER** (old schedules off,
new on) and an **IRREVERSIBLE** data/schema migration. Each needs its own owner
yes for the exact action and date.

**Role.** Signals is a narrow pipe: collect through Hub → normalize →
deduplicate → store → offer read access. Scoring, hypotheses, ActionCandidates,
action dispatch, Outcomes and feedback belong to the analyst role (step 4). This
follows the [2026-12-09 decision record §4](../../decisions/2026-12-09-system-direction-and-mvp1.md)
and overrides the orchestrator description in
[service-integration-v1](../service-integration-v1.md#signal-intelligence);
see the [README](README.md#signals-role-resolution-of-the-conflict).

## 1. Gates

- **G-0** from the [README](README.md#start-gate-applies-to-every-step): starts
  only after the Railway-to-VDS migration is finished and stable for 7 days.
- **G-3a.** Step 2 complete, including its 14-day observation (AC-2-10).
- **G-3b.** P-1 and P-2 from the README are in place and green for the last 7
  nights.
- **G-3c. Capacity first** (decision 1): before the Signals stack is started,
  the home-base migration allocation is raised above 8192 MiB and Hermes gets a
  tighter cap, within the existing 24 GiB host, recorded in the home-base
  runbook (§5.1).

## 2. Scope

**From** Mastra v2 origin/main `mastra/src/mastra/domains/signal-intelligence/`
(already including the merged M12 work from `codex/m12-signals-gxg-hub`): the
collection side — `core`, `ports`, `catalog`, application `collect-source*`,
`process-signal-hint`, `manage-automation`, `manage-configuration`,
`preview-configuration`, `index-source-items`, `erase-personal-data`, workers
and leases; adapters `gxg-hub/*` (client, collection and participants drivers,
webhook receiver and Postgres webhook store), `postgres-collection`,
`postgres-configuration`, `postgres-workers`, `postgres-queries`,
`blob-artifact-store`/`local-blob-store`/`artifact-store-config`,
`apify-http-driver` and `paid-provider-driver` (only if an active Source uses
them, see §3), `openai-embedding` and `postgres-semantic-index` (only if
`source_embeddings` is in use).

**Not carried** (stay in the old runtime, stop at cutover, belong to step 4 or
to removal): `evaluate-*`, scoring workflows, `mastra-scoring`,
`keyword-scoring`, `project-actions`, `project-scoring-workflow-actions`,
`run-action-workflow`, `run-pipeline`, `process-feedback`,
`verified-outcome-feedback`, `human-inbox*` (Human Inbox is dropped, decision
7), `capability-hub` adapter (old hub), the legacy Telegram drivers (stopped in
step 2).

**Data.** Supabase schema `signal_v12`. The first build task classifies every
table and records the result; the default classification:

| Class | Tables (default) | Step 3 action |
| --- | --- | --- |
| Collection (moves) | `sources`, `source_runs`, `source_run_queries`, `source_run_rejections`, `source_cursors`, `source_cursor_advances`, `source_cursor_consumed_evidence`, `source_inbox_items`, `source_artifacts`, `source_embeddings`, `provider_start_journal`, `gxg_hub_webhook_deliveries`, `work_leases`, `person_pii`, `person_pii_erasures`, `signal_profiles`, `signal_profile_versions` (**VERIFY**: collection configuration, not scoring) | Migrated to `signals` |
| Analysis (frozen) | `evaluation_attempts`, `evaluation_scan_cursors`, `scored_signals`, `scoring_workflow*`, `semantic_retrieval_*`, `action_candidates`, `action_candidate_attempts`, `outcomes`, `feedback_events`, `tenant_workflow*` | Not migrated; frozen read-only in Supabase and included in the pre-cutover dump; step 4 decides their future |
| Legacy `public.signal_*`, `raw_signal*`, `search_profile*` | — | Untouched (already retired paths); step 9 |

Artifact bytes: after migration M5 they live in the `signal` volume of the old
`gxg-hub` stack (or the `SIGNAL_ARTIFACT_S3_*` bucket if still configured;
**VERIFY** which in the inventory). Target: the Signals stack's own volume on
the VDS, included in P-2 backup.

**Out.** Analyst role, shared board, hypotheses (step 4). Admin page switch
(step 6). Any Hub change except the grants and registration below.

## 3. Design

**Options for the repository.**

| Option | Cost | Risk |
| --- | --- | --- |
| A. New repository `dmitry-v-ko/gxg-signals-service` (TypeScript, Node), code copied from the Mastra v2 domain with history noted in `SOURCE.md`, Mastra packages as a library for workflows and the scheduler | Moderate: copy, prune, own build and compose stack | Divergence from the old copy during transition; acceptable because only keep-alive fixes go into the old repository |
| B. Keep Signals inside the Mastra v2 repository and deploy it as a separate process | Least code motion | Keeps the coupled-deploy problem (row 23) and the "Mastra hub" shape; contradicts decision 5 and row 8 |

**Chosen: A.** The name follows `gxg-kb-service` and `gxg-telegram-service`.

**Shape.**

- **Runtime:** one container `signals` (workers + scheduler + webhook receiver
  + read facade) in a compose stack `/srv/signals` on `hermes-eu-01`;
  `mem_limit` from §5.1; no public port; webhook and facade reachable only on
  the tailnet/internal network through ContextForge or the Telegram service.
- **Scheduling:** Mastra workflow scheduler used as a library inside the
  container, driven by the existing `manage-automation` configuration rows.
  A schedule row carries `owner = 'signals-service'`; the old runtime runs only
  rows with `owner = 'mastra-v2'`. This column is the CUTOVER switch (§5).
- **Database:** `modules-db`, schema `signals`; roles `signals_owner`
  (migrations only) and `signals_app` (runtime, DML on `signals` only, no
  access to other schemas). Migrations are the carried `signal_v12` DDL for the
  collection tables, renamed to schema `signals`, applied by the service's
  migration command.
- **Collection through Hub:** Telegram Sources use Hub
  `telegram.messages.collect`, `telegram.participants.collect`,
  `telegram.chats.list` via `GxgHubToolClient`. Webhook hints
  (`telegram.message.created`) trigger a normal collect, as in
  service-integration-v1 item 7 (the hint rule is unchanged).
- **Non-Hub providers** (Apify, paid provider): only if an active Source uses
  them; they keep their current direct driver and credential inside the module
  for this step (read-only collection, no effects). Q-3-2.
- **Read facade** (MCP tools served by the module behind ContextForge, using the
  official `@modelcontextprotocol` server SDK that matches the client already
  used): `signals.items.search` (`read`: source, time range, text, cursor,
  limit ≤ 100) and `signals.items.get` (`read`: item id). Results exclude
  `person_pii` fields unless the caller has the `pii` group grant; resource RID
  `signals:<tenant>/source/<source_key>`. These are the contract for the step 4
  analyst and the step 6 admin pages; no other consumer is wired in step 3.
- **Admin pages:** prepared in the module repository as page components against
  the step 6 contribution contract once it exists; until step 6 the old admin
  Signals pages show the frozen Supabase data read-only with a "moved" notice.
- **Personal data:** `erase-personal-data` carries over unchanged; erasure
  requests after cutover run against `signals`; the frozen Supabase copy is
  covered by the same erasure job until it is dropped (step 9).

**Tool to build:** `gxg-signals-service/scripts/migrate_from_signal_v12.ts` —
copies the collection tables from a frozen Supabase `signal_v12` into
`modules-db.signals` in dependency order, preserving ids and timestamps, one
transaction per table batch, then resets sequences. `--dry-run` prints per-table
counts only. `--reverse --since <cutover_ts>` copies rows created or changed in
`signals` after the cutover back into `signal_v12` (rollback, §6). No row
content in output.

## 4. Hub registration and grants (new caller)

| Principal | Visible tools | Grants | Not granted |
| --- | --- | --- | --- |
| `agent:<tenant>:signals-service` (new) | `telegram.messages.collect`, `telegram.participants.collect`, `telegram.chats.list` | `collect` on exactly the chats the old Signals principal holds today; `ext:read:pii` only where the old principal has it | `*.propose`, `*.execute`, KB, any write |
| ContextForge registration of the module | `signals.items.search`, `signals.items.get` | No consumer grants in step 3 (step 4 adds the analyst) | — |

The Telegram service's `TELEGRAM_SIGNALS_PRINCIPALS` and webhook target switch
from the old Signals principal to the new one at cutover, with a new webhook
secret for the pair (SEC-16/17). The old Signals principal's grants are removed
after the 7-day observation; its token is revoked with a separate owner yes.

## 5. Capacity, cutover

### 5.1 Capacity (before the stack starts)

Measure 7-day peak memory of the old Signals workers, Hermes and the migration
stacks (`docker stats` samples, recorded). Proposed caps, adjusted to the
measurements: `signals` 1 GiB, `modules-db` 2 GiB (if not already set in step
2); migration allocation raised from 8192 MiB by at least the sum of the new
caps; Hermes cap reduced by the same amount but not below 1.3 × its measured
peak. If that floor cannot be met within 24 GiB, stop and ask the owner (no
host upgrade, decision 1). Memory of the old workers is counted as freed only
after they actually stop.

### 5.2 Cutover

Steps 1–3 are reversible; 4 is IRREVERSIBLE (data); 5 is the CUTOVER.

1. **Build alongside.** Deploy the stack with an empty `signals` schema and no
   schedules owned by it. Register facade tools; issue the new principal token;
   merge the grants PR.
2. **Rehearse.** Restore the latest Supabase dump to a scratch database; run
   `migrate_from_signal_v12.ts` into a scratch `signals`; run one manual collect
   per active Source against it (Hub reads are side-effect free); then rehearse
   `--reverse`. Record counts.
3. **Freeze old.** Set every schedule row to `owner = 'none'`; wait for running
   leases to finish (`work_leases` empty); stop the old Signals workers and the
   old scoring/action/feedback workers (Q-3-1). Verify no writes to
   `signal_v12` for 30 minutes.
4. **Back up and migrate** (owner yes: "migrate Signals data to the VDS").
   Supabase dump of `signal_v12` (all tables, including the frozen analysis
   ones) copied off-server and listed from another machine; artifact volume
   snapshot off-server. Run the migration; reconcile counts (AC-3-07). Move
   the artifact volume to the Signals stack.
5. **CUTOVER — schedules** (owner yes: "switch Signals schedules to the new
   module"). Set schedule rows to `owner = 'signals-service'`; switch the
   Telegram webhook target and principal. Old and new schedules are never both
   active: the owner column has one value per row, and the old runtime build
   refuses to run rows it does not own.
6. **Observe 7 days**: the new module collects through Hub; old Signals code
   receives no work. Then remove the old principal's grants; the old code is
   deleted only at step 8/9.

## 6. Rollback

| Point | Rollback | New writes |
| --- | --- | --- |
| After 1–3 | Set schedule rows back to `owner = 'mastra-v2'`, restart old workers | None diverged |
| After 4–5 | Stop the new stack; run `migrate_from_signal_v12.ts --reverse --since <cutover_ts>`; switch webhook target and principal back; set owners to `mastra-v2`; start old workers | Rows collected by the new module are carried back by `--reverse`; duplicates are prevented by the existing dedupe keys; artifacts copied back from the Signals volume |

Changing a URL or flag back alone is not a data rollback; the `--reverse` run
is mandatory after step 4 and is rehearsed in step 2.

## 7. Failure modes

| Failure | Handling |
| --- | --- |
| Hub or Telegram service unavailable | Collect run fails retryably; cursor not advanced; next schedule resumes (no data loss) |
| Webhook lost | Hint only; the next scheduled collect picks the data up by cursor |
| Both schedulers active | Prevented by single `owner` column; old runtime check; AC-3-05 |
| Migration mismatch | Abort before cutover; old remains frozen and can be restarted (point 1–3 rollback) |
| Memory pressure | Container caps; OOM of `signals` restarts the container only; alert to owner |
| Backup night fails twice | P-2 rule blocks cutover; after cutover, owner alerted, collection continues |

## 8. Threats (critical parts: data move, backups, Hub grants, personal data)

| Asset | Entry point | Abuse case | Control |
| --- | --- | --- | --- |
| Collected items with personal data (`person_pii`, profile photos) | Facade tools | Agent reads PII without need | PII fields only with `pii` group grant; no consumer grants in step 3; audit without PII (SEC-18) |
| Collected data integrity | Migration and reverse run | Rows lost, duplicated or tenant-mixed | Id-preserving copy, count reconciliation, dedupe keys, rehearsal on restored dump, retained off-server dump |
| Telegram chat access | New principal | Broader `collect` than before | Grants PR equals the old principal's set, reviewed against a listing; no `*` masks |
| Webhook endpoint | Tailnet | Forged hints trigger collection storms | Signature, 300 s window, tenant from secret, hint only triggers a normal collect (service-integration-v1 item 7) |
| Backups | Off-server destination | Leaked dump exposes PII | Client-side encryption; credentials only on the backup job |
| Other module schemas | `signals_app` role | Reads Telegram archive directly, bypassing Hub | Role has no privileges outside `signals`; AC-3-10 |

## 9. Acceptance criteria

| ID | Criterion | Test level |
| --- | --- | --- |
| AC-3-01 | The new repository builds and its test suite passes; it contains none of the "not carried" modules of §2 and no Mastra server, Studio or registry | CI + architecture test |
| AC-3-02 | The table classification and the active Source inventory are recorded, each table and Source with its class and target | Review |
| AC-3-03 | Collect for a Telegram Source calls only Hub tools through `GxgHubToolClient` and writes `source_inbox_items` with the same dedupe keys as the old module for the same fixture input | Unit/integration (fake MCP, temporary PostgreSQL 16) |
| AC-3-04 | A valid `telegram.message.created` hint triggers one Hub collect; invalid signature, stale time or tenant mismatch are rejected; a repeated `event_id` is acknowledged and ignored | Integration |
| AC-3-05 | A schedule row runs only in the runtime named by its `owner`; the old runtime build refuses rows owned by `signals-service` | Unit (both repositories) |
| AC-3-06 | `migrate_from_signal_v12.ts` dry run prints counts only (planted PII string absent); the real run preserves ids and timestamps; `--reverse --since` returns post-cutover rows without duplicates | Unit (temporary PostgreSQL 16) + rehearsal on restored dump |
| AC-3-07 | After migration, each migrated table's row count in `signals` equals the frozen source count; recorded per table | Script report, reviewed |
| AC-3-08 | Before migration, an off-server dump of all of `signal_v12` and an artifact snapshot exist, `pg_restore --list` succeeds, and the snapshot is listed from another machine | Manual, recorded |
| AC-3-09 | `signals.items.search/get` without the `pii` grant return no `person_pii` fields; with it they do; a Source outside the caller's grants returns `not_found` | Integration (ContextForge stand) |
| AC-3-10 | `signals_app` cannot read or write any schema other than `signals` | Integration (role test on `modules-db`) |
| AC-3-11 | Capacity measurements, the new allocation and the Hermes cap are recorded in the home-base runbook before the stack starts; the Hermes cap is ≥ 1.3 × its measured peak | Review |
| AC-3-12 | For 7 days after cutover, every active Source collects through Hub with the new principal (Hub audit), and the old Signals workers process zero runs | Production evidence |
| AC-3-13 | Nightly P-2 backup covers `signals` and the artifact volume, and one restore drill matches counts | Production evidence |
| AC-3-14 | The reverse rollback is rehearsed once end to end on a restored copy before the real cutover | Rehearsal, recorded |
| AC-3-15 | G-0, G-3a–G-3c evidence and each owner yes (data migration, schedule cutover, old token revocation) are recorded with dates | Review |

## 10. Owner questions

- **Q-3-1. Scoring and actions pause between step 3 and step 4.** Moving
  collection out leaves the old scoring, ActionCandidate and feedback workers
  without input; under the 2026-12-09 decision they are not carried into the
  module. Advised: stop them at step 3 cutover and keep their tables frozen for
  the step 4 analyst; MVP-1 hypotheses come from the analyst, not from old
  scoring. The alternative, keeping old scoring alive on new data, needs a
  cross-database bridge that is thrown away at step 4.
- **Q-3-2. Non-Telegram providers.** If an active Source uses Apify or the paid
  provider, step 3 keeps their direct driver inside the module. Advised: accept
  for step 3 (read-only, no effects, credential owned by the module) and add a
  Hub connector only when a second module needs that provider. The completion
  check "collects through Hub" then applies to Telegram Sources only.
