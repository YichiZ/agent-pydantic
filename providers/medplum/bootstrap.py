"""Create the local "EHR Sandbox" project and an API client, and write their credentials to .env.medplum.

Run once against a fresh local server (after `docker compose ... up`). Local only: it relies on the server
skipping reCAPTCHA, which it does when none is configured.

Usage: uv run python -m providers.medplum.bootstrap
"""

import secrets
import sys
from pathlib import Path

import httpx

BASE_URL = "http://localhost:8103/"
ENV_FILE = Path(__file__).parent / ".env.medplum"
PROJECT_NAME = "EHR Sandbox"
DEV_EMAIL = "dev@ehr-sandbox.localhost"
PKCE = {"codeChallenge": "local-bootstrap", "codeChallengeMethod": "plain"}


def check(resp: httpx.Response) -> dict:
    if not resp.is_success:
        sys.exit(f"{resp.request.method} {resp.request.url.path} failed: HTTP {resp.status_code} {resp.text[:300]}")
    return resp.json()


def main() -> int:
    if ENV_FILE.exists():
        print(f"{ENV_FILE} already exists; delete it first to bootstrap a fresh server.")
        return 1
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
    ENV_FILE.write_text(
        f"MEDPLUM_BASE_URL={BASE_URL}\n"
        f"MEDPLUM_CLIENT_ID={app['id']}\n"
        f"MEDPLUM_CLIENT_SECRET={app['secret']}\n"
        "# Web app login (http://localhost:3000)\n"
        f"MEDPLUM_DEV_EMAIL={DEV_EMAIL}\n"
        f"MEDPLUM_DEV_PASSWORD={password}\n"
    )
    ENV_FILE.chmod(0o600)
    print(f"Project {PROJECT_NAME!r} ({project_id}) ready; credentials in {ENV_FILE}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
