"""The revenue agent's commands: `python -m agents wip.revenue <command> [args...]`."""
import argparse
import asyncio
import sqlite3
import sys
import time
from collections.abc import Callable, Sequence

import logfire
from dotenv import load_dotenv
from pydantic_ai.exceptions import AgentRunError, UserError
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart, ToolReturnPart

from agents.wip.revenue import data
from agents.wip.revenue.agent import MODEL, OUTPUT_TOOL, AskResult, run_ask
from agents.wip.revenue.queries import Ctx

PROMPT = 'revenue ➤ '
EXIT_WORDS = frozenset({'exit', 'quit', '/exit', '/quit'})
# What a run can fail with that is not a bug here: the request limit or a model or provider failure; no login, no
# key or an unknown model; a world database that cannot be read.
RUN_ERRORS = (AgentRunError, UserError, sqlite3.Error)


def load_data(args: Sequence[str]) -> int:
    """Load SalesWorlds into world.sqlite and benchmark.sqlite; needs `uv run --with pyarrow`."""
    if args:
        print(f'error: load-data takes no arguments, got {" ".join(args)!r}', file=sys.stderr)
        return 2
    started = time.perf_counter()
    try:
        counts = data.load()
    except (FileNotFoundError, ModuleNotFoundError) as error:
        print(f'error: {error}', file=sys.stderr)
        return 1
    print('\n'.join(f'{name} {count}' for name, count in counts.items()))
    for path in (data.WORLD_DB, data.BENCHMARK_DB):
        print(f'wrote {path} ({path.stat().st_size / 1e6:.1f} MB)')
    print(f'took {time.perf_counter() - started:.1f}s')
    return 0


def trace_to_logfire() -> None:
    """Send every run (model requests, tool calls and their results) to Logfire when credentials are present:
    LOGFIRE_TOKEN, or .logfire/ from `logfire-cli init`. Without either this sends and prints nothing.
    Call it after load_dotenv()."""
    logfire.configure(send_to_logfire='if-token-present', service_name='revenue', console=False)
    logfire.instrument_pydantic_ai()


def ask(args: Sequence[str]) -> int:
    """Answer one question from the world's records as a user: ask "<question>" --as <user id or email>."""
    parser = _parser('ask', 'Answer one question from the world records, as one user.')
    parser.add_argument('question')
    parser.add_argument('--trace', action='store_true',
                        help='after the answer, print each tool call and the size of its result')
    options = parser.parse_args(args)
    ctx = _world_as(options.user)
    if ctx is None:
        return 2
    try:
        result = asyncio.run(run_ask(options.question, ctx, model=options.model))
    except RUN_ERRORS as error:
        print(_failure(error), file=sys.stderr)
        return 1
    finally:
        ctx.db.close()
    print('\n'.join([*answer_lines(result), *(trace_lines(result.messages) if options.trace else ())]))
    return 0


def chat(args: Sequence[str]) -> int:
    """Ask question after question as one user, each seeing the turns before it: chat --as <user id or email>."""
    options = _parser('chat', 'Chat about the world records as one user. A follow-up sees the earlier turns and '
                              f'may cite a record they read. Leave with {" or ".join(sorted(EXIT_WORDS))}, or '
                              'Ctrl-D.').parse_args(args)
    ctx = _world_as(options.user)
    if ctx is None:
        return 2
    messages: list[ModelMessage] = []
    try:
        with asyncio.Runner() as runner:  # one event loop for the session, so the model's HTTP client outlives a turn
            while (question := _next_question()) is not None:
                try:
                    result = runner.run(run_ask(question, ctx, model=options.model, message_history=messages))
                except UserError as error:  # no login, no key, an unknown model: every later turn would fail too
                    print(_failure(error), file=sys.stderr)
                    return 1
                except (AgentRunError, sqlite3.Error) as error:  # the turn is dropped: the next sees only the
                    print(_failure(error), file=sys.stderr)       # turns that answered
                    continue
                except KeyboardInterrupt:
                    print('interrupted; that turn is dropped', file=sys.stderr)
                    continue
                messages = result.messages
                print('\n'.join(['', *answer_lines(result), '']))
    finally:
        ctx.db.close()
    return 0


