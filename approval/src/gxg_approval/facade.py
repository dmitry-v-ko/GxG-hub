"""`<domain>.<tool>.propose` facade of an upstream MCP server (EFF-34…EFF-37, GR-26, GR-27).

Pure: from the current bundle and the verified caller it builds the `intent-create` body that a connector would
send (EFF-04…EFF-08). The upstream server is never called here; the executor does that after approval (AS-33).
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Mapping
from typing import Any

from jsonschema import Draft202012Validator

from gxg_connector_kit import canonical
from gxg_connector_kit.errors import GxgError
from gxg_connector_kit.grants import Bundle, GrantResolver
from gxg_connector_kit.svc_jwt import Service

KEY = "idempotency_key"  # EFF-08: the one argument the facade adds; it never reaches the upstream server
_KEY_SCHEMA = {"type": "string", "minLength": 8, "maxLength": 256}
_REF = re.compile(r"[^/*\s]+")  # the last RID segment (grants._RID)
MAX_LABEL, MAX_TITLE, MAX_VALUE, MAX_FIELDS, MULTILINE = 200, 120, 20000, 30, 200


def tools(bundle: Bundle) -> dict[str, tuple[str, str]]:
    """Facade name → (upstream service id, tool version): every `propose` tool of every `upstream_mcp` service."""
    out: dict[str, tuple[str, str]] = {}
    for s in sorted(bundle.platform.values(), key=lambda s: s.id):
        for name, version in sorted(s.tools):
            if s.kind == "upstream_mcp" and s.tools[(name, version)]["action"] == "propose":
                out[name] = (s.id, version)  # one version per name: the newest in sort order wins
    return out


def input_schema(tool: Mapping[str, Any]) -> dict[str, Any]:
    """EFF-35: the markup's schema (never the server's), plus the optional idempotency key."""
    schema = json.loads(json.dumps(tool["input_schema"]))
    props = schema.setdefault("properties", {})
    if KEY not in props:
        props[KEY] = _KEY_SCHEMA
    return dict(schema)


def _value(args: Mapping[str, Any], path: str) -> Any:
    node: Any = args
    for key in path[2:].split("."):
        if not isinstance(node, Mapping) or key not in node:
            raise GxgError("invalid_input", f"{path} is required")
        node = node[key]
    return node


def _resource(tool: Mapping[str, Any], args: Mapping[str, Any]) -> str:
    """GR-26, GR-27: the argument that is the resource, exactly one value."""
    value = _value(args, tool["resource"]["path"])
    if isinstance(value, list):
        if len(value) != 1:
            raise GxgError("invalid_input", "exactly one resource per proposal")
        value = value[0]
    if not isinstance(value, str | int) or isinstance(value, bool):
        raise GxgError("invalid_input", "the resource must be a string")
    ref = str(value).strip()
    if tool["resource"].get("normalize") == "lower":
        ref = ref.lower()
    if not _REF.fullmatch(ref):
        raise GxgError("invalid_input", "the resource is not a valid identifier")
    return ref


def _connection(bundle: Bundle, tenant: str, domain: str) -> str:
    conns = [c for c, d in sorted(bundle.tenants[tenant].connections.items()) if d == domain]
    if len(conns) != 1:  # v1: one connection of the domain per tenant
        raise GxgError("permission_denied", f"the tenant has no single {domain} connection")
    return conns[0]


def _field(label: str, value: Any) -> dict[str, str]:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)
    if len(text) > MAX_VALUE:
        raise GxgError("invalid_input", f"{label} is too long for the approval card")
    kind = "multiline" if len(text) > MULTILINE or "\n" in text else "text"
    return {"label": label[:80], "value": text, "kind": kind}


def preview(service: Service, tool: Mapping[str, Any], args: Mapping[str, Any], ref: str, rid: str) -> dict[str, Any]:
    """EFF-37: deterministic, from the canonical args; labels from the optional markup template."""
    template = tool.get("preview") or {}
    labels = template.get("fields", {})
    order = list(tool["input_schema"].get("properties", {}))
    keys = [k for k in order if k in args] + sorted(k for k in args if k not in order)
    fields = [_field(labels.get(k, k), args[k]) for k in keys] or [_field("arguments", {})]
    if len(fields) > MAX_FIELDS:
        raise GxgError("invalid_input", "too many arguments for the approval card")
    title = template.get("title") or f"{service.id}: {tool['upstream_tool']}"
    return {
        "schema_version": 1,
        "title": title[:MAX_TITLE],
        "target": {"label": ref[:MAX_LABEL], "rid": rid},
        "fields": fields,
    }


def intent_body(
    bundle: Bundle,
    grants: GrantResolver,
    name: str,
    *,
    tenant: str,
    principal: str,
    arguments: Mapping[str, Any],
) -> dict[str, Any]:
    """EFF-36: the `intent-create` body for a facade call, or a GxgError for the agent."""
    found = tools(bundle).get(name)
    service = bundle.platform.get(found[0]) if found else None
    if found is None or service is None or not service.serves(tenant) or tenant not in bundle.tenants:
        raise GxgError("not_found", "tool not found")
    version = found[1]
    tool = service.tools[(name, version)]
    error = next(iter(Draft202012Validator(input_schema(tool)).iter_errors(dict(arguments))), None)
    if error is not None:
        where = "/".join(map(str, error.absolute_path)) or "arguments"
        raise GxgError("invalid_input", f"invalid at {where}")
    args = dict(arguments)
    key = args.pop(KEY, None) if KEY not in tool["input_schema"].get("properties", {}) else None
    banned = sorted(set(args) & set(tool.get("forbidden_args", [])))
    if banned:  # GR-27: e.g. cc/bcc would add recipients past the checked resource
        raise GxgError("invalid_input", f"not allowed: {', '.join(banned)}")
    args = canonical.normalize(args)
    ref = _resource(tool, args)
    domain = name.split(".", maxsplit=1)[0]
    connection = _connection(bundle, tenant, domain)
    rid = f"{domain}:{connection}/{tool['resource']['type']}/{ref}"
    if not grants.check(tenant, principal, "propose", rid).allowed:  # GR-17: no right reads as no resource
        raise GxgError("not_found", "resource not found")
    args_hash = canonical.hash(
        {
            "tool_key": name,
            "tool_version": version,
            "tenant_id": tenant,
            "connection_id": connection,
            "resource_id": rid,
            "args": args,
        }
    )
    return {
        "tool_key": name,
        "tool_version": version,
        "connection_id": connection,
        "resource_id": rid,
        "canonical_args": args,
        "canonical_args_hash": args_hash,
        "idempotency_key": key or f"hub:{uuid.uuid4()}",  # EFF-08: no key from the agent, no dedupe
        "preview": preview(service, tool, args, ref, rid),
        "requester": {"principal": principal, "tenant_id": tenant},
    }
