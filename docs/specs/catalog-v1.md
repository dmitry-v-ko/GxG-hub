# Hub catalog: finding your way among hundreds of servers

**Status:** proposed, 2026-12-22. Docs only: no code, config, grant or
ContextForge change. Every step below that changes a running system needs the
owner's explicit yes for that exact action.

## 1. Problem

At 9 MCP servers the Hub is readable by name. At 100–200 it is not. A person
must answer three questions quickly, and today the Hub cannot answer them in
one place:

1. **What is this server?** Which domain, which client, what it gives.
2. **Who can do what with it?** Which agent, which actions, since when, why,
   until when.
3. **Where is this written down?** One source, not five copies that drift.

### Found on 2026-12-22 (live ContextForge DB and UI, VDS `hermes-eu-01`)

- 9 gateways, 79 tools: **0 tags and 0 descriptions** on any of them. Only
  names carry meaning.
- 18 virtual servers in the DB, 12 shown in the new UI to the operator account,
  `vs-kb-t-pilot` and `vs-kb-t-pilot-hermes` among the hidden ones. Cause
  (checked 2026-12-22): the UI asks `/api/v1/virtual-servers?limit=12` and does
  not page further; all 18 are in team `t-pilot` with visibility `team`
  ([drift report](../../reports/catalog-drift-2026-12-22.md)).
- Rights already live in Git and are good: tenant file
  (`policies/pilot/tenants/t-pilot.yaml`: connections with `domain`, agents,
  grants with `reason` and `expires_at`) and connector manifests
  (`gxg-manifest.yaml`: every tool has `title`, `effect_class`, `action`).
  What is missing is a **connector-level card** and a **view** that joins
  these files for a person.
- Agent access outside the Hub exists: the KB server `kb-access`
  (`https://kb-access.agents.gxg-labs.com/mcp/read`, voice assistant read key)
  and Hermes calling `kb-access` directly on the VDS.

## 2. Owner decisions (2026-12-22)

| # | Question | Decision |
| --- | --- | --- |
| D1 | Who needs to find their way | The owner, clients (their own tenant only), agents. **No staff role for now.** |
| D2 | Grouping | **Domain first, then client** (KB → t-pilot, client X …). |
| D3 | Where a person looks | **One page in the Hub UI**, generated from Git files. |
| D4 | Who approves a new server or a new right | **As the current Hub documents say**: a widening is confirmed by an approver of the tenant ([HA-06/HA-07](hub-admin-v1.md)); the operator is not an approver by default ([TEN-05](target-platform-v1.md)). Today the owner is the only approver of `t-pilot`. |
| D5 | Client view | Sees own servers and what own agents can do; can press **"Request access"**; an approver of the tenant decides (D4). |
| D6 | Paths outside the Hub | **Everything goes through the Hub.** Bypass paths are listed and closed one by one. |

D4 changes nothing in the approval rules: the catalog only shows requests and
sends them down the existing path.

## 3. Where each fact lives

One fact, one place. Everything else is generated.

| Fact | Source (Git, this repo) | Copies, generated |
| --- | --- | --- |
| What a domain is and gives | connector card in `gxg-manifest.yaml` (CAT-01) | ContextForge description and tags, catalog page |
| What each tool does and its risk | tool entries in `gxg-manifest.yaml` (exist) | ContextForge tools, catalog page |
| Which client has which connection | `policies/tenants/<tenant>.yaml` `connections` (exists) | gateway `<domain>-<tenant>` in ContextForge |
| Who may do what, why, until when | `policies/tenants/<tenant>.yaml` `grants` (exists) | signed bundle (exists), rights table (CAT-05) |
| Paths outside the Hub | `catalog/bypass.yaml` (CAT-08) | catalog page, red marks |
| Where a service is deployed | Home registry `data/deployments.json` | — (the catalog links to it, does not copy it) |

Catalog files live in `catalog/`, not under `policies/`: the policy tools treat
every file under `policies/` as a policy and reject anything else.

ContextForge is a **copy for routing**, never a source. A change made by hand
in its panel is drift (CAT-04).

## 4. Requirements

- **CAT-01. Connector card.** `gxg-manifest.yaml` gets a required `card`:
  - `title` — short human name, Russian (`"База знаний"`);
  - `summary` — one sentence: what it gives an agent;
  - `data` — what data it touches (`"статьи и черновики базы знаний"`);
  - `status` — `active`, `pilot` or `retired`.
  The domain is the existing `connector` field. The highest risk is computed
  from the tools' `effect_class`, not written by hand. Servers that have no
  manifest in this repository yet (the Approval MCP, the Apify and Gmail
  upstreams) keep their card in `catalog/upstream-cards.yaml`, keyed
  by the gateway prefix, until they get a manifest. Manifests copied here from
  a service repository keep their card when they are copied again. CI rejects
  a deployed manifest without a card and a gateway prefix without a card.
- **CAT-02. Names.** Gateway `<domain>-<tenant>`; virtual server
  `vs-<domain>-<tenant>[-<agent>]`. These are today's names; CI checks them
  against the tenant files and rejects anything else.
