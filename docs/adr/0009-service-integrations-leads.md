# ADR-0009: Service integrations for the landing and creative generators (Loops, CRM, Meta, GA/GTM, webhooks)

**Status:** Proposed. Draft for the owner. Nothing here is approved, and no code, configuration or server changes with it.
**Date:** 2026-12-24
**Related:** [security-v1](../specs/security-v1.md) (SEC-13, SEC-16, SEC-17), [resource-grants-v1](../specs/resource-grants-v1.md) (connections, `credential_ref`), [approval-service-v1](../specs/approval-service-v1.md) (outbox, webhooks), [service-integration-v1 «CRM»](../specs/service-integration-v1.md#crm), open proposal PR #38 `docs/specs/crm-contact-capture-v1.md` (`gxg-contacts`).

Code read for this ADR: GxG Hub `6f84027`, GxG-landings-engine `b8cf626`, GxG-creatives-engine `2722c89`, home-coding `data/deployments.json` as of 2026-12-24. Paths in other repositories are written as `<repo>:<path>`.

## Problem

Landing pages already collect leads and load ad tags. Each new provider (Loops, Meta Conversions API, a CRM, a client's own webhook) is wired into the page bundle on its own. There is no single place that holds the lead, knows its consent, retries a failed delivery or tells the owner what was sent where. More clients will multiply this.

## What exists today

| Concern | Where | What it does |
| --- | --- | --- |
| Lead capture | `GxG-landings-engine:src/subscribe.mjs` | Vercel function `/api/subscribe` in every published bundle. Checks origin, size, the page registry `api/_lib/pages.json`, demo mode. Hub artifacts accept only `leadDelivery.kind = "loops"` (line 47). |
| Lead shape | `GxG-landings-engine:src/leads.mjs` | `validateLead`: email, consent `true`, version, form, five UTM fields cut to 150 chars. `deliverLead` (generic webhook) already sends an `Idempotency-Key` of `sha256(email|version)`. |
| Loops | `GxG-landings-engine:src/loops.mjs` | One `PUT contacts/update` per lead, 8 s timeout, **no retry** (line 85). Key name must be `LOOPS_API_KEY_<CLIENT>`; two clients cannot share a key (`assertSeparateLoopsKeys`). UTM go to fixed contact properties, so a repeat sign-up **overwrites** them. |
| Bundle packaging | `GxG-landings-engine:src/waitlist.mjs`, `src/mcp/publication.mjs` (lines 113–120) | Each publication ships the function plus `runtime.json` with the client's `leadDelivery`. The Loops key itself is an env variable of the client's Vercel project. |
| Delivery config | `GxG-landings-engine:src/app/engine.mjs` (lines 78, 157–160) | `clients[].leadDelivery` in engine config, validated at start. Engine secrets are named values and secret files (`secretFile`, mode 0600). |
| Public ids | `GxG-landings-engine:src/client-analytics.mjs`, `clients/reverse/profile.json` | `metaPixelId`, `gaMeasurementId`, `gtmContainerId`, `consentBanner`, pattern-checked, "never code". They reach the page as body attributes from the pinned profile, never from the request (`publication.mjs` line 109). |
| Browser tracker | `GxG-landings-engine:public/landing.js` | CookieConsent categories. Pixel and GTM load only after marketing consent (lines 84–183). Analytics gets only trusted UTM values. Loops gets the full UTM. |
| Own storage | none | Only Loops holds the lead. If Loops is down or rejects, the visitor sees an error and the lead is lost. |
| Creatives | `GxG-creatives-engine:src/mcp/creative.mjs`, `README.md` | Renders PNGs through Hub. No lead or ad-platform integration. The link to leads is the bundle pair id in `utm_content`, which `loops.mjs` writes as `pairId` (line 80). |
| Hub connections | `policies/pilot/tenants/t-pilot.yaml` | Per-tenant `connections` with `credential_ref: secret://…`; secrets stay in the service that owns the domain (landing, creative, kb). |
| Hub outbox and webhooks | `approval/src/gxg_approval/migrations/versions/0001_core.py` (outbox), `0005_ops.py` (`webhook_deliveries`), `approval/notifier/src/gxg_approval_notifier/webhooks.py` | Transactional outbox, one delivery row per subscriber, head-of-line order, backoff 5 s·2ⁿ up to 1 h, `dead` after 24 h with an alert, signed body, `secret://` read from a mounted file, HTTPS-only and no private IPs. |
| Secret rotation | `approval/src/gxg_approval/config.py` (`JsonFile`) | Files re-read on change, rotation without restart. |
| Network rule | `docs/specs/security-v1.md` SEC-13 | Nothing in Hub is open to the internet. |
| Where it runs | `data/deployments.json` (home-coding) | Landing and creatives engines on `hermes-eu-01` in `/srv/hub`, secrets in `/srv/hub/secrets/<engine>/`. `lp.revrs.ai` is the Vercel project `reverse-landing-versions`, which rewrites `/h/*` to `reverse-landings-hub`. |

Facts established on 2026-12-24 that this ADR takes as given:

- The Loops connection the owner added as a Codex plugin (MCP, OAuth) is for interactive agent sessions only. It sees teams GxG and REVRS. It cannot serve a 24/7 runtime and its tokens must not be extracted. Runtime needs a separate team-scoped API key per Loops team.
- A short-term fix runs separately and is not redesigned here: Meta `Lead` event after a confirmed write, UTM kept in `sessionStorage`, `lp.revrs.ai` routing for Hub forms, the REVRS Loops key.

## Decision drivers

1. A lead is never lost because one provider is down.
2. One tenant's lead or key can never reach another tenant's provider.
3. Secrets live in one place per tenant, rotate without a redeploy, and never sit in a public repo, a page or a profile.
4. Adding a provider means one adapter, not a change to every page bundle.
5. Respect SEC-13: no public entry into Hub.
6. Reuse what Hub already runs (outbox, delivery rows, `secret://`, signed webhooks). Add as little as possible.

## Options

### A. Keep direct writes from the page function, harden in place

Each provider gets a call inside `/api/subscribe`, with its key in the client's Vercel env. Add an outbox-less retry in the function and a `first*` / `last*` UTM split in Loops.

- **Cost:** lowest now. No new service.
- **Risk:** every key is copied into every client's Vercel project; there is still no lead record and no retry beyond the request lifetime; the function grows with each provider; audit is spread across vendor dashboards.

### B. Thin capture at the edge, delivery inside Hub (recommended)

The page function only validates and writes one immutable submission into an insert-only buffer, then answers. A Hub-side intake service pulls the buffer, keeps its own lead store (lead, consent snapshot, UTM per submission), and delivers through per-provider adapters from an outbox, the same way the notifier delivers webhooks today.

- **Cost:** one new small service and its database on `hermes-eu-01`, one buffer table, one adapter per provider.
- **Risk:** delivery becomes asynchronous (a welcome email can be up to a minute later); a new component to run on a single server.

### C. A public Lead API in Hub

One public endpoint (e.g. `leads.<domain>`) that every page posts to. Synchronous; adapters behind it.

- **Cost:** similar to B, minus the buffer.
- **Risk:** needs an exception to SEC-13; the service holding every provider key faces the internet. PR #38 rejects the same variant for the same reason.

### D. A ready-made event pipeline (CDP)

Send events to a CDP (for example RudderStack self-hosted, or Segment) and let its destinations handle Loops, Meta CAPI, GA and webhooks.

- **Cost:** fewer own adapters; a heavy self-hosted stack or a paid cloud vendor.
- **Risk:** another processor of personal data; consent and tenant isolation move into a tool we do not control; overkill for two clients and four destinations. Worth revisiting past roughly five destinations or ten clients.

## Recommendation: option B

```mermaid
flowchart LR
  P[Landing page<br/>landing.js] -->|POST /api/subscribe<br/>submission_id, consent, UTM| F[Vercel function<br/>per client]
  F -->|insert only<br/>tenant token| B[(Lead buffer<br/>EU, sealed payload)]
  F -->|200 after insert| P
  P -->|Meta Lead, event_id = submission_id<br/>only with marketing consent| PX[Meta Pixel]
  I[Lead intake<br/>Hub, hermes-eu-01] -->|pull every N s, then delete| B
  I --> DB[(Lead store<br/>leads, consents, outbox, deliveries)]
  DB --> AL[Loops adapter] --> L[Loops team of the client]
  DB --> AM[Meta CAPI adapter] --> M[Meta]
  DB --> AC[CRM adapter] --> T[Twenty]
  DB --> AW[Webhook adapter<br/>signed] --> W[Client endpoint]
```

### 1. Capture (landing engine)

- `/api/subscribe` keeps today's checks (`subscribe.mjs` lines 15–44) and writes one row to the buffer. The visitor sees success only after that insert. No provider key is in the Vercel project anymore, only an insert-only buffer token for that tenant.
- The page sends a `submission_id` (`crypto.randomUUID()`, already required by the page) and a consent snapshot taken from CookieConsent (`analytics`, `marketing`, consent text version). It also sends Meta `fbp`/`fbc` only if marketing consent is given.
- As PR #38 proposes, the payload is sealed with the intake service's public key, so the buffer holds no readable personal data and its token can only add rows.
- The browser fires Meta `Lead` with `eventID = submission_id` after the confirmed write (this is the short-term fix, kept as is), so the server event later deduplicates against it.

### 2. Lead store (intake service)

Tables, no PII in logs:

| Table | Holds |
| --- | --- |
| `submissions` | One immutable row per `submission_id`: tenant, client, page (`build/version` as in `pages.json`), form, UTM, `pairId`, `ad_id`, consent snapshot, received time. Unique `(tenant, submission_id)`. |
| `leads` | One row per `(tenant, client, email)`: first-touch and last-touch UTM, first and last submission. |
| `outbox` | One row per submission per enabled destination, written in the same transaction as the submission. |
| `deliveries` | Attempts, last status code, `delivered_at`, `dead_at`. Same rules as `webhook_deliveries`: backoff 5 s·2ⁿ up to 1 h, `dead` after 24 h, alert. |

The tenant and client come from the token that wrote the buffer row, never from the payload (same rule as CRM-01 in PR #38).

### 3. Adapters (one file each, one concern)

| Adapter | Secret | Idempotency | Notes |
| --- | --- | --- | --- |
| Loops | Team-scoped API key of the client's Loops team | Upsert by email; delivery row per `(submission_id, loops)` | Moves `loopsContact` from `loops.mjs`. Writes last-touch UTM to today's properties and first-touch to `utmSourceFirst`… only when the lead is new. That fixes the overwrite. `subscribed` is still never sent. |
| Meta CAPI | Conversions API access token per pixel | `event_id = submission_id` | Sent only when the snapshot has marketing consent. Email SHA-256. Pixel id stays a public profile value. |
| CRM (Twenty) | Twenty API key | `contact_ref` per PR #38 | This is the `gxg-contacts` path of PR #38, fed from the same store. |
| Webhook | Signing secret per subscriber | `Idempotency-Key` header, as `leads.mjs` already sends | Reuses the kit `webhooks.sign` and `allowed_url` rules from the notifier. |
| GA4 / GTM | none today | n/a | Client-side only, public ids in the profile. A GA4 Measurement Protocol adapter would need an `api_secret` and is not proposed now. |

Inbound webhooks (for example Loops unsubscribe events) stay out of scope: SEC-13 forbids a public entry. If needed later, the intake polls the provider.

### 4. Connections: tenant scope, inheritance, limited overrides

Secrets go where Hub already puts them: a connection with `credential_ref: secret://<tenant>/<domain>/<name>`, the file mounted only into the service that uses it (AS-28 pattern).

```yaml
# policies/tenants/<tenant>.yaml (shape proposal)
connections:
  - id: loops-revrs
    domain: loops
    credential_ref: secret://t-pilot/loops/revrs
  - id: meta-capi-reverse
    domain: meta_capi
    credential_ref: secret://t-pilot/meta_capi/reverse
integrations:
  defaults:                 # inherited by every client of the tenant
    webhook: []             # none
  clients:
    reverse:
      loops: { connection: loops-revrs, list_id: "…", user_group: reverse-waitlist }
      meta_capi: { connection: meta-capi-reverse }
```

- **Inheritance:** a client uses tenant defaults unless it names its own binding.
- **Limited overrides:** a client may override only non-secret settings (list id, user group, event name, enabled flag). A different key always means a different connection.
- **No inheritance for audiences:** Loops and CRM bindings must be set per client. A client without its own Loops binding gets no Loops delivery, never the tenant's. This keeps today's rule from `loops.mjs` (no shared key, no fallback).
- **Check:** the policy lint fails if a client binds a connection of another tenant (GR-02) or if two clients share an audience connection.

### 5. Public ids and secrets, one rule

| Kind | Examples | Lives in | Who can see it |
| --- | --- | --- | --- |
| Public id | Pixel id, GA4 id, GTM id, consent banner, Loops list id | Client profile `analytics` (public repo, pinned bundle) | Anyone who opens the page |
| Secret | Loops API key, CAPI token, Twenty key, webhook signing secret, buffer token | `/srv/hub/secrets/<service>/<tenant>/…`, named by `secret://` | Only the service that uses it |

`leadDelivery.apiKeyEnv` leaves the profile and engine config once option B is live; the profile keeps public ids only.

### 6. Rotation and audit

- Secret files are re-read on change, as `JsonFile` in `config.py` does. A rotation is: add the new key in the provider, replace the file, watch one delivery succeed, revoke the old key. One runbook per provider.
- Every delivery attempt is a row: who (tenant, client, destination), what (submission id, never the email), result (status code), when. That is the audit trail the owner can read without opening a vendor dashboard.

### 7. Creatives engine

Nothing changes now. It keeps rendering through Hub. The pair id in `utm_content` already ties a creative to a lead, and the lead store keeps it. If ads are later pushed to Meta via the Marketing API, that is a new connection (`meta_ads`) for the creatives engine under the same rules, not part of the lead path.

## Migration plan

| Phase | What | Done when |
| --- | --- | --- |
| 0 | Short-term fix (in progress separately): Meta `Lead` after a confirmed write, UTM in `sessionStorage`, `lp.revrs.ai` routing, REVRS Loops key | Its own checks pass; this ADR does not change it |
| 1 | Buffer table and the capture write. `/api/subscribe` inserts first, then still calls Loops as today (dual write) | For 20 test submits on `gxg-test`, buffer rows equal Loops contacts; a submit with the buffer down returns an error and writes nothing to Loops |
| 2 | Intake service, lead store, outbox, Loops adapter. Remove the Loops call and key from the Vercel function | With Loops egress blocked for 10 minutes, every test lead is delivered after unblocking; a double submit gives one delivery; `vercel env ls` on the client project shows no `LOOPS_*`; first-touch UTM survives a repeat sign-up |
| 3 | Meta CAPI adapter | Meta test events show browser and server `Lead` deduplicated by `event_id`; no server event for a submission without marketing consent |
| 4 | CRM (Twenty, per PR #38) and signed webhook adapters | A webhook receiver verifies the signature; a failing receiver is retried and turns `dead` with an alert after 24 h |
| 5 | Connections and `integrations` in tenant policy, lint, rotation runbooks | Lint rejects a cross-tenant binding and a shared audience; a key file swap is picked up without restart and the next delivery succeeds |

Each phase is one pull request per repository and can stop without breaking the previous one.

## Risks

- **Async delivery.** Loops sees the lead up to one poll interval later. Welcome emails are delayed by that much.
- **One more service on one server.** `hermes-eu-01` already runs the whole Hub. If the intake is down, leads wait in the buffer (nothing lost), but nothing is delivered.
- **Buffer region and processor.** If the buffer is the platform Supabase, its region is not verified here. It must be in the EU before real leads go in.
- **Dual write in phase 1.** Buffer and Loops can disagree for a short time; phase 1 must be short.
- **Meta CAPI and consent.** Sending hashed email to Meta needs a legal basis; the proposal sends only with marketing consent. A lawyer should confirm.
- **Scope creep.** Lead store plus CRM registry can grow into a CRM. Keep it to submissions, consents, deliveries.

## What the owner must decide

1. **Option B as the direction?** Recommended: yes.
2. **One service with PR #38's `gxg-contacts`, or a separate lead intake?** Recommended: one service; leads are its first slice and the CRM adapter its second.
3. **Where is the buffer?** Recommended: a table in the existing platform Supabase, after its EU region is confirmed; otherwise a small EU Postgres.
4. **UTM in Loops:** last-touch in today's properties plus first-touch in new `*First` properties? Recommended: yes.
5. **Meta CAPI only with marketing consent?** Recommended: yes.
6. **How long to keep submissions?** Recommended: 24 months, then delete; consent records as long as the contact exists.
7. **Per-client Loops binding with no fallback to the tenant (as today)?** Recommended: yes.
8. **Meta Marketing API for creatives now?** Recommended: no, later and separately.

## Out of scope

Implementation, migrations, deployments, provider account setup, secret values (only names appear here), inbound webhooks, GA4 Measurement Protocol, a CDP.
