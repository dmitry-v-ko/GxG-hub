# Design: Hermes reaches the knowledge base through GxG Hub

**Status:** proposed, 2026-12-11. Docs only: no code, config, secret, grant or
Hermes setting changes. Board card 50 (related: 49, 35). Owner decisions of
2026-12-11: option B (Hermes keeps writing, through the KB module and
`propose`); the read-only variant is a grant profile of one KB MCP (section 7);
rotation of the shared Supabase credentials is postponed to 2026-12-18.
Every step that changes a running system needs the owner's explicit yes for
that exact action. The Hermes-side caller change gets its own spec in the
Hermes repository.

## 1. Where things stand (2026-12-11)

- Hermes (VDS `hermes-eu-01`, container `hermes-hermes-1`) answered "top 3 for
  AI" by reading Supabase **directly**. Its direct paths: env names
  `SUPABASE_URL`, `SUPABASE_KEY` (service role), `KB_WORKSPACE_ID`,
  `SUPABASE_MGMT_TOKEN`, `SUPABASE_PROJECT_ID`; the `skills/knowledge-base/*`
  skills (curl to PostgREST); `profiles/orchestrator/scripts/kb_create.py` →
  `kb_provenance_fix._sql` (Supabase Management API, SQL); cron jobs
  `kb-friend-email` (every 5 min, writes), `Supabase retention` (daily, deletes),
  `kb-curator`, KB Browser.
- Hermes also has MCP `gxg-kb` → `GXG_KB_MCP_URL` = Railway `kb-access` (the old
  KB Access Layer from the Hermes repo, shared keys). Cutover Part A would point
  it at the VDS bridge `http://172.17.0.1:8090/mcp`. That is still the old
  layer, not Hub. The 11:30 UTC attempt aborted before any change.
- One hosted Supabase project. Railway `kb-access`, the VDS bridge and the Hub KB
  module all read it.
- **Hub already has most of the wiring for Hermes, unused by Hermes today**
  (GxG-hub `origin/main`):
  - principal `agent:t-pilot:hermes` in `policies/pilot/tenants/t-pilot.yaml`;
  - grant `kb-pilot-read`: `read` on collections `tool`, `blueprint`, `insight`,
    `growth_hack` (owner decision 2026-12-02);
  - ContextForge PDP rule `t-pilot.hermes` allows `kb.documents.search`,
    `kb.documents.get`, `kb.context.get`;
  - its own virtual servers via `deploy/railway/pilot_agent_job.py` (`GXG_AGENT=hermes`)
    and token `HERMES_AGENT_TOKEN` in the `pilot-agent` vault;
  - the KB module is `gxg-kb-service` (ADR-0006: the only entry to KB). It runs
    as the Railway pilot service `kb`, is private, built from branch
    `claude/m6-kb-service`, and reads through the `SELECT`-only role
    `gxg_kb_reader`.
  - Gap: the tailnet ACL still names Hermes as the Mac mini (`hermes-mac`).
    Gateway `:443` is open to `tag:agent` and the owner's own devices. The
    tag of the VDS Hermes node is unverified.

"GxG Hub" here means the GxG-hub ContextForge gateway, its approval service and
its grants bundle. It is not the old Mastra Capability Hub at
`hub.agents.gxg-labs.com`, which is being retired (decision 2026-12-10, row 1).

## 2. Target

```text
Hermes ──MCP over tailnet, bearer = Hermes Hub token──▶ GxG Hub (ContextForge:
   grants, PDP, audit, routing; no KB logic)
      ──▶ gxg-kb-service (KB module: kb.documents.search/get, kb.context.get;
          later writes via propose) ──role gxg_kb_reader──▶ KB data
          (Supabase today; VDS Postgres at extraction step 9)
```

- Hermes holds **no** Supabase credential and no KB Access Layer key. It holds
  one credential: its Hub token.
- Hub stores the access (principal, grants, PDP rule) and routes the call. The
  KB module owns its data, its schema, its housekeeping (retention) and its
  database role.
- **VDS bridge / kb-access:** Hermes never uses it. Cancel Part A instead of
  running it as an interim step. The bridge stays only for the old Mastra
  Capability Hub (home-base M5) until Mastra extraction step 1. Then it is
  retired together with Railway `kb-access`, each under its own owner yes
  (card 35).
- When Hub moves from Railway to the VDS (home-base M4), Hermes needs no change
  as long as the gateway keeps its tailnet name.

## 3. Hermes' KB writes (decided: option B)

Hermes writes as well as reads (email ingest, `kb-add`, curator, retention).
The Hub KB module has read tools only. Its writes are planned later, through
`propose` (ADR-0006).

