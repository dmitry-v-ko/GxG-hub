# Mastra v2 extraction — implementation specs, steps 1–3

**Status:** proposed implementation specs, 2026-12-10. Nothing here is
implemented, deployed or approved for execution. The owner decisions and the
step order come from the
[Mastra v2 decomposition decision](../../decisions/2026-12-10-mastra-v2-decomposition.md)
(below: "the decision record"); these specs only make steps 1–3 buildable and
testable. Where a spec and the decision record disagree, the decision record
wins and the spec is the bug.

| Spec | Step | One line |
| --- | --- | --- |
| [step-1-kb.md](step-1-kb.md) | 1 | Mastra KB reads go through GxG Hub `kb.*` tools served by `gxg-kb-service`; KB data stays in place |
| [step-2-telegram.md](step-2-telegram.md) | 2 | `gxg-telegram-service` becomes the only Telegram session owner; Mastra `telegram_ingest` and archive-sync stop; the archive moves to the module Postgres on the VDS |
| [step-3-signals.md](step-3-signals.md) | 3 | Signals becomes a narrow collect → store module in its own repository, Mastra as a library, data in the VDS Postgres schema `signals` |

## Start gate (applies to every step)

**G-0.** No step in these specs starts — no build that touches a running
service, no Hub registration in production, no caller switch, no data move —
until the Railway-to-VDS migration in the
[home-base runbook](https://github.com/GxG-labs/home-base/blob/main/infra/hermes-eu-01/RUNBOOK.md)
is finished (including its M5: the old Mastra hub, Oscar and cloud adapter on
the VDS) **and has been stable for 7 days**. "Stable" means: no rollback, no
unplanned restart loop and no open migration incident in those 7 days, recorded
by the owner with the date. Building and testing in a branch, against fixtures
or a local stand, may happen earlier. Merging into the old Mastra repository may
not, unless deploy coupling (decision record §4, row 23) is shown removed: a
docs-only merge there can redeploy all three services.

Each step also has its own entry gate (previous step complete, listed in the
spec). Steps run in order 1 → 2 → 3; they do not overlap in production.

## Shared rules for all three steps

1. **Build alongside, switch, observe, stop.** The replacement runs next to the
   old part; callers switch by a flag; the old part stops only after the
   observation window. The old Mastra runtime stays alive on the VDS until its
   last caller leaves; only keep-alive fixes go into that repository.
2. **Mastra stays a library.** New code may import Mastra packages for agents,
   workflows and the scheduler. Nothing new is deployed as a Mastra hub, and no
   new module receives a Mastra server, Studio or registry.
3. **Every new caller is a Hub principal.** One machine principal per caller
   and tenant (`agent:<tenant>:<name>`, TEN-06), one credential each, tools
   visible through ContextForge RBAC, resources through grants in
   `policies/tenants/<tenant>.yaml` (resource-grants-v1). Grants are least
   privilege: only the tools and resources named in the step spec. A grant
   change is a reviewed Hub pull request; widening follows
   `docs/setup/widening-approval.md`.
4. **Reuse before build.** Existing services (`gxg-kb-service`,
   `gxg-telegram-service`, ContextForge, Approval Service), the existing GxG Hub
   MCP client in Mastra
   (`mastra/src/mastra/domains/signal-intelligence/adapters/gxg-hub/client.ts`)
   and existing open-source tools (`pg_dump`/`pg_restore`, `restic`) are used.
   No new framework, gateway or plugin system.
5. **Owner yes at every CUTOVER and IRREVERSIBLE action**, for the exact action
   and date, recorded in the step's evidence file. The decision record is not
   that approval, and neither is a merged spec.
6. **Evidence** for each step lives in the implementing repository under
   `reports/` and is linked from the retirement intent's inventory row; states
   change from `open` only with that evidence.

## Shared prerequisites for data moves (steps 2 and 3)

Step 1 moves no data and does not need these. Steps 2 and 3 may not run their
data cutover until both exist and have passed one restore drill.

**P-1. One module Postgres on the VDS.** Decision 2 asks for one Postgres with
one schema and one role per module. No such instance exists yet: the VDS has
per-stack databases (`hub-pilot/telegram-db`, `twenty-crm/postgres`, …).
*Proposed:* a separate compose stack `modules-db` on `hermes-eu-01`, PostgreSQL
16 with pgvector (same major version and extension the archive already uses),
reachable only on the stack's internal Docker network and the tailnet, no
public port. Each module gets: schema(s), an owner role used only for
migrations, and a runtime login role with privileges on its own schemas only.
No module role can read another module's schema. Created in step 2 (first data
step); step 3 adds the `signals` schema to it.

