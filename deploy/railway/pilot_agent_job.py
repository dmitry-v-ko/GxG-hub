# ruff: noqa: E501, PLC0415
"""One-off jobs of the pilot agent (M13). Runs inside the Approval image as a transient Railway service; the script
arrives in the variable GXG_JOB_PY and `scripts/deploy/pilot_agent.py` reads the log. Never prints a secret value:
the agent token leaves sealed (RSA-OAEP wrapped Fernet key, the public key is GXG_JOB_SEAL_PUBKEY), ids and tool
names are not secrets.

GXG_JOB=setup  platform admin (PLATFORM_ADMIN_EMAIL / PLATFORM_ADMIN_PASSWORD, references to ContextForge's variables):
               team, agent user (created once) and a new API token (SEC-02: random password nobody keeps), gateways for the Telegram
               connector, the Approval MCP, the KB service and (pilot exception) the Apify MCP, one virtual server
               each with only the allowed tools. Prints
               `IDS <json>` and `SEALED <token>`.
GXG_JOB=probe  as the agent (PILOT_AGENT_TOKEN, reference): `tools/list` and one `message.propose` through ContextForge;
               prints tool names and the error code of the propose, nothing else.
"""

import base64
import json
import os
import secrets
import socket
import sys
import time
from urllib.parse import urlsplit

import httpx
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

CF = os.environ.get("GXG_CF_URL", "http://contextforge.railway.internal:4444")
TENANT = os.environ.get("GXG_TENANT", "t-pilot")
AGENT = os.environ.get("GXG_AGENT", "pilot")
EMAIL = f"{AGENT}@{TENANT}.agents.gxg.example.com"
APIFY_TOOLS = (  # read-only discovery and docs; never call-actor, add-actor, apify-api-write, ...
    "search-actors",
    "fetch-actor-details",
    "search-apify-docs",
    "fetch-apify-docs",
    "apify-api-search",
    "apify-api-details",
)
GATEWAYS = {  # name -> upstream MCP url (Streamable HTTP)
    f"telegram-{TENANT}": os.environ.get("GXG_TELEGRAM_MCP", "http://telegram.railway.internal:8080/mcp"),
    f"approval-{TENANT}": os.environ.get("GXG_APPROVAL_MCP", "http://mcp.railway.internal:8091/mcp"),
    f"kb-{TENANT}": os.environ.get("GXG_KB_MCP", "http://kb.railway.internal:8080/mcp"),  # M6 KB service, read tools
    # PILOT EXCEPTION to MCC-01/SEC-15 (owner decision 2026-11-25): the official Apify MCP server registered directly,
    # not through a connector of ours. Only the six tools Apify serves WITHOUT a token; no actor runs, no token here
    # (docs.apify.com/platform/integrations/mcp: no token only when `tools` has only these six tools).
    f"apify-{TENANT}": os.environ.get("GXG_APIFY_MCP", "https://mcp.apify.com?tools=" + ",".join(APIFY_TOOLS)),
}
# Landing engine (owner decision 2026-12-19): it runs on hermes-eu-01, not in this Railway project, so it has no default
# address; the gateway is registered only once the deploy sets GXG_LANDING_MCP to its MCP URL. The engine refuses every
# request without its gateway bearer, tools/list included, so ContextForge registers it with GXG_LANDING_GATEWAY_TOKEN
# (a reference to pilot-agent.LANDING_GATEWAY_TOKEN; never printed) and setup fails closed without it.
GATEWAY_AUTH: dict[str, str] = {}  # gateway name -> bearer ContextForge sends upstream
if os.environ.get("GXG_LANDING_MCP"):
    if not os.environ.get("GXG_LANDING_GATEWAY_TOKEN"):
        raise SystemExit(
            "GXG_LANDING_MCP is set without GXG_LANDING_GATEWAY_TOKEN: the engine needs its gateway bearer"
        )
    GATEWAYS[f"landing-{TENANT}"] = os.environ["GXG_LANDING_MCP"]
    GATEWAY_AUTH[f"landing-{TENANT}"] = os.environ["GXG_LANDING_GATEWAY_TOKEN"]