| Option | Cost | Risk |
| --- | --- | --- |
| A. Switch off direct access once reads go through Hub; Hermes stops writing to KB until module writes exist | Small | Email ingest and curation stop; retention stops unless the module takes it over |
| B. Build KB module writes (`kb.documents.create/update` through `propose`, own write role), move Hermes writes there and retention into the module, then switch off | Medium: one module feature plus an approval policy | Direct access lives some weeks longer |

**Owner chose B on 2026-12-11.** A breaks active Hermes cycles. B is the path ADR-0006
already names. Reads move to Hub first in both options, so B does not delay the
part the owner checks.

## 4. Migration steps

Every step is reversible except step 8 and the module retention job of step 7,
which hard-deletes archived rows (recovery only from the Supabase backup).
Steps 3, 5, 7 and 8 change a running system, and each needs the owner's yes for the exact action.

1. **Inventory (read-only).** List Hermes' direct Supabase users: env names,
   skills, scripts, cron jobs, KB Browser. List the KB collections Hermes reads
   today and compare them with the 4 granted. Record the VDS Hermes node's
   tailnet tag. Check `gxg-kb-service` `/readyz` and its role.
2. **Hub grants PR (GxG-hub).** Make the collection list for
   `agent:t-pilot:hermes` explicit (no `*`) and match what Hermes needs. Fix
   the stale `hermes-mac` ACL entry. Confirm that the `-hermes` virtual server
   and the token exist.
3. **Network (owner yes, tailnet identity change).** Give the VDS Hermes node
   `tag:agent`. ACL tests: it reaches `tag:gateway:443` and nothing else from
   the Hub nodes.
4. **Hermes MCP entry (Hermes repo).** Add server `gxg-hub`: the gateway virtual
   server URL, with a bearer from env `GXG_HUB_TOKEN`. The value lives only in
   the `/srv/hermes` env files. Use the gateway-override mechanism described in
   the old cutover plan, not YAML edits. The old paths stay.
5. **Switch the reads (owner yes).** Rewrite the read skills (`kb-search`, any
   read in `kb-curator` and `kb-triage`) to call `kb.documents.search/get` and
   `kb.context.get` through `gxg-hub`. No runtime fallback to Supabase, because
   a silent fallback would bypass Hub audit.
6. **Owner check.** The owner asks the same question again: "Search the GxG
   knowledge base for AI, top 3 results." Pass: an answer with KB titles, and Hub
   audit shows `kb.documents.search` by `agent:t-pilot:hermes`. Then observe for
   7 days: Hermes' direct read paths stay unused.
7. **Writes (option B).** The module write tools ship. Move `kb-add`,
   `kb-friend-email` and the curator writes to `propose`. Retention becomes a
   job of the module. Stop the Hermes job only after the module job runs. Then
   remove `GXG_KB_MCP_URL` and `gxg-kb` from Hermes (owner yes).
8. **LAST, separate action: switch off Hermes' direct Supabase access.**
   Execute it only after step 6 has passed, step 7 is done and the owner has
   confirmed that Hermes works through Hub, **and** the owner has given an
   explicit yes for this exact action. The action removes the five Supabase env
   names from the Hermes env files, the direct calls from the skills and
   scripts, and the backups that hold them. Removal alone does not revoke what
   Hermes has already seen. The service-role key and the management token must
   be rotated (or a Hermes-only key revoked, if the project has per-consumer
   keys; unverified). The same key is held by Railway `kb-access`, Mastra and
   the admin portal, so rotation needs an inventory of its holders and one
   window to update them all. This ties in with the exposed-key rotation the
   owner postponed to 2026-12-18.

**Rollback.** Steps 2–5 and 7: revert the PR or the env line and restart Hermes.
The old paths stay intact until step 8. Target: Hermes answers from the old
path within 10 minutes. Step 8 cannot be undone by restoring the old key. Its
rollback is a new key for Hermes, with a new owner yes. Keep a dated record of
the removed env names (names only).

## 5. Acceptance criteria

| ID | Criterion | Test level |
| --- | --- | --- |
| H-1 | `tools/list` for the Hermes token shows exactly its granted tools; no `*.execute`, no `kb.collections.list` | Integration (Hub stand) |
| H-2 | A document from an ungranted collection gives the same `not_found` as a missing id | Integration (reuses AC-M6-02 fixtures) |
| H-3 | After step 5, Hermes' KB read skills contain no Supabase URL, key or Management API call | Static check in the Hermes repo/profile |
| H-4 | Hub unreachable → Hermes says KB is unavailable and makes no Supabase call | Manual on the VDS, logged |
| H-5 | The owner's "top 3 for AI" question is answered through Hub, and the audit line is present | Manual (owner) + audit export |
| H-6 | After step 8, the Hermes env and profiles contain none of the five names, and the old key fails from the Hermes container | Manual on the VDS, names only |
| H-7 | No secret value in any diff | CI (gitleaks) |

