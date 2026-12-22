"""The Hub services on hermes-eu-01 (landing, creative): registry and identity-map structure, and the rollout fill."""

from __future__ import annotations

import base64
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from scripts.deploy import offrail_fill as of
from scripts.deploy import pilot_bundle as pb

ROOT = Path(__file__).resolve().parents[2]
VALUES = {
    "landing_key": "ed25519:" + base64.urlsafe_b64encode(b"L" * 32).decode().rstrip("="),
    "creative_key": "ed25519:" + base64.urlsafe_b64encode(b"C" * 32).decode().rstrip("="),
    "landing_gateway": "a" * 32,
    "creative_gateway": "b" * 32,
}


def registry(root: Path) -> dict[str, dict]:
    doc = yaml.safe_load((root / "policies/pilot/platform/registry.yaml").read_text("utf-8"))
    return {s["id"]: s for s in doc["services"]}


def connectors(root: Path) -> dict[str, str]:
    doc = yaml.safe_load((root / "deploy/railway/contextforge/plugins.yaml").read_text("utf-8"))
    return next(p for p in doc["plugins"] if p["name"] == "GxgIdentity")["config"]["connectors"]


# The values filled at the hermes-eu-01 rollout (public keys of step 3a, gateway ids of step 6).
FILLED = {
    "landing_key": "ed25519:NBj-tUpP7VrjQXE00GgS_61yQKYNK8XuyT3Apwzy2Hg",
    "creative_key": "ed25519:RbENt5woe08y9Zsno-b3OZhjR5GoNBkgt7yzrqdLIiw",
    "landing_gateway": "5fae62e961bc4593991fd90857f60ef6",
    "creative_gateway": "7830acea941d459dac3d302d71303e05",
}


def copy(tmp: Path) -> Path:
    """A copy of the repository files with the rollout values turned back into markers, as before the fill."""
    for rel in ("policies", "deploy/railway/contextforge", "deploy/railway/manifests"):
        shutil.copytree(ROOT / rel, tmp / rel)
    for name, (path, marker, _) in of.MARKERS.items():
        target = tmp / path.relative_to(ROOT)
        text = target.read_text("utf-8")
        assert text.count(FILLED[name]) == 1
        target.write_text(text.replace(FILLED[name], marker), "utf-8")
    return tmp


def test_engines_execute_on_their_edge_names_with_the_filled_keys() -> None:
    reg = registry(ROOT)
    assert reg["landing"]["internal_url"] == "https://landing-engine.railway.internal:8081"
    assert reg["creative"]["internal_url"] == "https://creative-engine.railway.internal:8081"
    for sid, name in (("landing", "landing_key"), ("creative", "creative_key")):
        assert reg[sid]["public_keys"] == [FILLED[name]]
        assert reg[sid]["tenants"] == ["t-pilot"] and reg[sid]["kind"] == "connector"
    assert set(pb.OFF_RAILWAY) == {"landing", "creative"}


def test_identity_map_names_each_new_gateway_once() -> None:
    audiences = connectors(ROOT)
    assert audiences[FILLED["landing_gateway"]] == "landing"
    assert audiences[FILLED["creative_gateway"]] == "creative"
    assert not any("ROLLOUT" in k for k in audiences)
    assert sorted(audiences.values()) == ["approval-mcp", "creative", "kb", "landing", "signals", "telegram"]


def test_fill_writes_the_rollout_values_once_and_the_bundle_builds(tmp_path: Path) -> None:
    root = copy(tmp_path)
    of.fill(VALUES, root)
    reg = registry(root)
    assert reg["landing"]["public_keys"] == [VALUES["landing_key"]]
    assert reg["creative"]["public_keys"] == [VALUES["creative_key"]]
    audiences = connectors(root)
    assert audiences["a" * 32] == "landing" and audiences["b" * 32] == "creative"
    assert not any("ROLLOUT" in k for k in audiences)
    with pytest.raises(SystemExit, match="already filled"):
        of.fill(VALUES, root)
    seed = base64.urlsafe_b64encode(b"s" * 32).decode().rstrip("=")
    manifests = sorted((root / "deploy/railway/manifests").glob("*/gxg-manifest.yaml"))
    build = ["build", str(root / "policies/pilot"), "--out", str(tmp_path / "b"), "--bundle-version", "0" * 40]
    built = subprocess.run(
        [sys.executable, "-m", "gxg_policy.cli", *build, *[a for f in manifests for a in ("--manifest", str(f))]],
        env={**os.environ, pb.SIGNING_VAR: seed, "GXG_BUNDLE_KID": pb.KID},
        capture_output=True,
        text=True,
        check=False,
    )
    assert built.returncode == 0, built.stdout + built.stderr
    assert VALUES["landing_key"] in (tmp_path / "b/grants-bundle.json").read_text("utf-8")


@pytest.mark.parametrize(
    ("name", "bad"),
    [("landing_key", "ed25519:short"), ("creative_gateway", "ROLLOUT" + "0" * 25), ("landing_gateway", "A" * 32)],
)
def test_fill_refuses_malformed_values_and_changes_nothing(tmp_path: Path, name: str, bad: str) -> None:
    root = copy(tmp_path)
    before = (root / "policies/pilot/platform/registry.yaml").read_text("utf-8")
    with pytest.raises(SystemExit):
        of.fill({**VALUES, name: bad}, root)
    assert (root / "policies/pilot/platform/registry.yaml").read_text("utf-8") == before
