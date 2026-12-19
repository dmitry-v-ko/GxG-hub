# Signals module in the Hub

Design: [agent-pipeline-v1.md](../specs/signals-module/agent-pipeline-v1.md), sections 5, 12.4 (item 6) and 15.1.
The module is [gxg-signals-service](https://github.com/dmitry-v-ko/gxg-signals-service); it runs on the VDS, off Railway.

Nothing here is registered by default. Each step needs the owner's yes; the Apify run step needs the yes to the paid probe.

## What is in the repository

| Piece | Where |
| --- | --- |
| Manifest and input schemas (copy of the module's `gxg-manifest.yaml` at main `6c3b332`, nine tools) | `deploy/railway/manifests/signals/` |
| Connection `signals-pilot`, principals, group `signals-pipeline-operator`, grants | `policies/pilot/tenants/t-pilot.yaml` |
| PDP rules `t-pilot.signals-agent-claude`, `t-pilot.signals-agent-codex`, `t-pilot.signals-service`, marketer reads (five read tools) | `deploy/railway/contextforge/unified_pdp.rules.json` |
| Gateways `signals-<tenant>` and `apify-signals-<tenant>`, agent tool sets | `deploy/railway/pilot_agent_job.py` |
| Vault names of the three agent tokens | `deploy/railway/services.yaml` (`pilot-agent`) |

| Design name | In ContextForge |
| --- | --- |
| `apify-signals` (run tools, module only) | gateway `apify-signals-t-pilot` (`call-actor`, `get-actor-run`, `get-actor-run-list`, `get-dataset-items`, `abort-actor-run`, Apify token as bearer); virtual server `vs-apify-signals-t-pilot-signals-service` |
| `apify-discovery` (read-only, the two agents) | the existing token-less gateway `apify-t-pilot`; virtual servers `vs-apify-t-pilot-signals-agent-claude` / `-codex` with `search-actors` and `fetch-actor-details` only |

## Steps at deploy (owner's yes)

1. Deploy the module on the VDS (tenant `t-pilot` is its default since module PR #13) with the identity adapter's
   public JWKs.
2. For each agent: `GXG_SIGNALS_MCP=<module MCP URL> GXG_AGENT=signals-agent-claude scripts/deploy/pilot_agent.py setup`,
   then the same for `signals-agent-codex` and `marketer` (its server gains the five read tools).
3. Add the new gateway id of `signals-t-pilot` to `connectors` in `deploy/railway/contextforge/plugins.yaml` as
   `signals` (aud of X-GxG-Identity), then redeploy ContextForge.
4. Paid probe, only after the owner's yes: the owner sets `pilot-agent.APIFY_SIGNALS_TOKEN`, then
   `GXG_APIFY_SIGNALS=1 GXG_AGENT=signals-service scripts/deploy/pilot_agent.py setup`. Add the gateway id of
   `apify-signals-t-pilot` to `external` in `plugins.yaml` (third-party server, no identity header), redeploy.
   Give the module the `signals-service` agent token, its virtual server URL and the gateway's tool prefix
   (`SIGNALS_HUB_TOKEN`, `SIGNALS_HUB_APIFY_URL`, `SIGNALS_HUB_APIFY_TOOL_PREFIX=apify-signals-t-pilot-`).

## Open points

- The module does not read the grants bundle: it checks the caller against `SIGNALS_OPERATORS`. The grants here are
  enforced by the PDP rules and virtual servers, not by the module.
- No platform registry entry: a `connector` entry needs an execute URL and a service key, and the module has no
  propose/execute path. The bundle therefore does not list the signals tools (AS-26).
- Apify runs follow the pilot exception for Apify (owner decision 2026-11-25: upstream server registered directly, no
  MCC-12 markup, no grants domain). A paid `call-actor` is not an Approval effect here; the budget is held by the module.
