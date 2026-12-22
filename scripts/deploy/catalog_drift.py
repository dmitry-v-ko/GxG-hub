#!/usr/bin/env python3
"""Name check and drift report of the Hub catalog (docs/specs/catalog-v1.md, CAT-02 and the read-only part of CAT-04).

Compares what Git says the Hub registers for a tenant with what ContextForge holds, and prints one line per finding.
It never writes to ContextForge.

    uv run python scripts/deploy/catalog_drift.py --names                  # CAT-02 on Git alone (CI)
    uv run python scripts/deploy/catalog_drift.py --ssh root@217.217.235.160   # live report, read-only SQL
    uv run python scripts/deploy/catalog_drift.py --live state.json        # report on a saved live state

Exit code: 0 no finding, 1 findings, 2 usage or read error.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
SETUP = ROOT / "deploy/railway/pilot_agent_job.py"
# Gateways registered by hand in the operator UI, not by pilot_agent_job.py (docs/runbooks/gmail-hermes.md).
HAND_REGISTERED = frozenset({"gmail"})
# The pilot agent keeps the bare names vs-<prefix>-<tenant> (pilot_agent_job.py SUFFIX).
BARE_AGENT = "pilot"
CF_DB = "hub-contextforge-db-1"
LIVE_SQL = """
select json_build_object(
  'gateways', (select coalesce(json_agg(json_build_object(
      'name', g.name, 'team', t.name, 'visibility', g.visibility, 'enabled', g.enabled,
      'description', g.description, 'tags', g.tags) order by g.name), '[]')
    from gateways g left join email_teams t on t.id = g.team_id),
  'servers', (select coalesce(json_agg(json_build_object(
      'name', s.name, 'team', t.name, 'visibility', s.visibility, 'enabled', s.enabled,
      'description', s.description, 'tags', s.tags) order by s.name), '[]')
    from servers s left join email_teams t on t.id = s.team_id));
