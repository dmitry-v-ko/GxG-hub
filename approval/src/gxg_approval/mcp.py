"""`mcp` process (port 8091): tools `effects.status` and `effects.cancel` for agents, via ContextForge, and the
`<domain>.<tool>.propose` facades of upstream MCP servers (EFF-35, AS-31) when a bundle is configured.

Identity comes only from the trusted channel (SEC-03, `IdentityVerifier` of the kit), never from tool
arguments. The process has no database access: it calls the `api` with its own service JWT (kind
`approval_mcp`) and `on_behalf_of` = the verified agent (AS-11a). Another tenant's or requester's intent
is `not_found`, byte for byte like a missing one.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

import httpx
from fastmcp import FastMCP
from fastmcp.server.dependencies import get_http_headers
from fastmcp.tools.base import Tool, ToolResult  # fastmcp 4 (integration): was fastmcp.tools.tool
from mcp.types import CallToolResult, ToolAnnotations
from pydantic import PrivateAttr

from gxg_connector_kit import svc_jwt
from gxg_connector_kit.cf_identity import ContextForgeVerifier
from gxg_connector_kit.errors import GxgError
from gxg_connector_kit.grants import BundleStore, bundle_store_from_env
from gxg_connector_kit.identity import IdentityVerifier
from gxg_connector_kit.mcp import parse_keys

from . import config as c
from . import facade


class ErrorResult(ToolResult):
    """MCC-05: a tool error is `isError: true` with the error envelope as `structuredContent`."""

    def to_mcp_result(self) -> CallToolResult:
        return CallToolResult(content=self.content, structured_content=self.structured_content, is_error=True)


class Refused(Exception):
    """The api answered with an error document (error.schema.json): passed to the agent as it is."""

    def __init__(self, doc: dict[str, Any]) -> None:
        self.doc = doc


def _result(doc: dict[str, Any], *, error: bool) -> ToolResult:
    """The text content is FastMCP's compact JSON of the same document."""
    # fastmcp 4: BaseModel dataclass_transform hides ToolResult.__init__ from mypy in subclasses (integration)
    return ErrorResult(structured_content=doc) if error else ToolResult(structured_content=doc)  # type: ignore[call-arg]


class _Facade(Tool):
    """A tool whose input schema comes from the bundle (the markup), not from a Python signature."""

    _call: Callable[[str, dict[str, Any]], Awaitable[ToolResult]] = PrivateAttr()

    async def run(self, arguments: dict[str, Any]) -> ToolResult:
        return await self._call(self.name, arguments)


def _add_facades(
    server: FastMCP,
    store: BundleStore,
    identity: IdentityVerifier,
    headers: Callable[[], Mapping[str, str]],
    call: Callable[..., Awaitable[dict[str, Any]]],
) -> None:
    """EFF-35: one `<domain>.<tool>.propose` per `propose` tool in the `upstream_mcp` markup of the bundle."""

    async def propose(name: str, arguments: dict[str, Any]) -> ToolResult:
        """EFF-36: identity, markup, rights and card here; T1 (quotas, kill switch, policy) in the api."""
        try:
            who = identity.verify(headers(), tool=name, arguments=arguments)  # SEC-03, bound to this call
            body = facade.intent_body(
                store.current, store, name, tenant=who.tenant_id, principal=who.principal, arguments=arguments
            )
            doc = await call("POST", "/v1/intents", json=body)
        except Refused as exc:
            return _result(exc.doc, error=True)
        except GxgError as exc:
            return _result(exc.to_dict(), error=True)
        except httpx.HTTPError:
            return _result(GxgError("temporarily_unavailable", "approval service is unavailable").to_dict(), error=True)
        return _result(doc, error=False)

    # shortcut: facades are read from the bundle at start; new markup needs a restart (a call re-reads the bundle,
    # so removed markup or a revoked right takes effect at once). Upgrade: re-register on bundle reload.
    for name, (sid, version) in facade.tools(store.current).items():
        tool = store.current.platform[sid].tools[(name, version)]
        entry = _Facade(
            name=name,
            description=f"Propose {tool['upstream_tool']} of {sid}: a person or the tenant policy approves it, "
            "then the Hub runs it once. Returns the intent; follow it with effects.status.",
            parameters=facade.input_schema(tool),
            annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False),
        )
        entry._call = propose
        server.add_tool(entry)


