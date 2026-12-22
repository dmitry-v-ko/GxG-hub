"""Name check and drift report (docs/specs/catalog-v1.md, CAT-02, CAT-04, AC-CAT-02)."""

from __future__ import annotations

from typing import Any

import pytest

from scripts.deploy import catalog_drift as cd

TENANT = "t-pilot"
PREFIXES = frozenset({"kb", "apify", "apify-signals"})
AGENTS = frozenset({"pilot", "hermes", "signals-service"})


def item(name: str, **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {"name": name, "team": TENANT, "visibility": "team", "enabled": True}
    base.update(over)
    return base


def live(gateways: list[dict[str, Any]], servers: list[dict[str, Any]]) -> dict[str, Any]:
    return {"gateways": gateways, "servers": servers}


GOOD = live(
    [item("kb-t-pilot"), item("apify-t-pilot"), item("apify-signals-t-pilot")],
    [item("vs-kb-t-pilot"), item("vs-kb-t-pilot-hermes"), item("vs-apify-signals-t-pilot-signals-service")],
)


def kinds(findings: list[cd.Finding]) -> list[tuple[str, str]]:
    return [(f.kind, f.name) for f in findings]


def test_the_repository_passes_the_name_check() -> None:
    assert cd.check_names(TENANT, cd.gateway_prefixes(), cd.tenant_agents(TENANT)) == []


def test_a_clean_live_state_has_no_finding() -> None:
    assert cd.drift(GOOD, TENANT, PREFIXES, AGENTS) == []


@pytest.mark.parametrize(
    ("name", "parts"),
    [
        ("vs-kb-t-pilot", ("kb", "pilot")),
        ("vs-kb-t-pilot-hermes", ("kb", "hermes")),
        ("vs-apify-signals-t-pilot-signals-service", ("apify-signals", "signals-service")),
        ("vs-apify-t-pilot-signals-service", ("apify", "signals-service")),
        ("vs-crm-t-pilot", None),
        ("kb-t-pilot", None),
        ("vs-kb-t-alpha", None),
    ],
)
def test_server_names_split_by_the_longest_prefix(name: str, parts: tuple[str, str] | None) -> None:
    assert cd.split_server(name, TENANT, PREFIXES) == parts


def test_missing_and_extra_gateways() -> None:
    state = live([item("kb-t-pilot"), item("apify-t-pilot"), item("crm-t-pilot")], [])
    assert kinds(cd.drift(state, TENANT, PREFIXES, AGENTS)) == [
        ("missing-gateway", "apify-signals-t-pilot"),
        ("extra-gateway", "crm-t-pilot"),
    ]


def test_bad_server_name_and_unknown_agent() -> None:
    state = live(GOOD["gateways"], [item("my-kb"), item("vs-kb-t-pilot-stranger")])
    assert kinds(cd.drift(state, TENANT, PREFIXES, AGENTS)) == [
        ("bad-name", "my-kb"),
        ("unknown-agent", "vs-kb-t-pilot-stranger"),
    ]


def test_team_visibility_and_disabled() -> None:
    state = live(
        GOOD["gateways"],
        [
            item("vs-kb-t-pilot", team="Operator's Team"),
            item("vs-kb-t-pilot-hermes", visibility="public"),
            item("vs-apify-signals-t-pilot-signals-service", enabled=False),
        ],
    )
    assert kinds(cd.drift(state, TENANT, PREFIXES, AGENTS)) == [
        ("wrong-team", "vs-kb-t-pilot"),
        ("wrong-visibility", "vs-kb-t-pilot-hermes"),
        ("disabled", "vs-apify-signals-t-pilot-signals-service"),
    ]


def test_missing_catalog_data_is_counted_not_a_finding() -> None:
    state = live([item("kb-t-pilot", description="База знаний", tags=["domain:kb"])], [item("vs-kb-t-pilot")])
    assert cd.without_catalog_data(state) == ["vs-kb-t-pilot"]


def test_main_on_a_saved_state(tmp_path: Any, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "live.json"
    path.write_text(
        '{"gateways": [], "servers": [{"name": "my-kb", "team": "t-pilot", "visibility": "team", "enabled": true}]}'
    )
    assert cd.main(["--live", str(path)]) == 1
    out = capsys.readouterr().out
    assert "bad-name" in out and "missing-gateway" in out
    assert cd.main(["--names"]) == 0


def test_an_unreadable_live_state_exits_2(tmp_path: Any) -> None:
    assert cd.main(["--live", str(tmp_path / "absent.json")]) == 2


def test_print_sql_is_one_read_only_select(capsys: pytest.CaptureFixture[str]) -> None:
    assert cd.main(["--print-sql"]) == 0
    sql = capsys.readouterr().out.lower()
    assert sql.startswith("select") and sql.count(";") == 1
    for word in ("insert", "update", "delete", "drop", "alter", "create", "grant", "truncate"):
        assert f"{word} " not in sql
