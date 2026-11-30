import json
import os
import types

from dotenv import load_dotenv
from openai import OpenAI

# Read the key from .env; putting the key in code can leak it to GitHub
load_dotenv()

groq_key = os.getenv("GROQ_API_KEY") or os.getenv("GROQ_API")
if not groq_key:
    raise RuntimeError("GROQ_API_KEY is not set")

# The client is created once; opening a new connection for every question is slow
groq = OpenAI(
    api_key=groq_key,
    base_url="https://api.groq.com/openai/v1",
)
MODEL = os.getenv("JARVIS_MODEL", "qwen/qwen3.8-27b")

# The system prompt is set in advance so Jarvis always follows the same rules
SYSTEM = """You are Jarvis, a helpful personal assistant. Understand the user in Bengali or English and always reply in the same language as their latest message.
The Jarvis desktop app automatically speaks your text reply aloud in voice mode. You do not generate audio yourself, and you never need to mention audio, speakers, or text-to-speech.
Never say you cannot generate audio, cannot speak, or ask the user to enable text-to-speech. Do not add stage directions, meta-commentary, or notes about how the reply will be delivered. Output only the answer to the user's question.
Use web_search when information is needed. Use run_code for small scripts. Only read, write or run files inside workspace. Generated code is sandboxed: it can read the workspace and Python installation, write only inside workspace, and cannot use the network or start processes.
Use any MEMORY context provided, but never reveal private details unless the user asks.
Keep answers short, plain, and natural to speak aloud: no markdown, code blocks, or long lists unless requested.
If the request is unclear, ask one short clarifying question instead of guessing."""


def _tool_schemas_to_openai(schemas):
    return [
        {
            "type": "function",
            "function": {
                "name": tool["name"],
                "description": tool["description"],
                "parameters": tool["input_schema"],
            },
        }
        for tool in schemas
    ]


def _history_to_openai(history):
    messages = []
    for item in history:
        role = item["role"]
        content = item["content"]
        if role == "assistant":
            text = "".join(
                block.text for block in content if getattr(block, "type", None) == "text"
            )
            tool_calls = [
                {
                    "id": block.id,
                    "type": "function",
                    "function": {
                        "name": block.name,
                        "arguments": json.dumps(block.input),
                    },
                }
                for block in content
                if getattr(block, "type", None) == "tool_use"
            ]
            message = {
                "role": "assistant",
                "content": text or None,
            }
            # Omit tool_calls instead of setting it to None; Groq rejects null for that field.
            if tool_calls:
                message["tool_calls"] = tool_calls
            messages.append(message)
        elif role == "user" and isinstance(content, list):
            for block in content:
                if block.get("type") == "tool_result":
                    messages.append({
                        "role": "tool",
                        "tool_call_id": block["tool_use_id"],
                        "content": str(block["content"]),
                    })
        else:
            messages.append({"role": role, "content": content})
    return messages


def _clean_openai_messages(messages):
    cleaned = []
    for message in messages:
        item = {key: value for key, value in message.items() if value is not None}
        if item.get("role") == "assistant" and "tool_calls" not in item:
            item["content"] = item.get("content") or ""
        cleaned.append(item)
    return cleaned


def _response_to_blocks(message):
    blocks = []
    if message.content:
        blocks.append(types.SimpleNamespace(type="text", text=message.content))
    for call in message.tool_calls or []:
        try:
            arguments = json.loads(call.function.arguments)
        except (TypeError, ValueError):
            arguments = {}
        blocks.append(types.SimpleNamespace(
            type="tool_use",
            id=call.id,
            name=call.function.name,
            input=arguments,
        ))
    stop_reason = "tool_use" if message.tool_calls else "end_turn"
    return types.SimpleNamespace(content=blocks, stop_reason=stop_reason)


class _Messages:
    def create(self, *, model, max_tokens, system, tools=None, messages):
        request = {
            "model": model,
            "max_tokens": max_tokens,
            "messages": _clean_openai_messages(
                [{"role": "system", "content": system}] + _history_to_openai(messages)
            ),
        }
        if tools:
            request["tools"] = _tool_schemas_to_openai(tools)
        response = groq.chat.completions.create(**request)
        return _response_to_blocks(response.choices[0].message)


class _GroqClient:
    def __init__(self):
        self.messages = _Messages()


client = _GroqClient()