"""


@dataclass(frozen=True)
class Finding:
    kind: str
    name: str
    detail: str

    def line(self) -> str:
        return f"{self.kind:<20} {self.name:<45} {self.detail}"


def gateway_prefixes() -> frozenset[str]:
    """Gateway prefixes the Hub registers: the f"<prefix>-{TENANT}" names in pilot_agent_job.py plus HAND_REGISTERED."""
    text = SETUP.read_text(encoding="utf-8")
    return frozenset(re.findall(r'f"([a-z][a-z0-9-]*)-\{TENANT\}"', text)) | HAND_REGISTERED


def setup_agent_names() -> frozenset[str]:
    """Keys of AGENT_ALLOWED in pilot_agent_job.py: the agents setup builds virtual servers for (besides the pilot)."""
    for node in ast.walk(ast.parse(SETUP.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "AGENT_ALLOWED" for t in node.targets
        ):
            if isinstance(node.value, ast.Dict):
                return frozenset(
                    k.value for k in node.value.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)
                )
    raise RuntimeError("AGENT_ALLOWED not found in pilot_agent_job.py")


def tenant_agents(tenant: str) -> frozenset[str]:
    """Agent names of the tenant: agent:<tenant>:<name> in policies/pilot/tenants/<tenant>.yaml."""
    doc = yaml.safe_load((ROOT / f"policies/pilot/tenants/{tenant}.yaml").read_text(encoding="utf-8"))
    prefix = f"agent:{tenant}:"
    return frozenset(a["id"][len(prefix) :] for a in doc["principals"]["agents"] if a["id"].startswith(prefix))


def split_server(name: str, tenant: str, prefixes: frozenset[str]) -> tuple[str, str] | None:
    """vs-<prefix>-<tenant>[-<agent>] -> (prefix, agent); the longest matching prefix wins (apify-signals over apify)."""
    for prefix in sorted(prefixes, key=len, reverse=True):
        head = f"vs-{prefix}-{tenant}"
        if name == head:
            return prefix, BARE_AGENT
        if name.startswith(head + "-"):
            return prefix, name[len(head) + 1 :]
    return None


def check_names(tenant: str, prefixes: frozenset[str], agents: frozenset[str]) -> list[Finding]:
    """CAT-02 on Git alone: every prefix has a card and a well-formed name, every agent of the setup is a tenant agent."""
    out = []
    cards = set(yaml.safe_load((ROOT / "catalog/upstream-cards.yaml").read_text(encoding="utf-8")))
    for path in sorted((ROOT / "deploy/railway/manifests").glob("*/gxg-manifest.yaml")):
        cards.add(yaml.safe_load(path.read_text(encoding="utf-8"))["connector"])
    for prefix in sorted(prefixes):
        if not re.fullmatch(r"[a-z][a-z0-9]*(-[a-z0-9]+)*", prefix):
            out.append(Finding("bad-name", f"{prefix}-{tenant}", "prefix is not lowercase words joined by '-'"))
        if prefix not in cards:
            out.append(Finding("no-card", f"{prefix}-{tenant}", "no card in a manifest or catalog/upstream-cards.yaml"))
    setup_agents = setup_agent_names()
    for agent in sorted(setup_agents - agents - {BARE_AGENT}):
        out.append(Finding("unknown-agent", agent, f"has tools in pilot_agent_job.py but is not an agent of {tenant}"))
    return out


def drift(live: dict[str, Any], tenant: str, prefixes: frozenset[str], agents: frozenset[str]) -> list[Finding]:
    """CAT-04, read-only: differences between Git and the live ContextForge state of one tenant."""
    out = []
    expected = {f"{p}-{tenant}" for p in prefixes}
    gateways = {g["name"]: g for g in live["gateways"]}
    for name in sorted(expected - set(gateways)):
        out.append(Finding("missing-gateway", name, "in Git, not in ContextForge"))
    for name in sorted(set(gateways) - expected):
        out.append(Finding("extra-gateway", name, "in ContextForge, not in Git"))
    for srv in live["servers"]:
        parts = split_server(srv["name"], tenant, prefixes)
        if parts is None:
            out.append(Finding("bad-name", srv["name"], f"not vs-<prefix>-{tenant}[-<agent>] with a known prefix"))
        elif parts[1] not in agents:
            out.append(Finding("unknown-agent", srv["name"], f"agent '{parts[1]}' is not an agent of {tenant}"))
    for item in [*live["gateways"], *live["servers"]]:
        name = item["name"]
        if item.get("team") != tenant:
            out.append(Finding("wrong-team", name, f"team {item.get('team')!r}, expected {tenant!r}"))
        if item.get("visibility") != "team":
            out.append(Finding("wrong-visibility", name, f"visibility {item.get('visibility')!r}, expected 'team'"))
        if not item.get("enabled", False):
            out.append(Finding("disabled", name, "disabled in ContextForge"))
    return out


def without_catalog_data(live: dict[str, Any]) -> list[str]:
    """Names with no description or no tags: expected until the sync (CAT-03) runs, so reported, not a finding."""
    items = [*live["gateways"], *live["servers"]]
    return [i["name"] for i in items if not (i.get("description") or "").strip() or not i.get("tags")]


def read_live_ssh(host: str) -> dict[str, Any]:
    """The live state by one read-only SELECT inside the ContextForge database container on the server."""
    psql = 'psql -U "${POSTGRES_USER:-postgres}" -d "${POSTGRES_DB:-postgres}" -At -v ON_ERROR_STOP=1'
    cmd = ["ssh", "-o", "BatchMode=yes", host, f"docker exec -i {CF_DB} sh -c '{psql}'"]
    done = subprocess.run(cmd, input=LIVE_SQL, capture_output=True, text=True, timeout=60, check=False)  # noqa: S603
    if done.returncode != 0:
        raise RuntimeError(done.stderr.strip() or f"ssh exited {done.returncode}")
    state: dict[str, Any] = json.loads(done.stdout)
    return state


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tenant", default="t-pilot")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--names", action="store_true", help="CAT-02 on Git alone")
    source.add_argument("--ssh", metavar="HOST", help="read the live state over ssh (read-only)")
    source.add_argument("--live", type=Path, metavar="JSON", help="a saved live state")
    parser.add_argument("--save", type=Path, metavar="JSON", help="also write the live state read over ssh")
    args = parser.parse_args(argv)

    prefixes, agents = gateway_prefixes(), tenant_agents(args.tenant)
    findings = check_names(args.tenant, prefixes, agents)
    if not args.names:
        try:
            live = read_live_ssh(args.ssh) if args.ssh else json.loads(args.live.read_text(encoding="utf-8"))
        except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
            print(f"catalog_drift: cannot read the live state: {exc}", file=sys.stderr)
            return 2
        if args.save:
            args.save.write_text(json.dumps(live, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        findings += drift(live, args.tenant, prefixes, agents)
        print(f"live: {len(live['gateways'])} gateways, {len(live['servers'])} virtual servers")
        bare = without_catalog_data(live)
        print(
            f"without description or tags (until the sync, CAT-03): {len(bare)} of {len(live['gateways']) + len(live['servers'])}"
        )
    for f in findings:
        print(f.line())
    print(f"{len(findings)} finding(s)")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
