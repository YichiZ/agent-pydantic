"""Chat service. Start it with `uv run uvicorn agents.personal_assistant.server:app`."""

import asyncio
import json
from collections import defaultdict

import anthropic
from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from agents.personal_assistant.db import create_task, finish_task, get_or_create_user

load_dotenv()  # ANTHROPIC_API_KEY
client = anthropic.AsyncAnthropic()
app = FastAPI()
queues = defaultdict(asyncio.Queue)  # per user: POST puts events in, GET takes them out
connected = []  # the user of each open GET stream


class Message(BaseModel):
    user: str
    text: str


async def answer(message: Message) -> None:
    queue = queues[message.user]
    transcript = [{'role': 'user', 'content': message.text}]
    task_id = create_task(get_or_create_user(message.user), transcript)
    print(f'task {task_id} created [running]: {message.text}')

    reply = ''
    async with client.messages.stream(model='claude-sonnet-5-6', max_tokens=16_000, messages=transcript) as stream:
        async for text in stream.text_stream:
            queue.put_nowait({'text': text})
            reply += text

    finish_task(task_id, [*transcript, {'role': 'assistant', 'content': reply}])
    print(f'task {task_id} finished [done]: {reply}')
    queue.put_nowait({'status': 'done'})


@app.post('/messages', status_code=202)
async def post_message(message: Message, background: BackgroundTasks) -> None:
    background.add_task(answer, message)  # runs after the 202 is sent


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
