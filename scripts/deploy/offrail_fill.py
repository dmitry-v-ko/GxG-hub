#!/usr/bin/env python3
"""Fill the rollout values of the Hub services on hermes-eu-01 (landing and creatives engines) into this repository.

    python scripts/deploy/offrail_fill.py --landing-key ed25519:<43> --creative-key ed25519:<43> \
        --landing-gateway <32 hex> --creative-gateway <32 hex>

The keys are the service public keys `engines/init-secrets.sh` printed on the server (public, never the private key);
the gateway ids are those of landing-t-pilot and creative-t-pilot that the marketer setup printed. Each value replaces
its ROLLOUT marker in policies/pilot/platform/registry.yaml and deploy/railway/contextforge/plugins.yaml once; a file
that no longer holds the marker is refused, so a second run cannot overwrite a filled value. Prints names only.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / "policies/pilot/platform/registry.yaml"
PLUGINS = ROOT / "deploy/railway/contextforge/plugins.yaml"
MARKERS = {  # option -> (file, marker, value pattern)
    "landing_key": (REGISTRY, "ed25519:ROLLOUT_landing_service_public_key_from_vds", r"ed25519:[A-Za-z0-9_-]{43}"),
    "creative_key": (REGISTRY, "ed25519:ROLLOUT_creative_service_public_key_fromvds", r"ed25519:[A-Za-z0-9_-]{43}"),
    "landing_gateway": (PLUGINS, "ROLLOUT_landing_gateway_id", r"[0-9a-f]{32}"),
    "creative_gateway": (PLUGINS, "ROLLOUT_creative_gateway_id", r"[0-9a-f]{32}"),
}


def fill(values: dict[str, str], root: Path = ROOT) -> None:
    texts: dict[Path, str] = {}
    for name, (path, marker, pattern) in MARKERS.items():
        value = values[name]
        if not re.fullmatch(pattern, value) or "ROLLOUT" in value:
            raise SystemExit(f"--{name.replace('_', '-')}: expected {pattern}")
        target = root / path.relative_to(ROOT)
        text = texts.get(target) or target.read_text("utf-8")
        if text.count(marker) != 1:
            raise SystemExit(f"{target.relative_to(root)}: marker for {name} not found once (already filled?)")
        texts[target] = text.replace(marker, value)
    if len(set(values.values())) != len(values):
        raise SystemExit("every value must be distinct")
    for target, text in texts.items():
        target.write_text(text, "utf-8")
        print(f"filled {target.relative_to(root)}")


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for name in MARKERS:
        p.add_argument("--" + name.replace("_", "-"), required=True, dest=name)
    fill(vars(p.parse_args(argv)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