# Creatives engine (owner decision 2026-12-19): the creative generator is a service of its own with its own gateway, off
# Railway like the landing engine, with its own bearer GXG_CREATIVE_GATEWAY_TOKEN (a reference to
# pilot-agent.CREATIVE_GATEWAY_TOKEN; never printed). Registered only once the deploy sets GXG_CREATIVE_MCP.
if os.environ.get("GXG_CREATIVE_MCP"):
    if not os.environ.get("GXG_CREATIVE_GATEWAY_TOKEN"):
        raise SystemExit(
            "GXG_CREATIVE_MCP is set without GXG_CREATIVE_GATEWAY_TOKEN: the creatives engine needs its gateway bearer"
        )
    GATEWAYS[f"creative-{TENANT}"] = os.environ["GXG_CREATIVE_MCP"]
    GATEWAY_AUTH[f"creative-{TENANT}"] = os.environ["GXG_CREATIVE_GATEWAY_TOKEN"]
# Signals module (owner decision 2026-12-19, docs/specs/signals-module/agent-pipeline-v1.md sections 5, 12.4, 15.1): it runs
# on the VDS, off Railway, so it has no default address; its gateway signals-<tenant> is registered only once the deploy
# sets GXG_SIGNALS_MCP. The module checks X-GxG-Identity (aud signals) on every call and needs no gateway bearer.
if os.environ.get("GXG_SIGNALS_MCP"):
    GATEWAYS[f"signals-{TENANT}"] = os.environ["GXG_SIGNALS_MCP"]
# Apify run tools for the signals module only (gateway apify-signals-<tenant>, the module principal's virtual server).
# They start paid actor runs, so they need the Apify token: GXG_APIFY_SIGNALS_TOKEN is a reference to
# pilot-agent.APIFY_SIGNALS_TOKEN, which the owner sets only after the yes to the paid probe. No token, no gateway.
APIFY_RUN_TOOLS = ("call-actor", "get-actor-run", "get-actor-run-list", "get-dataset-items", "abort-actor-run")
if os.environ.get("GXG_APIFY_SIGNALS_TOKEN"):
    GATEWAYS[f"apify-signals-{TENANT}"] = "https://mcp.apify.com?tools=" + ",".join(APIFY_RUN_TOOLS)
    GATEWAY_AUTH[f"apify-signals-{TENANT}"] = os.environ["GXG_APIFY_SIGNALS_TOKEN"]
