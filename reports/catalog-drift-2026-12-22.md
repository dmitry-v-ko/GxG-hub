# Catalog drift report, 2026-12-22

First run of `scripts/deploy/catalog_drift.py` ([catalog-v1](../docs/specs/catalog-v1.md), CAT-02 and the
read-only part of CAT-04) against the live Hub on `hermes-eu-01`, tenant `t-pilot`. One read-only SELECT in
`hub-contextforge-db-1`; nothing was written.

```text
uv run python scripts/deploy/catalog_drift.py --print-sql | ssh root@217.217.235.160 '<psql in hub-contextforge-db-1>' > live.json
uv run python scripts/deploy/catalog_drift.py --live live.json
live: 9 gateways, 18 virtual servers
without description or tags (until the sync, CAT-03): 27 of 27
0 finding(s)
```

## Result

- **Names (CAT-02):** every gateway is `<prefix>-t-pilot` with a prefix that has a card; every virtual server is
  `vs-<prefix>-t-pilot[-<agent>]` with an agent of the tenant file. Git and ContextForge hold the same 9 gateways.
- **Team and visibility:** all 9 gateways and 18 virtual servers are in team `t-pilot`, visibility `team`, enabled.
- **Catalog data:** none of the 27 has a description or tags. Expected: the sync (CAT-03, step 3) fills them and
  needs the owner's yes.

## Why the UI showed only 12 virtual servers

The new ContextForge UI (`/app/gateways`, "Virtual servers") requests `/api/v1/virtual-servers?limit=12` and offers
no next page, so the 6 oldest servers are not listed: `vs-apify-t-pilot`, `vs-approval-t-pilot`, `vs-kb-t-pilot`,
`vs-kb-t-pilot-hermes`, `vs-telegram-t-pilot`, `vs-telegram-t-pilot-signals`. They are not hidden by rights or
visibility. The `/catalog` page (CAT-06) must list every server; until then use this report.
