# Decision: Mastra v2 decomposition

**Status:** decided by the owner on 2026-12-10, following the architecture
discussion. This records decisions and the extraction sequence, not an
implementation specification or evidence that anything has moved. No runtime,
deployment, data or access policy changes are authorized by this record alone.

**How to read:** **Decided** records the owner's answer; **Proposed** identifies
an implementation detail from the architect's inventory; **Open** needs a later
decision. All inventory states remain `open` until extraction evidence exists.

The [system direction and MVP-1](2026-12-09-system-direction-and-mvp1.md) and
[Mastra v2 retirement intent](https://github.com/dmitry-v-ko/gxg_agents_v2/blob/91222406029858cd9907013b47f453608ec1d2fd/intent/mastra-v2-retirement/intent.md)
provide the goal. GxG Hub owns access storage, grants, approvals, audit and
routing. Business data and business orchestration belong to modules reached
through Hub over MCP; the bounded Oscar exception is recorded below.

## 1. Owner decisions

1. **Decided — owner, 2026-12-10. VDS capacity.** `hermes-eu-01` has 24 GiB
   RAM, with 16.6 GiB available in the read-only check of 2026-12-10. No VDS
   upgrade. At extraction step 3, raise the home-base migration allocation
   above its current 8192 MiB budget and give Hermes a tighter cap.
2. **Decided — owner, 2026-12-10. Data.** Module data, S3 storage and heavy
   databases live on the VDS. Module relational data uses one Postgres, with
   one schema and one role per module. Supabase remains only for login (Auth)
   on the free tier. A nightly off-server backup of the VDS database is
   mandatory because the VDS has a single disk; evidence is required before
   step 2 (Telegram archive move), not first at step 3.
3. **Decided — owner, 2026-12-10. KB data last.** Knowledge base data moves to
   the VDS last, after Telegram and Signals. Moving KB calls behind Hub first
   does not move KB data.
4. **Decided — owner, 2026-12-10. Admin UI.** One standard: shadcn/ui, one
   theme and a shared block library; the framework depends on where the UI
   lives. Hub screens stay on Vite inside the approval service, per
   [ADR-0008 in PR #47](https://github.com/dmitry-v-ko/GxG-hub/pull/47).
   The growth-system admin keeps the existing Next.js application and
   `next-shadcn-admin-dashboard` foundation from
   [Mastra v2 PR #394](https://github.com/dmitry-v-ko/gxg_agents_v2/pull/394),
   moves to its own repository, and accepts pages contributed by modules.
   This narrows ADR-0008 decision item 5 to Hub screens: its Vite choice does
   not require rewriting the growth-system admin. The shared visual standard
   applies to both. More modules will be built on Mastra.
5. **Decided — owner, 2026-12-10. Agent runtime.** Mastra is a library inside
   new modules, never a hub. GxG Hub owns access.
6. **Decided — owner, 2026-12-10. Oscar.** Meeting start goes through Hub and
   is audited there. Live director control goes directly between the admin
   and the voice module, only inside the tailnet. This is a deliberate
   exception to “everything through Hub”.
7. **Decided — owner, 2026-12-10. Drops.** Drop public Studio, content machine,
   Human Inbox, release train, voice through Hermes/desktop, the cloud adapter
   and voice edge. Each removal still requires its own owner yes at the
   irreversible step; this decision does not supply that execution approval.
8. **Decided — owner, 2026-12-10. Placement.** Modules run on the VDS. The
   admin stays on Vercel until extraction step 6; its host is then decided
   together with the move to its own repository.

The owner accepted decisions 6–8 “as advised” on 2026-12-10. These answers
supersede the architect's alternatives about a VDS upgrade, keeping module
data in Supabase, changing admin frameworks or changing the admin host early.

## 2. Trust and data boundaries

**Decided.** The ordinary path is admin or agent → GxG Hub → module. A shell
backend-for-frontend (BFF) may mediate the admin's calls but must still call
Hub. External effects use Hub's propose → approve → execute path, including
CRM campaign sends. Hub remains access storage and routing, not the business
admin or a store for company context.

**Decided.** Oscar meeting start follows that Hub path with a Hub audit record.
Only live director control bypasses Hub, via admin/BFF ↔ voice module inside
the tailnet. It is not a general direct-module route: KB and Telegram tool
calls from the voice brain still go through Hub. Live turns do not become Hub
tool calls. Public exposure of the live control API is outside this exception.

**Mandatory implementation controls.** Authenticate the direct control path
with a service token and restrict its tailnet access to the admin backend and
voice module. Tailnet membership alone is not authentication: step 7 must
include evidence that a direct-control call from inside the tailnet without
the token is rejected. The voice module must keep an audit log of direct-control
actions, separate from Hub's meeting-start audit. These controls and their
evidence are required before switching live control in step 7. Existing
configuration names include `VOICE_BOT_OPERATOR_URL` and
`VOICE_BOT_OPERATOR_KEY`; no values belong in this record. The step 6/7 spec
must demonstrate private connectivity from the selected admin host before
switching controls; staying on Vercel does not authorize a public shortcut.

**Decided.** Supabase Auth is for growth-system login only; module tables,
traces, board/context data and heavy storage have the VDS as their target.
Each module owns its schema and Postgres role; this does not move business
data into Hub. S3 storage also stays on the VDS, separately from relational
tables. This does not replace the Hub screens' existing OIDC/session controls.
Legacy Supabase data may remain during the staged migration; that is a
transition state, not permission for new modules to keep their data there.

**Decided requirement, implementation open.** Nightly database backups must
leave the VDS; another directory on the same disk does not satisfy the rule.
The extraction specs must name the destination, retention, restore check and
backup-failure handling. Before step 2 starts, record evidence that the nightly
VDS Postgres backup is configured and has successfully produced an off-server
copy, with coverage for the Telegram module's target schema. A one-time
migration dump does not replace the nightly backup. Before a data cutover,
the specs must record a usable dump and an off-server copy, and define how
new writes are preserved on rollback.
Changing a URL back alone is not a data rollback. KB data is the final module
data migration, after Telegram and Signals and before retiring the old runtime.

## 3. Per-part targets

Rows 1–19 retain the retirement intent's numbering; 20–23 are the architect's
additional rows. The host column is the target, not a live-status assertion.
`open` means extraction or removal is not yet evidenced, even when its target
is decided. A proposed drop is not a completed drop. Final `moved`/`dropped`
states and their evidence belong in the retirement intent's inventory.

| # | Part | Target module / disposition | Host | State |
| --- | --- | --- | --- | --- |
| 1 | Capability Hub v3.0, machine auth, registry and dispatch | Retire; GxG Hub replaces access/routing; remaining capabilities become connectors | VDS: GxG Hub and connectors | open |
| 2 | Operator MCP and agents | Roles module; model + instructions + skills, Mastra library; tools through Hub | VDS | open |
| 3 | Voice bot Oscar | Voice module in its own repository; meeting start through Hub, live control exception in section 2 | VDS | open |
| 4 | Voice channel to Hermes and desktop | Drop, decision 7; separate owner yes for removal | None after removal | open |
| 5 | Cloud execution adapter | Drop with row 4, decision 7; revoke its credentials at removal | None after removal | open |
| 6 | Voice edge / Jitsi / launchd | Drop, decision 7; remove the old Mac launchd job | None after removal | open |
| 7 | Telegram bot channel, archive ingest and connector | `gxg-telegram-service` through Hub, one session owner; operator bot disposition remains open | VDS | open |
| 8 | Signals v1.2 | Signals module: collect → store; analyst role owns scoring/hypotheses; Mastra workflows/scheduler as library | VDS; module schema and role in Postgres | open |
| 9 | Human Inbox | Drop, decision 7; Hub approvals/notify bot and shared board cover its responsibilities | VDS replacements; no separate Inbox | open |
| 10 | CRM agents and campaign dispatcher | CRM connector behind Hub plus sales-role skills; effects via `propose` | VDS; Twenty after home-base migration M3 | open |
| 11 | Content machine | Drop, decision 7; any later content skill is separate work | None after removal | open |
| 12 | Knowledge Base access from Mastra | `gxg-kb-service` through Hub; remove duplicate Mastra client; KB data moves last | VDS; KB schema and role in Postgres at final data move | open |
| 13 | Mastra Studio | Drop public Studio, decision 7; development Studio local only, never public | Developer machine only, if needed | open |
| 14 | Admin frontend | Growth-system admin in its own repository; existing Next.js foundation, shadcn/ui theme and shared blocks; modules contribute pages | Vercel until step 6; final host decided with repository move | open |
| 15 | Portal / Knowledge Base UI | KB pages in the growth-system admin; public KB pages only if still wanted (open) | Admin host; public surface disposition open | open |
| 16 | Product database / Supabase migrations | Module data to one VDS Postgres, one schema and role per module; S3 on VDS; nightly off-server DB backup; Supabase only Auth | VDS for data; Supabase free tier for login | open |
| 17 | Observability and traces | Hub audit for calls; module logs/traces, with Mastra traces inside the roles module | VDS | open |
| 18 | Release train and gates | Drop, decision 7; fleet release role replaces repository-specific machinery | No legacy service or launchd job after removal | open |
| 19 | Ops-improvement schemas and Hermes connector script | Proposed drop from inventory; not explicitly listed in decision 7, owner confirmation still required | None if drop is confirmed | open |
| 20 | Meeting-voice brain (`request_work`) | Voice module with row 3, as a Mastra role; KB/Telegram through Hub | VDS | open |
| 21 | Scheduled jobs | Collection schedules move with Signals; old schedules off before new ones start; release launchd follows row 18 | VDS for Signals; no legacy Mac release job | open |
| 22 | Auth | Growth-system login: Supabase Auth; machine access: Hub principals; retire old machine tokens; direct Oscar control is section 2's bounded exception | Supabase free tier for login; Hub/voice on VDS | open |
| 23 | Coupled deploys of all three Mastra Railway services | Replace with independently built/deployed module stacks after the migration; verify no old repo-triggered deploy remains | VDS stacks; admin host per step 6 | open |

Reuse the existing Hub, Telegram service, KB connector design and file-storage
design; do not rebuild them as a second hub. The landing engine is external to
this extraction inventory and still needs its own Hub registration.

## 4. Extraction order

**Start condition — no extraction step that changes a running service may
start until the Railway-to-VDS migration in the
[home-base runbook](https://github.com/GxG-labs/home-base/blob/main/infra/hermes-eu-01/RUNBOOK.md)
is finished and stable for 7 days.** This includes the production Mastra hub,
Oscar and cloud adapter move called M5 in that runbook, and completion of its
other migration steps. Migration M5 is not GxG Hub's development milestone M5.
Do not change those migration stacks as part of extraction before this gate.

Documentation preparation in step 0 can precede the gate only if it has no
runtime effect. A merge into the old Mastra repository can redeploy all three
Railway services even when it changes only docs; do not use that loophole to
bypass the start condition. Verify deploy coupling is removed before such a
merge, or keep the preparation unmerged until the gate is satisfied.

**Sequence.** Build each replacement alongside the old part, register it in
Hub, switch callers, observe it, then stop the old part. Keep the old Mastra
runtime alive on the VDS until its final caller has left; only keep-alive fixes
belong in that repository. Each step is a separate task with intent → spec →
review. The table preserves architect steps 0–9, adjusted to decisions 1–8.

**Legend:** **Reversible** means a flag/restart can restore the old path before
new writes diverge. **CUTOVER** requires the owner's yes for the exact switch.
**IRREVERSIBLE** cannot be undone by a flag and requires a separately approved
operation with retained recovery evidence. This record is not that approval.

| Step | Work and ordering reason | Reversibility / approval boundary | Completion evidence |
| --- | --- | --- | --- |
| 0 | Register Mastra v2, GxG Hub and Telegram service in the home deployment registry; inventory env names per part; record confirmed drop decisions in the retirement intent. This identifies every owner before a switch. | Reversible, docs only, subject to the deploy-coupling guard above. | Registry covers the services; env inventories contain names only; targets and open questions are recorded. |
| 1 | Route Mastra company-knowledge and voice-brain KB calls through Hub `kb.*` (ADR-0006). Prove the smallest read-only Hub-client path first; leave KB data in place. | Reversible: flag back to old client. No KB data migration here. | Hub audit shows KB calls; duplicate direct client unused. |
| 2 | Route Signals/operator Telegram access through Hub `telegram.*`; stop Mastra ingest and archive-sync; move archive data to the Telegram module's VDS schema. Removes dual session ownership before Signals extraction. | **PREREQUISITE:** record nightly off-server VDS Postgres backup evidence from section 2 before this step starts. Reversible before the session switch. **CUTOVER:** log out the old session owner. **IRREVERSIBLE:** archive data migration and destruction of old session volume; retain a dump and never run two owners. | Required pre-step evidence: configured nightly backup, successful off-server copy and coverage for the Telegram target schema. One owner per session; retain old session volume for 14 days before approved destruction; verify archive data in the target. |
| 3 | Extract Signals into its own repository, with Mastra as a library and scheduler; module data goes to the VDS `signals` schema and own role. First raise the 8192 MiB migration allocation and tighten Hermes's cap within the existing 24 GiB host (no upgrade). Prepare Signals pages against the step 6 admin contract. | Reversible only while the old data path remains valid. **CUTOVER:** old schedules off before new ones on, never both. **IRREVERSIBLE:** data/schema migration; keep dump and off-server copy, plan rollback of new writes. | Capacity/caps reviewed; nightly off-server backup required before step 2 remains active and covers the Signals schema; new module collects through Hub for 7 days; old Signals code unused. |
| 4 | Build roles module and shared board: analyst on Mastra as a library, operator agents re-expressed as skills. Board/context gets its own schema and role in VDS Postgres; refine the research in Hub PRs #45/#46 in the step spec. | Reversible new build; no legacy part is stopped yet. | Analyst reads signals and writes hypotheses through Hub; board ownership/claiming contract is specified. |
| 5 | Extract CRM connector behind Hub after home-base M3; CRM agent logic becomes role skills; campaign sends use `propose`. Follows Twenty migration and is outside the first MVP-1 link. | Reversible caller switch while data remains compatible; effect execution retains Hub approval. | Old CRM agents unused; connector and approved-send path verified. |
| 6 | Move existing Next.js growth-system admin to its own repository with one shadcn/ui theme and shared blocks. Modules contribute pages; retain `admin.gxg-labs.com`. Decide Vercel versus VDS host with this move, after earlier module contracts exist. | Reversible through retained Vercel deployment while contracts remain compatible. **CUTOVER:** any host/DNS or auth change requires owner yes; no switch away from Supabase Auth is decided here. | Business pages reach modules through Hub via BFF where needed; no calls to old Mastra routes. Oscar live control alone uses the private section 2 exception; Hub screens remain Vite. |
| 7 | Move Oscar and meeting-voice brain into the voice repository; `request_work` targets its Mastra role; KB/Telegram calls go through Hub. Keep Recall/xAI; owner runs a real call before switching the most user-visible part. | Require section 2's direct-control security evidence before switching live control. Reversible endpoint switch (for example `MASTRA_BASE_URL`) only before state diverges. **IRREVERSIBLE:** voice-state transfer/cutover from `/var/lib/gxg-voice`; retain a copy and define reverse transfer for new writes. | Real call with a deck and KB question passes; meeting start is audited in Hub. Live control is tailnet-only and requires a service token; evidence shows a tailnet call without the token is rejected and direct-control actions appear in the voice module's audit log. |
| 8 | Remove rows 4, 5, 6, 9, 11, 13 and 18 once dependencies are gone; row 19 only after its drop is confirmed. Each removal has its own recorded owner yes. | **IRREVERSIBLE:** credential revocation, service/job deletion. Public Studio removed; local development Studio is separate. | Intent rows carry `dropped`, reason and owner decision; no remaining callers or jobs depend on removed parts. |
| 9 | Move KB data to the VDS last, after Telegram/Signals and the other data moves; validate it through Hub before retirement. Then require 14 days of zero calls to old routes, retire Capability Hub and the old Mastra runtime, remove obsolete DNS, revoke old machine keys, dump/drop unused tables and archive the old repository. | **CUTOVER + IRREVERSIBLE:** final KB data switch, service retirement, DNS removal, revocation, table deletion and archive. Keep final dump/off-server copy; owner approval covers exact actions. | KB data/restore checks pass; nightly off-server backup covers all module schemas; all three intent done checks pass with evidence, including no old services, surfaces, schedules or webhooks. |

The old VDS stack named `gxg-hub` in the home-base runbook is the Mastra v2
stack, not the replacement GxG Hub pilot. Retire only the old stack after all
its components have left. Obsolete names to review at step 9 include
`hub.agents.gxg-labs.com`, `hub-origin.agents.gxg-labs.com`,
`studio.mastra.agents.gxg-labs.com` and `inbox.agents.gxg-labs.com`; do not remove
a name that still serves an approved replacement. Memory is freed only after
the old workload actually stops, not when its replacement is first started.

## 5. Open implementation details

- Resolve the existing Signals “collect → store” decision versus the broader
  orchestrator described in `service-integration-v1` before step 3. This record
  does not silently rewrite that specification.
- Specify board/context ownership and claiming in step 4. Earlier research
  that places business data in Supabase is superseded by decision 2.
- Decide the operator bot channel, public KB pages and row 19's proposed drop
  in their extraction tasks; do not infer approval from lack of usage evidence.
- Select exact memory caps, the admin repository name and final host, page
  contribution packaging, backup destination/retention and restoration checks
  in the relevant specs. No new framework or runtime plugin system is decided.

## Related documents

- [Target platform](../specs/target-platform-v1.md),
  [security](../specs/security-v1.md),
  [effects and approval](../specs/effects-and-approval-v1.md) — Hub boundaries.
- [ADR-0005](../adr/0005-telegram-service-mcp.md) and
  [ADR-0006](../adr/0006-kb-service-mcp.md) — single Telegram and KB services.
- [ADR-0008](../adr/0008-admin-ui-framework.md) — Hub UI framework, with item 5
  narrowed to Hub screens by decision 4 here; shadcn/ui, one theme and shared
  blocks remain the common visual standard.
- [File storage](../specs/file-storage-v1.md) — storage access and transfer design.
- [Home-base migration layout](https://github.com/GxG-labs/home-base/blob/main/infra/hermes-eu-01/README.md)
  and its runbook linked above — migration and capacity baseline, not evidence
  that the extraction start condition is already satisfied.

Source basis: owner's eight answers of 2026-12-10 (authoritative), architect
inventory and extraction order of 2026-12-10 (sections 1–2, proposals adjusted
to those answers), the linked retirement intent and UI records. No live
service health or migration completion was re-verified for this documentation
change.
