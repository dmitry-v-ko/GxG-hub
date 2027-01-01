"""Markup of an upstream MCP server (MCC-12, GR-26…GR-28, AS-32, AS-34): schemas, lint, bundle, diff."""

from __future__ import annotations

import copy
import json
import os
import shutil
from pathlib import Path
from typing import Any

import pytest
import yaml

from gxg_connector_kit import canonical
from gxg_connector_kit.svc_jwt import parse_registry
from gxg_policy.bundle import BUNDLE, build, bundle_doc
from gxg_policy.diff import diff
from gxg_policy.lint import lint, schema_sha256
from gxg_policy.load import Finding, validator

HERE = Path(__file__).parent
GOOD = HERE / "good"
SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["to", "subject"],
    "properties": {
        "to": {"type": "string"},
        "subject": {"type": "string", "description": "Café"},  # not NFC: the hash is of the NFC form
        "body": {"type": "string"},
        "cc": {"type": "array", "items": {"type": "string"}},
    },
}
SEND: dict[str, Any] = {
    "name": "gmail.send_email.propose",
    "upstream_tool": "send_email",
    "version": "1.0.0",
    "effect_class": "external_effect",
    "action": "propose",
    "resource": {"type": "recipient", "path": "$.to", "normalize": "lower"},
    "forbidden_args": ["cc", "bcc"],
    "input_schema": "send_email.input.json",
    "input_schema_sha256": schema_sha256(SCHEMA),
    "preview": {"title": "Письмо", "fields": {"to": "Кому"}},
}
SEARCH: dict[str, Any] = {
    "name": "gmail.messages.search",
    "upstream_tool": "search_emails",
    "version": "1.0.0",
    "effect_class": "read",
    "action": "read",
    "resource": {"type": "mailbox"},
    "input_schema": "send_email.input.json",
    "input_schema_sha256": schema_sha256(SCHEMA),
}
UPSTREAM_SVC = {"id": "gmail", "kind": "upstream_mcp", "tenants": ["t-alpha"], "gateway": "gmail-t-alpha"}


def manifest(tools: list[dict[str, Any]], contract: str = "gxg-upstream-mcp/v1") -> dict[str, Any]:
    return {"connector": "gmail", "version": "1.0.0", "contract": contract, "tools": tools}


def setup(tmp: Path, tools: list[dict[str, Any]] | None = None, *, contract: str = "gxg-upstream-mcp/v1") -> list[Path]:
    """GOOD policies plus the gmail upstream service; returns the manifests to lint (demo + gmail)."""
    shutil.copytree(GOOD / "policies", tmp / "policies")
    reg = tmp / "policies/platform/registry.yaml"
    doc = yaml.safe_load(reg.read_text())
    doc["services"].append(UPSTREAM_SVC)
    reg.write_text(yaml.safe_dump(doc))
    (tmp / "gmail").mkdir()
    (tmp / "gmail/send_email.input.json").write_text(json.dumps(SCHEMA))
    m = tmp / "gmail/gxg-manifest.yaml"
    m.write_text(yaml.safe_dump(manifest(copy.deepcopy([SEND, SEARCH] if tools is None else tools), contract)))
    return [GOOD / "manifest.yaml", m]


def codes(tmp: Path, tools: list[dict[str, Any]] | None = None, **kw: Any) -> set[str]:
    pol = lint(tmp / "policies", setup(tmp, tools, **kw))
    return {f.code for f in pol.findings}


def test_schema_hash_is_the_kit_canonical_hash() -> None:
    # AS-34: the executor hashes tools/list with the kit; the CI markup hash must be the same bytes.
    assert schema_sha256(SCHEMA) == canonical.hash(SCHEMA)