## 6. Threats (critical part: Hermes credential and KB data)

| Asset | Entry point | Abuse case | Control |
| --- | --- | --- | --- |
| KB data | Prompt injection in Hermes chat or email ingest | Read other collections, mass-write or delete | Grants per collection; `SELECT`-only role; writes only via `propose`; no service-role key in Hermes |
| Hermes Hub token | `/srv/hermes` env, logs, backups | Token reused elsewhere | Token works only inside the tailnet and only for granted tools; revocable in Hub; never logged |
| Audit | Fallback in skills | Calls bypass Hub | No runtime fallback; H-3 static check; step 8 removes the path |
| Supabase service key | Hermes env, old repo commits | Full DB control | Step 8 rotation; holder inventory first |

## 7. Read-only variant: one MCP, rights split per principal

**Decision: one KB MCP server (the `kb` connector) with read and write tools.
"Read-only" is a grant profile, not a second server.** One option clearly wins,
so there is no choice to put to the owner.

Why:
- ContextForge already isolates per principal. `pilot_agent_job.py` gives each
  agent its own virtual server, which holds only that agent's allowed tools.
  `unified_pdp` allows `tools.invoke.<tool>` per `subject.email`. The kit
  checks the grant action (`read` or `propose`) on the collection RID before any
  query. A tool outside the profile is not listed, the PDP refuses it, and the
  connector answers `not_found`/`resource_forbidden`. That is three
  independent layers.
- A second server would duplicate the manifest, the deployment, the readiness
  check and the audit stream. It would add no isolation: both servers would
  read through the same `gxg_kb_reader` role. ADR-0006 also names one entry to
  the KB.

**Profile `kb-reader`** (exists today for `agent:t-pilot:pilot` and
`agent:t-pilot:hermes`):
- grant `kb-pilot-read`: `actions: [read]` on explicit collection RIDs (no `*`);
- PDP: only `kb.documents.search`, `kb.documents.get`, `kb.context.get` (both
  the prefixed and the original names), no `*propose*`;
- virtual server allow-list (`pilot_agent_job.py` `ALLOWED[<agent>]`): the
  same three tools.

**Profile `kb-writer`** = `kb-reader` plus:
- grant `kb-<agent>-propose`: `actions: [propose]` on explicit collection RIDs
  (it can be narrower than the read grant);
- the two propose tools added to the PDP rule and the allow-list.

`execute` is never an MCP tool (`deny:agents-never-execute` stays).

**Consequence for the plan:** no "read-only MCP" build task. Hermes' safe first
step is the profile it already has. Task 3 of section 9 (grants PR) only
makes the read collections explicit. Writing is switched on for Hermes by one
later GxG-hub PR (grant, PDP and allow-list), after the module write path ships.
Every other agent stays `kb-reader` unless it is granted more.

## 8. KB module write path through `propose`

### 8.1. Shape

```text
Hermes ─MCP─▶ ContextForge ─▶ kb :8080  kb.document.propose_{create,update}
              (grant check(propose), validation, canonical args, preview)
              ─▶ Approval Service POST /v1/intents ─▶ policy: write_reversible → not_required
Executor ─TLS + svc JWT + exec token─▶ kb :8081 /internal/v1/execute/kb.document.execute_{create,update}
              ─▶ role gxg_kb_writer: one transaction = KB row + journal row
```

The MCC path is used here, not the upstream facade (EFF-35). The KB service is
an MCC connector, and the kit already provides `effects.propose` and
`effects.Internal`. So the connector itself does the propose step (EFF-04…08),
and no facade in `approval-mcp` is involved.

### 8.2. Tools and classes

| Tool | effect_class | action | resource | executes_via | Unattended because |
| --- | --- | --- | --- | --- | --- |
| `kb.document.propose_create` | `write_reversible` | `propose` | `{type: collection, scope: single, from_arg: collection, resolve: arg}` | `kb.document.execute_create` | AP-01: `write_reversible` → `not_required`; policy.py already does this |
| `kb.document.propose_update` (also archive and unarchive) | `write_reversible` | `propose` | same, `from_arg: collection` | `kb.document.execute_update` | same; the `auto_version_entity` trigger snapshots the old row, so changes can be undone |
| Retention (delete) | none: it is not an agent tool | n/a | n/a | n/a | It is a module job (8.7). An agent cannot hard-delete. If a delete tool is ever made, it is `high_risk` and needs a human (AP-02 forbids `auto_approve`) |
| `kb.documents.search/get`, `kb.context.get` | `read` | `read` | unchanged | none | unchanged |

