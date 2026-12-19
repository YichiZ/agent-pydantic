"""Run the tutor agent server in a Daytona sandbox.

    uv run --group deploy --env-file <main checkout>/.env python -m agents.tutor.deploy.daytona create [--branch main]
    uv run --group deploy --env-file <main checkout>/.env python -m agents.tutor.deploy.daytona status|stop|start|delete [ID]

ID defaults to env DAYTONA_SANDBOX_ID. Run it with `-m`: as a file path, `import daytona` would import this file.

Why these choices (checked 2026-12-19, SDK `daytona` 2.17.0 from PyPI):
- SDK 2.x has two namespaces. `Daytona().v0` talks to https://app.daytona.io/api, the REST API the Edge Functions
  call (supabase/functions/_shared/agent.ts); `.v2` is a different API at https://api.daytona.com. We use v0 so the
  functions can find the sandbox. It needs the `v0-sdk` extra (daytona/__init__.py docstring).
- The server runs as the image's ENTRYPOINT, so it comes back after stop/start. Docs: stopping "terminates the
  running container. The filesystem is preserved, but memory state is not"
  (https://www.daytona.io/docs/en/sandboxes.md), so a process started with `process.exec` dies on stop and nothing
  reruns it. The docs don't say what runs on start; the runner source does (daytonaio/daytona at b5a5d9e,
  apps/runner/pkg/docker/container_configs.go): the container's entrypoint is the Daytona daemon and its args are
  the image's ENTRYPOINT, which the daemon runs in an "entrypoint" session (apps/daemon/cmd/daemon/main.go) every
  time the container starts. Only ENTRYPOINT is passed, not CMD. Declarative image API:
  https://www.daytona.io/docs/en/declarative-builder.md.
- Secrets go in as sandbox env vars at create, never into the image (snapshots are stored by Daytona).
- The clone is pinned to the branch's current commit: Daytona caches the image by its Dockerfile text, so a moving
  `git clone -b main` would keep serving an old build. A new commit means a new image (and a new `create`).
- Auto-stop 15 min; requests through the preview URL reset it (sandboxes.md, "auto_stop_interval").
"""

import argparse
import os
import subprocess
import sys
import time
import urllib.request

REPO = "https://github.com/YichiZ/agent-pydantic"
PORT = 8000
# No DATABASE_URL: Daytona Tier 1/2 allows only outbound 443, so the server reaches data through Supabase's REST API
# (role tutor_agent, token from `tutor agent-token`).
REQUIRED_ENV = ("OPENAI_API_KEY", "TUTOR_SECRET", "TUTOR_CHAT_MODEL", "SUPABASE_URL", "SUPABASE_ANON_KEY",
                "TUTOR_AGENT_TOKEN")
OPTIONAL_ENV = ("TUTOR_DAILY_LIMIT",)  # forwarded when set
NO_CODEX = ("TUTOR_CHAT_MODEL is an openai-codex: model, but there is no Codex login in the sandbox; "
            "set an openai: model (billed to OPENAI_API_KEY), e.g. openai:gpt-6.1-terra")
AUTO_STOP_MINUTES = 15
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
    from daytona.v0 import Image

    return (
        Image.debian_slim("3.13")
        .env({"PLAYWRIGHT_BROWSERS_PATH": "/ms-playwright"})  # the same at build and run, whatever user runs it
        .run_commands(
            "apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*",
            "pip install uv",
            f"git init /app && cd /app && git remote add origin {REPO} && git fetch --depth 1 origin {sha} "
            "&& git checkout FETCH_HEAD",
            "cd /app && uv sync --frozen --no-dev",
            # Step 6: headless Chromium (about 300 MB with its libraries) for links trafilatura can't read (§5.3).
            "cd /app && uv run --no-sync playwright install --with-deps --only-shell chromium",
        )
        .workdir("/app")
        .entrypoint(serve_entrypoint())
    )


def wait_healthy(sandbox) -> None:
    preview = sandbox.get_preview_link(PORT)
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


def client():
    from daytona import Daytona

    return Daytona().v0  # reads DAYTONA_API_KEY


def create(args) -> None:
    if problem := missing_env(os.environ):
        sys.exit(problem)
    # /health never touches the model, so without this check create would succeed and every turn would fail.
    if os.environ["TUTOR_CHAT_MODEL"].startswith("openai-codex:"):
        sys.exit(NO_CODEX)
    from daytona.v0 import CreateSandboxFromImageParams

    sha = branch_commit(args.branch)
    print(f"building {args.branch} @ {sha[:12]}")
    sandbox = client().create(
        CreateSandboxFromImageParams(
            image=build_image(sha),
            env_vars=sandbox_env(os.environ),
            auto_stop_interval=AUTO_STOP_MINUTES,
            public=False,
            labels={"app": "tutor"},
        ),
        timeout=0,  # image build has no client-side limit
        on_snapshot_create_logs=print,
    )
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
