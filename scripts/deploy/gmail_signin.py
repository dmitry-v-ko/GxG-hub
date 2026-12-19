#!/usr/bin/env python3
"""Google sign-in for Hermes's Gmail through the Hub (docs/runbooks/gmail-hermes.md).

    python scripts/deploy/gmail_signin.py start   # prints the Google link, serves the browser binding on localhost
    python scripts/deploy/gmail_signin.py status  # whose Google tokens the gateway holds (no token values)

ContextForge keeps an upstream OAuth token per user, so the flow must start as Hermes: `start` reads Hermes's Hub
token from the vault service `pilot-agent` (Railway CLI, in memory) and, through `railway ssh` into `contextforge`,
calls /oauth/authorize/<gateway> with it (that path is not published on the tailnet). The answer carries the Google
link and a one-time browser-binding cookie that the callback requires (v1.1.2, oauth_router.py). The binding is
served once on 127.0.0.1 to a popup opened from the gateway's own origin, which sets it as a cookie; it never reaches the
terminal. Google returns `refresh_token` only with access_type=offline and prompt=consent, which ContextForge does not
add: they are appended to the link. The flow expires 300 s after `start`. No token, secret or binding is printed.
"""

from __future__ import annotations

import argparse
import http.server
import json
import subprocess
import threading
from urllib.parse import parse_qs, urlsplit

PROJECT = "62d7d9be-311a-4037-bce5-b1388da935b2"  # gxg-hub-pilot
ENV = "production"
GATEWAY = "a047ef4f7c2f4fd3b64f76480e7d9270"  # gmail-t-pilot
ORIGIN = "https://gxg-gateway.tail9fb746.ts.net"
PORT = 8765
GOOGLE = "https://accounts.google.com/"
READONLY = "https://www.googleapis.com/auth/gmail.readonly"

AUTHORIZE_PY = f"""
import json,sys,httpx
token=sys.stdin.readline().strip()
r=httpx.get("http://127.0.0.1:4444/oauth/authorize/{GATEWAY}",headers={{"Authorization":"Bearer "+token}},timeout=30)
c=[(k,v) for k,v in r.cookies.items() if k.startswith("oauth_bind_")]
print("AUTHZ "+json.dumps({{"status":r.status_code,"location":r.headers.get("location",""),"cookie":c[0] if c else None}}))
"""

STATUS_PY = f"""
import os
from sqlalchemy import create_engine,text
with create_engine(os.environ["DATABASE_URL"]).connect() as c:
    q="select app_user_email, updated_at, expires_at, scopes, refresh_token is not null from oauth_tokens where gateway_id=:g"
    for row in c.execute(text(q),{{"g":"{GATEWAY}"}}): print("TOKEN",row[0],row[1],row[2],row[3],"refresh" if row[4] else "no-refresh")
"""  # noqa: S608 - a constant gateway id, the query is bound

# The gateway's CSP forbids fetching http://127.0.0.1, so the binding comes by postMessage from a popup the person opens
# with a click (a popup needs a user gesture): paste in the console of ORIGIN/health, then click the page.
SNIPPET = (
    f"addEventListener('message',e=>{{if(e.origin==='http://127.0.0.1:{PORT}'){{document.cookie=e.data.name+'='+"
    "e.data.value+'; path=/oauth/callback; secure; samesite=lax';document.body.textContent='binding set'}});"
    f"document.body.addEventListener('click',()=>open('http://127.0.0.1:{PORT}/bind'),{{once:true}});"
    "document.body.style.minHeight='100vh';document.body.textContent='click here once'"
)


def railway(*args: str, stdin: str | None = None) -> str:
    base = ["railway", *args[:1], "--project", PROJECT, "--environment", ENV, *args[1:]]
    done = subprocess.run(base, input=stdin, capture_output=True, text=True, timeout=180, check=False)  # noqa: S603
    if done.returncode:
        raise SystemExit(f"railway {args[0]} failed with code {done.returncode}")  # stderr may echo values: not shown
    return done.stdout


def hermes_token() -> str:
    token = str(json.loads(railway("variables", "--service", "pilot-agent", "--json")).get("HERMES_AGENT_TOKEN", ""))
    if not token:
        raise SystemExit("HERMES_AGENT_TOKEN is not in the vault service pilot-agent")
    return token


def in_gateway(code: str, stdin: str | None = None) -> list[str]:
    out = railway("ssh", "--service", "contextforge", "--", "sh", "-c", f"cd /app && python3 -c '{code}'", stdin=stdin)
    return out.splitlines()


def authorize(lines: list[str]) -> tuple[str, tuple[str, str]]:
    """The Google link with offline access, and the binding cookie, from the job's AUTHZ line."""
    found = next((json.loads(x[6:]) for x in lines if x.startswith("AUTHZ ")), None)
    if (
        not found
        or found["status"] not in (302, 303, 307)
        or not found["location"].startswith(GOOGLE)
        or not found["cookie"]
    ):
        status = found["status"] if found else "no answer"
        raise SystemExit(f"/oauth/authorize did not redirect to Google with a binding (status {status})")
    scope = parse_qs(urlsplit(found["location"]).query).get("scope", [""])[0]
    if scope != READONLY:  # a changed gateway config must not get a wider grant through this script
        raise SystemExit(f"the gateway asks Google for {scope!r}, not only {READONLY}")
    link = found["location"] + "&access_type=offline&prompt=consent"
    return link, (found["cookie"][0], found["cookie"][1])


def serve_binding_once(cookie: tuple[str, str], timeout_s: int = 300) -> bool:
    served = threading.Event()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path != "/bind" or served.is_set():
                self.send_response(404)
                self.end_headers()
                return
            data = json.dumps({"name": cookie[0], "value": cookie[1]})
            # only a window opened from ORIGIN receives it (targetOrigin); the popup closes itself
            body = f"<script>opener.postMessage({data},{json.dumps(ORIGIN)});close()</script>".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            served.set()

        def log_message(self, *args: object) -> None:
            pass

    server = http.server.HTTPServer(("127.0.0.1", PORT), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    ok = served.wait(timeout_s)
    server.shutdown()
    return ok


def start() -> None:
    link, cookie = authorize(in_gateway(AUTHORIZE_PY, stdin=hermes_token() + "\n"))
    if urlsplit(link).hostname != "accounts.google.com":
        raise SystemExit("the authorization link is not Google's")
    print(
        "1. In the browser, open", ORIGIN + "/health", "run this in its console, then click the page once:", flush=True
    )
    print("  ", SNIPPET, flush=True)
    print("2. Then open this link in the same browser and allow read-only access (within 5 minutes):", flush=True)
    print("  ", link, flush=True)
    if not serve_binding_once(cookie):
        raise SystemExit("the browser did not take the binding within 300 s: run start again")
    print("binding served; finish the Google step, then check with: gmail_signin.py status", flush=True)


def status() -> None:
    for line in in_gateway(STATUS_PY):
        if line.startswith("TOKEN "):
            print(line[6:])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["start", "status"])
    {"start": start, "status": status}[parser.parse_args().action]()


if __name__ == "__main__":
    main()