def test_good_markup_lints_clean_and_goes_into_the_bundle(tmp_path: Path) -> None:
    pol = lint(tmp_path / "policies", setup(tmp_path))
    assert pol.errors == []
    build(pol, tmp_path / "out", bundle_version="0" * 40, built_at="2026-12-02T10:00:00Z", seed=os.urandom(32), kid="k")
    services = {s["id"]: s for s in json.loads((tmp_path / "out" / BUNDLE).read_bytes())["platform"]["services"]}
    send, search = services["gmail"]["tools"]
    assert send == {
        **{k: v for k, v in SEND.items() if k != "input_schema"},
        "executes_via": "send_email",  # T1 needs it; the executor runs the upstream tool by this name
        "input_schema": SCHEMA,
    }
    assert "executes_via" not in search and search["input_schema"] == SCHEMA
    reg = parse_registry({"services": list(services.values())})  # the kit reads an upstream service without keys
    assert reg["gmail"].gateway == "gmail-t-alpha" and reg["gmail"].public_keys == ()
    assert reg["gmail"].tools[("gmail.send_email.propose", "1.0.0")]["resource"]["path"] == "$.to"


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"input_schema_sha256": "0" * 64}, "schema-hash"),
        ({"resource": {"type": "recipient"}}, "no-resource-path"),  # GR-26: no path, no rights check
        ({"resource": {"type": "recipient", "path": "$.recipient"}}, "unknown-resource-arg"),
        ({"forbidden_args": ["to"]}, "forbidden-resource"),
        ({"input_schema": "missing.json"}, "input-schema"),
        ({"effect_class": "write_reversible", "action": "write"}, "upstream-direct"),  # Q5
    ],
)
def test_bad_markup(tmp_path: Path, change: dict[str, Any], code: str) -> None:
    assert code in codes(tmp_path, [{**SEND, **change}])


def test_every_markup_error_is_reported_with_its_place(tmp_path: Path) -> None:
    """One manifest, one error per tool: an unreadable schema of one tool does not hide the errors of the next ones."""
    schemas = {
        "list.json": [1],
        "float.json": {"type": "object", "x": 1.5},
        "nested.json": {"type": "object", "properties": {"msg": {"type": "object", "properties": {"to": {}}}}},
        "leaf.json": {"type": "object", "properties": {"any": True, "to": {"type": "string"}}},
    }

    def tool(n: int, file: str, path: str | None, **change: Any) -> dict[str, Any]:
        resource = {"type": "recipient"} | ({} if path is None else {"path": path})
        good = file in ("nested.json", "leaf.json")
        digest = schema_sha256(schemas[file]) if good else "0" * 64
        base = {k: v for k, v in SEND.items() if k != "forbidden_args"}
        return {**base, "name": f"gmail.t{n}.propose", "input_schema": file, "input_schema_sha256": digest} | {
            "resource": resource,
            **change,
        }

    tools = [
        tool(0, "missing.json", "$.to"),
        tool(1, "list.json", "$.to"),
        tool(2, "float.json", "$.to"),
        tool(3, "leaf.json", "$.to", input_schema_sha256="0" * 64),
        tool(4, "leaf.json", "$.to", effect_class="write_reversible", action="write"),
        tool(5, "leaf.json", None),
        tool(6, "leaf.json", "$.to.name"),  # a property without `properties`
        tool(7, "leaf.json", "$.any.name"),  # a boolean subschema
        tool(8, "nested.json", "$.msg.to", forbidden_args=["msg"]),  # the root argument carries the resource
        tool(9, "nested.json", "$.msg.to", forbidden_args=["to"]),  # another argument: fine
    ]
    paths = setup(tmp_path, tools)
    for name, schema in schemas.items():
        (tmp_path / "gmail" / name).write_text(json.dumps(schema))
    file = str(paths[1])
    missing = tmp_path / "gmail/missing.json"
    got = [f for f in lint(tmp_path / "policies", paths).findings if f.file == file]
    assert got == [
        Finding(file, "tools[0].input_schema", "input-schema", f"[Errno 2] No such file or directory: '{missing}'"),
        Finding(file, "tools[1].input_schema", "input-schema", "not a JSON Schema of an object"),
        Finding(file, "tools[2].input_schema", "input-schema", "not allowed in a bundle (float or unsafe int): 1.5"),
        Finding(
            file,
            "tools[3].input_schema_sha256",
            "schema-hash",
            f"the file hashes to {schema_sha256(schemas['leaf.json'])}",
        ),
        Finding(file, "tools[4].action", "upstream-direct", "an upstream effect is only proposed"),
        Finding(file, "tools[5].resource.path", "no-resource-path", "an effect needs resource.path"),
        Finding(file, "tools[6].resource.path", "unknown-resource-arg", "$.to.name: not in the schema"),
        Finding(file, "tools[7].resource.path", "unknown-resource-arg", "$.any.name: not in the schema"),
        Finding(file, "tools[8].forbidden_args", "forbidden-resource", "the resource is forbidden"),
    ]