`auto_approve` is not used: AP-01.5 applies it only to `external_effect`.
Unattended bounds come from the propose grant (which collections),
the quotas (AP-05) and the DB role (8.4).
**Quota impact:** t-pilot has `propose_per_requester_per_hour: 30` for
**all** of Hermes' proposals, Telegram included. Ingest every 5 minutes plus the
curator will exceed it. See question Q2.

### 8.3. Schemas (`schemas/`)

`document-propose-create.input.json`:

- Required: `collection` (`^[a-z][a-z0-9_]{0,63}$`) and `title` (1–300, `\S`).
- Optional, filled with defaults by the handler before canonicalisation, so the
  hash and the preview always hold every field:
  - `summary` (≤2000, default `""`);
  - `body_md` (≤20000, default `""`);
  - `status` (`draft` | `enriched`, default `draft`);
  - `data` (object, ≤16 KiB in canonical JSON, default `{}`; no floats, EFF-05);
  - `source_ref` (≤256, e.g. `email:<Message-ID>`, stored in `provenance.source_ref`).
- `idempotency_key` (8–256) and `business_task_id` are not part of the
  approved args.
- `additionalProperties: false`. There is no `published` status, no
  `workspace_id`, no `public` and no `provenance` from the agent.

`document-propose-update.input.json`:

- Required: `collection`, `document_id` (1–64), and `patch` (at least one
  property, `additionalProperties: false`).
- `patch` holds `title`, `summary`, `body_md`, `status`
  (`draft` | `enriched` | `archived`), and `data_merge` (object, shallow
  merge, ≤16 KiB).
- `idempotency_key` and `business_task_id` are as in create.

`document-propose.output.json`: `{intent_id, status}`. It is the same shape as
the Telegram output. The agent reads the result with `effects.status`.
`operation_id` = the document id, which is how create returns its new id.

### 8.4. Database write role `gxg_kb_writer` (`schema/roles/gxg_kb_writer.sql`, owner applies)

It is separate from `gxg_kb_reader`. The reader file and the reader's readiness
check do not change.

- **Attributes:**
  - `LOGIN NOINHERIT NOBYPASSRLS`, with no memberships and `CONNECTION LIMIT 5`;
  - `statement_timeout 5s`, `lock_timeout 1s`, `search_path ''`;
  - no password in the file.
- **Schema `gxg_kb`** (new, owner `postgres`): table
  `gxg_kb.write_journal(intent_id uuid PK, tool text, requester text,
  workspace_id uuid, entity_id bigint, executed_at timestamptz)`.
  It is outside `pgrst.db_schemas` and the `kb` default ACLs, so `anon` gets
  nothing. The file still revokes `ALL` from `anon`, `authenticated` and
  `service_role`.
- **Grants**, columns only:
  - `kb.entities`:
    - `INSERT(workspace_id, entity_type_id, title, summary, body_md, status, data, provenance)`;
    - `UPDATE(title, summary, body_md, status, data, provenance)`: no
      `archived_at`. Only the guard trigger sets it, so a client that names it
      in `SET` gets `permission denied`;
    - `SELECT(id, workspace_id, entity_type_id, status, archived_at, data, provenance)`;
    - `DELETE`.
  - `kb.entity_types`: `SELECT(id, workspace_id, key, is_active, is_versioned)`.
  - `gxg_kb.write_journal`: `UPDATE(entity_id)` (the journal row is written
    before the entity id exists; correction approved by the lead on
    2026-12-11 during build task 1, in the exact set that `/readyz` checks).
  - `kb.entity_versions`: `INSERT` on the trigger's columns.
  - `USAGE` on `kb.entities_id_seq` and `kb.entity_versions_id_seq`.
  - `gxg_kb.write_journal`: `INSERT, SELECT`.
  - Nothing on taxonomy, relations, embeddings, profiles, feedback or `public`.
- **RLS for the role** (workspace = `SET LOCAL gxg.workspace_id`, same as the
  reader). RLS checks only the new row, so it holds no rule about how a row
  changes:
  - `INSERT WITH CHECK (workspace matches AND status IN ('draft','enriched'))`.
    `archived_at` is not in the `INSERT` grant, so it is always `NULL`;
  - `UPDATE USING (workspace matches) WITH CHECK (workspace matches)`;
  - `DELETE USING (workspace matches AND status = 'archived' AND archived_at < now() - interval '30 days')`;
  - `SELECT USING (workspace matches)`.
