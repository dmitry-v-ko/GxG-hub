# Step 1 — Mastra KB access through Hub `kb.*`

**Status:** proposed implementation spec, 2026-12-10. Not implemented. Step 1 of
the [decision record](../../decisions/2026-12-10-mastra-v2-decomposition.md#4-extraction-order),
row 12 of its inventory. Reversible: a flag returns callers to the old client.
**No KB data moves in this step** (decision 3: KB data moves last, step 9).

## 1. Gates

- **G-0** from the [README](README.md#start-gate-applies-to-every-step): starts
  only after the Railway-to-VDS migration is finished and stable for 7 days.
- **G-1a.** `gxg-kb-service` is merged to its default branch, deployed on the
  VDS behind the production ContextForge, and its own M6 checks are green
  (AC-M6-02, AC-M6-04, `/readyz`). Today the service exists only on branch
  `claude/m6-kb-service` and is not deployed.
- **G-1b.** The owner has created the Supabase role `gxg_kb_reader` from
  `schema/roles/gxg_kb_reader.sql` of that service (owner action, its M6 pending
  item 5). The service's `/readyz` proves the role has no write path.

## 2. Scope

In: the two in-process KB readers of Mastra v2 and the tools they expose to
agents:

| Caller (old Capability Hub id) | Code (origin/main) | Uses |
| --- | --- | --- |
| `agt-voice-operator` | `mastra/src/mastra/domains/voice/knowledge-toolsets.ts`; agent `agents/company-knowledge.ts` receives this toolset | `kb_search`, `kb_get`, `kb_get_context` |
| `agt-meeting-voice` | `mastra/src/mastra/agents/meeting-voice.ts` (`createHubKnowledgeTools`) | same three tools |

Both go today through `platform/capability-hub/knowledge-tools.ts` →
in-process Capability Hub `knowledge.read@1.0.0` → adapter
`knowledge.kb_access` (`providers/knowledge-base/kb-access-adapter.ts`) → KB
Access Layer MCP at `CAPABILITY_HUB_KNOWLEDGE_ACCESS_URL` with a shared KB key.

Out: `knowledge.write@1.0.0` (curator writes) and the KB operations that
`gxg-kb-service` does not publish (taxonomy, profiles, quality audit,
`kb_list`, relations): they stay on the old path until KB writes get their own
step. The KB frontend's direct Supabase reads. Any KB schema or data change.
Revoking the KB Access Layer key (step 8/9, it may have other users).

## 3. Design

**Options.**

| Option | Cost | Risk |
| --- | --- | --- |
| A. Replace the body of the three Mastra tools with calls to GxG Hub `kb.*` through the existing `GxgHubToolClient`; same tool ids for the agents | Small: one adapter file and composition wiring, reusing a client Signals already runs in production | Answers change where `gxg-kb-service` is stricter (published-only documents, no `domain`/`pillar` filter) |
| B. Point the old `knowledge.kb_access` adapter at the GxG Hub URL instead of the KB Access Layer | Smallest diff | The old Capability Hub stays in the path, so the caller is not a GxG Hub principal and there is no per-agent grant; contradicts ADR-0006 |

**Chosen: A.** It makes each Mastra caller a real Hub principal (ADR-0006, last
access row) and moves the dependency off the old Capability Hub, which is
retired at step 9. B keeps the bypass ADR-0006 forbids.

**Shape.**

- New module `mastra/src/mastra/platform/gxg-hub/knowledge-tools.ts` in the
  Mastra v2 repository exports `createGxgHubKnowledgeTools({ client, correlationId })`
  returning tools with the **same ids and input schemas** as today
  (`kb_search`, `kb_get`, `kb_get_context`), so agent instructions and
  `company-knowledge-tool.ts` source parsing do not change. `client` is a
  `GxgHubToolClient` (`domains/signal-intelligence/adapters/gxg-hub/client.ts`),
  moved or re-exported to a shared `platform/gxg-hub/` path without changing
  behaviour.
- Mapping:

  | Mastra tool | Hub tool | Input mapping | Not supported → behaviour |
  | --- | --- | --- | --- |
  | `kb_search` | `kb.documents.search` | `query`; `limit` (1–50); `entity_types[]` → `collections[]` (entity type key = collection key) | `domain`, `pillar`, `include_body`: tool input rejects them with a clear `invalid_input` message naming the field, so the model retries without them; never silently ignored |
  | `kb_get` | `kb.documents.get` | `id` → document id | Draft, archived, other tenant or no grant → `not_found`, shown to the model as "not available" |
  | `kb_get_context` | `kb.context.get` | `topic` or `query` → `query`; `max_tokens` → `max_chars = max_tokens × 4`, capped by the service | — |

- Errors: Hub codes map to the existing `HubKnowledgeReadError` codes:
  `permission_denied`/`not_found`/`resource_forbidden` → `knowledge_denied`;
  `invalid_input`/`internal_error`/`invalid_hub_response` → `knowledge_failed`;
  `temporarily_unavailable`/`rate_limited`/`timeout_before_start`/transport
  failure → `knowledge_unavailable`. No provider text reaches the model or logs.
- Timeout: 15 s per call (as today), below the 20 s tool budget (MCC-08).
- **Switch flag** `MASTRA_KB_ROUTE=legacy|gxg-hub`, read per caller at toolset
  creation: `MASTRA_KB_ROUTE_VOICE_OPERATOR`, `MASTRA_KB_ROUTE_MEETING_VOICE`.
  Default `legacy`. Unknown value → fail closed at startup. There is **no
  runtime fallback** from `gxg-hub` to `legacy` on error: a silent fallback
  would hide a broken Hub path and bypass its audit.
- Credentials: one Hub machine principal and token per caller:
  `GXG_HUB_KB_TOKEN_VOICE_OPERATOR`, `GXG_HUB_KB_TOKEN_MEETING_VOICE`, same
  `GXG_HUB_MCP_URL` and `GXG_HUB_PROXY_URL` as Signals. Values only in the VDS
  env files of the old Mastra stack, names added to its env inventory (step 0).

## 4. Hub registration and grants (new callers)

| Principal | Visible tools (RBAC / `unified_pdp`) | Grants | Not granted |
| --- | --- | --- | --- |
| `agent:<tenant>:mastra-voice-operator` | `kb.documents.search`, `kb.documents.get`, `kb.context.get` | `read` on `kb:<connection>/collection/<key>` for each collection listed in the grants PR | `kb.collections.list`, any `*.propose`, any `*.execute`, any other domain |
| `agent:<tenant>:mastra-meeting-voice` | same three | same rule, own list | same |

`<tenant>` is the GxG tenant id in `policies/tenants/`; `<connection>` its
single KB connection (`KB_CONNECTIONS_FILE`). The grants PR names the
collections explicitly (no `*` mask). Default list: the active entity types the
old read key sees today, so answers do not narrow silently; narrowing is a later
owner choice. Tokens are issued per principal and rotated like other agent
tokens (`docs/runbooks/drill-agent-token.md`).

## 5. Cutover and rollback

1. Deploy the Mastra build with the new module and both flags `legacy`. Verify
   no behaviour change (AC-1-08).
2. Merge the grants PR; issue the two tokens; put them in the VDS env.
3. **Switch `meeting-voice` first** (lower traffic), then after 2 days
   `voice-operator`: set the flag to `gxg-hub`, restart the Mastra service.
   Reversible step; owner yes is not required by the decision record but the
   owner is told the switch time.
4. Observe 7 days: Hub audit lines for both principals, zero calls through
   `knowledge.kb_access` read for those callers, no rise in
   `knowledge_unavailable`.
5. Remove the legacy read path for these two callers in a later keep-alive
   change (delete the flag branch, keep `knowledge.write`). Unset nothing that
   other users need.

**Rollback** (any time before step 5): set the flag back to `legacy`, restart.
No data was written, so nothing else is needed. Target: answers via the old path
within 10 minutes. Tokens of the new principals are revoked only if the step is
abandoned.

## 6. Failure modes

| Failure | Handling |
| --- | --- |
| ContextForge or `gxg-kb-service` down | Tool returns `knowledge_unavailable`; the agent says the information is unavailable. Operator rolls back by flag if it lasts more than 30 min |
| Grant missing for a collection | `not_found`; recorded in Hub audit; fixed by a grants PR, never by widening to `*` |
| Bundle expired (GR-13) | `gxg-kb-service` `/readyz` 503 → calls fail as unavailable; existing bundle reissue runbook |
| Draft-only documents the agent used to see | No longer returned (published-only rule). Owner question Q-1-1 |
| Token leaked | Revoke the principal's token in Hub; reads were bounded by grants; audit shows calls |

## 7. Threats (critical part: Hub grants for new callers)

| Asset | Entry point | Abuse case | Control |
| --- | --- | --- | --- |
| KB content of other collections or tenants | Prompt injection in a meeting asks the agent to read anything | Agent requests an ungranted collection or a document id | Grants checked in `gxg-kb-service` before the database; foreign id → byte-identical `not_found` (SC-05); RLS by workspace |
| Mastra Hub token | VDS env file, logs | Token copied and used elsewhere | Per-caller principal, least-privilege tools; client never logs tokens or remote text (`GxgHubError`); revocation drill |
| Audit completeness | Fallback path | Errors silently routed to the old client, outside Hub audit | No runtime fallback; flag only; AC-1-04 |
| KB data integrity | Service DB role | Read path used to write | `gxg_kb_reader` SELECT only, `/readyz` write-path check (AC-M6-04) |

## 8. Acceptance criteria

| ID | Criterion | Test level |
| --- | --- | --- |
| AC-1-01 | With route `gxg-hub`, each of `kb_search`, `kb_get`, `kb_get_context` makes exactly one Hub call to `kb.documents.search`, `kb.documents.get`, `kb.context.get` respectively, with the mapped input of §3, and zero calls to the KB Access Layer endpoint | Unit (fake `GxgHubToolClient` + fake `fetch` asserting no KB request) |
| AC-1-02 | `kb_search` with `domain`, `pillar` or `include_body` returns `invalid_input` naming the field and makes no Hub call | Unit |
| AC-1-03 | Every Hub error code in §3 maps to the listed `HubKnowledgeReadError` code; the thrown message and logs contain no remote text and no token | Unit (table test with a planted secret string) |
| AC-1-04 | With route `gxg-hub` and Hub unreachable, the tool fails with `knowledge_unavailable` and the legacy adapter receives zero calls | Unit |
| AC-1-05 | Unknown route value or a `gxg-hub` route without its token stops startup with a named configuration error | Unit |
| AC-1-06 | On the Hub stand, `tools/list` for each new principal shows exactly the three `kb.*` tools; `kb.collections.list` and any `*.execute` are absent | Integration (ContextForge stand) |
| AC-1-07 | On the stand, a new principal searching a collection outside its grants, or getting a document id from such a collection, gets `not_found` identical to a missing id | Integration (stand, reuses AC-M6-02 fixtures) |
| AC-1-08 | With both routes `legacy`, the Mastra test suite and the existing voice KB tests pass unchanged | Unit/CI |
| AC-1-09 | In production, after the switch, Hub audit contains `kb.*` calls attributed to each of the two principals, and the old `knowledge.kb_access` read adapter logs zero calls from these callers for 7 consecutive days | Production evidence (audit export + log query, names only) |
| AC-1-10 | A real meeting-voice KB question, asked by the owner after the switch, returns an answer with a `Sources:` line naming a KB title | Manual (owner) |
| AC-1-11 | Rollback drill: route set to `legacy` and service restarted; the same question is answered through the old path within 10 minutes; route set back | Manual on VDS, recorded |
| AC-1-12 | G-0, G-1a and G-1b evidence (dates, links) is recorded in the step evidence file before the first switch | Review |
| AC-1-13 | No secret value appears in either repository diff (gitleaks clean); new env names appear in the step 0 env inventory | CI + review |

## 9. Owner questions

Pending owner decision: until answered, the spec proceeds on the advised
default below.

- **Q-1-1 (pending owner decision). Published-only answers.** `gxg-kb-service` returns only published,
  non-archived, `public`-flagged documents; the old path also returned drafts.
  Advised: accept published-only (drafts were never meant as company truth);
  if a needed document is missing, publish it in the KB.
