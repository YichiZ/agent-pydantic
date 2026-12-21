"""Harbor entry points: `-a agents.wip.revenuebench.harbor_agent:BaselineAgent` (or `HabitsAgent`), with `PYTHONPATH=.`.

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
from pydantic_ai.exceptions import ModelAPIError, UsageLimitExceeded
from pydantic_ai.messages import ModelMessage, ModelMessagesTypeAdapter
from pydantic_ai.usage import RunUsage

from agents.wip.revenuebench.agent import CONFIG, REQUEST_LIMIT, Deps, build_agent
from agents.wip.revenuebench.prompts import Config

TIME_BUDGET_SEC = 1500.0  # under the tasks' 1800 s agent timeout, so the logs get written
MODEL_ATTEMPTS = 3  # a failed model request resumes the run from its history, up to this many failures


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
        deps = Deps(environment=environment)
        messages: list[ModelMessage] = []
        usage, stopped, model_errors = RunUsage(), None, 0
        try:
            async with asyncio.timeout(TIME_BUDGET_SEC):
                while stopped is None:
                    agent_run = None
                    try:
                        async with agent.iter(None if messages else instruction, message_history=messages or None,
                                              deps=deps, usage_limits=UsageLimits(
                                                  request_limit=REQUEST_LIMIT - usage.requests)) as agent_run:
                            async for _ in agent_run:
                                pass
                        break
                    except ModelAPIError:
                        model_errors += 1
                        if model_errors >= MODEL_ATTEMPTS:
                            stopped = 'model_error'
                    finally:
                        if agent_run:
                            messages, usage = agent_run.all_messages(), usage + agent_run.usage
        except UsageLimitExceeded:
            stopped = 'request_limit'
        except TimeoutError:
            stopped = 'time_budget'
        finally:
            self._save(context, messages, usage, stopped, model_errors)

    def _save(self, context: AgentContext, messages: list[ModelMessage], usage: RunUsage,
              stopped: str | None, model_errors: int) -> None:
        """Fill Harbor's context and write the transcript, whatever ended the run."""
        if usage.requests:
            context.n_input_tokens = usage.input_tokens
            context.n_cache_tokens = usage.cache_read_tokens
            context.n_output_tokens = usage.output_tokens
            context.cost_usd = _cost(usage)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        (self.logs_dir / 'messages.json').write_bytes(ModelMessagesTypeAdapter.dump_json(messages, indent=2))
        run = {'config': self.CONFIG, 'requests': usage.requests, 'stopped': stopped, 'model_errors': model_errors}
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