# Gmail: Google's Gmail MCP as gateway gmail-<tenant>, registered by the owner in the operator UI with an OAuth client of the owner
# and scope gmail.readonly (2026-12-03). Not in GATEWAYS: setup neither creates nor refreshes it (a refresh needs the
# user's Google token); it builds Hermes's server from the tools the gateway already has. See docs/runbooks/gmail-hermes.md.
GMAIL_READ = ("search_threads", "get_thread", "get_message", "list_labels")  # never drafts, labels, trash, filters
SKIP = {g for g in os.environ.get("GXG_SKIP_GATEWAYS", "").split(",") if g}  # not deployed yet (e.g. kb-t-pilot)
PILOT_ALLOWED = {  # the tools the pilot agent may see and call (originalName); everything else stays unlisted and denied
    "telegram.messages.search",
    "telegram.thread.read",
    "telegram.participants.collect",  # M11.4 live check: authors/reactors/commenters of large chats (collect grant)
    "telegram.message.propose",
    "effects.status",
    "effects.cancel",
    "kb.documents.search",
    "kb.documents.get",
    "kb.context.get",
    *APIFY_TOOLS,
}
SIGNALS_READ_TOOLS = (  # read and collect tools of the signals manifest: no lease, no change
    "signals.pipeline.status",
    "signals.sources.list",
    "signals.profile.get",
    "signals.cards.query",
    "signals.stats.get",
)
SIGNALS_OPERATOR_TOOLS = (
    *SIGNALS_READ_TOOLS,
    "signals.lease.acquire",
    "signals.lease.release",
    "signals.pipeline.set",
    "signals.profile.propose",
    "signals.search_plan.get",  # owner decision 2026-12-20: search plan variants (section 14), the code promotes
    "signals.search_plan.propose_variant",
    "signals.entities.get",  # enrichment (section 18): read entity cards and order one inside the enrichment budget
    "signals.enrichment.request",
)
APIFY_DISCOVERY_TOOLS = ("search-actors", "fetch-actor-details")
AGENT_ALLOWED = {  # other agents of the tenant: their own tool sets (owner decision 2026-11-29: Signals agent)
    "signals": {"telegram.chats.list", "telegram.participants.collect"},
    "hermes": {  # owner decisions 2026-12-01/02: Telegram read + propose (approved by the owner), effects, KB read; card 50: KB propose
        "telegram.chats.list",
        "telegram.messages.search",
        "telegram.thread.read",
        "telegram.message.propose",
        "effects.status",
        "effects.cancel",
        "kb.documents.search",
        "kb.documents.get",
        "kb.context.get",
        "kb.document.propose_create",
        "kb.document.propose_update",
        *GMAIL_READ,  # owner goal 2026-12-19: read and search mail, never send, change or delete
    },
    # Hermes' working profile `marketer` with its own principal (owner decision 2026-12-19): reVerse bundles only.
    # Proposals only: a person approves publication; pairs, hypotheses, metrics and renders run at once; effects.status
    # reads its own proposals; never bundle.run.add (agent-supplied run results). bundle.metrics.record carries no
    # numbers: the landing engine reads them from PostHog itself (owner 2026-12-19). No Telegram, KB or Gmail.
    # creative.image.render comes from the creatives engine's gateway creative-<tenant>, the rest from landing-<tenant>.
    "marketer": {
        "landing.catalog.list",
        "landing.published.search",
        "landing.page.propose_publish",
        "bundle.pairs.list",
        "bundle.pair.create",
        "bundle.hypotheses.list",
        "bundle.hypothesis.create",
        "bundle.hypothesis.update_status",
        "bundle.metrics.record",
        "creative.image.render",
        "effects.status",
        *SIGNALS_READ_TOOLS,  # signals read and scored cards, never a changing signals tool (2026-12-19)
    },
    # The creatives engine itself (agent:t-pilot:creative-engine): reads its client profile from gxg-files, read tools
    # only; the grant files-creative-engine-read limits it to the space profile-reverse. No upload, share or propose.
    # Oscar, the owner's voice bot (owner 2026-12-22): KB search and read through its own virtual server, nothing else.
    "oscar": {"kb.documents.search", "kb.documents.get", "kb.context.get"},
    "creative-engine": {"files.objects.list", "files.objects.search", "files.objects.get"},
    # Signals pipeline agents (section 15.1): Claude and Codex, the same tools; Apify discovery is read-only and comes from
    # the token-less gateway apify-<tenant>; never an Apify run tool (those belong to the module itself).
    "signals-agent-claude": {*SIGNALS_OPERATOR_TOOLS, *APIFY_DISCOVERY_TOOLS},
    "signals-agent-codex": {*SIGNALS_OPERATOR_TOOLS, *APIFY_DISCOVERY_TOOLS},
    # The signals module itself: only the Apify run tools of gateway apify-signals-<tenant>.
    "signals-service": set(APIFY_RUN_TOOLS),
}
if AGENT != "pilot" and AGENT not in AGENT_ALLOWED:  # fail closed: a typo must not get the pilot's tool set
    raise SystemExit(f"unknown agent {AGENT!r}: add its tool set to AGENT_ALLOWED")
ALLOWED = AGENT_ALLOWED.get(AGENT, PILOT_ALLOWED)
SUFFIX = "" if AGENT == "pilot" else f"-{AGENT}"  # each agent its own virtual servers; the pilot keeps its names


def items(resp, key):
    return resp if isinstance(resp, list) else resp.get(key, resp.get("items", []))


def seal(plain: str) -> str:
    public = serialization.load_pem_public_key(os.environ["GXG_JOB_SEAL_PUBKEY"].encode())
    data_key = Fernet.generate_key()
    wrapped = public.encrypt(
        data_key, padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA256()), algorithm=hashes.SHA256(), label=None)
    )
    return base64.b64encode(wrapped).decode() + "." + Fernet(data_key).encrypt(plain.encode()).decode()


def wait_healthy(deadline_s=300):
    end = time.monotonic() + deadline_s
    while time.monotonic() < end:
        try:
            if httpx.get(CF + "/health", timeout=5).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(3)
    raise SystemExit("ContextForge is not healthy")


class Api:
    def __init__(self, token):
        self.http = httpx.Client(base_url=CF, headers={"Authorization": f"Bearer {token}"}, timeout=60)

    def __call__(self, method, path, body=None, ok=(200, 201)):
        r = self.http.request(method, path, json=body)
        if r.status_code not in ok:
            text = r.text
            for secret in GATEWAY_AUTH.values():  # a validation error may echo the request body
                text = text.replace(secret, "***")
            raise SystemExit(f"{method} {path} -> {r.status_code}: {text[:300]}")
        return r.json() if r.content else None


