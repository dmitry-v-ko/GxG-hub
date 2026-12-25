"""The pilot-agent jobs: the agent token leaves the job sealed and only this process can open it; the log is parsed."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from scripts.deploy import pilot_agent

JOB = Path(__file__).resolve().parents[2] / "deploy/railway/pilot_agent_job.py"
TOKEN = "eyJhbGciOiJIUzI1NiJ9.AGENT-TOKEN-MARKER.signature"  # noqa: S105


def load_job() -> object:
    spec = importlib.util.spec_from_file_location("pilot_agent_job", JOB)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_sealed_token_roundtrip_and_the_ciphertext_hides_it(monkeypatch: pytest.MonkeyPatch) -> None:
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = private.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    monkeypatch.setenv("GXG_JOB_SEAL_PUBKEY", pem.decode())
    job = load_job()
    sealed = job.seal(TOKEN)  # type: ignore[attr-defined]
    assert "AGENT-TOKEN-MARKER" not in sealed and TOKEN not in sealed
    assert pilot_agent.unseal(sealed, private) == TOKEN
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(ValueError, match=r".*"):
        pilot_agent.unseal(sealed, other)


def test_log_parsing_takes_ids_and_the_sealed_token() -> None:
    lines = ["noise", 'IDS {"team": "t1", "gateways": {}, "servers": {}, "tools": []}', "SEALED abc.def "]
    ids, sealed = pilot_agent.parse_log(lines)
    assert ids == {"team": "t1", "gateways": {}, "servers": {}, "tools": []} and sealed == "abc.def"
    assert pilot_agent.parse_log(["only noise"]) == (None, None)


APIFY_SIX = {  # the tools Apify serves without a token (docs.apify.com/platform/integrations/mcp)
    "search-actors", "fetch-actor-details", "search-apify-docs", "fetch-apify-docs",
    "apify-api-search", "apify-api-details",
}  # fmt: skip


def test_the_allowed_tools_are_the_pilot_tools_kb_reads_and_apify_discovery() -> None:
    job = load_job()
    assert job.ALLOWED == {  # type: ignore[attr-defined]
        "telegram.messages.search", "telegram.thread.read", "telegram.participants.collect", "telegram.message.propose",
        "effects.status", "effects.cancel",
        "kb.documents.search", "kb.documents.get", "kb.context.get",
        *APIFY_SIX,
    }  # fmt: skip
    assert not [t for t in job.ALLOWED if "execute" in t or "reconcile" in t]  # type: ignore[attr-defined]
    assert not [t for t in job.ALLOWED if t.startswith(("call-", "add-")) or t.endswith(("-write", "-create"))]  # type: ignore[attr-defined]


def test_kb_and_apify_gateways() -> None:
    job = load_job()
    gw = job.GATEWAYS  # type: ignore[attr-defined]
    assert gw["kb-t-pilot"] == "http://kb.railway.internal:8080/mcp"
    url = gw["apify-t-pilot"]
    assert url.startswith("https://mcp.apify.com?tools=")
    assert set(url.split("tools=", 1)[1].split(",")) == APIFY_SIX  # no actor runs, nothing that needs a token
    assert job.urlsplit(url).hostname == "mcp.apify.com"  # type: ignore[attr-defined]


def test_pdp_rules_allow_exactly_the_allowed_tools_of_the_pilot_agent() -> None:
    rules = json.loads((JOB.parent / "contextforge/unified_pdp.rules.json").read_text("utf-8"))
    actions = {a.removeprefix("tools.invoke.") for a in next(r for r in rules if r["id"] == "t-pilot.pilot")["actions"]}
    assert {"kb-t-pilot-kb-documents-search", "kb-t-pilot-kb-documents-get", "kb-t-pilot-kb-context-get"} <= actions
    assert {f"apify-t-pilot-{t}" for t in APIFY_SIX} <= actions
    assert "telegram-t-pilot-telegram-participants-collect" in actions
    assert len(actions) == 6 + 3 + 6


def test_sql_splitter_keeps_dollar_bodies_quotes_and_comments_whole() -> None:
    spec = importlib.util.spec_from_file_location("telegram_db_init", JOB.parent / "telegram_db_init.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    text = """-- a; comment
