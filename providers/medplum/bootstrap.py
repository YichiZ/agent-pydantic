"""Create the local "EHR Sandbox" project and an API client, and add their credentials to the repo's .env.

Run once against a fresh local server (after `docker compose ... up`). Local only: it relies on the server
skipping reCAPTCHA, which it does when none is configured.

Usage: uv run python -m providers.medplum.bootstrap   (from the main checkout, which holds .env)
"""

import secrets
import sys
from pathlib import Path

import httpx
from dotenv import dotenv_values, find_dotenv

BASE_URL = "http://localhost:8103/"
PROJECT_NAME = "EHR Sandbox"
DEV_EMAIL = "dev@ehr-sandbox.localhost"
PKCE = {"codeChallenge": "local-bootstrap", "codeChallengeMethod": "plain"}


def check(resp: httpx.Response) -> dict:
    if not resp.is_success:
        sys.exit(f"{resp.request.method} {resp.request.url.path} failed: HTTP {resp.status_code} {resp.text[:300]}")
    return resp.json()


def main() -> int:
    found = find_dotenv(usecwd=True)  # walks up from here, so a worktree finds the main checkout's .env
    if not found:
        print("No .env found: run from the repo, after `cp .env.example .env` in the main checkout.")
        return 1
    env_file = Path(found)
    if dotenv_values(env_file).get("MEDPLUM_CLIENT_ID"):
        print(f"{env_file} already has Medplum credentials; remove its MEDPLUM_* lines to bootstrap a fresh server.")
        return 1
    env = env_file.read_text()
    password = secrets.token_urlsafe(18)
    with httpx.Client(base_url=BASE_URL, timeout=60) as client:
        user = {"firstName": "Dev", "lastName": "Sandbox", "email": DEV_EMAIL, "password": password}
        login = check(client.post("auth/newuser", json={**user, "recaptchaToken": "", **PKCE}))["login"]
        code = check(client.post("auth/newproject", json={"login": login, "projectName": PROJECT_NAME}))["code"]
        token = check(
            client.post(
                "oauth2/token",
                data={"grant_type": "authorization_code", "code": code, "code_verifier": PKCE["codeChallenge"]},
            )
        )
        project_id = token["project"]["reference"].split("/")[1]
        app = check(
            client.post(
                f"admin/projects/{project_id}/client",
                json={"name": "ehr-agent", "description": "Loader and agents"},
                headers={"authorization": f"Bearer {token['access_token']}"},
            )
        )
    env_file.write_text(
        env
        + ("\n" if env and not env.endswith("\n") else "")
        + "\n# Medplum (written by providers/medplum/bootstrap.py)\n"
        f"MEDPLUM_BASE_URL={BASE_URL}\n"
        f"MEDPLUM_CLIENT_ID={app['id']}\n"
        f"MEDPLUM_CLIENT_SECRET={app['secret']}\n"
        "# Web app login (http://localhost:3000)\n"
        f"MEDPLUM_DEV_EMAIL={DEV_EMAIL}\n"
        f"MEDPLUM_DEV_PASSWORD={password}\n"
    )
    env_file.chmod(0o600)
    print(f"Project {PROJECT_NAME!r} ({project_id}) ready; credentials in {env_file}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
