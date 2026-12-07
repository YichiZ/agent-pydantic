"""The RevenueBench agent: a model with one tool, a shell in the task container."""

from dataclasses import dataclass
from pathlib import Path

import yaml
from harbor.environments.base import BaseEnvironment
from pydantic_ai import Agent, RunContext

from agents.revenuebench.prompts import PROMPTS, Config
from agents.revenuebench.shell import COMMAND_TIMEOUT_SEC, run_command

CONFIG = yaml.safe_load((Path(__file__).parent / 'config.yaml').read_text())
REQUEST_LIMIT = 150


@dataclass
class Deps:
    environment: BaseEnvironment


def build_agent(config: Config, model_key: str | None = None) -> Agent[Deps, str]:
    """The agent for one prompt config and one entry of config.yaml; the `default` entry without a key."""
    entry = CONFIG['models'][model_key or CONFIG['default']]
    agent = Agent(
        entry['model'],
        name=entry['name'],
        deps_type=Deps,
        defer_model_check=True,  # importing this module shouldn't need an API key
        instructions=PROMPTS[config],
    )

    @agent.tool
    async def bash(ctx: RunContext[Deps], command: str, timeout_sec: int = COMMAND_TIMEOUT_SEC) -> str:
        """Run a shell command in /app and return its exit code and output."""
        return await run_command(ctx.deps.environment, command, timeout_sec)

    return agent
