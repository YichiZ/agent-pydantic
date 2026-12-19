import base64
import hashlib
import hmac
import json

import pytest

from agents.tutor import cli
from agents.tutor.agent_token import agent_token


def b64decode(part: str) -> bytes:
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


def test_token_is_hs256_for_tutor_agent_and_verifies_with_the_secret():
    token = agent_token("jwt-secret", now=1_000)
    header, payload, sig = token.split(".")
    assert json.loads(b64decode(header)) == {"alg": "HS256", "typ": "JWT"}
    assert json.loads(b64decode(payload)) == {"role": "tutor_agent", "iss": "supabase", "iat": 1_000,
                                              "exp": 1_000 + 10 * 365 * 24 * 3600}
    expected = hmac.new(b"jwt-secret", f"{header}.{payload}".encode(), hashlib.sha256).digest()
    assert hmac.compare_digest(b64decode(sig), expected)
    assert "=" not in token


def test_cli_prints_the_token(monkeypatch, capsys):
    monkeypatch.setenv("SUPABASE_JWT_SECRET", "jwt-secret")
    assert cli.main(["agent-token"]) == 0
    token = capsys.readouterr().out.strip()
    assert token.count(".") == 2 and json.loads(b64decode(token.split(".")[1]))["role"] == "tutor_agent"


def test_cli_without_secret_is_one_line_error(monkeypatch, capsys):
    monkeypatch.delenv("SUPABASE_JWT_SECRET", raising=False)
    assert cli.main(["agent-token"]) == 1
    err = capsys.readouterr().err.strip()
    assert "SUPABASE_JWT_SECRET" in err and "\n" not in err


@pytest.mark.parametrize("secret", [""])
def test_empty_secret_is_refused(secret):
    with pytest.raises(ValueError):
        agent_token(secret)