def gateway_body(name, url, team_id):
    """POST /v1/gateways body; a gateway with a bearer (GATEWAY_AUTH) gets it as ContextForge's upstream auth."""
    body = {"name": name, "url": url, "transport": "STREAMABLEHTTP", "teamId": team_id, "visibility": "team"}
    if name in GATEWAY_AUTH:
        body |= {"auth_type": "bearer", "auth_token": GATEWAY_AUTH[name]}
    return body


def ensure_agent_user(api, users):
    """Create the agent user once. ContextForge refuses some random passwords ("too many sequential characters"): draw
    another one. An existing user keeps its password: since v1.1.2 a password change revokes all of the user's API
    tokens at once (PASSWORD_RESET_INVALIDATE_SESSIONS), so a re-run would cut the agent off before its new token is
    delivered (GL-6)."""
    if EMAIL in users:
        return
    for attempt in range(1, 9):
        password = secrets.token_urlsafe(32)  # used once, not kept: nobody can log in as the agent (SEC-02)
        try:
            api(
                "POST",
                "/v1/auth/email/admin/users",
                {
                    "email": EMAIL,
                    "password": password,
                    "full_name": f"agent:{TENANT}:{AGENT}",
                    "password_change_required": False,
                },
            )
            return
        except SystemExit as exc:
            if "Password" not in str(exc) or attempt == 8:
                raise
            print(f"password refused (attempt {attempt}), drawing another", flush=True)


def setup():
    wait_healthy()
    login = httpx.post(
        CF + "/v1/auth/login",
        json={"email": os.environ["PLATFORM_ADMIN_EMAIL"], "password": os.environ["PLATFORM_ADMIN_PASSWORD"]},
        timeout=30,
    )
    login.raise_for_status()
    api = Api(login.json()["access_token"])
    teams = {t["slug"]: t for t in items(api("GET", "/v1/teams/?limit=100"), "teams")}
    team = teams.get(TENANT) or api("POST", "/v1/teams/", {"name": TENANT, "slug": TENANT, "visibility": "private"})
    users = {u["email"] for u in items(api("GET", "/v1/auth/email/admin/users?limit=100"), "users")}
    ensure_agent_user(api, users)
    members = {
        m.get("user_email") or m.get("email") for m in items(api("GET", f"/v1/teams/{team['id']}/members"), "members")
    }
    if EMAIL not in members:
        api("POST", f"/v1/teams/{team['id']}/members", {"email": EMAIL, "role": "member"})
    token = api(
        "POST",
        "/v1/tokens",
        {
            "name": f"agent-{TENANT}-{AGENT}-{int(time.time())}",
            "team_id": team["id"],
            "user_email": EMAIL,
            "expires_in_days": 30,
        },
    )
    for url in [
        u for n, u in GATEWAYS.items() if n not in SKIP
    ]:  # which addresses the private names resolve to (SSRF allow-list of ContextForge)
        host = urlsplit(url).hostname or url
        try:
            found = sorted({a[4][0] for a in socket.getaddrinfo(host, None)})
        except OSError as exc:
            found = [type(exc).__name__]
        print(f"resolve {host} -> {found}", flush=True)
    gateways = {g["name"]: g for g in items(api("GET", "/v1/gateways?include_inactive=true&limit=0"), "gateways")}
    for name, url in GATEWAYS.items():
        if name not in gateways and name not in SKIP:
            gateways[name] = api("POST", "/v1/gateways", gateway_body(name, url, team["id"]))
    for name in [n for n in GATEWAYS if n not in SKIP]:  # re-discover: a gateway keeps the tools it was registered with
        api("POST", f"/v1/gateways/{gateways[name]['id']}/tools/refresh")
    tools = items(api("GET", "/v1/tools?include_inactive=true&limit=0"), "tools")
    ids = {name: g["id"] for name, g in gateways.items()}
    listed = [
        {"original": t.get("originalName"), "name": t["name"], "gateway": t.get("gatewayId"), "id": t["id"]}
        for t in tools
        if t.get("gatewayId") in ids.values()
    ]
    servers = {s["name"]: s for s in items(api("GET", "/v1/servers?include_inactive=true&limit=0"), "servers")}
    out_servers = {}
    for gw_name, gw_id in ids.items():
        own = [t["id"] for t in listed if t["gateway"] == gw_id and t["original"] in ALLOWED]
        name = f"vs-{gw_name}{SUFFIX}"
        if not own and name not in servers:  # an agent gets no empty server for a gateway it has no tool on
            continue
        srv = servers.get(name) or api(
            "POST",
            "/v1/servers",
            {"server": {"name": name, "associated_tools": own}, "team_id": team["id"], "visibility": "team"},
        )
        api("PUT", f"/v1/servers/{srv['id']}", {"associated_tools": own})  # an existing server follows ALLOWED too
        out_servers[name] = srv["id"]
    for t in tools:  # EFF-02: execute is never registered
        if "execute" in str(t.get("originalName")) and t.get("gatewayId") in ids.values():
            api("DELETE", f"/v1/tools/{t['id']}", ok=(200, 204))
    print(
        "IDS " + json.dumps({"team": team["id"], "gateways": ids, "servers": out_servers, "tools": listed}), flush=True
    )
    print("SEALED " + seal(token.get("access_token") or token.get("token")), flush=True)


