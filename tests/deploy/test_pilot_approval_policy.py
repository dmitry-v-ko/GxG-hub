"""The pilot's approval policy (owner decisions 2026-12-02, 2026-12-19): Hermes sends to the owner's two own chats
without a human, at most 30 per hour; the public group «Serbia IT Jobs» needs a human (Hermes reads mail since
2026-12-19); the 31st proposal is rate_limited before any intent; everyone and everything else needs a human."""

from __future__ import annotations

from pathlib import Path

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