def create_server(
    api: httpx.AsyncClient,
    token: Callable[[], str],
    identity: IdentityVerifier,
    headers: Callable[[], Mapping[str, str]] = lambda: get_http_headers(include_all=True),
    store: BundleStore | None = None,
) -> FastMCP:
    """`api`: client with base_url of the `api` process; `token()`: a fresh service JWT for it; `store`: the bundle
    whose `upstream_mcp` markup gives the facades (none: only effects.status/cancel)."""
    server = FastMCP("gxg-approval")

    async def call(method: str, path: str, **kw: Any) -> dict[str, Any]:
        r = await api.request(method, path, headers={"Authorization": f"Bearer {token()}"}, **kw)
        doc = dict(r.json())
        if r.status_code not in (200, 201):  # 201: a new intent (T1)
            raise Refused(doc)
        return doc

    async def run(intent_id: str, cancel: bool) -> ToolResult:
        try:
            # SEC-03: the assertion of ContextForge is bound to this call (`tool`, hash of the arguments)
            who = identity.verify(
                headers(), tool="effects.cancel" if cancel else "effects.status", arguments={"intent_id": intent_id}
            )
            scope = {"tenant_id": who.tenant_id, "principal": who.principal}
            try:  # only a UUID reaches the URL path: no `../` to other api endpoints
                path = f"/v1/intents/{uuid.UUID(intent_id)}"
            except ValueError:
                raise GxgError("not_found", "intent not found") from None  # the bytes of api's 404
            doc = await call("GET", path, params=scope)
            if cancel:
                body = {"on_behalf_of": scope, "expected_version": doc["version"]}
                doc = await call("POST", f"{path}/cancel", json=body)
        except Refused as exc:
            return _result(exc.doc, error=True)
        except GxgError as exc:
            return _result(exc.to_dict(), error=True)
        except httpx.HTTPError:
            return _result(GxgError("temporarily_unavailable", "approval service is unavailable").to_dict(), error=True)
        return _result(doc, error=False)

    if store is not None:
        _add_facades(server, store, identity, headers, call)

    @server.tool(
        name="effects.status",
        description="Status of your own intent (no args, preview or tokens).",
        annotations={"readOnlyHint": True},
    )
    async def status(intent_id: str) -> ToolResult:
        return await run(intent_id, cancel=False)

    @server.tool(
        name="effects.cancel",
        description="Cancel your own intent before it is reserved for execution.",
        annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True},
    )
    async def cancel(intent_id: str) -> ToolResult:
        return await run(intent_id, cancel=True)

    return server


def from_env(
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    headers: Callable[[], Mapping[str, str]] | None = None,
) -> FastMCP:
    """The production `mcp` process (ADR-0001 variant C): identity only from the ContextForge adapter's signed
    assertion, verified with its public keys (`GXG_IDENTITY_KEYS`, `kid=ed25519:<key>[,…]`, the same value the
    connectors get); the api is called with this process's own service JWT (`GXG_SVC_KEY_FILE`)."""
    service_id, audience = c.env("GXG_SERVICE_ID", "approval-mcp"), c.env("GXG_API_AUDIENCE")
    key = c.signing_key("GXG_SVC_KEY")
    verifier = ContextForgeVerifier(service_id, parse_keys(c.env("GXG_IDENTITY_KEYS"), "GXG_IDENTITY_KEYS"))
    api = httpx.AsyncClient(base_url=c.env("GXG_API_URL"), transport=transport)
    token = lambda: svc_jwt.sign(key, iss=service_id, aud=audience)  # noqa: E731
    # EFF-35: with a bundle (GXG_BUNDLE_DIR, GXG_BUNDLE_KEYS, GXG_BUNDLE_STATE_FILE) the upstream facades appear
    store = bundle_store_from_env(os.environ) if os.environ.get("GXG_BUNDLE_DIR") else None
    if headers is None:
        return create_server(api, token, verifier, store=store)
    return create_server(api, token, verifier, headers, store)
