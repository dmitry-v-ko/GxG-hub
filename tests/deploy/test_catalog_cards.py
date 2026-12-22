"""Catalog cards (docs/specs/catalog-v1.md, CAT-01, AC-CAT-01): every deployed server has a card for people."""

import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[2]
CARD = Draft202012Validator(json.loads((ROOT / "schemas/gxg-manifest.schema.json").read_text())["properties"]["card"])
DEPLOYED = sorted((ROOT / "deploy/railway/manifests").glob("*/gxg-manifest.yaml"))
CONNECTORS = sorted((ROOT / "connectors").glob("*/gxg-manifest.yaml"))
UPSTREAM = yaml.safe_load((ROOT / "catalog/upstream-cards.yaml").read_text(encoding="utf-8"))
# Registered by hand in the operator UI, not by pilot_agent_job.py (docs/runbooks/gmail-hermes.md).
HAND_REGISTERED = {"gmail"}


def load(path: Path) -> Any:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def registered_prefixes() -> set[str]:
    """Gateway prefixes that setup registers: the f"<prefix>-{TENANT}" names in pilot_agent_job.py (CAT-02)."""
    text = (ROOT / "deploy/railway/pilot_agent_job.py").read_text(encoding="utf-8")
    return set(re.findall(r'f"([a-z][a-z0-9-]*)-\{TENANT\}"', text)) | HAND_REGISTERED


@pytest.mark.parametrize("path", DEPLOYED + CONNECTORS, ids=lambda p: str(p.relative_to(ROOT)))
def test_every_manifest_has_a_card(path: Path) -> None:
    card = load(path).get("card")
    assert card is not None, f"{path.relative_to(ROOT)}: no card (CAT-01)"
    assert not list(CARD.iter_errors(card))


@pytest.mark.parametrize("prefix", sorted(UPSTREAM))
def test_upstream_cards_are_valid(prefix: str) -> None:
    assert re.fullmatch(r"[a-z][a-z0-9-]*", prefix)
    assert not list(CARD.iter_errors(UPSTREAM[prefix]))


def test_every_registered_gateway_has_a_card() -> None:
    with_manifest = {load(p)["connector"] for p in DEPLOYED}
    assert not with_manifest & set(UPSTREAM), "a server with a manifest keeps its card there, not in upstream-cards"
    prefixes = registered_prefixes()
    assert {"kb", "telegram", "approval", "apify"} <= prefixes, (
        "pilot_agent_job.py gateway names changed; update the test"
    )
    assert prefixes - with_manifest - set(UPSTREAM) == set()


def test_a_card_without_a_field_is_rejected() -> None:
    assert list(CARD.iter_errors({"title": "x", "summary": "y", "status": "active"}))
    assert list(CARD.iter_errors({"title": "x", "summary": "y", "data": "z", "status": "unknown"}))
