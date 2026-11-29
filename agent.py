from llm import client, MODEL, SYSTEM
from tools import TOOL_SCHEMAS, dispatch

# Conversation history builds up here, so Jarvis remembers earlier messages in the next question
history: list = []
MAX_TOOL_TURNS = 8


def ask(user_text: str) -> str:
    history.append({"role": "user", "content": user_text})

    for _ in range(MAX_TOOL_TURNS):
        try:
            response = client.messages.create(
                model=MODEL,
                max_tokens=1024,
                system=SYSTEM,
                tools=TOOL_SCHEMAS,
                messages=history,
            )
        except Exception as e:
            return f"Error: {e}"
        # The assistant's reply (including tool requests) must be kept in history; otherwise Claude loses context on the next step
        history.append({"role": "assistant", "content": response.content})

        # If no tool was requested, the answer is final and the loop exits
        if response.stop_reason != "tool_use":
            return "".join(b.text for b in response.content if b.type == "text")

        # Claude may request several tools at once; run them all and return the results together
        results = []
        for block in response.content:
            if block.type == "tool_use":
                output = dispatch(block.name, block.input)
                print(f"  🔧 {block.name} executed")
                results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,  # Needed to match each result to its request
                    "content": output,
                })
        history.append({"role": "user", "content": results})

    return "Jarvis stopped after too many tool calls. Please try a smaller request."
