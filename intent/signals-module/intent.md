# Intent: signals module

Status: `draft` (written on the owner's request of 2026-12-11; wording not yet
confirmed by the owner)
Owner of the decision: the owner
Author: fleet worker, from the owner's decisions of 2026-12-11 (concept A1–A3)
and the earlier draft decisions D1–D11
Design: [`docs/specs/signals-module/concept.md`](../../docs/specs/signals-module/concept.md)
Old code: [`docs/specs/signals-module/old-code-review.md`](../../docs/specs/signals-module/old-code-review.md)
Code changes: none. This file records the goal; requirements go to the module
spec in the module repository.

If this file and the concept disagree, the concept wins and this file is fixed.
This file replaces the draft `intent/signal-search/intent.md` of
[gxg_agents_v2 PR #397](https://github.com/dmitry-v-ko/gxg_agents_v2/pull/397)
and moves to the module repository when that repository exists.

## Why

Signal search lives today inside the old Mastra v2 monolith. On 2026-12-01 that
monolith ran out of memory and took every function down at once, signals
included. Row 8 of the
[Mastra v2 decomposition](../../docs/decisions/2026-12-10-mastra-v2-decomposition.md)
moves signals into its own module behind GxG Hub.

The owner decided on 2026-12-11 how the system is centered:

- GxG Hub is the center of the whole system, only as a dispatcher: access and
  routing, no business logic.
- Mastra is the center only inside the signals module: the collection
  schedules, the scoring workflow and the module's agents run on it.

The old Signal Intelligence v1.2 is too heavy to carry as it is (versioned
profile objects, projections, per-tenant workflow objects, evaluation replay,
its own admin UI). The module is rebuilt simpler, reusing old code only where
the review says it saves effort.

## For whom

- **The owner:** one place to collect and score signals for several of their
  companies, controlled from Claude Desktop through Hub tools, within a fixed
  monthly budget.
- **Pilot tenants:** GXG, Reverse and Epstein. Each has its own profiles,
  keywords, scores and budget; collected cards are shared.
- **Workers** of those tenants (in the pilot only our own, for example an
  analyst, content or sales worker): they take scored cards through Hub, keep
  their own copy and report reactions.
- **Other modules and their authors:** a module failure or rewrite on either
  side does not touch them, because the only contract is the Hub tool.

## Checkable result

The signals module runs from its own repository on the VDS, in its own process
with its own memory cap and its own database schema, is registered in GxG Hub
as an MCP connector, and for the three pilot tenants:

- collects broadly through Apify across all sources (LinkedIn, Reddit,
  YouTube, Google, Threads, Facebook and others), not only Reddit and Google,
  plus Telegram (the Telegram service through Hub), on the default schedule: Telegram once per hour, other sources once every
  6 hours;
- turns every collected item into one unified card (hard core, flexible JSON,
  raw original), stored once and deleted with its raw original after 14 days;
- scores cards 1 to 10 with a reason against each tenant's plain-text
  profiles, in a Mastra workflow inside the module, after a cheap pre-filter;
- lets workers take scored cards through `signals.cards.query` and report
  reactions;
- offers enrichment as a side station: one on-demand trip per entity, called
  by a worker or the scoring workflow, written into a shared entity card with
  its fetch date;
- refuses in code any paid call that does not fit a budget;
- shows per tenant, through `signals.stats.get`, spend against budget and the
  pilot metric: the share of high-scored cards that workers took into work,
  with the "high score" threshold fixed in the module spec before the pilot.

## Done criterion

Done when all of the following hold, each with evidence linked from the module
repository:

1. **Own home.** The module's repository exists; the module is built and
   deployed from it to the VDS as its own stack; it is registered in Hub; the
   deployment is recorded in the home-coding registry `data/deployments.json`.
   The module has no code dependency on `gxg_agents_v2`.
2. **Isolation from failure.** A forced out-of-memory stop of the signals
   container leaves Hub and every other module answering, and the container
   restarts on its own.
3. **Only through Hub.** Every call between the module and another module or a
   worker goes through Hub and appears in the Hub audit; the module's database
   role cannot read any other module's schema.
4. **Pilot run.** Over one continuous pilot window collection ran on the
   default schedule for all three tenants across every source enabled for the
   pilot (Apify sources beyond Reddit and Google, plus Telegram), cards were
   scored, and at least one
   worker per tenant took cards through `signals.cards.query` and reported
   reactions.
5. **Budgets held in code.** The ledger for the window shows collection at most
   50 USD per month in total (GXG 37.50, Reverse 6.25, Epstein 6.25), scoring at
   most 30 USD per month as one global cap (its tenant split is not set),
   enrichment at most 10 USD per month with a per-call
   cap; a test proves a call over a budget or cap is refused.
6. **Retention.** No card or raw original is older than 14 days; statistics
   rows older than 4 months are gone; a retention test passes.
7. **Tenant isolation.** Tests prove a tenant cannot read another tenant's
   profiles, scores, reactions, keywords, budgets, statistics or raw originals,
   and that tenant identity comes from the Hub caller.
8. **Metric reported** per tenant for the window, using the "high score"
   threshold fixed in the module spec before the window started.
9. **Old path off.** The old monolith's signal collection, scoring and action
   workers process no runs; row 8 of the decomposition inventory points to the
   module with this evidence. Removal of the old code is a separate owner yes.

## Non-goals

- Hub gets no signals logic, no card store and no scoring.
- Mastra does not become the system center. Our pilot workers are built on
  Mastra (draft D5), but a module in another stack, such as the Python
  Telegram service, is not required to use it.
- No action candidates, hypotheses, approvals of effects or outcomes in the
  module: they belong to workers and to Hub's approval path.
- No admin UI of the module's own; control is the set of Hub tools. Pages in
  the growth-system admin come later (extraction step 6).
- No own access control or action log: Hub provides them.
- No SaaS: no external customers, no sign-up, no versioned profile objects, no
  per-tenant workflow objects.
- No privacy handling in the pilot beyond the 14-day deletion and Hub's PII
  grants.
- No entity merging across sources.
- No deletion of old code or data in this work: the old schema is frozen and
  dumped; removal is its own owner-approved step.
- This intent changes no code, deployment, Hub grant or service by itself.

## Constraints

- Starts only after the gates of extraction step 3 (Railway-to-VDS migration
  finished and stable; capacity measured; backups green).
- Scale target 10,000 cards per day without redesign.
- Scoring model "Jev" through OpenRouter; refused by the ledger until its
  prices are recorded.

## Open questions

See concept section 6 (Q-S1 to Q-S8). The two that shape the first build:
Q-S2 (start empty or migrate old collection data; default: start empty) and
Q-S7 (pilot window and target; default: 4 weeks, target set after two weeks).

REVIEW: independent review required before any merge question. Merge only on
the owner's explicit yes.