- **CAT-03. Tags and descriptions are generated.** On every deploy a sync step
  writes to ContextForge, for each gateway, virtual server and tool:
  description from the card or tool `title`, and tags `domain:<d>`,
  `tenant:<t>`, `agent:<a>` (virtual servers), `risk:<effect_class>`,
  `status:<status>`. VERIFY on the pinned ContextForge version: tag filter in
  `/v1/servers`, `/v1/tools` and the admin UI.
- **CAT-04. Drift.** Read-only part: `scripts/deploy/catalog_drift.py`
  (`--names` in CI, `--print-sql` and `--live` for the live report). The sync step compares ContextForge with Git and reports
  every difference (extra server, missing server, hand-edited tag or
  description, visibility other than `team`). It overwrites tags and
  descriptions, and only reports servers and visibility; it never creates or
  removes a gateway or virtual server by itself.
- **CAT-05. Rights table.** The bundle build also writes a table, one row per
  grant: tenant, agent, domain, actions, resources, `expires_at`, `reason`,
  and the tools that the actions open (from the manifests). No secret values,
  no `pii`.
- **CAT-06. Catalog page.** One page `/catalog` in the `admin` UI, read only,
  built from the card set, rights table, bypass list and drift report.
  - Grouped by domain, then tenant (D2); filters by agent, risk, status;
    search by any text.
  - A row says, in plain words: what it is, which agents can do what, since
    when and why, until when.
  - Red marks: grant expiring within 14 days, server without card, drift,
    bypass path for this domain.
  - Each row links to its Git file and, for "why", to `access.explain`
    ([HA-03](hub-admin-v1.md)).
- **CAT-07. Client view.** A client signed in to the UI sees the same page
  limited to its tenant (TEN-01 team scope), without other tenants' names,
  counts or drift. A **"Request access"** button creates an access request:
  agent, domain, actions, free-text reason. The request is not a grant; it
  goes to the tenant's approvers (CAT-09). The client never changes anything.
- **CAT-08. Bypass list.** `catalog/bypass.yaml` lists every known
  path where an agent reaches data without the Hub: who, what, where, since
  when, plan to close, and the spec that closes it. Initial entries:
  `kb-access` public read entry (voice assistant) and Hermes → `kb-access`
  (closed by [hermes-kb-via-hub](hermes-kb-via-hub.md)). A new bypass needs
  the owner's yes and an entry here first.
- **CAT-09. Widening follows the existing rules (D4).** A new grant, group
  member or enabled extension, and every client access request, are confirmed
  as [HA-06/HA-07](hub-admin-v1.md) say: by an approver of the tenant, through
  the existing bot button, never by the requesting client's own token. Rights
  outside `hub-admin` (HA-08: `pii`, write and `propose`, roles, new agents,
  new servers) keep the manual PR path. Narrowing stays immediate (HA-05).
- **CAT-10. Agents find the right server.** An agent still sees only its own
  virtual servers (TEN-01). Their descriptions carry the card `summary`, so
  the model can choose by task. When an agent passes ~30–50 tools,
  `hub.search_tools` ([roadmap](roadmap-v1.md)) searches cards and tool
  titles, never other tenants.

## 5. Build order

Small tasks, each with its own PR and check; the owner's yes before any step
that touches a running system.

1. **Cards.** CAT-01 schema change and the 9 cards. Docs and CI only.
2. **Names and drift report.** CAT-02 check and the read-only part of CAT-04.
   First run also explains the 6 hidden virtual servers.
3. **Sync.** CAT-03 tags and descriptions into ContextForge (needs the owner's
   yes: writes to the live gateway).
4. **Rights table.** CAT-05 in the bundle build.
5. **Catalog page for the owner.** CAT-06.
6. **Bypass list.** CAT-08, then the voice assistant moves to a Hub virtual
   server `vs-kb-<tenant>-voice` with a read grant; after it works, the public
   `kb-access` entry is closed (owner's yes for each).
7. **Client view and access requests.** CAT-07 and CAT-09, before the first
   client signs in.

## 6. Acceptance criteria

| ID | Criterion |
| --- | --- |
| AC-CAT-01 | A manifest without `card` fails CI |
| AC-CAT-02 | A gateway or virtual server name that does not match a tenant connection fails CI |
| AC-CAT-03 | After sync every gateway, virtual server and tool in ContextForge has a description and `domain:`/`tenant:` tags |
| AC-CAT-04 | A tag edited by hand in the panel is reported and restored by the next sync |
| AC-CAT-05 | For any agent the catalog lists exactly the grants of its tenant file, with reason and expiry |
| AC-CAT-06 | A client sees only its tenant on `/catalog`; another tenant's domain returns nothing |
| AC-CAT-07 | "Request access" creates no grant until an approver of the tenant confirms in the bot |
| AC-CAT-08 | Every bypass in `bypass.yaml` shows as a red mark on its domain |

## 7. Not in scope

- Staff roles (D1). Added later as a separate decision.
- Client self-service beyond viewing and requesting.
- Replacing ContextForge's own admin panel; it stays read only (HA-15).
