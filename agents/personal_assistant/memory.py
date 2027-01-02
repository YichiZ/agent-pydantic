"""What the assistant remembers about each user, in `memory/<user name>.json`."""

import json
from pathlib import Path
from urllib.parse import quote

from anthropic import AsyncAnthropic
from pydantic import BaseModel

FOLDER = Path(__file__).with_name('memory')
PROMPT = """Update what a personal assistant remembers about its user, from their latest conversation.
Keep lasting facts and preferences the user stated, such as a home city or a diet. Leave out one-off requests,
calendar events and anything only the assistant said. Correct facts that changed, and drop any the user wants forgotten.
Return the whole updated list, one short sentence per fact."""


class Memory(BaseModel):
    facts: list[str]


def memory_file(user: str) -> Path:
    return FOLDER / f'{quote(user, safe="")}.json'  # quoted, so a name cannot point to another folder


def load_memory(user: str) -> str:
    """The user's memory as JSON; empty if there is none."""
    file = memory_file(user)
    return file.read_text() if file.exists() else ''


async def update_memory(client: AsyncAnthropic, user: str, transcript: list[dict]) -> None:
    # Only what was said: text from web pages must not get into the memory.
    conversation = [
        {'role': message['role'], 'text': block['text']}
        for message in transcript
        for block in message['content']
        if block['type'] == 'text'
    ]
    response = await client.messages.parse(
        model='claude-haiku-5-5',
        max_tokens=4_000,
        system=PROMPT,
        messages=[{'role': 'user', 'content': json.dumps({'memory': load_memory(user), 'conversation': conversation})}],
        output_format=Memory,
    )
    FOLDER.mkdir(exist_ok=True)
    memory_file(user).write_text(response.parsed_output.model_dump_json(indent=2))
    print(f'memory of {user}: {response.parsed_output.facts}')
