import os
import threading
import time
import types

import memory
from llm import MODEL, SYSTEM, client
from tools import TOOL_SCHEMAS, dispatch

MAX_TOOL_TURNS = 8
MAX_HISTORY_TURNS = max(1, int(os.getenv("JARVIS_HISTORY_TURNS", "12") or "12"))

# history holds the active turn (including tool results). _TURNS keeps a compact,
# bounded record of finished turns so context does not grow forever.
history: list = []
_TURNS: list = []


def _rebuild_history():
    rebuilt = []
    for user_text, answer in _TURNS[-MAX_HISTORY_TURNS:]:
        rebuilt.append({"role": "user", "content": user_text})
        rebuilt.append({
            "role": "assistant",
            "content": [types.SimpleNamespace(type="text", text=answer)],
        })
    return rebuilt


def _finish(user_text, answer):
    _TURNS.append((user_text, answer))
    del _TURNS[:-MAX_HISTORY_TURNS]
    history[:] = _rebuild_history()
    if memory.enabled():
        threading.Thread(
            target=memory.maybe_update, args=(user_text, answer), daemon=True
        ).start()
    return answer


def ask(user_text: str) -> str:
    system = SYSTEM
    if memory.enabled():
        context = memory.context_text()
        if context:
            system += "\n\n" + context

    history.append({"role": "user", "content": user_text})
    retries = 0
    for _ in range(MAX_TOOL_TURNS):
        try:
            response = client.messages.create(
                model=MODEL,
                max_tokens=1024,
                system=system,
                tools=TOOL_SCHEMAS,
                messages=history,
            )
        except Exception as exc:
            if "429" in str(exc) and retries < 1:
                retries += 1
                time.sleep(1)
                continue
            if "429" in str(exc):
                return _finish(user_text, "I'm rate limited right now. Please try again in a moment.")
            return _finish(user_text, f"Error: {exc}")

        # Keep the assistant's own tool requests in the active history.
        history.append({"role": "assistant", "content": response.content})

        if response.stop_reason != "tool_use":
            answer = "".join(
                block.text for block in response.content if getattr(block, "type", None) == "text"
            )
            return _finish(user_text, answer)

        results = []
        for block in response.content:
            if getattr(block, "type", None) == "tool_use":
                output = dispatch(block.name, block.input)
                print(f"  🔧 {block.name} executed")
                results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": output,
                })
        history.append({"role": "user", "content": results})

    return _finish(user_text, "Jarvis stopped after too many tool calls. Please try a smaller request.")
