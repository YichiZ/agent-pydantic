"""The JWT the deployed server sends to Supabase's REST API: role tutor_agent, which may only execute the agent's
functions (functions.sql). HS256 with the project's legacy JWT secret; stdlib only."""

import base64
import hashlib
import hmac
import json
import time

TEN_YEARS_S = 10 * 365 * 24 * 3600


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def agent_token(secret: str, now: int | None = None, role: str = "tutor_agent") -> str:
    if not secret:
        raise ValueError("empty JWT secret")
    iat = int(time.time()) if now is None else now
    header = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64(json.dumps({"role": role, "iss": "supabase", "iat": iat, "exp": iat + TEN_YEARS_S},
                              separators=(",", ":")).encode())
    sig = hmac.new(secret.encode(), f"{header}.{payload}".encode(), hashlib.sha256).digest()
    return f"{header}.{payload}.{_b64(sig)}"
