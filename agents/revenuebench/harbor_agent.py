"""Harbor entry points: `-a agents.revenuebench.harbor_agent:BaselineAgent` (or `HabitsAgent`), with `PYTHONPATH=.`.

Harbor's `-m` model choice is ignored: the agent runs on config.yaml's default model.
"""

import asyncio
import json
from typing import ClassVar

from genai_prices import calc_price
from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from pydantic_ai import UsageLimits
from pydantic_ai.exceptions import UsageLimitExceeded
from pydantic_ai.messages import ModelMessagesTypeAdapter

from agents.revenuebench.agent import CONFIG, REQUEST_LIMIT, Deps, build_agent
from agents.revenuebench.prompts import Config

TIME_BUDGET_SEC = 1500.0  # under the tasks' 1800 s agent timeout, so the logs get written


class RevenueBenchAgent(BaseAgent):
    CONFIG: ClassVar[Config]

    @classmethod
    def name(cls) -> str:
        return f'revenuebench-{cls.CONFIG}'

    def version(self) -> str:
        return '0.1.0'

    async def setup(self, environment: BaseEnvironment) -> None:
        pass

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        agent = build_agent(self.CONFIG)
        agent_run, stopped = None, None
        try:
            async with asyncio.timeout(TIME_BUDGET_SEC):
                async with agent.iter(instruction, deps=Deps(environment=environment),
                                      usage_limits=UsageLimits(request_limit=REQUEST_LIMIT)) as agent_run:
                    async for _ in agent_run:
                        pass
        except UsageLimitExceeded:
            stopped = 'request_limit'
        except TimeoutError:
            stopped = 'time_budget'
        messages = agent_run.all_messages() if agent_run else []
        usage = agent_run.usage if agent_run else None
        if usage:
            context.n_input_tokens = usage.input_tokens
            context.n_cache_tokens = usage.cache_read_tokens
            context.n_output_tokens = usage.output_tokens
            context.cost_usd = _cost(usage)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        (self.logs_dir / 'messages.json').write_bytes(ModelMessagesTypeAdapter.dump_json(messages, indent=2))
        run = {'config': self.CONFIG, 'requests': usage.requests if usage else 0, 'stopped': stopped}
        (self.logs_dir / 'run.json').write_text(json.dumps(run, indent=2))


def _cost(usage) -> float | None:
    """API-equivalent price of the run on config.yaml's default model; None when genai-prices can't price it."""
    model_ref = CONFIG['models'][CONFIG['default']]['model'].split(':', 1)[-1]
    try:
        return float(calc_price(usage, model_ref).total_price)
    except Exception:  # genai-prices raises LookupError for an unknown model; never lose the run over a price
        return None


class BaselineAgent(RevenueBenchAgent):
    CONFIG = 'baseline'


class HabitsAgent(RevenueBenchAgent):
    CONFIG = 'habits'
