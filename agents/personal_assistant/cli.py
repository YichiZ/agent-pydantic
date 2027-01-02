"""Send one message and print the reply: `uv run python -m agents personal_assistant [--user NAME]`."""

import argparse
import json

import httpx

URL = 'http://127.0.0.1:8000/messages'


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog='personal_assistant')
    parser.add_argument('--user', default='default', help='user name, created if it does not exist')
    user = parser.parse_args(argv).user

    text = input('you> ')
    if not text:
        return 0
    with httpx.stream('GET', URL, params={'user': user}, timeout=None) as response:
        httpx.post(URL, json={'user': user, 'text': text}).raise_for_status()
        for line in response.iter_lines():
            if line == 'data: {"status": "done"}':
                break
            if line:  # a blank line ends each event
                print(json.loads(line.removeprefix('data: '))['text'], end='', flush=True)
    print()
    return 0