- **Guard trigger** `trg_entities_gxg_writer_guard`: `BEFORE UPDATE ON
  kb.entities FOR EACH ROW`. It runs the function
  `gxg_kb.entities_writer_guard()`, which is owned by `postgres`. The function
  is **not** SECURITY DEFINER, so `current_user` is the caller, and it sets
  `search_path = ''`. It does nothing unless
  `current_user = 'gxg_kb_writer'`, so the other KB clients are unchanged
  during the migration. For the writer it does this:
  1. If `NEW.status = 'published'` and `OLD.status <> 'published'`, it refuses.
     The writer cannot publish.
  2. If `OLD.status = 'published'`, it refuses any change to `title`,
     `summary`, `body_md` or `status`. Only `data` and `provenance` may change.
  3. It sets `archived_at` itself:
     - `now()` when the status becomes `archived`;
     - `OLD.archived_at` when the row stays `archived`, so a later
       `data_merge` does not restart the 30 days;
     - `NULL` for any other status.
  Each refusal raises SQLSTATE `42501` with the message prefix
  `gxg_kb_writer_guard:`. `execute` maps it to `reject`. The trigger order
  with the existing `trg_entities_*` triggers does not matter: a refusal
  aborts the statement, and no other trigger reads `archived_at`.
  So the database alone decides when a row was archived. With the 30-day
  `DELETE` policy, even a compromised service can delete only rows that it,
  or a person, archived more than 30 days ago.
  `gxg_kb_writer.sql` creates the function and the trigger (idempotent:
  `CREATE OR REPLACE`, `DROP TRIGGER IF EXISTS`) and runs
  `REVOKE ALL ON FUNCTION gxg_kb.entities_writer_guard() FROM PUBLIC`.
  A trigger does not need the caller's `EXECUTE`.
- **Bounded by `/readyz`:** with writes on, `/readyz` runs `SQL_WRITE_PATHS`
  as the writer. The result must **equal** a fixed expected set. Any extra
  path or attribute makes the service not ready (`kb_writer_extra_path: …`),
  and so does a missing one. `/readyz` also checks that
  `trg_entities_gxg_writer_guard` exists on `kb.entities` and is enabled
  (`pg_trigger.tgenabled = 'O'`); if not, it reports `kb_writer_guard_missing`.
  It also needs the executor JWKS and a reachable Approval Service (MCC-09).
- **Bounded by tests:** `tests/test_role.py` covers the writer on PG16 with
  `kb-schema.sql`, as listed in W-8.

### 8.5. Facade (propose) vs connector (execute)

- **Propose:** this is MCP port 8080, which holds only the reader pool.
  - The kit pipeline runs: identity, then the schema, then `check(propose)` on
    `kb:<conn>/collection/<collection>`. A collection outside the grant gives
    `not_found` (GR-17).
  - The handler fills the defaults.
  - Then `effects.propose(...)` runs with `target_label = collection`, and the
    preview labels come from the manifest.
  - No KB query happens at propose time.
- **Execute:** this is the internal port 8081, which holds the writer pool.
  - `effects.Internal` runs EFF-18 in order. Then it calls `Provider.send(claims, args)`.
  - `send` opens one transaction:
    1. `SET LOCAL gxg.workspace_id`;
    2. `INSERT INTO gxg_kb.write_journal … ON CONFLICT (intent_id) DO NOTHING RETURNING`.
       On a conflict it returns `Sent("duplicate", entity_id)`.
    3. **Create:** resolve `entity_type_id` by `(workspace, key, is_active)`.
       A missing type gives `reject`. The provenance is set by the server:
       `{source_ref, gxg_intent: intent_id, requester: claims.req}`.
    4. **Update:** `UPDATE kb.entities SET <patch columns> WHERE id = $doc AND workspace_id = ws AND entity_type_id = <type of collection> RETURNING id`.
       - The `SET` list holds only `title`, `summary`, `body_md`, `status`,
         `data` (merged with `data_merge`) and `provenance`. It never names
         `archived_at`: the guard trigger sets it from the status change (8.4).
       - On a `published` row the service rejects any patch field other than
         `data_merge` before the query, as a fast path. The trigger refuses the
         same change if the service check is wrong. A trigger refusal
         (`42501`, `gxg_kb_writer_guard:`) gives `reject`, and the transaction,
         journal row included, is rolled back.
       - Zero rows gives `reject`, which is the same for a missing document
         and one in another collection.
    5. The journal `entity_id` is filled in, then commit.
  - `lookup(intent_id)` reads the journal for `reconcile` (EFF-25).
- **Code boundary:** `tools.py` never imports the writer module. A static test
  checks this.

