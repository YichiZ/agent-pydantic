"""Run the tutor agent server in a Daytona sandbox.

    uv run --group deploy --env-file <main checkout>/.env python -m agents.tutor.deploy.daytona create [--branch main]
    uv run --group deploy --env-file <main checkout>/.env python -m agents.tutor.deploy.daytona status|stop|start|delete [ID]

ID defaults to env DAYTONA_SANDBOX_ID. Run it with `-m`: as a file path, `import daytona` would import this file.

Why these choices (docs and SDK `daytona` 2.24.0, checked with a trial sandbox on v2, 2026-12-31):
- `Daytona().v2` talks to https://api.daytona.com, the REST API the Edge Functions call
  (supabase/functions/_shared/agent.ts). `.v0` is the old API at https://app.daytona.io/api, with its own sandboxes:
  a v0 sandbox id means nothing to this script. v2 needs no extra (daytona/__init__.py docstring).
- The server runs as the image's ENTRYPOINT. A stop is "a clean shutdown that keeps the disk", and a start boots again
  from that disk (https://www.daytona.com/docs/lifecycle.md), so something must run the server again on start.
  The docs don't say so, but the ENTRYPOINT does rerun: /health answered about 3 s after a wake.
- `persistent=True`: without it a sandbox can't stop and start, and a timeout deletes it
  (https://www.daytona.com/docs/persistence.md). It can't be changed after create.
- Two timeouts, both set to stop. Idle: 15 min; requests to a private port's preview URL reset it, requests to a
  public port don't (https://www.daytona.com/docs/preview.md), so port 8000 stays private. Lifetime: counted from each
  start, busy or not, and it can't be turned off; 24 h is the Starter plan's maximum. Every field is set because an
  omitted one comes from the project's defaults.
- Outbound network: only ALLOWED_DOMAINS and the Supabase host, and no DNS for other names. They are also passthrough
  domains: otherwise Daytona's proxy decrypts HTTPS to them, and it carries our OpenAI key and Supabase token
  (https://www.daytona.com/docs/network-limits.md, "HTTPS interception"). Checked: the sandbox sees OpenAI's own
  certificate, and example.com doesn't resolve. The cost: code in the sandbox could reach
  other sites behind the same TLS endpoints; it runs only our server, not users' code.
- CPU, memory and disk limits are set because v2's defaults are far larger (16 cores). 1 core is 2 vCPUs.
- Secrets go in as sandbox env vars at create, never into the image (images are stored by Daytona).
- The clone is pinned to the branch's current commit, so the image's Dockerfile names the code it holds and a cached
  `git clone -b main` can't serve an old build. A new commit means a new image (and a new `create`).
"""

import argparse
import os
import subprocess
import sys
import time
import urllib.request
from urllib.parse import urlsplit

REPO = "https://github.com/YichiZ/agent-pydantic"
PORT = 8000
# No DATABASE_URL: the server reaches data through Supabase's REST API (role tutor_agent, token from
# `tutor agent-token`), never Postgres.
REQUIRED_ENV = ("OPENAI_API_KEY", "TUTOR_SECRET", "TUTOR_CHAT_MODEL", "SUPABASE_URL", "SUPABASE_ANON_KEY",
                "TUTOR_AGENT_TOKEN")
OPTIONAL_ENV = ("TUTOR_DAILY_LIMIT", "LOGFIRE_TOKEN", "LOGFIRE_RELAY_URL")  # forwarded when set
NO_CODEX = ("TUTOR_CHAT_MODEL is an openai-codex: model, but there is no Codex login in the sandbox; "
            "set an openai: model (billed to OPENAI_API_KEY), e.g. openai:gpt-6.1-terra")
IDLE_STOP_S = 15 * 60
LIFETIME_S = 24 * 60 * 60
# Plus the SUPABASE_URL host. tiktoken downloads its encoding from the blob host (ingest.py).
ALLOWED_DOMAINS = ("api.openai.com", "openaipublic.blob.core.windows.net")
HEALTH_TIMEOUT_S = 180


def missing_env(env) -> str | None:
    """One line naming the required variables that are unset or empty, or None."""
    missing = [name for name in REQUIRED_ENV if not env.get(name)]
    return f"missing env: {', '.join(missing)}" if missing else None


def serve_entrypoint() -> list[str]:
    return [
        "sh",
        "-c",
        f"cd /app && exec uv run --no-sync python -m agents tutor serve --host 0.0.0.0 --port {PORT}",
    ]


