"""The pilot's approval policy (owner decisions 2026-12-02, 2026-12-19): Hermes sends to the owner's two own chats
without a human, at most 30 per hour; the public group «Serbia IT Jobs» needs a human (Hermes reads mail since
2026-12-19); the 31st proposal is rate_limited before any intent; everyone and everything else needs a human.
reVerse bundles (owner 2026-12-19, principal agent:t-pilot:marketer, not Hermes): every landing publication needs a
person; pairs and renders do not; the marketer never records a run (results come only from a person). Creatives come
from the separate creatives engine (connector creative, owner 2026-12-19)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from gxg_approval import policy, quotas

ROOT = Path(__file__).resolve().parents[2]
DOC = yaml.safe_load((ROOT / "policies/pilot/approval/t-pilot.yaml").read_text("utf-8"))
GRANTS = yaml.safe_load((ROOT / "policies/pilot/tenants/t-pilot.yaml").read_text("utf-8"))
PROPOSE = "telegram.message.propose"
HERMES, PILOT = "agent:t-pilot:hermes", "agent:t-pilot:pilot"
PUBLIC_GROUP = "telegram:tg-pilot/chat/tgc1_-xrk033uuz8qNKNE96ys5EKooJvWXVon"  # «Serbia IT Jobs [RU/UA/ENG]»


def decide(requester: str, resource: str, used: int = 0) -> policy.Outcome:
    req = policy.Request(PROPOSE, "external_effect", resource, requester)
    return policy.evaluate(DOC, {}, req, lambda _rule: (used, used))


def hermes_chats() -> list[str]:
    return next(g["resources"] for g in GRANTS["grants"] if g["id"] == "tg-hermes-propose")


def test_hermes_sends_without_a_human_only_in_the_owners_own_chats() -> None:
    rule = next(r for r in DOC["rules"] if r["id"] == "tg-propose-hermes-auto")
    own = [c for c in hermes_chats() if c != PUBLIC_GROUP]
    assert PUBLIC_GROUP in hermes_chats() and len(own) == 2
    assert sorted(rule["match"]["resources"]) == sorted(own)  # auto only where it may propose, never the public group
    for chat in own:
        assert decide(HERMES, chat).mode == "auto"


def test_hermes_needs_a_human_in_the_public_group() -> None:
    assert decide(HERMES, PUBLIC_GROUP).mode == "human"


def test_everything_else_needs_a_human() -> None:
    chat = hermes_chats()[0]
    assert decide(PILOT, chat).mode == "human"  # the pilot agent: as before
    assert decide(HERMES, "telegram:tg-pilot/chat/tgc1_other").mode == "human"  # not auto (the grant refuses it anyway)
    assert decide("agent:t-pilot:signals", chat).mode == "human"  # the default for a new requester
    assert decide(HERMES, chat, used=30).mode == "human"  # past the auto limit: a person, never more auto


def test_the_31st_proposal_of_an_hour_is_rate_limited_before_any_intent() -> None:
    assert quotas.exceeded(DOC["quotas"], quotas.Counts(29, 600.0, 0, 0)) is None
    hit = quotas.exceeded(DOC["quotas"], quotas.Counts(30, 600.0, 0, 0))
    assert hit is not None and hit[0] == "propose_per_requester_per_hour" and hit[1] >= 1


REVERSE = "landing:landing-pilot/client/reverse"
CREATIVE = "creative:creative-pilot/client/reverse"
MARKETER = "agent:t-pilot:marketer"  # Hermes' working profile `marketer` (owner 2026-12-19)


def test_reverse_marketer_publishes_landings_without_a_human_others_need_one() -> None:
    # Owner 2026-12-23: the reVerse marketer publishes at once; any other requester keeps the external_effect default.
    req = policy.Request("landing.page.propose_publish", "external_effect", REVERSE, MARKETER)
    assert policy.evaluate(DOC, {}, req, lambda _rule: (0, 0)).mode == "auto"
    other = policy.Request("landing.page.propose_publish", "external_effect", REVERSE, PILOT)
    assert policy.evaluate(DOC, {}, other, lambda _rule: (0, 0)).mode == "human"
    elsewhere = policy.Request("landing.page.propose_publish", "external_effect", "landing:landing-pilot/client/other", MARKETER)
    assert policy.evaluate(DOC, {}, elsewhere, lambda _rule: (0, 0)).mode == "human"


@pytest.mark.parametrize(
    ("tool", "rid"),
    [
        ("bundle.pair.create", REVERSE),
        ("bundle.hypothesis.create", REVERSE),
        ("bundle.hypothesis.update_status", REVERSE),
        ("bundle.metrics.record", REVERSE),  # numbers are read by the engine from PostHog, never typed (2026-12-19)
        ("creative.image.render", CREATIVE),
    ],
)
def test_marketer_bundle_writes_run_without_a_human(tool: str, rid: str) -> None:
    req = policy.Request(tool, "write_reversible", rid, MARKETER)
    assert policy.evaluate(DOC, {}, req, lambda _rule: (0, 0)).mode == "not_required"


def test_the_marketer_never_records_a_run_but_other_principals_may() -> None:
    req = policy.Request("bundle.run.add", "write_reversible", REVERSE, MARKETER)
    assert policy.evaluate(DOC, {}, req, lambda _rule: (0, 0)).mode is None  # deny: no intent is stored
    other = policy.Request("bundle.run.add", "write_reversible", REVERSE, PILOT)
    assert policy.evaluate(DOC, {}, other, lambda _rule: (0, 0)).mode == "not_required"


def test_landing_rights_belong_to_the_marketer_only() -> None:
    landing = [g for g in GRANTS["grants"] if any(r.startswith("landing:") for r in g["resources"])]
    assert {g["id"] for g in landing} == {"landing-marketer-read", "landing-marketer-propose"}
    for g in landing:
        assert g["subjects"] == [MARKETER] and g["resources"] == [REVERSE]  # the client reverse only
    marketer = [g for g in GRANTS["grants"] if MARKETER in g["subjects"]]
    creative = [g for g in GRANTS["grants"] if any(r.startswith("creative:") for r in g["resources"])]
    signals = [g for g in GRANTS["grants"] if g["id"] in ("signals-marketer-read", "signals-marketer-collect")]
    assert marketer == landing + creative + signals  # no Telegram, KB or anything else


def test_creative_rights_belong_to_the_marketer_only_on_reverse() -> None:
    creative = [g for g in GRANTS["grants"] if any(r.startswith("creative:") for r in g["resources"])]
    assert {g["id"]: g["actions"] for g in creative} == {
        "creative-marketer-read": ["read"],
        "creative-marketer-propose": ["propose"],
    }
    for g in creative:
        assert g["subjects"] == [MARKETER] and g["resources"] == [CREATIVE]
    assert {"id": "creative-pilot", "domain": "creative"}.items() <= next(
        c for c in GRANTS["connections"] if c["id"] == "creative-pilot"
    ).items()


def test_the_creatives_engine_reads_only_the_reverse_profile_space() -> None:
    engine = "agent:t-pilot:creative-engine"
    assert {"id": engine} in GRANTS["principals"]["agents"]
    mine = [g for g in GRANTS["grants"] if engine in g["subjects"]]
    assert [(g["id"], g["subjects"], g["actions"], g["resources"]) for g in mine] == [
        ("files-creative-engine-read", [engine], ["read"], ["files:files-pilot/space/profile-reverse"])
    ]  # read only, one space, no mask: a neighbouring client's profile space is not covered
    files = [g for g in GRANTS["grants"] if any(r.startswith("files:") for r in g["resources"])]
    assert files == mine
    assert {"id": "files-pilot", "domain": "files"}.items() <= next(
        c for c in GRANTS["connections"] if c["id"] == "files-pilot"
    ).items()


SIGNALS = "signals:signals-pilot/pipeline/main"
PROFILES = "signals:signals-pilot/profile/*"
OPERATORS = ["agent:t-pilot:signals-agent-claude", "agent:t-pilot:signals-agent-codex"]


def test_the_signals_pipeline_agents_share_one_role_and_workers_only_read() -> None:
    assert GRANTS["groups"]["signals-pipeline-operator"] == OPERATORS
    signals = {g["id"]: g for g in GRANTS["grants"] if any(r.startswith("signals:") for r in g["resources"])}
    assert {k: (g["subjects"], g["actions"], g["resources"]) for k, g in signals.items()} == {
        "signals-operator-read": (["group:signals-pipeline-operator"], ["read"], [SIGNALS, PROFILES]),
        "signals-operator-collect": (["group:signals-pipeline-operator"], ["collect"], [PROFILES]),
        "signals-operator-write": (["group:signals-pipeline-operator"], ["write"], [SIGNALS, PROFILES]),
        "signals-marketer-read": ([MARKETER], ["read"], [SIGNALS, PROFILES]),
        "signals-marketer-collect": ([MARKETER], ["collect"], [PROFILES]),
    }
    module = "agent:t-pilot:signals-service"
    assert {"id": module} in GRANTS["principals"]["agents"]
    assert not [g for g in GRANTS["grants"] if module in g["subjects"]]  # its only right is the PDP rule on Apify runs
    assert {"id": "signals-pilot", "domain": "signals"}.items() <= next(
        c for c in GRANTS["connections"] if c["id"] == "signals-pilot"
    ).items()