### 8.6. Idempotency (EFF-08) and preview (EFF-06)

- **Agent level:** the Approval Service is unique on
  `(tenant, requester, idempotency_key)`.
  - Hermes passes `email:<Message-ID>` for ingest, `kb-add:<sha256(url|title)>`
    for kb-add, and `curator:<doc>:<sha256(patch)>` for the curator.
  - A repeat with the same args returns the existing intent, and a repeat with
    other args returns `conflict`. So a 5-minute rerun over the same mailbox
    creates nothing new.
  - Without a key the kit generates one, so there is no dedup. The Hermes skills
    must pass a key.
- **Executor level:** the journal primary key `intent_id`, written in the same
  transaction as the effect, means at most one effect per intent, even when the
  executor retries.
- **Preview:**
  - The title is "KB: новый документ" or "KB: изменение документа".
  - The target is the collection and its RID.
  - The fields are the canonical args, with `body_md` as `multiline`.
  - The kit renders objects (`data`, `patch`) with `str()`. If that is not JSON,
    the builder records it as a kit follow-up and does not patch the vendored kit.

### 8.7. Retention as a module job

- It runs as `python -m kb_service retention` under `gxg_kb_writer`, as a daily
  Railway cron service. Deploying it is a later task, after the owner's yes.
- For each connection it runs
  `DELETE … WHERE workspace = ws AND status = 'archived' AND archived_at < now() - $days ORDER BY archived_at LIMIT $max RETURNING id`.
- Configuration:
  - `KB_RETENTION_DAYS`: at least 30, default 90;
  - `KB_RETENTION_MAX_ROWS`: default 500, at most 5000;
  - `KB_RETENTION_ENABLED`: default off, which means dry run with counts only.
- Each run writes one audit line:
  `{job: "retention", connection, candidates, deleted, more, dry_run}`. The ids
  go to the journal table only.
- Cascades remove the row's versions, embeddings, relations, taxonomy links
  and feedback. Recovery is the Supabase backup.
- Deletion has two phases. An agent can only archive, which can be undone for
  at least 30 days. Only the job deletes. What Hermes' current "Supabase
  retention" job deletes is unknown (see Q1). Until that is answered, the job
  covers archived KB entities only.

### 8.8. Failure modes

| Failure | Handling |
| --- | --- |
| Approval Service down at propose | `temporarily_unavailable`, no intent; Hermes retries next cycle with the same key |
| Quota hit | `rate_limited` + `retry_after_s`, no intent (AP-05); repeated hits alert (AP-07) |
| Collection not granted / unknown | `not_found` before any request to Approval |
| Float or oversize `data` | `invalid_input` at propose |
| Type inactive/missing, doc missing or other collection, content patch on published | execute → `reject`, intent `failed`, nothing written |
| DB down / timeout before commit | before dispatch: retry by executor (`max_attempts`); after dispatch: `outcome_unknown` → `reconcile` reads the journal |
| Writer role drifted (extra grant) | `/readyz` not ready → no execute, no propose served |
| `KB_WRITES` off (default) | propose tools not served, writer DSN not needed, read path unchanged |
| Retention over cap | deletes `max`, logs `more: true`, continues next day |

### 8.9. Allowed paths

**First build task (gxg-kb-service only, module write path with tests):**
- `gxg-manifest.yaml`
- `schemas/document-propose-*.json`
- `src/kb_service/{tools.py,server.py,__main__.py,writer.py,retention.py,testdb.py}`
- `schema/roles/gxg_kb_writer.sql`, `schema/ROLES.md`
- `tests/{conftest.py,test_role.py,test_write.py,test_retention.py}`
- `Dockerfile`, `Dockerfile.railway` (port 8081), `README.md`

**Later task, GxG-hub** (policies, grants and approval; owner yes; second
reviewer under GR-10):
- `deploy/railway/manifests/kb/` (the manifest and schema copy);
- `policies/pilot/tenants/t-pilot.yaml` (grant `kb-hermes-propose`);
- `policies/pilot/approval/t-pilot.yaml` (the quota, Q2);
- `policies/pilot/platform/registry.yaml` (`kb` connector key and `internal_url`);
- `deploy/railway/contextforge/unified_pdp.rules.json` and
  `stand/unified_pdp.rules.json`;
- `deploy/railway/pilot_agent_job.py` (`ALLOWED["hermes"]`);
- an ADR-0006 amendment.

**Later tasks, elsewhere:**
- **Operations:** the owner applies `gxg_kb_writer.sql`, sets the secrets and
  starts the retention cron.
- **Hermes:** the `kb-add`, `kb-friend-email` and `kb-curator` writes move to
  `propose` with keys. The Hermes retention cron stops in task 12's window,
  when the module job is enabled.
