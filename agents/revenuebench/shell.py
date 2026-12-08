"""The agent's one tool: run a shell command in the task container and return what came back as text."""

import asyncio

from harbor.environments.base import BaseEnvironment

OUTPUT_LIMIT_CHARS = 20_000
COMMAND_TIMEOUT_SEC = 120
WORKDIR = '/app'


async def run_command(environment: BaseEnvironment, command: str, timeout_sec: int = COMMAND_TIMEOUT_SEC) -> str:
    try:
        result = await environment.exec(command, cwd=WORKDIR, timeout_sec=timeout_sec)
    except asyncio.TimeoutError:
        return f'command timed out after {timeout_sec}s'
    except RuntimeError as error:
        # Harbor's Docker environment reports its own timeout as RuntimeError('Command timed out after N seconds').
        if 'timed out' not in str(error).lower():
            raise
        return f'command timed out after {timeout_sec}s'
    output = result.stdout or ''
    if result.stderr:
        output += f'\nstderr:\n{result.stderr}'  # late-message banners arrive on stderr
    return f'exit code: {result.return_code}\n{_cut(output)}'


def _cut(text: str) -> str:
    """Keep the start and the end of the output; the middle goes."""
    if len(text) <= OUTPUT_LIMIT_CHARS:
        return text
    half = OUTPUT_LIMIT_CHARS // 2
    return f'{text[:half]}\n[output cut: {len(text) - OUTPUT_LIMIT_CHARS} more characters]\n{text[-half:]}'
