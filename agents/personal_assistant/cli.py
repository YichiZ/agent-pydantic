"""Chat in the terminal: `uv run python -m agents personal_assistant [--user NAME] [--task ID]`. An empty line quits."""

import argparse
import json
from uuid import uuid4

import httpx

URL = 'http://127.0.0.1:8000/messages'


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog='personal_assistant')
    parser.add_argument('--user', default='default', help='user name, created if it does not exist')
    parser.add_argument('--task', default=str(uuid4()), help='id of the task to continue; a new task without it')
    args = parser.parse_args(argv)
    print('task', args.task)

    with httpx.stream('GET', URL, params={'user': args.user}, timeout=None) as response:
        lines = response.iter_lines()  # one iterator for the whole chat: a stream can only be read once
        while text := input('you> '):
            httpx.post(URL, json={'task_id': args.task, 'user': args.user, 'text': text}).raise_for_status()
            for line in lines:
                if line == 'data: {"status": "done"}':
                    break
                if line:  # a blank line ends each event
                    print(json.loads(line.removeprefix('data: '))['text'], end='', flush=True)
            print()
    return 0