- **Out of scope for v1:** relations, tags, publish, media and profiles. They
  follow the same pattern later.

### 8.10. Threats (critical: who may write and delete, the write role, deletion)

| Asset | Entry point | Abuse case | Control |
| --- | --- | --- | --- |
| KB content | Prompt injection in an ingested email | Mass create or overwrite | Propose grant per collection; quota 30–120/h + AP-07 alert; versions snapshot; no publish path |
| Published content | Curator update | Publish a draft, or rewrite what readers trust | The guard trigger refuses `→ published` and any content or status change on a published row (W-7, W-8); `INSERT` cannot publish (RLS) |
| KB rows | Agent or compromised service | Hard delete, including backdating `archived_at` so a fresh archive deletes at once | No delete tool; no `UPDATE(archived_at)` grant; the guard trigger alone sets `archived_at`; RLS lets DELETE hit only rows archived more than 30 days ago |
| Writer credential | Service env | Use outside the service | Column grants, RLS by workspace, no BYPASSRLS, `/readyz` exact-set check, CONNECTION LIMIT |
| Execute endpoint | Internal network | Forged execute | Kit EFF-18: executor svc JWT, exec token, args hash, grant still valid, dispatch CAS + kill switch |
| Other agents | Reader principals | Call a write tool | Not in their virtual server, PDP has no rule, grant lacks `propose` → `not_found` |
| Early deletion before step 12 | Legacy `service_role` (Hermes, `kb-access`) | Backdate `archived_at` so module retention deletes early | Retention stays `KB_RETENTION_ENABLED=off` (dry run) until step 12 removes and rotates that key |
| Tenant isolation | Service bug | Write to other workspace | `SET LOCAL gxg.workspace_id` + RLS WITH CHECK |

### 8.11. Criteria (first build task unless marked)

| ID | Criterion | Test level |
| --- | --- | --- |
| W-1 | Manifest has the two propose tools with the classes, resource and `executes_via` of 8.2; the kit's `load_manifest` lint passes | Unit |
| W-2 | `propose_create` on a granted collection posts one intent with canonical args, defaults filled, hash per EFF-05, preview per 8.6 | Integration (in-process fake Approval via kit `Wiring`) |
| W-3 | Collection without `propose` grant (read only, or none) → `not_found`/`resource_forbidden` per GR-17, zero requests to Approval, zero KB queries | Integration |
| W-4 | Schema refuses `status: published`, `workspace_id`, `provenance`, floats, `data` >16 KiB | Unit |
| W-5 | Execute twice with the same `intent_id` → one row, second result `duplicate` with the same entity id; `reconcile` finds it | Integration (PG16) |
| W-6 | Update of a document of another collection or workspace, or a missing one → `reject`, nothing changed, same answer | Integration (PG16) |
| W-7 | On a published document, content patch → `reject`; `data_merge` succeeds and a version snapshot exists | Integration (PG16) |
| W-8 | `gxg_kb_writer.sql` is idempotent; the role can do exactly the 8.4 set. The database refuses all of these: INSERT of `published`; DELETE of a fresh or non-archived row; any write to taxonomy, profiles or feedback; cross-workspace writes; `SET archived_at` (`permission denied`); an UPDATE from draft to `published`; a title, summary, body or status change on a published row; archive followed by an immediate DELETE. Archiving sets `archived_at` to the transaction time; a later `data_merge` on the archived row keeps it; unarchiving clears it; a `service_role` update is not affected by the trigger | Integration (PG16, `test_role.py`) |
| W-9 | `/readyz` is not ready when the writer has any extra or missing privilege, or JWKS/Approval is unreachable, with `KB_WRITES=on`; with `off` it equals today's behaviour | Integration |
| W-10 | Retention: dry run deletes nothing and reports counts; enabled deletes only archived rows older than the days, at most `max`, one audit line; `KB_RETENTION_DAYS < 30` refused at start | Integration (PG16) |
| W-11 | `tools.py` does not import the writer; MCP port has no writer pool | Unit (static) |
| W-12 | Read-tool tests, `check-all.sh` and `check-connectors` stay green | CI |
| W-13 (later, GxG-hub) | `tools/list` for Hermes shows the two propose tools only after the grants PR; for the pilot agent never | Integration (Hub stand) |
| W-14 (later, GxG-hub) | A Hermes `propose_create` intent gets `approval.mode = not_required` and executes without a human; a non-granted agent's call is refused | E2E (Hub stand) |
| W-15 (later) | No secret value in any diff | CI (gitleaks) |

### 8.12. Open questions for the owner (none blocks build task 1)