def test_nested_resource_path(tmp_path: Path) -> None:
    schema = {"type": "object", "properties": {"msg": {"type": "object", "properties": {"to": {"type": "string"}}}}}
    tool = {**SEND, "resource": {"type": "recipient", "path": "$.msg.to"}, "input_schema_sha256": schema_sha256(schema)}
    paths = setup(tmp_path, [tool])
    (tmp_path / "gmail/send_email.input.json").write_text(json.dumps(schema))
    assert lint(tmp_path / "policies", paths).errors == []


def test_input_schema_must_be_an_object_schema(tmp_path: Path) -> None:
    paths = setup(tmp_path)
    (tmp_path / "gmail/send_email.input.json").write_text("[1]")
    assert "input-schema" in {f.code for f in lint(tmp_path / "policies", paths).findings}
    (tmp_path / "gmail/send_email.input.json").write_text('{"type": "object", "x": 1.5}')
    assert "input-schema" in {f.code for f in lint(tmp_path / "policies", paths).findings}


def test_kind_and_contract_must_match(tmp_path: Path) -> None:
    mcc = {k: v for k, v in SEND.items() if k not in ("forbidden_args", "input_schema_sha256", "upstream_tool")}
    mcc["resource"] = {"type": "recipient"}
    mcc["executes_via"] = "gmail.send_email.execute"
    paths = setup(tmp_path, [mcc], contract="gxg-mcp-connector/v1")
    reg = tmp_path / "policies/platform/registry.yaml"
    message = "upstream_mcp with a gxg-mcp-connector/v1 manifest"
    where = ("platform/registry.yaml", f"services[{len(yaml.safe_load(reg.read_text())['services']) - 1}].kind")
    assert lint(tmp_path / "policies", paths).findings == [Finding(*where, "contract-kind", message)]


def test_a_connector_service_with_upstream_markup_is_refused(tmp_path: Path) -> None:
    paths = setup(tmp_path)
    reg = tmp_path / "policies/platform/registry.yaml"
    doc = yaml.safe_load(reg.read_text())
    demo = next(s for s in doc["services"] if s["id"] == "demo")
    doc["services"] = [{**demo, "id": "gmail"}]
    reg.write_text(yaml.safe_dump(doc))
    assert (
        Finding(
            "platform/registry.yaml",
            "services[0].kind",
            "contract-kind",
            "connector with a gxg-upstream-mcp/v1 manifest",
        )
        in lint(tmp_path / "policies", paths).findings
    )


def test_connector_manifest_rejects_upstream_fields(tmp_path: Path) -> None:
    # In an MCC manifest `upstream_tool` would satisfy the schema instead of executes_via: lint refuses it.
    tool = {k: v for k, v in SEND.items() if k != "input_schema_sha256"}
    tool["resource"] = {"type": "recipient", "path": "$.to", "normalize": "lower"}
    paths = setup(tmp_path, [tool], contract="gxg-mcp-connector/v1")
    extra = ["upstream_tool", "forbidden_args", "resource.path", "resource.normalize"]
    assert [f for f in lint(tmp_path / "policies", paths).findings if f.file == str(paths[1])] == [
        Finding(str(paths[1]), "tools[0]", "upstream-field", f"upstream-only fields in a connector: {extra}")
    ]


def test_upstream_service_without_markup_is_a_warning(tmp_path: Path) -> None:
    paths = setup(tmp_path)
    pol = lint(tmp_path / "policies", paths[:1])
    at = f"services[{len(pol.platform[1]['services']) - 1}].id" if pol.platform else ""
    assert pol.findings == [
        Finding("platform/registry.yaml", at, "no-markup", "no markup: every tool stays closed", "warning")
    ]
    doc = bundle_doc(pol, "0" * 40, "2026-12-02T10:00:00Z")  # the service is in the bundle, with no tool open
    assert {s["id"]: s for s in doc["platform"]["services"]}["gmail"]["tools"] == []


