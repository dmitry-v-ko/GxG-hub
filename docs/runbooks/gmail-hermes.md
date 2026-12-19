# Runbook: Gmail read-only for Hermes

Owner goal 2026-12-19: Hermes reads and searches the owner's Gmail through the Hub and can never send, change or
delete mail. Plan: "Решения владельца 2026-12-02 (вечер): Gmail" in `docs/implementation-plan-v1.md`.

## What is where

| Part | Where | How it got there |
| --- | --- | --- |
| Google OAuth client, project `personal-mode-app` (user type Personal: only the creator's mailbox, no verification, no weekly expiry) | Google Cloud console of the owner | the owner, 2026-12-03 |
| Gateway `gmail-t-pilot` → `https://gmailmcp.googleapis.com/mcp/v1self`, OAuth `authorization_code`, scope `gmail.readonly` only, client secret encrypted in ContextForge | ContextForge DB | the owner in the operator UI, 2026-12-03 |
| Hermes's Google token with a refresh token, stored per user (`hermes@t-pilot…`) | ContextForge DB, `oauth_tokens` | `scripts/deploy/gmail_signin.py start`, 2026-12-19 |
| Virtual server `vs-gmail-t-pilot-hermes`: `search_threads`, `get_thread`, `get_message`, `list_labels` | ContextForge | admin API, 2026-12-19; `pilot_agent.py setup` for hermes keeps it (`GMAIL_READ`) |
| PDP: only Hermes, only those four tools | `deploy/railway/contextforge/unified_pdp.rules.json` | this repository |
| No identity header to Google | `external` in `deploy/railway/contextforge/plugins.yaml` | this repository |
| Hermes MCP entry `gxg-gmail` | `/data/.hermes/config.yaml` on the Hermes VPS, token `${GXG_HUB_TOKEN}` as for the other Hub servers | Hermes operations |

Why no send, change or delete is possible, from the outside in: Google's Gmail MCP has no send tool at all; the token
carries only `gmail.readonly`, so Google refuses any write; Hermes's server lists only four read tools; the PDP denies
every other Gmail tool to every agent.

## Sign in again (token lost or access revoked in Google)

The sign-in must run as Hermes: ContextForge keeps one Google token per Hub user, and a sign-in in the operator UI
stores it for the operator, not for Hermes. The browser must be on a tailnet device signed in to the owner's Google
account. Within 5 minutes:

1. `python scripts/deploy/gmail_signin.py start` (Railway CLI signed in). It prints a console snippet and a Google link.
2. Open `https://gxg-gateway.tail9fb746.ts.net/health`, paste the snippet into the browser console, click the page
   once: it shows `binding set` (a one-time binding cookie the callback requires; it never appears in the terminal).
3. Open the Google link in the same browser, choose the owner's account, Continue. The page says
   "OAuth Authorization Successful".
   The callback also leaves a short-lived (5 minutes) Hub session cookie of Hermes in that browser (ContextForge
   behaviour); close the tab.
4. `python scripts/deploy/gmail_signin.py status`: a line for `hermes@t-pilot.agents.gxg.example.com` with `refresh`.

## Check

As Hermes, `tools/list` on `vs-gmail-t-pilot-hermes` gives exactly the four tools, `search_threads` returns threads
with `isError=false`, and `hermes -p default mcp test gxg-gmail` passes.

## Remove access

Delete Hermes's row in Google Account → Security → Third-party access (or the whole app), remove `gxg-gmail` from the
Hermes config, delete the server `vs-gmail-t-pilot-hermes`, revert the PDP lines.
