# Step 2 — Telegram: one session owner through `gxg-telegram-service`

**Status:** proposed implementation spec, 2026-12-10. Not implemented. Step 2 of
the [decision record](../../decisions/2026-12-10-mastra-v2-decomposition.md#4-extraction-order),
row 7 of its inventory, under [ADR-0005](../../adr/0005-telegram-service-mcp.md).
Contains a **CUTOVER** (old session logout) and **IRREVERSIBLE** actions
(archive data move, later destruction of the old session volume). Each needs
its own owner yes for the exact action and date.

## 1. Gates

- **G-0** from the [README](README.md#start-gate-applies-to-every-step): starts
  only after the Railway-to-VDS migration is finished and stable for 7 days.
- **G-2a.** Step 1 complete (AC-1-09 evidence recorded).
- **G-2b.** Prerequisites P-1 (module Postgres `modules-db`) and P-2 (nightly
  off-server backup with one restore drill) from the README exist. Without
  them no data cutover in this step.
- **G-2c.** `gxg-telegram-service` runs on the VDS behind the production
  ContextForge with a healthy session for every Connection that the old ingest
  serves (`/readyz` 200, `status` per Connection).

## 2. Scope

**Old owner (Mastra v2, origin/main).** Python `telegram_ingest/main.py`
(Pyrofork) with commands `account-lookup`, `account-check`, `folder-list`,
`folder-invite-check`, `archive-sync`, `signal-search`, `folder-collection`;
TypeScript wrappers in `mastra/src/mastra/connectors/telegram/`; workflow
`telegram-archive-sync-v1` (`workflows/telegram/archive-sync.ts`, every 10
minutes, sync then embedding); session files in `TG_SESSION_WORKDIR` (after
migration M5: the `telegram-sessions` volume of the old `gxg-hub` stack);
archive in Supabase schema `telegram_archive` (`chats`, `connection_state`,
`folders`, `folder_members`, `messages`, semantic columns) plus cursor tables
`public.telegram_ingest_cursors` and `public.telegram_global_search_cursors`.

**Known callers of the old owner** (the first build task re-runs this
inventory with `git grep` over `connectors/telegram`, `telegram-*-driver` and
`run_telegram_ingest` and records the result; a caller missing here blocks the
cutover):

| Caller | Uses | Target after step 2 |
| --- | --- | --- |
| Signals Source drivers `telegram-pool` (`adapters/telegram-pool-driver.ts`, Global search) | `signal-search` | **Stopped** (no chat-scoped equivalent; Q-2-1) |
| Signals Source driver `telegram-chat-folders` (`adapters/telegram-chat-folders-driver.ts`) | `folder-collection`, archive | Hub `telegram.messages.collect` over the folder's chats placed in the Connection scope (existing `adapters/gxg-hub/collection-driver.ts`) |
| Signals participants | — | already Hub `telegram.participants.collect` (unchanged) |
| CRM workflow `workflows/crm/telegram-account-enrichment.ts` | `account-lookup` | **Stopped** until step 5 (Q-2-1) |
| Old Capability Hub admin routes (Connection validation, folder pick) | `account-check`, `folder-list`, `folder-invite-check` | Removed with the routes; Connection health is the service's `status`, scope is managed through the service admin API |
| Archive sync workflow | `archive-sync` | Stopped; the service runs its own archive-sync |

**Target owner.** `gxg-telegram-service` (MCP server behind ContextForge;
tools `telegram.messages.search`, `telegram.thread.read`,
`telegram.messages.collect`, `telegram.participants.collect`,
`telegram.chats.list`, `telegram.ext.*`; `telegram.message.propose` stays
disabled). Its data moves to `modules-db`: schemas `telegram_service` and
`telegram_archive`, roles as in its `db/service_role.sql` and
`db/reader_role.sql`.

**Out.** The operator Telegram **bot** channel (bot token, not a user session;
row 7 disposition stays open). The Approval notify bot. Enabling
`telegram.message.propose`. Dropping the Supabase `telegram_archive` tables
(step 9). Signals extraction itself (step 3).

## 3. Design

**Options for the archive.**

| Option | Cost | Risk |
| --- | --- | --- |
| A. Freeze the old archive, copy it once into the service's `telegram_archive` on `modules-db`, merge with what the service already synced, then let only the service sync | One reviewed migration script and one window | chat_ref/Connection mapping must be exact; mitigated by dry run and count reconciliation |
| B. Do not copy; let the service re-sync history from Telegram | No migration code | Telegram history depth and flood limits make a full backfill slow and incomplete; deleted messages are lost; contradicts "move archive data" in the decision record |

**Chosen: A.**

**Session ownership rule.** At every moment each Telegram account authorization
used by GxG has exactly one owner process. Today the service and the old ingest
may hold two authorizations of the same account; after cutover only the
service's remains. The old authorization is ended by **logging out from the old
session itself** (`auth.logOut` ends only the current authorization), never by
terminating sessions from the service (forbidden in the service registry) and
never from the phone's device list (the two Pyrofork sessions can look alike).

**Tools to build (all small, reviewed, no new dependency).**

1. `gxg-telegram-service/scripts/migrate_legacy_archive.py` — reads the frozen
   Supabase `telegram_archive` with a read-only role, writes into
   `modules-db.telegram_archive` in one transaction per chat:
   - Connection mapping from a reviewed file `legacy-connections.yaml`
     (`old_connection_id → new_connection_id`), owner-confirmed; an unmapped
     Connection aborts the run.
   - Chats are matched on the provider peer id stored inside the archive
     (internal column, never logged or exported). `chat_ref` is recomputed with
     the service's secret. **VERIFY** before the run that both archives use the
     same chat_ref derivation; the recompute makes the result correct either
     way.
   - Messages: insert rows absent in the target; on key conflict
     `(connection, chat, message_id)` keep the target row (it is the newer
     sync). Folders and folder members: copied as history, marked not current.
   - Embedding columns copied as-is when present.
   - `--dry-run` prints per-chat counts only (source, target before, would
     insert, conflicts), no text, no peer ids.
2. `gxg-telegram-service/scripts/legacy_session_logout.py` — opens the given
   old session file with Pyrofork, checks the account id equals the expected
   id from the operator's argument, calls `auth.logOut`, prints `ok` or an error
   code only. Refuses if the file is the service's own session directory.
3. Mastra keep-alive change: flag `MASTRA_TELEGRAM_LEGACY=on|off` (default
   `on`). `off` disables the archive-sync workflow schedule, the legacy Source
   drivers, the enrichment workflow and the admin routes listed above, and
   makes any remaining call fail closed with `telegram_legacy_disabled`.
4. Grants PR in Hub: the Signals principal gets `collect` on each chat moved
   from a folder into the Connection scope; nothing else changes.

## 4. Hub registration and grants

No new principal is required: Signals already calls the service through Hub
(M12). The grants PR adds only `collect` on `telegram:<connection>/chat/<chat_ref>`
for the chats that replace folder collection, and the scope entries in the
service's Connection metadata (service cap: 20 chats per Connection). If the
folders hold more chats than the cap, the cutover stops and the owner chooses
which chats stay (no silent truncation). Any other caller found by the
inventory gets its own principal and a spec amendment before cutover.

## 5. Cutover

Order is fixed. Steps 1–4 are reversible; 5 is the CUTOVER; 6 is IRREVERSIBLE.

1. **Prepare.** Deploy the Mastra keep-alive build with `MASTRA_TELEGRAM_LEGACY=on`.
   Merge the grants PR. Run `migrate_legacy_archive.py --dry-run` against a
   restored copy of the latest Supabase dump; review the counts.
2. **Switch callers.** Point the `telegram-chat-folders` Source of Signals to the
   Hub collection driver; observe 48 hours that it collects through Hub
   (AC-2-05).
3. **Freeze old writers.** Set `MASTRA_TELEGRAM_LEGACY=off`, restart. Verify no
   `telegram_ingest` process runs and no writes reach Supabase
   `telegram_archive` (row counts and `max(updated_at)` unchanged for 30 min).
4. **Back up and move data** (owner yes: "move Telegram archive and service
   tables"). Stop `gxg-telegram-service`. Take: Supabase dump of
   `telegram_archive` and the two cursor tables; dump of `hub-pilot/telegram-db`;
   both copied off-server (P-2 destination) and listed from another machine.
   Restore `telegram-db` dumps into `modules-db`, run
   `migrate_legacy_archive.py`, reconcile counts (AC-2-07). Repoint
   `TELEGRAM_ARCHIVE_DSN` and `TELEGRAM_SERVICE_DSN` to `modules-db`; start the
   service; check `/readyz` and one `telegram.messages.search` per Connection.
   Keep `hub-pilot/telegram-db` stopped with its volume intact.
5. **CUTOVER — log out the old session** (owner yes: "log out the legacy
   Telegram session of account X"). Copy the old `telegram-sessions` volume
   off-server first (it is a credential: encrypted restic snapshot only). Run
   `legacy_session_logout.py`. Verify the service still has a healthy session
   for the same account (AC-2-09).
6. **Observe 14 days.** Then, with a separate owner yes, destroy the old session
   volume and its off-server copy, and drop `hub-pilot/telegram-db`. The
   Supabase `telegram_archive` tables stay frozen until step 9.

## 6. Rollback

| Point | Rollback | New writes |
| --- | --- | --- |
| After 1–3 | Set `MASTRA_TELEGRAM_LEGACY=on`, restart; point the Source back to the folder driver | None diverged |
| After 4 (data moved), before 5 | Stop the service; repoint its DSNs to `hub-pilot/telegram-db`; dump `telegram_service` from `modules-db` and restore its rows written since the move (outbox, sends, read_flood) into `telegram-db`; start; then legacy `on` | Service rows are carried back by that dump; archive rows need no carry-back because Telegram is their source and both archives re-sync from their cursors |
| After 5 (old session logged out) | The old authorization cannot be restored. Rollback = new login of the old ingest with the owner's code and 2FA (owner present), only after the service is stopped for that account, so there is never a second owner | As above |

The archive merge itself is not undone: the target keeps the merged history,
and the frozen Supabase tables plus the pre-move dumps remain the recovery copy.

## 7. Failure modes

| Failure | Handling |
| --- | --- |
| Unknown caller still uses the old ingest after freeze | It fails with `telegram_legacy_disabled`; logged with caller name; cutover pauses until it has a Hub path or an owner stop |
| Migration count mismatch | Abort before repointing the service; nothing switched; investigate on the restored copy |
| Service session `busy` after start | A second process holds it: stop, find it (`ps`, container list), never start both; ADR runbook row "busy" |
| Logout script targets the wrong file | Account id check and path refusal (§3 tool 2); the session copy from step 5 exists |
| Flood wait during the service's first sync | Existing service behaviour (no `error` state for flood, AC from service-integration-v1); collection resumes from cursors |
| Backup or off-server copy fails | Step 4 does not start; P-2 failure rule applies |

## 8. Threats (critical parts: Telegram sessions, data move, backups)

| Asset | Entry point | Abuse case | Control |
| --- | --- | --- | --- |
| Telegram session (full account access) | Old session volume, its backup copy | Copy kept after logout is replayed; copy leaks from backup | Logout before destruction makes the file useless; backup only as encrypted restic snapshot; destroyed after 14 days with owner yes; never in a repository or log |
| Single writer | Two processes on one account | Old ingest restarted by a deploy of the old repository | Legacy flag `off` persisted in the VDS env; deploy coupling check (G-0); AC-2-10 |
| Message archive (personal data) | Migration script, dry-run output, logs | Texts or peer ids leak into logs or reports | Script prints counts only; peer ids stay internal (MCC-04); reports reviewed for absence |
| Archive integrity | Migration | Rows lost or mixed between Connections/tenants | Explicit Connection mapping, unmapped aborts, per-chat transaction, count reconciliation, retained dumps |
| Backups | Off-server bucket | Bucket credential misuse | Credentials only on the backup job and the owner's secret manager; client-side encryption |
| Hub grants | Grants PR | Signals gets more chats than the folders held | PR lists chats explicitly; reviewer checks against the dry-run chat list |

## 9. Acceptance criteria

| ID | Criterion | Test level |
| --- | --- | --- |
| AC-2-01 | The caller inventory is recorded; every caller has a target from §2 or an owner stop, and none is left unassigned | Review |
| AC-2-02 | With `MASTRA_TELEGRAM_LEGACY=off`, the archive-sync schedule is not registered, the legacy drivers, enrichment workflow and admin routes return `telegram_legacy_disabled`, and no `telegram_ingest` process is started | Unit + integration (Mastra test suite) |
| AC-2-03 | `migrate_legacy_archive.py` aborts on an unmapped Connection and writes nothing | Unit (temporary PostgreSQL 16) |
| AC-2-04 | On fixture archives with overlapping messages, the script inserts only missing rows, keeps target rows on conflict, recomputes `chat_ref`, and its output contains counts only (test plants a message text and a peer id and asserts neither appears in output) | Unit (temporary PostgreSQL 16) |
| AC-2-05 | After the caller switch, the `telegram-chat-folders` Source collects only through Hub `telegram.messages.collect` for 48 hours (Hub audit lines for the Signals principal; zero `folder-collection` runs) | Production evidence |
| AC-2-06 | Before the data move, a Supabase dump of `telegram_archive` and the cursor tables and a dump of `telegram-db` exist off-server, `pg_restore --list` succeeds on each, and the snapshot is listed from a machine other than the VDS | Manual, recorded |
| AC-2-07 | After the move, for every chat: target message count ≥ source count, and target count = target-before + inserted; totals per Connection recorded | Script report, reviewed |
| AC-2-08 | After the move, `telegram.messages.search` returns a known old message (chosen by the owner) through Hub, and the service `/readyz` is 200 on `modules-db` | Manual (stand-in for the owner check) |
| AC-2-09 | After logout, the old session reports `auth_required` and the service's session for the same account stays healthy for 24 hours | Manual, recorded |
| AC-2-10 | For 14 days after cutover, no process other than `gxg-telegram-service` opens a Telegram session for any GxG account (container list and service `busy` alerts checked daily) | Production evidence |
| AC-2-11 | The `telegram` roles on `modules-db` cannot read any other module schema, and the archive reader role cannot write | Integration (role test on `modules-db`) |
| AC-2-12 | One nightly P-2 backup including the `telegram_*` schemas completes and is restored in the monthly drill with matching counts | Production evidence |
| AC-2-13 | The rollback before logout is rehearsed once on a restored copy: DSN back to `telegram-db`, rows since the move carried back, legacy `on` works | Rehearsal, recorded |
| AC-2-14 | Destruction of the old session volume and drop of `hub-pilot/telegram-db` happen only after 14 days and with a recorded owner yes | Review |
| AC-2-15 | G-0, G-2a–G-2c evidence and each owner yes (data move, logout, destruction) are in the step evidence file with dates | Review |

## 10. Owner questions

- **Q-2-1. Old-only Telegram features stop at step 2.** The service has no
  equivalent for Global search (`messages.searchGlobal`, not chat-scoped, so it
  cannot be granted per chat) or for user lookup by id used by CRM enrichment.
  Advised: stop the `telegram-pool` Source and the CRM enrichment workflow at
  step 2; bring them back later as service extensions with their own spec and
  grants (CRM in step 5). The alternative, keeping the old ingest for them,
  keeps two session owners and blocks this step.
