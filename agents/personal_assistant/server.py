"""Chat service. Start it with `uv run uvicorn agents.personal_assistant.server:app`."""

import asyncio
import json
from collections import defaultdict
from datetime import datetime
from uuid import UUID

import anthropic
from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from agents.personal_assistant.db import get_or_create_user, load_transcript, save_task
from agents.personal_assistant.memory import load_memory, update_memory
from agents.personal_assistant.tools import TOOLS, run_tool

load_dotenv()  # ANTHROPIC_API_KEY
client = anthropic.AsyncAnthropic()
app = FastAPI()
queues = defaultdict(asyncio.Queue)  # per user: POST puts events in, GET takes them out
connected = []  # the user of each open GET stream


class Message(BaseModel):
    task_id: UUID  # a known id continues that task, a new one starts a task
    user: str
    text: str


async def run_loop(message: Message) -> None:
    queue = queues[message.user]
    user_id = get_or_create_user(message.user)
    transcript = load_transcript(message.task_id)
    content = [{'type': 'text', 'text': message.text}]
    if not transcript:
        # Not in the system prompt: Claude rejects its saved thinking if the prompt or tools change.
        context = f'It is now {datetime.now():%A %Y-%m-%d %H:%M}, local time.'
        if memory := load_memory(message.user):
            context += f'\nWhat you remember about the user: {memory}'
        content = [{'type': 'text', 'text': context}, *content]
    transcript = [*transcript, {'role': 'user', 'content': content}]
    save_task(message.task_id, user_id, transcript, 'running')
    print(f'task {message.task_id} [running]: {message.text}')

    status = 'running'
    while status == 'running':
        async with client.messages.stream(
            model='claude-sonnet-5-6',
            max_tokens=16_000,
            system='You are a personal assistant.',
            tools=TOOLS,
            messages=transcript,
        ) as stream:
            async for text in stream.text_stream:
                queue.put_nowait({'text': text})
            reply = await stream.get_final_message()
        queue.put_nowait({'text': '\n'})

        content = [block.to_dict() for block in reply.content]
        transcript = [*transcript, {'role': 'assistant', 'content': content}]
        # pause_turn: a long web search stopped halfway, and calling again continues it
        status = 'running' if reply.stop_reason in ('tool_use', 'pause_turn') else 'done'
        save_task(message.task_id, user_id, transcript, status)
        print(f'task {message.task_id} [{status}]: {content}')

        if reply.stop_reason == 'tool_use':
            results = [await run_tool(block, user_id) for block in reply.content if block.type == 'tool_use']
            transcript = [*transcript, {'role': 'user', 'content': results}]
            save_task(message.task_id, user_id, transcript, status)
            print(f'task {message.task_id} [{status}]: {results}')
    queue.put_nowait({'status': 'done'})
    await update_memory(client, message.user, transcript)


@app.post('/messages', status_code=202)
async def post_message(message: Message, background: BackgroundTasks) -> None:
    background.add_task(run_loop, message)  # runs after the 202 is sent


@app.get('/messages')
async def get_messages(user: str) -> StreamingResponse:
    queue = queues[user] = asyncio.Queue()  # start fresh, without leftovers from an earlier connection

    async def events():
        connected.append(user)
        print('connected:', connected)
        try:
            while True:
                yield f'data: {json.dumps(await queue.get())}\n\n'
        finally:  # the client disconnected
            connected.remove(user)
            print('connected:', connected)

    return StreamingResponse(events(), media_type='text/event-stream')