CREATE ROLE a LOGIN;
CREATE FUNCTION f() RETURNS int AS $$ BEGIN RETURN 1; END; $$ LANGUAGE plpgsql;
CREATE FUNCTION g() RETURNS text AS $b$ SELECT 'a;b'; $b$ LANGUAGE sql;
COMMENT ON ROLE a IS 'it''s; fine';
GRANT EXECUTE ON FUNCTION f() TO a"""
    parts = module.statements(text)
    assert [p.split()[0] for p in parts] == ["CREATE", "CREATE", "CREATE", "COMMENT", "GRANT"]
    assert "END; $$ LANGUAGE" in parts[1] and "'a;b'" in parts[2] and "it''s; fine" in parts[3]


def test_the_signals_agent_gets_only_its_two_tools_and_its_own_servers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GXG_AGENT", "signals")
    job = load_job()
    assert job.ALLOWED == {"telegram.chats.list", "telegram.participants.collect"}  # type: ignore[attr-defined]
    assert job.SUFFIX == "-signals" and job.EMAIL == "signals@t-pilot.agents.gxg.example.com"  # type: ignore[attr-defined]
    rules = json.loads((JOB.parent / "contextforge/unified_pdp.rules.json").read_text("utf-8"))
    signals = next(r for r in rules if r["id"] == "t-pilot.signals")
    assert signals["conditions"] == {"subject.email": job.EMAIL}  # type: ignore[attr-defined]
    assert set(signals["actions"]) == {
        "tools.invoke.telegram-t-pilot-telegram-chats-list",
        "tools.invoke.telegram-t-pilot-telegram-participants-collect",
        "tools.invoke.telegram.chats.list",
        "tools.invoke.telegram.participants.collect",
    }


def test_hermes_gets_telegram_read_and_propose_effects_kb_and_gmail_read_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GXG_AGENT", "hermes")
    job = load_job()
    gateways = {
        "telegram.chats.list": "telegram", "telegram.messages.search": "telegram", "telegram.thread.read": "telegram",
        "telegram.message.propose": "telegram", "effects.status": "approval", "effects.cancel": "approval",
        "kb.documents.search": "kb", "kb.documents.get": "kb", "kb.context.get": "kb",
        "kb.document.propose_create": "kb", "kb.document.propose_update": "kb",  # card 50: KB writes via propose
        "search_threads": "gmail", "get_thread": "gmail", "get_message": "gmail", "list_labels": "gmail",
    }  # fmt: skip
    assert job.ALLOWED == set(gateways) and job.SUFFIX == "-hermes"  # type: ignore[attr-defined]
    assert "telegram.participants.collect" not in job.ALLOWED  # type: ignore[attr-defined]  # no collect, no pii
    gmail_writes = {"create_draft", "update_draft", "trash_message", "trash_thread", "label_message", "create_filter"}
    assert not gmail_writes & job.ALLOWED  # type: ignore[attr-defined]  # Google's server has no send; no write either
    rules = json.loads((JOB.parent / "contextforge/unified_pdp.rules.json").read_text("utf-8"))
    hermes = next(r for r in rules if r["id"] == "t-pilot.hermes")
    assert hermes["conditions"] == {"subject.email": job.EMAIL}  # type: ignore[attr-defined]
    prefixed = {f"tools.invoke.{gw}-t-pilot-{t.replace('.', '-').replace('_', '-')}" for t, gw in gateways.items()}
    original = {"tools.invoke." + t for t, gw in gateways.items() if gw != "gmail"}  # gmail: prefixed names only
    assert set(hermes["actions"]) == prefixed | original
    assert not [a for a in hermes["actions"] if "landing" in a or "bundle" in a or "creative" in a]  # marketer's


def test_the_marketer_gets_only_its_landing_tools_and_its_own_status(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GXG_AGENT", "marketer")
    job = load_job()
    gateways = {
        "landing.catalog.list": "landing",
        "landing.published.search": "landing", "landing.page.propose_publish": "landing", "bundle.pairs.list": "landing",
        "bundle.pair.create": "landing", "creative.image.render": "creative", "effects.status": "approval",
        "bundle.hypotheses.list": "landing", "bundle.hypothesis.create": "landing",  # hypotheses journal (2026-12-19)
        "bundle.hypothesis.update_status": "landing", "bundle.metrics.record": "landing",  # engine-read PostHog metrics
        "signals.pipeline.status": "signals", "signals.sources.list": "signals", "signals.profile.get": "signals",
        "signals.cards.query": "signals", "signals.stats.get": "signals",  # read and collect only (2026-12-19)
    }  # fmt: skip
    assert job.ALLOWED == set(gateways) and job.SUFFIX == "-marketer"  # type: ignore[attr-defined]
    assert job.EMAIL == "marketer@t-pilot.agents.gxg.example.com"  # type: ignore[attr-defined]
    assert "bundle.run.add" not in job.ALLOWED  # type: ignore[attr-defined]  # run results come only from a person
    rules = json.loads((JOB.parent / "contextforge/unified_pdp.rules.json").read_text("utf-8"))
    marketer = next(r for r in rules if r["id"] == "t-pilot.marketer")
    assert marketer["conditions"] == {"subject.email": job.EMAIL}  # type: ignore[attr-defined]
    prefixed = {f"tools.invoke.{gw}-t-pilot-{t.replace('.', '-').replace('_', '-')}" for t, gw in gateways.items()}
    assert set(marketer["actions"]) == prefixed  # prefixed names only: no tool of another gateway with the same name
    assert "tools.invoke.landing-t-pilot-creative-image-render" not in marketer["actions"]  # the creatives engine's own


LANDING_BEARER = "landing-gateway-bearer-MARKER"


def test_the_landing_gateway_is_registered_only_with_its_address(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GXG_LANDING_MCP", raising=False)
    job = load_job()
    assert "landing-t-pilot" not in job.GATEWAYS  # type: ignore[attr-defined]  # off Railway: no default
    assert "auth_token" not in job.gateway_body("kb-t-pilot", "http://kb/mcp", "team")  # type: ignore[attr-defined]
    monkeypatch.setenv("GXG_LANDING_MCP", "https://landing.example.test/mcp")
    monkeypatch.setenv("GXG_LANDING_GATEWAY_TOKEN", LANDING_BEARER)
    job = load_job()
    assert job.GATEWAYS["landing-t-pilot"] == "https://landing.example.test/mcp"  # type: ignore[attr-defined]
    body = job.gateway_body("landing-t-pilot", "https://landing.example.test/mcp", "team")  # type: ignore[attr-defined]
    assert body["auth_type"] == "bearer" and body["auth_token"] == LANDING_BEARER  # tools/list needs the bearer
    assert "auth_token" not in job.gateway_body("kb-t-pilot", "http://kb/mcp", "team")  # type: ignore[attr-defined]


def test_the_landing_gateway_without_its_bearer_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GXG_LANDING_MCP", "https://landing.example.test/mcp")
    monkeypatch.delenv("GXG_LANDING_GATEWAY_TOKEN", raising=False)
    with pytest.raises(SystemExit, match="GXG_LANDING_GATEWAY_TOKEN"):
        load_job()


CREATIVE_BEARER = "creative-gateway-bearer-MARKER"


def test_the_creative_gateway_is_registered_only_with_its_address_and_its_own_bearer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GXG_CREATIVE_MCP", raising=False)
    job = load_job()
    assert "creative-t-pilot" not in job.GATEWAYS  # type: ignore[attr-defined]  # off Railway: no default
    monkeypatch.setenv("GXG_LANDING_MCP", "https://landing.example.test/mcp")
    monkeypatch.setenv("GXG_LANDING_GATEWAY_TOKEN", LANDING_BEARER)
    monkeypatch.setenv("GXG_CREATIVE_MCP", "https://creative.example.test/mcp")
    monkeypatch.setenv("GXG_CREATIVE_GATEWAY_TOKEN", CREATIVE_BEARER)
    job = load_job()
    assert job.GATEWAYS["creative-t-pilot"] == "https://creative.example.test/mcp"  # type: ignore[attr-defined]
    body = job.gateway_body("creative-t-pilot", "https://creative.example.test/mcp", "team")  # type: ignore[attr-defined]
    assert body["auth_type"] == "bearer" and body["auth_token"] == CREATIVE_BEARER
    landing = job.gateway_body("landing-t-pilot", "https://landing.example.test/mcp", "team")  # type: ignore[attr-defined]
    assert landing["auth_token"] == LANDING_BEARER  # each engine gets only its own bearer


def test_the_creative_gateway_without_its_bearer_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GXG_CREATIVE_MCP", "https://creative.example.test/mcp")
    monkeypatch.delenv("GXG_CREATIVE_GATEWAY_TOKEN", raising=False)
    with pytest.raises(SystemExit, match="GXG_CREATIVE_GATEWAY_TOKEN"):
        load_job()


def test_an_api_error_never_carries_the_gateway_bearer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GXG_LANDING_MCP", "https://landing.example.test/mcp")
    monkeypatch.setenv("GXG_LANDING_GATEWAY_TOKEN", LANDING_BEARER)
    job = load_job()
    echo = httpx.MockTransport(lambda req: httpx.Response(422, text=req.content.decode()))  # echoes the body
    api = job.Api("admin-token")  # type: ignore[attr-defined]
    api.http = httpx.Client(base_url="http://cf.test", transport=echo)
    body = job.gateway_body("landing-t-pilot", "https://landing.example.test/mcp", "team")  # type: ignore[attr-defined]
    with pytest.raises(SystemExit) as err:
        api("POST", "/v1/gateways", body)
    assert LANDING_BEARER not in str(err.value) and "***" in str(err.value)


def test_an_unknown_agent_name_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GXG_AGENT", "signal")  # a typo must not get the pilot's tool set
    with pytest.raises(SystemExit, match="unknown agent"):
        load_job()


def test_the_gmail_gateway_is_external_and_only_hermes_may_call_gmail_tools() -> None:
    plugins = (JOB.parent / "contextforge/plugins.yaml").read_text("utf-8")
    assert "'a047ef4f7c2f4fd3b64f76480e7d9270'" in plugins.split("external:")[1].splitlines()[0]
    rules = json.loads((JOB.parent / "contextforge/unified_pdp.rules.json").read_text("utf-8"))
    reads = {"search_threads", "get_thread", "get_message", "list_labels"}
    gmail = {r["id"] for r in rules for a in r["actions"] if "gmail" in a or a.split(".")[-1] in reads}
    assert gmail == {"t-pilot.hermes"}


def test_creative_image_render_is_served_by_the_creatives_engine_only() -> None:
    """Owner decision 2026-12-19: two independent services; the tool name exists in one manifest, so the marketer's
    original-name allowlist can never pick it up from the landing gateway."""
    manifests = JOB.parent / "manifests"
    landing = json.loads((manifests / "landing/gxg-manifest.yaml").read_text("utf-8"))
    creative = json.loads((manifests / "creative/gxg-manifest.yaml").read_text("utf-8"))
    assert creative["connector"] == "creative"
    assert [t["name"] for t in creative["tools"]] == ["creative.image.render"]
    assert creative["tools"][0]["executes_via"] == "creative.image.execute"
    assert "creative.image.render" not in [t["name"] for t in landing["tools"]]
    assert not (manifests / "landing/schemas/creative-image-render.input.json").exists()


def test_the_creatives_engine_reads_files_only_and_has_its_own_vault_names(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GXG_AGENT", "creative-engine")
    job = load_job()
    reads = {"files.objects.list", "files.objects.search", "files.objects.get"}
    assert job.ALLOWED == reads and job.SUFFIX == "-creative-engine"  # type: ignore[attr-defined]
    assert job.EMAIL == "creative-engine@t-pilot.agents.gxg.example.com"  # type: ignore[attr-defined]
    rules = json.loads((JOB.parent / "contextforge/unified_pdp.rules.json").read_text("utf-8"))
    engine = next(r for r in rules if r["id"] == "t-pilot.creative-engine")
    assert engine["conditions"] == {"subject.email": job.EMAIL}  # type: ignore[attr-defined]
    assert set(engine["actions"]) == {f"tools.invoke.files-t-pilot-{t.replace('.', '-')}" for t in reads}
    assert not [r["id"] for r in rules if r["id"] != engine["id"] and any("files-" in a for a in r["actions"])]
    spec = importlib.util.spec_from_file_location("pilot_agent_ce", JOB.parents[2] / "scripts/deploy/pilot_agent.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.PREFIX == "CREATIVE_ENGINE"  # a valid variable name: CREATIVE_ENGINE_AGENT_TOKEN in the vault
    vault = yaml.safe_load((JOB.parent / "services.yaml").read_text("utf-8"))["services"]["pilot-agent"]
    assert "CREATIVE_ENGINE_AGENT_TOKEN" in vault["secrets"] and "CREATIVE_ENGINE_AGENT_IDS" in vault["owner_env"]


SIGNALS_READ = {
    "signals.pipeline.status", "signals.sources.list", "signals.profile.get", "signals.cards.query",
    "signals.stats.get",
}  # fmt: skip
SIGNALS_OPERATOR_READ = {"signals.search_plan.get", "signals.entities.get"}  # operators only (2026-12-20)
SIGNALS_OPERATOR = SIGNALS_READ | SIGNALS_OPERATOR_READ | {
    "signals.lease.acquire", "signals.lease.release", "signals.pipeline.set", "signals.profile.propose",
    "signals.search_plan.propose_variant", "signals.enrichment.request",
}  # fmt: skip
APIFY_DISCOVERY = {"search-actors", "fetch-actor-details"}
APIFY_RUNS = {"call-actor", "get-actor-run", "get-actor-run-list", "get-dataset-items", "abort-actor-run"}


def _rule(agent: str) -> dict[str, Any]:
    rules = json.loads((JOB.parent / "contextforge/unified_pdp.rules.json").read_text("utf-8"))
    rule: dict[str, Any] = next(r for r in rules if r["id"] == f"t-pilot.{agent}")
    assert rule["conditions"] == {"subject.email": f"{agent}@t-pilot.agents.gxg.example.com"}
    return rule


def _prefixed(gateway: str, tools: set[str]) -> set[str]:
    return {f"tools.invoke.{gateway}-t-pilot-{t.replace('.', '-').replace('_', '-')}" for t in tools}


@pytest.mark.parametrize("agent", ["signals-agent-claude", "signals-agent-codex"])
def test_the_signals_pipeline_agents_have_the_same_tools_and_no_apify_run(
    monkeypatch: pytest.MonkeyPatch, agent: str
) -> None:
    """Design agent-pipeline-v1 section 15.1: two principals, one role, same rights; Apify discovery is read-only."""
    monkeypatch.setenv("GXG_AGENT", agent)
    job = load_job()
    assert job.ALLOWED == SIGNALS_OPERATOR | APIFY_DISCOVERY  # type: ignore[attr-defined]
    assert job.SUFFIX == f"-{agent}"  # type: ignore[attr-defined]
    assert set(_rule(agent)["actions"]) == _prefixed("signals", SIGNALS_OPERATOR) | _prefixed("apify", APIFY_DISCOVERY)
    assert not APIFY_RUNS & job.ALLOWED  # type: ignore[attr-defined]


def test_only_the_signals_module_may_run_apify_actors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GXG_AGENT", "signals-service")
    job = load_job()
    assert job.ALLOWED == APIFY_RUNS  # type: ignore[attr-defined]
    assert set(_rule("signals-service")["actions"]) == _prefixed("apify-signals", APIFY_RUNS)
    rules = json.loads((JOB.parent / "contextforge/unified_pdp.rules.json").read_text("utf-8"))
    runners = {
        r["id"] for r in rules for a in r["actions"] if "apify-signals-" in a or a.split("-t-pilot-")[-1] in APIFY_RUNS
    }
    assert runners == {"t-pilot.signals-service"}
    spec = importlib.util.spec_from_file_location("pa_sig", JOB.parents[2] / "scripts/deploy/pilot_agent.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.PREFIX == "SIGNALS_SERVICE"
    vault = yaml.safe_load((JOB.parent / "services.yaml").read_text("utf-8"))["services"]["pilot-agent"]
    for name in ("SIGNALS_AGENT_CLAUDE", "SIGNALS_AGENT_CODEX", "SIGNALS_SERVICE"):
        assert f"{name}_AGENT_TOKEN" in vault["secrets"] and f"{name}_AGENT_IDS" in vault["owner_env"]
    assert "APIFY_SIGNALS_TOKEN" not in vault["secrets"]  # set by the owner after the paid-probe yes, never generated


APIFY_BEARER = "apify-bearer-MARKER"


def test_no_signals_or_apify_run_gateway_until_their_switches_are_set(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("GXG_SIGNALS_MCP", "GXG_APIFY_SIGNALS_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    job = load_job()
    assert "signals-t-pilot" not in job.GATEWAYS and "apify-signals-t-pilot" not in job.GATEWAYS  # type: ignore[attr-defined]
    assert set(job.GATEWAYS["apify-t-pilot"].split("tools=", 1)[1].split(",")).isdisjoint(APIFY_RUNS)  # type: ignore[attr-defined]


def test_the_apify_run_gateway_carries_only_the_run_tools_and_the_token_as_its_bearer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GXG_SIGNALS_MCP", "https://signals.example.test/mcp")
    monkeypatch.setenv("GXG_APIFY_SIGNALS_TOKEN", APIFY_BEARER)
    job = load_job()
    assert job.GATEWAYS["signals-t-pilot"] == "https://signals.example.test/mcp"  # type: ignore[attr-defined]
    assert "signals-t-pilot" not in job.GATEWAY_AUTH  # type: ignore[attr-defined]  # the module checks X-GxG-Identity
    url = job.GATEWAYS["apify-signals-t-pilot"]  # type: ignore[attr-defined]
    assert job.urlsplit(url).hostname == "mcp.apify.com"  # type: ignore[attr-defined]
    assert set(url.split("tools=", 1)[1].split(",")) == APIFY_RUNS
    body = job.gateway_body("apify-signals-t-pilot", url, "team")  # type: ignore[attr-defined]
    assert body["auth_type"] == "bearer" and body["auth_token"] == APIFY_BEARER
    assert "auth_token" not in job.gateway_body("apify-t-pilot", job.GATEWAYS["apify-t-pilot"], "team")  # type: ignore[attr-defined]


def test_the_setup_passes_the_apify_token_as_a_reference_only_on_the_switch(monkeypatch: pytest.MonkeyPatch) -> None:
    def load() -> object:
        spec = importlib.util.spec_from_file_location("pa_switch", JOB.parents[2] / "scripts/deploy/pilot_agent.py")
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    monkeypatch.delenv("GXG_APIFY_SIGNALS", raising=False)
    assert load().APIFY_SIGNALS_VARS == {}  # type: ignore[attr-defined]
    monkeypatch.setenv("GXG_APIFY_SIGNALS", "1")
    assert load().APIFY_SIGNALS_VARS == {"GXG_APIFY_SIGNALS_TOKEN": "${{pilot-agent.APIFY_SIGNALS_TOKEN}}"}  # type: ignore[attr-defined]


def test_the_signals_manifest_is_the_module_copy() -> None:
    manifest = yaml.safe_load((JOB.parent / "manifests/signals/gxg-manifest.yaml").read_text("utf-8"))
    assert manifest["connector"] == "signals"
    # profile.propose_activation is an effect the owner approves; no agent is granted it.
    assert {t["name"] for t in manifest["tools"]} == SIGNALS_OPERATOR | {"signals.profile.propose_activation"}
    reads = {t["name"] for t in manifest["tools"] if t["effect_class"] == "read"}
    assert reads == SIGNALS_READ | SIGNALS_OPERATOR_READ  # the marketer gets SIGNALS_READ; the rest are writes
    assert {t["action"] for t in manifest["tools"] if t["effect_class"] == "write_reversible"} == {"write"}
    high_risk = {t["name"] for t in manifest["tools"] if t["effect_class"] == "high_risk"}
    assert high_risk == {"signals.profile.propose_activation"}
    for t in manifest["tools"]:
        assert (JOB.parent / "manifests/signals" / t["input_schema"]).is_file()


def test_oscar_gets_only_kb_search_and_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GXG_AGENT", "oscar")
    job = load_job()
    found = vars(job)
    allowed, suffix, email = found["ALLOWED"], found["SUFFIX"], found["EMAIL"]
    tools = {"kb.documents.search", "kb.documents.get", "kb.context.get"}
    assert allowed == tools and suffix == "-oscar"
    assert email == "oscar@t-pilot.agents.gxg.example.com"
    rules = json.loads((JOB.parent / "contextforge/unified_pdp.rules.json").read_text("utf-8"))
    oscar = next(r for r in rules if r["id"] == "t-pilot.oscar")
    assert oscar["conditions"] == {"subject.email": email}
    assert set(oscar["actions"]) == {f"tools.invoke.kb-t-pilot-{t.replace('.', '-')}" for t in tools}
    assert not [a for a in oscar["actions"] if "propose" in a]  # read only: no KB writes