def test_the_bundle_does_not_share_the_markup_with_the_loaded_manifest(tmp_path: Path) -> None:
    pol = lint(tmp_path / "policies", setup(tmp_path))
    before = copy.deepcopy(pol.manifests["gmail"])
    doc = bundle_doc(pol, "0" * 40, "2026-12-02T10:00:00Z")
    send = {s["id"]: s for s in doc["platform"]["services"]}["gmail"]["tools"][0]
    send["resource"]["path"] = "$.cc"
    send["preview"]["fields"].clear()
    send["input_schema"]["properties"].clear()
    assert pol.manifests["gmail"] == before


def test_schemas() -> None:
    m, reg = validator("gxg-manifest.schema.json"), validator("platform-registry.schema.json")
    assert m.is_valid(manifest([SEND, SEARCH]))
    assert not m.is_valid(manifest([{**SEND, "executes_via": "gmail.send_email.execute"}]))
    assert not m.is_valid(manifest([{k: v for k, v in SEND.items() if k != "upstream_tool"}]))
    assert not m.is_valid(manifest([{k: v for k, v in SEND.items() if k != "input_schema_sha256"}]))
    ok = {"schema_version": 1, "services": [UPSTREAM_SVC]}
    assert reg.is_valid(ok)
    for bad in (
        {**UPSTREAM_SVC, "public_keys": ["ed25519:" + "C" * 43]},
        {**UPSTREAM_SVC, "internal_url": "https://x.internal"},
        {k: v for k, v in UPSTREAM_SVC.items() if k != "gateway"},
        {**UPSTREAM_SVC, "tenants": ["*"]},
        {"id": "executor", "kind": "executor", "tenants": ["*"]},  # every other kind still needs its key
    ):
        assert not reg.is_valid({"schema_version": 1, "services": [bad]}), bad


def _tree(root: Path, tools: list[dict[str, Any]], gateway: str = "gmail-t-alpha") -> tuple[Path, Path]:
    setup(root, tools)
    reg = root / "policies/platform/registry.yaml"
    doc = yaml.safe_load(reg.read_text())
    doc["services"][-1]["gateway"] = gateway
    reg.write_text(yaml.safe_dump(doc))
    conns = root / "connectors"
    (conns / "demo").mkdir(parents=True)
    shutil.copy(GOOD / "manifest.yaml", conns / "demo/gxg-manifest.yaml")
    shutil.move(root / "gmail", conns / "gmail")
    return root / "policies", conns


def test_diff_markup_changes(tmp_path: Path) -> None:
    # GR-28: the markup is part of the rights.
    base = _tree(tmp_path / "b", [SEND])
    head = _tree(
        tmp_path / "h",
        [
            {**SEND, "resource": {"type": "recipient", "path": "$.subject"}, "forbidden_args": ["bcc", "x"]},
            SEARCH,
        ],
        gateway="gmail-other",
    )
    r = diff(base[0], head[0], base[1], head[1])
    wide = {e["change"] for e in r["widening"]}
    assert {"resource_changed", "forbidden_args_removed", "added", "gateway_changed"} <= wide
    assert {e["change"] for e in r["narrowing"]} == {"forbidden_args_added"}
    tool = {"tenant": None, "kind": "tool", "connector": "gmail", "tool": "gmail.send_email.propose"}
    removed = {**tool, "change": "forbidden_args_removed", "forbidden_args": ["cc"]}
    added = {**tool, "change": "forbidden_args_added", "forbidden_args": ["x"]}
    assert removed in r["widening"] and r["narrowing"] == [added]


def test_diff_another_upstream_tool_is_widening(tmp_path: Path) -> None:
    base = _tree(tmp_path / "b", [SEND])
    head = _tree(tmp_path / "h", [{**SEND, "upstream_tool": "send_raw"}])
    r = diff(base[0], head[0], base[1], head[1])
    assert [(e["change"], e["base"], e["head"]) for e in r["widening"]] == [
        ("upstream_tool_changed", "send_email", "send_raw")
    ]


def test_diff_schema_change_is_widening(tmp_path: Path) -> None:
    base = _tree(tmp_path / "b", [SEND])
    wider = {**SCHEMA, "properties": {**SCHEMA["properties"], "bcc": {"type": "string"}}}
    head = _tree(tmp_path / "h", [{**SEND, "input_schema_sha256": schema_sha256(wider)}])
    (head[1] / "gmail/send_email.input.json").write_text(json.dumps(wider))
    r = diff(base[0], head[0], base[1], head[1])
    assert "input_schema_sha256_changed" in {e["change"] for e in r["widening"]}
