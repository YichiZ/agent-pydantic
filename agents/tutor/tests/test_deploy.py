import pytest

from agents.tutor.deploy.daytona import missing_env


def test_missing_env_names_every_unset_or_empty_var_on_one_line():
    env = {"OPENAI_API_KEY": "x", "DATABASE_URL": "", "TUTOR_CHAT_MODEL": "m"}
    assert missing_env(env) == "missing env: DATABASE_URL, TUTOR_SECRET"


def test_missing_env_is_none_when_all_set():
    assert (
        missing_env(
            dict.fromkeys(
                ("OPENAI_API_KEY", "DATABASE_URL", "TUTOR_SECRET", "TUTOR_CHAT_MODEL"),
                "x",
            )
        )
        is None
    )


def test_image_runs_server_as_entrypoint_at_pinned_commit():
    pytest.importorskip("daytona.v0", reason="needs `uv run --group deploy`")
    from agents.tutor.deploy.daytona import build_image

    dockerfile = build_image("abc123").dockerfile()
    assert "git fetch --depth 1 origin abc123" in dockerfile
    assert (
        dockerfile.rstrip()
        .splitlines()[-1]
        .startswith('ENTRYPOINT ["sh", "-c", "cd /app && exec uv run')
    )
