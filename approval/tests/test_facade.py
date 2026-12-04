"""Card and resource of the upstream facade (EFF-37, GR-26, GR-27), without a database."""

from __future__ import annotations

from typing import Any

import pytest

from gxg_approval import facade
from gxg_connector_kit.errors import GxgError
from gxg_connector_kit.svc_jwt import Service

SVC = Service(id="gmail", kind="upstream_mcp", public_keys=(), tenants=frozenset({"t"}), gateway="gmail-t")
TOOL: dict[str, Any] = {
    "upstream_tool": "send_email",
    "resource": {"type": "recipient", "path": "$.msg.to", "normalize": "lower"},
    "input_schema": {"type": "object", "properties": {"msg": {"type": "object"}, "subject": {"type": "string"}}},
}


def test_card_follows_the_schema_order_and_shows_everything() -> None:
    args = {"zeta": 1, "subject": "Hi", "msg": {"to": "A@x.org", "text": "x" * 300}}
    card = facade.preview(SVC, TOOL, args, "a@x.org", "gmail:gm/recipient/a@x.org")
    assert card["title"] == "gmail: send_email"  # no template: server and tool
    assert card["target"] == {"label": "a@x.org", "rid": "gmail:gm/recipient/a@x.org"}
    assert [f["label"] for f in card["fields"]] == ["msg", "subject", "zeta"]  # schema order, then the rest
    assert card["fields"][0]["kind"] == "multiline" and '"to": "A@x.org"' in card["fields"][0]["value"]
    assert card["fields"][1] == {"label": "subject", "value": "Hi", "kind": "text"}
    assert card["fields"][2]["value"] == "1"


def test_template_labels_and_limits() -> None:
    tool = {**TOOL, "preview": {"title": "Письмо", "fields": {"subject": "Тема"}}}
    card = facade.preview(SVC, tool, {"subject": "a\nb"}, "r", "x:c/t/r")
    assert card["title"] == "Письмо" and card["fields"] == [{"label": "Тема", "value": "a\nb", "kind": "multiline"}]
    with pytest.raises(GxgError, match="too long"):  # EFF-31: never cut, refuse instead
        facade.preview(SVC, TOOL, {"subject": "x" * 20001}, "r", "x:c/t/r")
    with pytest.raises(GxgError, match="too many"):
        facade.preview(SVC, TOOL, {f"a{i}": i for i in range(31)}, "r", "x:c/t/r")
    assert facade.preview(SVC, TOOL, {}, "r", "x:c/t/r")["fields"] == [
        {"label": "arguments", "value": "{}", "kind": "text"}
    ]


@pytest.mark.parametrize(
    ("msg", "expected"),
    [({"to": "A@X.org"}, "a@x.org"), ({"to": ["B@x.org"]}, "b@x.org"), ({"to": 42}, "42")],
)
def test_resource(msg: Any, expected: str) -> None:
    assert facade._resource(TOOL, {"msg": msg}) == expected


@pytest.mark.parametrize(
    "args", [{}, {"msg": {}}, {"msg": {"to": []}}, {"msg": {"to": ["a", "b"]}}, {"msg": {"to": True}}, {"msg": "x"}]
)
def test_resource_refusals(args: Any) -> None:
    with pytest.raises(GxgError) as exc:
        facade._resource(TOOL, args)
    assert exc.value.code == "invalid_input"


def test_published_schema_adds_only_the_key() -> None:
    schema = facade.input_schema(TOOL)
    assert set(schema["properties"]) == {"msg", "subject", "idempotency_key"}
    assert "idempotency_key" not in TOOL["input_schema"]["properties"]  # the markup is not changed
