"""`<domain>.<tool>.propose` facade of an upstream MCP server → api T1 → PostgreSQL (EFF-34…EFF-38, AS-31, GR-26)."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import psycopg
import pytest
from fastmcp import Client
from psycopg_pool import ConnectionPool

from gxg_approval.api import create_app
from gxg_approval.mcp import create_server
from gxg_connector_kit.identity import StubIssuer, StubVerifier

BOT, OTHER, BETA_BOT = "agent:t-alpha:bot", "agent:t-alpha:other", "agent:t-beta:bot"
SEND = "gmail.send_email.propose"
SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["to", "subject"],
    "properties": {
        "to": {"anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]},
        "subject": {"type": "string"},
        "body": {"type": "string"},
        "cc": {"type": "array", "items": {"type": "string"}},
    },
}
GMAIL = {
    "id": "gmail",
    "kind": "upstream_mcp",
    "tenants": ["t-alpha"],
    "gateway": "gmail-t-alpha",
    "tools": [
        {
            "name": SEND,
            "version": "1.0.0",
            "effect_class": "external_effect",
            "action": "propose",
            "upstream_tool": "send_email",
            "executes_via": "send_email",
            "resource": {"type": "recipient", "path": "$.to", "normalize": "lower"},
            "forbidden_args": ["cc"],
            "input_schema": SCHEMA,
            "input_schema_sha256": "0" * 64,
            "preview": {"title": "Письмо", "fields": {"to": "Кому", "subject": "Тема"}},
        },
        {
            "name": "gmail.messages.search",
            "version": "1.0.0",
            "effect_class": "read",
            "action": "read",
            "upstream_tool": "search",
            "resource": {"type": "mailbox"},
            "input_schema": {"type": "object"},
            "input_schema_sha256": "0" * 64,
        },
    ],
}
GRANT = {"id": "mail", "subjects": [BOT], "actions": ["propose"], "resources": ["gmail:gm-main/recipient/ann@x.org"]}


class Agent:
    def __init__(self, issuer: StubIssuer) -> None:
        self.issuer = issuer
        self.headers: dict[str, str] = {}

    def be(self, tenant: str, principal: str) -> None:
        self.headers = self.issuer.headers(tenant_id=tenant, principal=principal, audience="approval-mcp")


@pytest.fixture
def mcp(world: Any, api_pool: ConnectionPool[Any], owner: Any, monkeypatch: pytest.MonkeyPatch) -> tuple[Any, Agent]:
    monkeypatch.setenv("GXG_PROFILE", "test")
    world.upstream = [GMAIL]
    world.extra = {
        "t-alpha": {
            "connections": [{"id": "gm-main", "domain": "gmail", "credential_ref": "secret://t-alpha/gmail"}],
            "grants": [GRANT],
        }
    }
    world.reload()
    agent = Agent(StubIssuer())
    api = httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(world.deps(api_pool))), base_url="http://api")
    verifier = StubVerifier("approval-mcp", agent.issuer.public_key)
    server = create_server(api, lambda: world.token("approval-mcp"), verifier, lambda: agent.headers, world.store)
    return server, agent


def call(server: Any, agent: Agent, args: dict[str, Any], who: tuple[str, str] = ("t-alpha", BOT)) -> Any:
    agent.be(*who)

    async def run() -> Any:
        async with Client(server) as c:
            return await c.call_tool(SEND, args, raise_on_error=False)

    return asyncio.run(run())


def mail(**kw: Any) -> dict[str, Any]:
    return {"to": "Ann@X.org", "subject": "Hi", "body": "line 1\nline 2", **kw}


def rows(owner: psycopg.Connection[Any]) -> list[tuple[Any, ...]]:
    return owner.execute(
        "SELECT connector_id, execute_tool, resource_id, max_attempts, status, tool_key FROM intents"
    ).fetchall()


def test_only_propose_tools_are_published(mcp: tuple[Any, Agent]) -> None:
    async def run() -> Any:
        async with Client(mcp[0]) as c:
            return {t.name: t for t in await c.list_tools()}

    tools = asyncio.run(run())
    assert set(tools) == {"effects.status", "effects.cancel", SEND}  # the read tool stays direct (EFF-35)
    schema = tools[SEND].inputSchema
    assert set(schema["properties"]) == {"to", "subject", "body", "cc", "idempotency_key"}  # from the markup
    assert schema["required"] == ["to", "subject"]


def test_proposal_goes_through_t1(mcp: tuple[Any, Agent], owner: psycopg.Connection[Any]) -> None:
    server, agent = mcp
    res = call(server, agent, mail())
    assert not res.is_error, res.structured_content
    assert res.structured_content["status"] == "pending_approval"  # external_effect: a person decides (AP-01)
    # AS-31: the upstream server owns the intent; EFF-38: one attempt; GR-26: the RID from the markup path
    assert rows(owner) == [("gmail", "send_email", "gmail:gm-main/recipient/ann@x.org", 1, "pending_approval", SEND)]
    audit = owner.execute("SELECT actor, details->>'identity_mode' FROM audit_events WHERE action = 'propose'")
    assert audit.fetchall() == [("approval-mcp", "gateway_attested")]


def test_idempotency_key_dedupes_and_never_reaches_the_args(mcp: tuple[Any, Agent], owner: Any) -> None:
    server, agent = mcp
    a = call(server, agent, mail(idempotency_key="mail-0001"))
    b = call(server, agent, mail(idempotency_key="mail-0001"))
    assert a.structured_content["intent_id"] == b.structured_content["intent_id"]
    c = call(server, agent, mail())  # no key: a new intent each time
    assert c.structured_content["intent_id"] != a.structured_content["intent_id"]
    assert len(rows(owner)) == 2


@pytest.mark.parametrize(
    ("args", "code"),
    [
        (mail(cc=["eve@x.org"]), "invalid_input"),  # GR-27: recipients past the checked resource
        (mail(to=["ann@x.org", "eve@x.org"]), "invalid_input"),  # one resource per proposal
        ({"to": "ann@x.org"}, "invalid_input"),  # the markup schema: subject is required
        (mail(bcc="eve@x.org"), "invalid_input"),  # not in the markup schema at all
        (mail(to="eve@x.org"), "not_found"),  # no grant: no resource (GR-17)
        (mail(to="a/b"), "invalid_input"),
    ],
)
def test_refusals(mcp: tuple[Any, Agent], owner: Any, args: dict[str, Any], code: str) -> None:
    res = call(mcp[0], mcp[1], args)
    assert res.is_error and res.structured_content["code"] == code
    assert rows(owner) == []


def test_one_element_list_is_the_resource(mcp: tuple[Any, Agent], owner: Any) -> None:
    res = call(mcp[0], mcp[1], mail(to=["ANN@x.org"]))
    assert not res.is_error and rows(owner)[0][2] == "gmail:gm-main/recipient/ann@x.org"


def test_other_requester_or_tenant(mcp: tuple[Any, Agent], owner: Any) -> None:
    assert call(*mcp, mail(), who=("t-alpha", OTHER)).structured_content["code"] == "not_found"  # no grant
    assert call(*mcp, mail(), who=("t-beta", BETA_BOT)).structured_content["code"] == "not_found"  # not served
    assert rows(owner) == []


def test_policy_and_kill_switch_apply(mcp: tuple[Any, Agent], world: Any, owner: Any) -> None:
    server, agent = mcp
    rule = {"id": "mail-auto", "match": {"tools": [SEND]}, "decision": "auto_approve", "limits": {"max_per_hour": 5}}
    world.set_policy("t-alpha", [rule])
    assert call(server, agent, mail()).structured_content["status"] == "approved"  # AP-03 auto, same T1
    world.set_policy("t-alpha", [{"id": "no-mail", "match": {"tools": [SEND]}, "decision": "deny"}])
    assert call(server, agent, mail()).structured_content["code"] == "permission_denied"
    world.set_policy("t-alpha", [])
    owner.execute(
        "INSERT INTO switches (scope, blocked, reason, changed_by, changed_at) VALUES ('global', true, 't', 't', now())"
    )
    assert call(server, agent, mail()).structured_content["code"] == "effect_disabled"  # AS-05


def test_no_store_no_facades(world: Any, api_pool: ConnectionPool[Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GXG_PROFILE", "test")
    world.upstream = [GMAIL]
    world.reload()
    api = httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(world.deps(api_pool))), base_url="http://api")
    server = create_server(api, lambda: "t", StubVerifier("approval-mcp", StubIssuer().public_key), lambda: {})

    async def run() -> Any:
        async with Client(server) as c:
            return {t.name for t in await c.list_tools()}

    assert asyncio.run(run()) == {"effects.status", "effects.cancel"}


def test_connector_cannot_propose_an_upstream_tool(mcp: tuple[Any, Agent], client: Any, world: Any) -> None:
    body = world.body(tool=SEND, connection="gm-main", resource="gmail:gm-main/recipient/ann@x.org")
    r = client.post("/v1/intents", json=body, headers=world.auth("demo"))
    assert r.status_code == 403 and r.json()["code"] == "permission_denied"