def revoke():
    """Keep the newest agent token (the one in the vault), revoke the older ones. Prints names and counts only."""
    wait_healthy()
    login = httpx.post(
        CF + "/v1/auth/login",
        json={"email": os.environ["PLATFORM_ADMIN_EMAIL"], "password": os.environ["PLATFORM_ADMIN_PASSWORD"]},
        timeout=30,
    )
    login.raise_for_status()
    api = Api(login.json()["access_token"])
    prefix = f"agent-{TENANT}-{AGENT}-"
    found = []
    for path in ("/v1/tokens/admin/all?limit=500", "/v1/tokens?limit=500&include_inactive=false"):
        r = api.http.get(path)
        print(f"GET {path.split('?')[0]} -> {r.status_code}", flush=True)
        if r.status_code == 200:
            found = [t for t in items(r.json(), "tokens") if str(t.get("name", "")).startswith(prefix)]
            if found:
                break
    found.sort(key=lambda t: t["name"])  # the suffix is the creation time
    print(f"agent tokens: {[t['name'] for t in found]}", flush=True)
    for t in found[:-1]:
        for path in (f"/v1/tokens/admin/{t['id']}", f"/v1/tokens/{t['id']}"):
            r = api.http.delete(path)
            print(f"revoke {t['name']} via {path.rsplit('/', 1)[0]} -> {r.status_code}", flush=True)
            if r.status_code in (200, 204):
                break
    print(f"kept {found[-1]['name'] if found else 'none'}", flush=True)


def agent_status(url, token):
    """HTTP status of a tools/call `propose` with no arguments as the agent: 200 = the token is accepted (the call
    itself fails on validation and creates nothing), 401/403 = refused."""
    body = {
        "jsonrpc": "2.0",
        "id": 9,
        "method": "tools/call",
        "params": {"name": "telegram-t-pilot-telegram-message-propose", "arguments": {}},
    }
    r = httpx.post(
        url,
        json=body,
        headers={"Authorization": "Bearer " + token, "Accept": "application/json, text/event-stream"},
        timeout=20,
    )
    return r.status_code


def ac03():
    """AC-M13-03 / OPS-02: the agent's tokens are revoked in ContextForge and the next propose is refused within a minute.
    Prints the status before, then polls every 3 s and prints how many seconds the old token still worked."""
    wait_healthy()
    token = os.environ["PILOT_AGENT_TOKEN"]
    url = f"{CF}/servers/{os.environ['GXG_PROBE_SERVER']}/mcp"
    print(f"ac03 before revocation: http={agent_status(url, token)}", flush=True)
    login = httpx.post(
        CF + "/v1/auth/login",
        json={"email": os.environ["PLATFORM_ADMIN_EMAIL"], "password": os.environ["PLATFORM_ADMIN_PASSWORD"]},
        timeout=30,
    )
    login.raise_for_status()
    api = Api(login.json()["access_token"])
    prefix = f"agent-{TENANT}-{AGENT}-"
    tokens = [
        t
        for t in items(api.http.get("/v1/tokens/admin/all?limit=500").json(), "tokens")
        if str(t.get("name", "")).startswith(prefix)
    ]
    for t in tokens:
        r = api.http.delete(f"/v1/tokens/admin/{t['id']}")
        print(f"ac03 revoke {t['name']} -> {r.status_code}", flush=True)
    t0 = time.monotonic()
    while time.monotonic() - t0 < 180:
        code = agent_status(url, token)
        elapsed = time.monotonic() - t0
        if code in (401, 403):
            print(f"ac03 refused http={code} after {elapsed:.0f}s", flush=True)
            return
        time.sleep(3)
    print("ac03 STILL ACCEPTED after 180s", flush=True)