def _next_question() -> str | None:
    """The next non-empty line typed at the prompt; None at an exit word, end of input or Ctrl-C."""
    while True:
        try:
            line = input(PROMPT).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return None
        if line.lower() in EXIT_WORDS:
            return None
        if line:
            return line


def _world_as(who: str) -> Ctx | None:
    """The world database opened read-only for the user with id or email `who`, after reading .env and starting the
    trace. The caller closes `ctx.db`. Without the database or the user: the reason on stderr, and None."""
    if not data.WORLD_DB.is_file():
        print(f'error: no world database at {data.WORLD_DB}; build it with: {data.LOAD_COMMAND}', file=sys.stderr)
        return None
    load_dotenv()  # provider keys and LOGFIRE_TOKEN from .env, found by walking up from this file; real env vars win
    trace_to_logfire()
    conn = data.connect(data.WORLD_DB)
    try:
        user = conn.execute('SELECT id FROM users WHERE id = :who OR lower(email) = lower(:who)',
                            {'who': who}).fetchone()
    except sqlite3.Error as error:  # not a database, or not one that load-data built
        conn.close()
        print(f'error: cannot read the world database at {data.WORLD_DB} ({error}); rebuild it with: '
              f'{data.LOAD_COMMAND}', file=sys.stderr)
        return None
    if user is None:
        conn.close()
        print(f'error: no user with id or email {who!r}', file=sys.stderr)
        return None
    return Ctx(conn, user['id'])


def _failure(error: Exception) -> str:
    return f'error: {type(error).__name__}: {error}'


def _parser(command: str, description: str) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=f'python -m agents wip.revenue {command}', description=description)
    parser.add_argument('--as', dest='user', required=True, metavar='USER', help='the asking user, by id or email')
    parser.add_argument('--model', default=MODEL, help='a Pydantic AI model string (default: %(default)s)')
    return parser


def answer_lines(result: AskResult) -> list[str]:
    """The answer text, each claim with its ids, then requests, time and cost."""
    answer = result.answer
    return [answer.text, '', *(f'- {claim.text} [{", ".join(claim.source_ids)}]' for claim in answer.claims),
            *(['(abstained)'] if answer.abstained else []), '',
            f'requests {result.requests}, {result.seconds:.1f}s, cost ${result.cost_usd:.4f} at API prices']


def trace_lines(messages: Sequence[ModelMessage]) -> list[str]:
    """Each tool call in order with its arguments, and the size of its result as the model was sent it."""
    results = {part.tool_call_id: part for message in messages for part in message.parts
               if isinstance(part, ToolReturnPart)}
    calls = [part for message in messages if isinstance(message, ModelResponse) for part in message.parts
             if isinstance(part, ToolCallPart) and part.tool_name != OUTPUT_TOOL]
    return ['', 'tool calls:', *(f'  {call.tool_name} {call.args_as_json_str()} -> '
                                 f'{_size(results.get(call.tool_call_id))}' for call in calls)]


def _size(result: ToolReturnPart | None) -> str:
    if result is None:
        return 'no result'
    outcome = '' if result.outcome == 'success' else f' ({result.outcome})'
    return f'{len(result.model_response_str()):,} chars{outcome}'


COMMANDS: dict[str, Callable[[Sequence[str]], int]] = {'load-data': load_data, 'ask': ask, 'chat': chat}


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ('-h', '--help'):
        print('\n'.join([f'usage: python -m agents wip.revenue {{{",".join(COMMANDS)}}} [args...]', '', 'commands:',
                         *(f'  {name:<11}{command.__doc__}' for name, command in COMMANDS.items())]))
        return 0
    if args[0] not in COMMANDS:
        print(f'error: unknown command {args[0]!r}; choose from {", ".join(COMMANDS)}', file=sys.stderr)
        return 2
    return COMMANDS[args[0]](args[1:])