**P-2. Nightly off-server backup.** Decision 2 makes it mandatory; another
directory on the VDS disk does not count. *Proposed*, reusing the
[file-storage §7](../file-storage-v1.md) design so the VDS runs one backup tool:

| Item | Value |
| --- | --- |
| What | `pg_dump --format=custom` per database of `modules-db` plus `pg_dumpall --globals-only`, nightly at a fixed UTC time; dumps written under `/srv/backups/modules-db/<UTC-date>/` and then sent off-server |
| Tool | `restic` with client-side encryption to an off-server repository (destination: owner question Q-1) |
| Retention | 7 daily, 4 weekly, 6 monthly snapshots (`restic forget --keep-daily 7 --keep-weekly 4 --keep-monthly 6`); local dump copies kept 3 days |
| Check | After each run: `restic check --read-data-subset=5%` and `pg_restore --list` of each dump. Monthly: restore the newest snapshot into an empty scratch Postgres and compare `count(*)` per table with the live counts taken at dump time |
| Failure | A failed dump, upload or check sends one alert to the owner through the existing Hub notify path and marks the night failed. Two consecutive failed nights block any further data cutover until a green run |
| Keys | The restic password and destination credentials live only on the VDS backup job and in the owner's secret manager (SEC-16); never in a repository |

P-2 is evidenced by one green nightly run, one off-server snapshot listed from a
machine other than the VDS, and one restore drill with matching counts.

## Signals role: resolution of the conflict

**Superseded in part (owner decision of 2026-12-11):** scoring belongs to the
Signals module; see the [signals module concept](../signals-module/concept.md#7-what-this-document-changes-in-earlier-documents).

[service-integration-v1](../service-integration-v1.md#signal-intelligence)
describes Signals as a business service and orchestrator that scores signals,
creates ActionCandidates and drives effects to an Outcome. The
[2026-12-09 decision record §4](../../decisions/2026-12-09-system-direction-and-mvp1.md)
says Signals is a narrow pipe that puts signals into a database, and that
hypotheses and conclusions belong to the analyst role; the 2026-12-10 decision
record (row 8) confirms "collect → store; analyst role owns scoring/hypotheses".

**These specs resolve the conflict in favour of the 2026-12-09 decision
record.** The Signals module built in step 3 collects through Hub, normalizes,
deduplicates and stores, and offers a read-only facade. Scoring,
ActionCandidates, action dispatch, Outcomes and feedback are not part of the
module; they belong to the analyst role (step 4). service-integration-v1 is not
edited here (its owner updates it separately); until then, its Signals section
is read as superseded on this point by the two decision records.

## Owner questions shared by steps 2 and 3

Pending owner decision: until answered, the specs proceed on the advised
defaults below.

- **Q-1 (pending owner decision). Backup destination for P-2.** Advised: an S3-compatible bucket at a
  provider other than the VDS host, used through `restic`. It is cheap, works
  with the file-storage backup, and survives loss of the host account.
- **Q-2 (pending owner decision). One module Postgres as a new `modules-db` stack (P-1).** Advised: yes,
  a new stack, rather than growing `hub-pilot/telegram-db` (which belongs to
  the Hub pilot stack and its own backup route). The Telegram service's own
  tables move there in step 2 in the same window as the archive, so Telegram
  data moves once.

## Related

- [Decision record 2026-12-10](../../decisions/2026-12-10-mastra-v2-decomposition.md),
  [decision record 2026-12-09](../../decisions/2026-12-09-system-direction-and-mvp1.md).
- [ADR-0005](../../adr/0005-telegram-service-mcp.md), [ADR-0006](../../adr/0006-kb-service-mcp.md).
- [Target platform](../target-platform-v1.md), [security](../security-v1.md),
  [resource grants](../resource-grants-v1.md),
  [MCP Connector Contract](../mcp-connector-contract-v1.md),
  [file storage](../file-storage-v1.md).
