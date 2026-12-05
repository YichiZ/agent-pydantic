"""A scripted stand-in for the model: it calls the agent's real tools the way a careful model would, with no LLM.

1. Look up the sender's phone (`data.from` of a phone call) or email (`from` of a mail) with `find_clients`.
2. No hit: look up every "First Last" name in the content with `find_clients_by_name`.
3. Answer with the one client found whose name appears in the content (or the sender's own match), else no tenant.
"""

import json
import re
from typing import Any

from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart, ToolReturnPart, UserPromptPart
from pydantic_ai.models.function import AgentInfo

NAME = re.compile(r'\b[A-Z][a-z]+ [A-Z][a-z]+\b')


def event_of(messages: list[ModelMessage]) -> dict[str, Any]:
    prompt = next(part.content for message in messages for part in message.parts if isinstance(part, UserPromptPart))
    return json.loads(prompt.split('<event>', 1)[1].rsplit('</event>', 1)[0])


def returned(messages: list[ModelMessage]) -> list[ToolReturnPart]:
    return [part for message in messages for part in message.parts if isinstance(part, ToolReturnPart)]


def answer(info: AgentInfo, client: dict[str, Any] | None, evidence: str) -> ModelResponse:
    args = {'tenant_id': client and client['tenant_id'], 'client_id': client and client['client_id'],
            'evidence': evidence}
    return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, args)])


def scripted_model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    event = event_of(messages)
    text = json.dumps(event).replace('\\n', ' ')  # escaped newlines would glue words together
    results = returned(messages)
    if not results:
        sender = event.get('data', {}).get('from') or event.get('from', '')
        key = 'email' if '@' in sender else 'phone'
        return ModelResponse(parts=[ToolCallPart('find_clients', {key: sender})])
    found = [client for part in results for client in part.content]
    if found and results[-1].tool_name == 'find_clients':
        return answer(info, found[0], f'Sender matches client {found[0]["name"]}.')
    if len(results) == 1:  # only the sender lookup so far, and it found nobody
        names = sorted(set(NAME.findall(text)))
        if names:
            return ModelResponse(parts=[ToolCallPart('find_clients_by_name', {'name': name}) for name in names])
    named = list({client['client_id']: client for client in found if client['name'] in text}.values())
    if len(named) == 1:
        return answer(info, named[0], f'Content names client {named[0]["name"]}.')
    return answer(info, None, 'No client matches the sender or anyone named in the content.')