def ex03():
    """EX-03 on the live connector (the cases that need no executor key): execute without a token, with garbage, and with a
    JWS of an unknown key and kid → refused before the provider. Prints HTTP statuses only."""
    import ssl

    import jwt
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    ctx = ssl.create_default_context(cadata=os.environ["GXG_CA"])
    base = (
        os.environ.get("GXG_EXEC_URL", "https://telegram.railway.internal:8081")
        + "/internal/v1/execute/"
        + os.environ["GXG_EXEC_TOOL"]
    )
    now = int(time.time())
    forged = jwt.encode(
        {
            "iss": "gxg-executor",
            "aud": "telegram",
            "sub": "00000000-0000-4000-8000-000000000000",
            "jti": "00000000-0000-4000-8000-000000000001",
            "iat": now,
            "exp": now + 60,
        },
        Ed25519PrivateKey.generate(),
        algorithm="EdDSA",
        headers={"kid": "unknown-kid", "typ": "gxg-exec+jwt"},
    )
    cases = {
        "no token": {},
        "garbage token": {"Authorization": "Bearer not-a-jws"},
        "unknown kid": {"Authorization": "Bearer " + forged},
        "wrong scheme": {"Authorization": "Basic Zm9vOmJhcg=="},
    }
    with httpx.Client(verify=ctx, timeout=20) as client:
        for name, headers in cases.items():
            r = client.post(base, json={}, headers=headers)
            print(f"ex03 {name}: http={r.status_code}", flush=True)
        r = client.post(base.replace("/execute/", "/execute-nonexistent/"), json={}, headers={})
        print(f"ex03 unknown route: http={r.status_code}", flush=True)


def rpc(client, url, method, params=None, rid=1):
    body = {
        "jsonrpc": "2.0",
        "method": method,
        **({"params": params} if params is not None else {}),
        **({"id": rid} if rid else {}),
    }
    r = client.post(url, json=body, headers={"Accept": "application/json, text/event-stream"})
    text = r.text
    if "data:" in text:  # SSE: the last data line is the answer
        text = [ln[5:].strip() for ln in text.splitlines() if ln.startswith("data:")][-1]
    return r.status_code, (json.loads(text) if text.strip().startswith("{") else {})


def probe():
    wait_healthy()
    server = os.environ["GXG_PROBE_SERVER"]  # id of the virtual server
    url = f"{CF}/servers/{server}/mcp"
    client = httpx.Client(headers={"Authorization": "Bearer " + os.environ["PILOT_AGENT_TOKEN"]}, timeout=60)
    status, _init = rpc(
        client,
        url,
        "initialize",
        {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "pilot-agent-probe", "version": "1"},
        },
    )
    print(f"initialize http={status}", flush=True)
    rpc(client, url, "notifications/initialized", rid=0)
    status, listed = rpc(client, url, "tools/list", {}, 2)
    names = sorted(t["name"] for t in listed.get("result", {}).get("tools", []))
    print(f"tools/list http={status} count={len(names)}", flush=True)
    for n in names:
        print(f"tool {n}", flush=True)
    call = os.environ.get("GXG_CALL_TOOL")
    for n in names:  # one named read-only tool with given arguments (effects.status of a proposal)
        if call and n.endswith(call):
            status, res = rpc(
                client, url, "tools/call", {"name": n, "arguments": json.loads(os.environ["GXG_CALL_ARGS"])}, 4
            )
            print(f"call {call} http={status} " + json.dumps(res.get("result", res))[:900], flush=True)
    for tool in listed.get("result", {}).get("tools", []):
        if tool["name"].endswith("message-propose"):  # the argument schema: names and types only, no values
            print("schema " + json.dumps(tool.get("inputSchema", {}), separators=(",", ":"))[:1500], flush=True)
    for n in names:
        if n.endswith("message-propose"):
            status, res = rpc(
                client,
                url,
                "tools/call",
                {"name": n, "arguments": json.loads(os.environ.get("GXG_PROBE_ARGS", "{}"))},
                3,
            )
            text = json.dumps(res)
            code = next(
                (
                    c
                    for c in ("effect_disabled", "not_found", "forbidden", "invalid_request", "rate_limited")
                    if c in text
                ),
                "other",
            )
            print(f"propose http={status} error_code={code}", flush=True)
            if code == "other" or os.environ.get("GXG_PROBE_ARGS"):  # the tool's own answer (no credentials in it)
                print("propose answer " + text.replace("\\n", " ")[:900], flush=True)


if __name__ == "__main__":
    {"setup": setup, "probe": probe, "revoke": revoke, "ac03": ac03, "ex03": ex03}[os.environ.get("GXG_JOB", "")]()
    sys.exit(0)