- **Q1.** What does Hermes' "Supabase retention" cron delete today: KB
  entities, or other tables such as raw email or agent runtime? **Advice:**
  the module covers archived KB entities only. Other tables are not KB and stay
  with their owners. Confirm this from the inventory in task 1.
- **Q2.** Hermes' propose quota is shared with Telegram (30 per hour).
  **Advice:** raise `propose_per_requester_per_hour` for t-pilot to 120. The
  Telegram auto-approve limit stays at 30 per hour, and AP-07 still alerts on
  loops. The alternative is a batch create tool, which is more code.
- **Q3.** Is `KB_RETENTION_DAYS` 90 (default) or another value? The floor is
  30 days in the database.
- **Q4.** Which collections does Hermes write to? **Advice:** the same four it
  reads, plus the collection that email ingest uses, named in the inventory.

## 9. Ordered build tasks (replaces the earlier task list)

Owner = the role that does it; "owner yes" = the action needs the owner's
explicit yes before it runs.

| # | Task | Repo | Roles | Depends on | Owner yes |
| --- | --- | --- | --- | --- | --- |
| 1 | **Module write path through `propose`, with tests** (section 8.2–8.9, criteria W-1…W-12; writes off by default `KB_WRITES=off`; retention job dry-run by default) | gxg-kb-service | builder, code review, security review, QA | design (done) | merge |
| 2 | Read-only inventory: Hermes' direct Supabase and kb-access users (env names, skills, scripts, crons, KB Browser), collections read and written, what Hermes' retention deletes (Q1), the VDS node's tailnet tag | Hermes, VDS (read-only) | info / analyst | none (parallel with 1) | no |
| 3 | Hub grants PR, read side: explicit `kb-reader` collections for Hermes, fix the stale `hermes-mac` ACL entry, confirm the `-hermes` virtual server and token | GxG-hub | builder, code review, security review | 2 | merge |
| 4 | Tailnet tag `tag:agent` for the VDS Hermes node, ACL tests | tailnet | operator | 2, 3 | yes (identity change) |
| 5 | Hermes: `gxg-hub` MCP entry (bearer from env, value never in git) and read skills rewritten to Hub, no Supabase fallback (H-3, H-4) | Hermes | builder, code review, security review, QA | 3, 4 | merge, then restart |
| 6 | Owner check "top 3 for AI" through Hub with audit line (H-5), then 7-day observation that direct read paths stay unused | live | owner + QA | 5 | owner does it |
| 7 | Hub grants PR, write side: profile `kb-writer` for Hermes (`propose` grant on Q4 collections, PDP rule, allow-list, `kb` registry entry, quota Q2, ADR-0006 amendment) | GxG-hub | builder, code review, security review | 1 merged, 2 (Q4), owner answers Q2 and Q4 | merge |
| 8 | Operations: apply `gxg_kb_writer.sql`, place the writer and executor secrets (never by voice), deploy the module with `KB_WRITES=on`, retention cron in dry run; enabled (Q3) only in task 12's window, after the legacy key is gone (threat "Early deletion before step 12") | Railway, Supabase | release / owner | 1, 7 | yes per step |
| 9 | Hermes writes moved to `propose` with idempotency keys (`kb-add`, `kb-friend-email`, curator); Hermes' retention cron keeps running until task 12, which stops it and enables the module job in the same window; `gxg-kb` / `GXG_KB_MCP_URL` removed; evidence that Hermes reads and writes through Hub (audit lines for search and propose, intents executed) | Hermes | builder, code review, security review, QA | 6, 8 | merge, then restart |
| 10 | Close cutover Part A as superseded for Hermes (the bridge stays for Mastra M5 only) | home-coding records | lead | none | yes (cancels a plan the owner approved) |
| 11 | Holder inventory for the Supabase service-role key and management token (kb-access, Mastra, admin portal, Hermes) and a rotation plan with one window | all holders (read-only) | info / security | owner's date 2026-12-18 (rotation postponed on 2026-12-11; no inventory before then) | no |
| 12 | **LAST, separate:** switch off Hermes' direct Supabase access: remove the five env names, direct calls and backups holding them, rotate the service-role key and management token in one window for all holders (H-6) | Hermes, Supabase, all holders | release + owner | 9 verified, 11 | **explicit yes for this exact action** |

## 10. Other open questions

- Q-1-1 from the Mastra step-1 spec also applies: `gxg-kb-service` returns
  published documents only, while direct reads also see drafts.
- KB Browser (ports 8087/8088 watchdog): who owns it after the change. It is
  likely a growth-system admin page (decision 2026-12-10, row 15), not Hermes.