def branch_commit(branch: str) -> str:
    out = subprocess.run(
        ["git", "ls-remote", REPO, f"refs/heads/{branch}"],
        capture_output=True,
        text=True,
        check=True,
    )
    if not out.stdout:
        sys.exit(f"no branch {branch} on {REPO}")
    return out.stdout.split()[0]


def build_image(sha: str):
    from daytona.v2 import ImageBuilder

    return (
        ImageBuilder.debian_slim("3.13")
        .run_commands(
            "apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*",
            "pip install uv",
            f"git init /app && cd /app && git remote add origin {REPO} && git fetch --depth 1 origin {sha} "
            "&& git checkout FETCH_HEAD",
            "cd /app && uv sync --frozen --no-dev",
        )
        .workdir("/app")
        .entrypoint(*serve_entrypoint())
    )


def wait_healthy(sandbox) -> None:
    preview = sandbox.ports.preview_link(PORT)
    request = urllib.request.Request(
        f"{preview.url.rstrip('/')}/health",
        headers={
            "X-Daytona-Preview-Token": preview.token,
            "X-Daytona-Skip-Preview-Warning": "true",
        },
    )
    deadline = time.monotonic() + HEALTH_TIMEOUT_S
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                if response.status == 200:
                    return
        except OSError:
            pass  # not listening yet (502 from the proxy, or a timeout)
        time.sleep(3)
    sys.exit(f"sandbox {sandbox.id}: /health not ok after {HEALTH_TIMEOUT_S} s")


def sandbox_env(env) -> dict[str, str]:
    """The required variables plus any optional ones that are set."""
    return {name: env[name] for name in (*REQUIRED_ENV, *OPTIONAL_ENV) if env.get(name)}


def create_options(env) -> dict:
    """Keyword arguments for v2's create_from_build."""
    from daytona.v2 import Resources

    hosts = [urlsplit(env["SUPABASE_URL"]).hostname, *ALLOWED_DOMAINS]
    return {
        "env": sandbox_env(env),
        "labels": {"app": "tutor"},
        "region": "us-east",  # "us" is refused: too broad for an image build
        "resources": Resources(cpu_max=0.5, memory_max_mib=2048, disk_max_mib=10240),
        "persistent": True,
        "lifecycle_policy": {
            "idle_expiry_seconds": IDLE_STOP_S,
            "on_idle_timeout": "stop",
            "timeout_seconds": LIFETIME_S,
            "on_timeout": "stop",
            "wake_on_request": False,  # the tutor-wake Edge Function starts it
        },
        "network_policy": {"block_all": True, "allow_domains": hosts, "passthrough_domains": hosts},
        "wait_seconds": 300,
    }


def client():
    from daytona import Daytona

    return Daytona().v2  # reads DAYTONA_API_KEY


def create(args) -> None:
    if problem := missing_env(os.environ):
        sys.exit(problem)
    # /health never touches the model, so without this check create would succeed and every turn would fail.
    if os.environ["TUTOR_CHAT_MODEL"].startswith("openai-codex:"):
        sys.exit(NO_CODEX)
    sha = branch_commit(args.branch)
    print(f"building {args.branch} @ {sha[:12]}")
    sandbox = client().create_from_build(build_image(sha), **create_options(os.environ))  # no limit on the build
    wait_healthy(sandbox)
    print(f"DAYTONA_SANDBOX_ID={sandbox.id}")


def sandbox_id(args) -> str:
    if found := args.id or os.environ.get("DAYTONA_SANDBOX_ID"):
        return found
    sys.exit("pass a sandbox id or set DAYTONA_SANDBOX_ID")


def status(args) -> None:
    print(client().get(sandbox_id(args)).state)


def start(args) -> None:
    sandbox = client().get(sandbox_id(args))
    sandbox.start()
    wait_healthy(sandbox)
    print("started, /health ok")


def stop(args) -> None:
    client().get(sandbox_id(args)).stop()
    print("stopped")


def delete(args) -> None:
    client().get(sandbox_id(args)).delete()
    print("deleted")


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(prog="python -m agents.tutor.deploy.daytona")
    sub = parser.add_subparsers(required=True)
    p = sub.add_parser("create")
    p.add_argument("--branch", default="main")
    p.set_defaults(fn=create)
    for name, fn in (
        ("status", status),
        ("start", start),
        ("stop", stop),
        ("delete", delete),
    ):
        p = sub.add_parser(name)
        p.add_argument("id", nargs="?")
        p.set_defaults(fn=fn)
    args = parser.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
