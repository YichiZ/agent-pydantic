import pytest

from agents.tutor.deploy.daytona import missing_env


def test_missing_env_names_every_unset_or_empty_var_on_one_line():
    env = {"OPENAI_API_KEY": "x", "SUPABASE_URL": "", "TUTOR_CHAT_MODEL": "m", "SUPABASE_ANON_KEY": "k"}
    assert missing_env(env) == "missing env: TUTOR_SECRET, SUPABASE_URL, TUTOR_AGENT_TOKEN"


def test_missing_env_is_none_when_all_set():
    assert (
        missing_env(
            dict.fromkeys(
                ("OPENAI_API_KEY", "TUTOR_SECRET", "TUTOR_CHAT_MODEL", "SUPABASE_URL", "SUPABASE_ANON_KEY",
                 "TUTOR_AGENT_TOKEN"),
                "x",
            )
        )
        is None
    )


def test_image_runs_server_as_entrypoint_at_pinned_commit():
    pytest.importorskip("daytona.v2", reason="needs `uv run --group deploy`")
    from agents.tutor.deploy.daytona import build_image

    dockerfile = build_image("abc123").to_dockerfile()
    assert "git fetch --depth 1 origin abc123" in dockerfile
    # no browser in the sandbox: the tutor-index Edge Function fetches links (§5.3)
    assert "playwright" not in dockerfile.lower()
    assert (
        dockerfile.rstrip()
        .splitlines()[-1]
        .startswith('ENTRYPOINT ["sh", "-c", "cd /app && exec uv run')
    )


def test_v2_sandbox_survives_stops_and_reaches_only_its_own_services():
    pytest.importorskip("daytona.v2", reason="needs `uv run --group deploy`")
    from agents.tutor.deploy import daytona

    env = {**dict.fromkeys(daytona.REQUIRED_ENV, "x"), "SUPABASE_URL": "https://ref.supabase.co"}
    options = daytona.create_options({**env, "DATABASE_URL": "postgresql://secret"})  # create passes all of os.environ
    assert options["persistent"] is True
    assert options["lifecycle_policy"] == {
        "idle_expiry_seconds": 900, "on_idle_timeout": "stop",
        "timeout_seconds": 86400, "on_timeout": "stop", "wake_on_request": False,
    }
    hosts = ["ref.supabase.co", "api.openai.com", "openaipublic.blob.core.windows.net"]
    # passthrough: Daytona's proxy must not decrypt traffic that carries our OpenAI key and Supabase token
    assert options["network_policy"] == {"block_all": True, "allow_domains": hosts, "passthrough_domains": hosts}
    assert options["env"] == env
    assert options["region"] == "us-east"  # images refuse the broader "us"


def test_create_refuses_a_codex_chat_model(monkeypatch):
    import argparse

    from agents.tutor.deploy import daytona

    for name in daytona.REQUIRED_ENV:
        monkeypatch.setenv(name, "x")
    monkeypatch.setenv("TUTOR_CHAT_MODEL", "openai-codex:gpt-6.1-terra")
    monkeypatch.setattr(daytona, "branch_commit", lambda _b: pytest.fail("must refuse before building"))
    with pytest.raises(SystemExit, match="no Codex login in the sandbox") as e:
        daytona.create(argparse.Namespace(branch="main"))
    assert "\n" not in str(e.value)


def test_sandbox_env_forwards_daily_limit_only_when_set():
    from agents.tutor.deploy import daytona

    env = {name: "x" for name in daytona.REQUIRED_ENV}
    assert daytona.sandbox_env(env) == env
    assert daytona.sandbox_env({**env, "TUTOR_DAILY_LIMIT": "50"}) == {**env, "TUTOR_DAILY_LIMIT": "50"}


def test_sandbox_needs_no_database_url_and_never_gets_it():
    # Daytona Tier 1/2 allows only port 443: the server reaches data through Supabase's REST API, not Postgres
    from agents.tutor.deploy import daytona

    env = {name: "x" for name in daytona.REQUIRED_ENV}
    assert "DATABASE_URL" not in daytona.REQUIRED_ENV
    assert daytona.sandbox_env({**env, "DATABASE_URL": "postgresql://secret"}) == env
