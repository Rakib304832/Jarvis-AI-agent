# Jarvis — Project README

## 1. What is Jarvis

Jarvis is a small Python personal assistant built around tool use. In this free-tier version you type into the terminal or speak through a microphone, `main.py` passes your text to `agent.py`, and `agent.py` uses the client in `llm.py` to call the Groq API through the OpenAI-compatible `openai` SDK. Groq can request tools implemented in `tools.py`: `web_search` uses the official `tavily-python` SDK when `TAVILY_API_KEY` is set and falls back to keyless `ddgs` when it is not. Jarvis can also read and write files inside `workspace/`, run Python scripts with `run_code`, ask for human approval through `confirm.py`, keep a conversation going with in-memory `history`, and speak replies with `voice.py` using `gTTS` (kept intentionally). All eight reviewed files (`main.py`, `agent.py`, `llm.py`, `tools.py`, `confirm.py`, `voice.py`, `requirements.txt`, and `.env.example`) are present. A local `.env` file holds the keys and is git-ignored; it is never committed.

## 2. System at a glance

```mermaid
flowchart TD
    U([User: typed text or speech]) -->|text| M[main.py]
    U -->|microphone audio| V[voice.py]
    V -->|text from speech_to_text| M
    M -->|ask user_text| A[agent.py]
    A -->|messages.create with TOOL_SCHEMAS and history| L[llm.py]
    L -->|OpenAI-compatible request| G[(Groq API)]
    G -->|tool_calls converted to tool_use blocks| A
    A -->|dispatch name and input| T[tools.py]
    T -->|ask_permission for write_file and run_code| P[confirm.py]
    P -->|y or n| T
    T -->|web_search with key: Tavily SDK| N1[(Tavily)]
    T -->|web_search without key: ddgs| N2[(DuckDuckGo)]
    T -->|read_file, write_file, run_code inside boundary| W[(workspace/)]
    T -->|tool_result string| A
    G -->|final text| A
    A -->|answer string| M
    M -->|speak answer in voice mode| V
    V -->|MP3 through gTTS and pygame| S([Speakers])
```

`agent.py` never imports `voice.py`: voice is an optional layer around the text agent, and raw audio never reaches Groq — only the text returned by `speech_to_text()` does.

## 3. Files and their relationships

| File name | Purpose | Calls which files | Called by which files |
|---|---|---|---|
| `main.py` | Terminal entry point and voice/text mode switch; reads input, calls `ask()`, prints the answer, and speaks it when voice mode is on. | `agent.py`, `voice.py` (lazy imports of `record`, `speech_to_text`, `speak`) | The user, by running `python main.py` |
| `agent.py` | Runs the tool-use loop, keeps `history`, and returns the final text for one user turn. | `llm.py`, `tools.py` | `main.py` |
| `llm.py` | Owns the shared Groq client adapter, the `MODEL` name, and the `SYSTEM` prompt; converts between the agent's block format and Groq's OpenAI-compatible format. | No project files; uses `openai` and `python-dotenv`, and sends requests to the Groq API | `agent.py` |
| `tools.py` | Declares `TOOL_SCHEMAS`, implements `web_search`, `read_file`, `write_file`, and `run_code`, and dispatches tool calls; it also owns the workspace boundary. | `confirm.py`; uses `tavily-python` and lazily `ddgs` | `agent.py` |
| `confirm.py` | Asks a keyboard `y`/`n` question before a file is written or code is run. | No project files; uses `input()` | `tools.py` (`write_file`, `run_code`) |
| `voice.py` | Records microphone audio, transcribes it with Whisper, and speaks replies with gTTS and pygame. | No project files; uses `sounddevice`, `numpy`, `soundfile`, `faster_whisper`, `gTTS`, and the `pygame` module provided by `pygame-ce` | `main.py` (lazy import) |
| `requirements.txt` | Lists the ten Python libraries the project needs. | No project files | `python -m pip install -r requirements.txt` |
| `.env.example` | Template for `GROQ_API_KEY`, optional `TAVILY_API_KEY`, and `JARVIS_MODEL`. | No project files | The user, during setup |
| `.gitignore` | Keeps `.env`, `venv/`, `workspace/`, `__pycache__/`, and `*.mp3` out of git. | No project files | Git |
| `workspace/` | The only directory Jarvis is allowed to read from or write to; created by `tools.py` on import. | No project files | `tools.py` |
| `README.md` | This documentation; it explains the flow, the code, setup, security, and limitations. | No project files | Readers of the repository |

## 4. Details of each file

### main.py

**Main functions**

- `main()` — runs the terminal loop: read typed or spoken input, handle `exit` and `voice`, call `ask(user_text)`, print the answer, and call `speak(answer)` only when voice mode is on.

**Design patterns**

- **Lazy import**: `from voice import record, speech_to_text` and `from voice import speak` are inside the loop, not at module level, so text-only sessions avoid loading the heavy model in `voice.py`.
- **Mode flag / command switch**: `voice_on` toggles on the literal input `voice`; `exit` breaks the loop and empty input is skipped.

**Important sections**

- `sys.stdout.reconfigure(encoding="utf-8", errors="replace")` runs at module level so the emoji in `agent.py`, `confirm.py`, and `voice.py` do not crash on a Windows `cp1252` console.
- `load_dotenv()` runs at module level, after `from agent import ask`; `llm.py` and `tools.py` also load the environment during that import chain.
- In voice mode, `record()` returns a WAV path or an empty string; `speech_to_text(wav_path)` is called only when the path is non-empty. In text mode input is `input("You: ").strip()`.
- `ask(user_text)` is called for every non-empty, non-command input, and the returned string is printed as `Jarvis: {answer}`.

### agent.py

**Main functions and state**

- `ask(user_text: str) -> str` — performs one complete user turn, including up to `MAX_TOOL_TURNS` rounds of tool calls, and returns the final text.
- `history: list` — module-level list shared by all calls to `ask()` in the current process.
- `MAX_TOOL_TURNS = 8` — stops a response that keeps requesting tools forever.

**Design patterns**

- **Capped agent loop**: `for _ in range(MAX_TOOL_TURNS)` calls `client.messages.create(...)` until the model stops requesting tools, then returns a short message if the cap is reached.
- **Tool result chaining**: every `tool_use` block is answered with a `tool_result` carrying the same `tool_use_id`, appended to `history` as a user message.
- **In-memory conversation state**: `history` gives context to later turns, but is not saved to disk.

**Important sections**

- The user message is appended to `history` before the first model call.
- `response.content` is appended as an assistant message before checking `response.stop_reason`; otherwise the model would lose its own tool requests from the context.
- If `response.stop_reason != "tool_use"`, the text blocks are joined with `"".join(b.text for b in response.content if b.type == "text")` and returned.
- Several `tool_use` blocks in one response are all run through `dispatch(block.name, block.input)`, and their results are appended together in one user message.
- `client.messages.create(...)` is wrapped in `try`/`except`, so an API exception is returned as `"Error: ..."` instead of crashing the terminal loop.
- `agent.py` did not need to change when the backend moved from Anthropic to Groq because `llm.py` preserves the `client.messages.create(...)` / block interface.

### llm.py

**Main objects and functions**

- `groq` — one `openai.OpenAI` instance configured with `base_url="https://api.groq.com/openai/v1"`.
- `client` — a small adapter exposing `client.messages.create(...)`, so `agent.py` keeps its original call shape.
- `MODEL` — model name from `JARVIS_MODEL`, defaulting to `qwen/qwen3.8-27b`.
- `SYSTEM` — the shared system prompt asking Jarvis to reply in Bengali or English, use `web_search` and `run_code` when needed, stay inside `workspace`, and keep answers short.
- `_tool_schemas_to_openai(schemas)` — converts each `TOOL_SCHEMAS` entry into an OpenAI/Groq `function` tool.
- `_history_to_openai(history)` — converts stored user, assistant, and `tool_result` blocks into OpenAI messages, including `tool_calls` and `role="tool"` entries.
- `_response_to_blocks(message)` — converts a Groq `message` back into `text` / `tool_use` blocks with a `stop_reason`.
- `_Messages.create(...)` — sends `system`, `messages`, and converted `tools` to `groq.chat.completions.create(...)`.
- `_GroqClient` — holds the `_Messages` adapter as `client.messages`.

**Design patterns**

- **Provider adapter / shim**: Groq's OpenAI-compatible tool format is translated at the boundary, so the agent loop and its Anthropic-style history remain unchanged.
- **Client singleton**: one `groq` instance is reused for every request instead of creating a new connection per question.
- **Centralized configuration**: model, key, base URL, and prompt live in one file.

**Important sections**

- `load_dotenv()` runs at import, before `groq` is created; a missing `GROQ_API_KEY` (or the `GROQ_API` alias) raises `RuntimeError` with a clear message.
- `_tool_schemas_to_openai()` maps `input_schema` to `function.parameters` and keeps `name` and `description` unchanged.
- `_history_to_openai()` reassembles assistant text blocks and turns `tool_use` blocks into `tool_calls` with JSON arguments; `tool_result` blocks become `role="tool"` messages with matching `tool_call_id`.
- `_response_to_blocks()` uses `"tool_use"` as `stop_reason` when Groq returns `tool_calls`, otherwise `"end_turn"`, which is what the capped loop in `agent.py` expects.
- `MODEL` defaults to `qwen/qwen3.8-27b`, which supports parallel tool calls; `openai/gpt-oss-20b` is faster but does not support parallel tool use.

### tools.py

**Main functions**

- `_safe_path(filename: str) -> Path` — resolves a filename and rejects a path outside `WORKSPACE`.
- `web_search(query: str) -> str` — uses `tavily.search(query=query, max_results=5, search_depth="advanced", include_favicon=True, include_usage=True)` when `tavily` exists, otherwise lazily imports `ddgs` and uses `DDGS().text(query, max_results=5)`.
- `read_file(filename: str) -> str` — reads a UTF-8 file inside `workspace/`.
- `write_file(filename: str, content: str) -> str` — asks permission, then writes a UTF-8 file inside `workspace/`.
- `run_code(filename: str, code: str) -> str` — asks permission, writes a Python script inside `workspace/`, runs it with `sys.executable`, and returns the exit code plus output.
- `dispatch(name: str, args: dict) -> str` — looks up a tool, calls it, and converts exceptions into error strings.

**Main data**

- `WORKSPACE` — `Path(__file__).parent / "workspace"`, created with `mkdir(exist_ok=True)`.
- `tavily` — a `TavilyClient` built from `TAVILY_API_KEY` when that key is set, otherwise `None`.
- `TOOL_SCHEMAS` — the tool definitions sent to the model.
- `TOOL_FUNCTIONS` — the registry mapping tool names to real functions.

**Design patterns**

- **Tool registry / dispatch table**: `TOOL_SCHEMAS` describes tools to the model and `TOOL_FUNCTIONS` maps a name to a Python function; both must be updated together when adding a tool.
- **Optional provider with keyless fallback**: Tavily is used when configured; `ddgs` is imported only inside `web_search` when no Tavily key exists.
- **Path sandboxing**: `_safe_path()` uses `.resolve()` so paths such as `../secret.txt` are rejected.
- **Errors as data**: `dispatch()` catches `Exception` and returns `"Error: ..."` as a normal tool result, so the model can react instead of the assistant crashing.
- **Permission gate at the call site**: `confirm.ask_permission()` is called inside `write_file` and `run_code`, not inside `dispatch()`.

**Important sections**

- `WORKSPACE.mkdir(exist_ok=True)`, `load_dotenv()`, and the optional `TavilyClient(...)` run at import time.
- A missing `TAVILY_API_KEY` no longer stops the program; it simply selects the `ddgs` fallback.
- `web_search` returns Tavily `title`/`content` or ddgs `title`/`body`, and treats a response without results as an empty search.
- `_safe_path()` checks `WORKSPACE.resolve() not in path.parents and path != WORKSPACE.resolve()`, which allows files inside the workspace (and the workspace directory itself) only.
- `write_file` calls `ask_permission(f"Write to '{filename}'?")` before `path.write_text(content, encoding="utf-8")`.
- `run_code` calls `ask_permission(f"Write and run '{filename}'?")`, writes the script, then uses `subprocess.run([sys.executable, str(path)], cwd=WORKSPACE, capture_output=True, text=True, timeout=30)`; no shell is used.

### confirm.py

**Main functions**

- `ask_permission(question: str) -> bool` — prints a `⚠️` prompt, reads the keyboard answer with `input()`, and returns `True` only for `y` or `yes`.

**Design patterns**

- **Human in the loop**: a single dedicated function is the approval gate for every file write and code execution.

**Important sections**

- The check is deliberately keyboard-based: even in voice mode, approval must be typed rather than spoken.

### voice.py

**Main functions**

- `record() -> str` — waits for Enter, collects microphone chunks in a nested `callback`, writes a 16 kHz WAV file with a unique name in the temp folder, and returns its path or `""` if nothing was recorded.
- `speech_to_text(wav_path: str) -> str` — transcribes with `language=None` so Whisper detects Bengali or English, then joins the segments.
- `speak(text: str) -> None` — chooses `bn` or `en` for gTTS based on Bengali characters, saves a uniquely named MP3, plays it with `pygame`, waits until playback finishes, then unloads and deletes it.

**Main data**

- `SAMPLE_RATE = 16000` — the rate Whisper expects.
- `_whisper` — one `WhisperModel("small", device="cpu", compute_type="int8")` loaded at import.

**Design patterns**

- **One-time model load**: `_whisper` is created once at module import rather than once per sentence.
- **Lazy import from `main.py`**: the expensive import happens only when voice mode is first enabled.
- **Streaming callback**: the nested `callback` appends small `indata.copy()` chunks to `frames`, which are combined with `np.concatenate(frames)`.

**Important sections**

- `record()` uses two `input()` prompts (start and stop) and `sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", callback=callback)`; an empty recording returns `""` instead of calling `np.concatenate([])`.
- `tempfile.mkstemp()` creates unique WAV and MP3 paths, avoiding collisions between runs.
- `pygame.mixer.init()` is called inside `speak()` in a `try`/`finally` block, so a missing audio device does not break the import of `voice.py`.
- `speak()` polls `pygame.mixer.music.get_busy()` with `pygame.time.wait(100)` so replies do not overlap, then calls `pygame.mixer.music.unload()` and removes the MP3.
- gTTS is kept as the text-to-speech engine; no offline TTS replacement was added.

### requirements.txt

Declares `openai`, `tavily-python`, `ddgs`, `python-dotenv`, `faster-whisper`, `sounddevice`, `numpy`, `soundfile`, `gTTS`, and `pygame-ce`. `pygame-ce` provides the same `import pygame` API and has wheels for newer Python versions. No versions are pinned, so installs follow whatever the package index resolves.

### .env.example

Template containing `GROQ_API_KEY`, an optional blank `TAVILY_API_KEY`, and `JARVIS_MODEL`. Copy it to `.env`, add a free Groq key, optionally add a Tavily key, and keep `.env` out of git.

### .gitignore

Ignores `.env`, `venv/`, `workspace/`, `__pycache__/`, and `*.mp3`, so keys, generated files, and caches are not committed.

### workspace/

The sandbox directory for Jarvis's files. `tools.py` creates it on import and `_safe_path()` limits every `read_file`, `write_file`, and `run_code` path to this location.

### README.md

This file: documentation of the flow, the code, setup, security, and limitations. It does not change or add comments in any source file.

## 5. Full request walkthrough

### Example A: "What is today's news?"

1. `main.py` reads the line with `input("You: ").strip()` and calls `ask(user_text)`.
2. `agent.py` appends `{"role": "user", "content": user_text}` to `history`, then calls `client.messages.create(...)` using `MODEL`, `SYSTEM`, `TOOL_SCHEMAS`, and `history`.
3. `llm.py` converts `TOOL_SCHEMAS` and `history` into Groq's OpenAI-compatible request, and Groq returns `tool_calls` for `web_search`.
4. `_response_to_blocks()` converts those into `tool_use` blocks with `stop_reason == "tool_use"`. `agent.py` appends the assistant blocks to `history` and calls `dispatch("web_search", block.input)`.
5. `tools.dispatch` finds `web_search` in `TOOL_FUNCTIONS`. With `TAVILY_API_KEY`, `web_search` calls `tavily.search(query=query, max_results=5, search_depth="advanced", include_favicon=True, include_usage=True)`; without it, `web_search` calls `DDGS().text(query, max_results=5)`.
6. `agent.py` wraps the result string in a `tool_result` with the matching `tool_use_id`, appends it to `history` as a user message, and loops. `llm.py` converts that history into a `role="tool"` message, and Groq returns final text.
7. `main.py` prints `Jarvis: {answer}`. If `voice_on` is true, it also calls `voice.speak(answer)`.

### Example B: "Write one line into workspace/notes.txt"

1. Steps 1–4 are the same, but Groq requests `write_file` with `filename` and `content`.
2. `tools.dispatch` calls `write_file(filename, content)`.
3. `_safe_path(filename)` calls `.resolve()` and rejects a path outside `WORKSPACE`, so `../secret.txt` fails here with `ValueError` (which `dispatch()` turns into an error string).
4. **Permission happens here**: `write_file` calls `confirm.ask_permission("Write to 'notes.txt'?")` before any write.
5. `confirm.py` prints the `⚠️` prompt and reads the keyboard. Without `y`/`yes`, `write_file` returns `"The user did not grant permission, so the file was not written."` and no file is touched.
6. With approval, `path.write_text(content, encoding="utf-8")` runs and `"'notes.txt' has been written."` is returned.
7. `agent.py` puts that string into `history` as a `tool_result`, and Groq produces the final answer that `main.py` prints.

### Example C: "Run a Python script that adds 2 and 3"

1. `agent.py` sends the request with the `SYSTEM` prompt from `llm.py`, which mentions `run_code`.
2. Groq requests `run_code` with a `filename` and the script in `code`.
3. `run_code` passes the filename through `_safe_path()` first.
4. **Permission happens here**: `run_code` calls `confirm.ask_permission("Write and run '<filename>'?")` before writing and executing. A refusal returns `"The user did not grant permission, so the code was not run."`
5. After approval, the script is written and `subprocess.run(...)` executes it with `cwd=WORKSPACE` and `timeout=30`. The returned string contains `Exit code:` plus combined stdout/stderr.
6. `agent.py` appends that as a `tool_result` and Groq gives the final answer.

## 6. How voice mode is added

Voice mode is an optional layer around the unchanged text agent. Typing `voice` in `main.py` toggles `voice_on`; from then on, `record()` waits for Enter, opens an `InputStream`, waits for a second Enter to stop, and saves a WAV file in the temp folder. `speech_to_text()` transcribes it and the resulting string goes to `ask(user_text)` exactly as if it had been typed. The answer is printed as usual and then passed to `speak()`, which creates an MP3 with gTTS and plays it through pygame.

`main.py` uses lazy imports for `voice.py` because that module creates `_whisper` at import time. Loading the Whisper `"small"` model takes several seconds, so text-only users would otherwise pay that cost at startup; `pygame.mixer.init()` is called only inside `speak()`. `agent.py`, `llm.py`, `tools.py`, and `confirm.py` have no voice dependency and need no changes. gTTS was deliberately kept as the speech engine.

## 7. Security design

- **Folder boundary**: `WORKSPACE = Path(__file__).parent / "workspace"` and `_safe_path()` call `.resolve()` so `read_file`, `write_file`, and `run_code` stay inside `workspace/`; paths such as `../secret.txt` are rejected with `ValueError`.
- **Human permission**: `write_file` and `run_code` call `confirm.ask_permission()` before touching the filesystem or starting a process. A refusal returns a plain string and changes nothing.
- **Execution limits**: `run_code` uses `subprocess.run` with an argument list (no `shell=True`), sets `cwd=WORKSPACE`, captures output, and applies `timeout=30`. This is not a full operating-system sandbox.
- **Errors returned to the model**: `dispatch()` catches exceptions and returns `"Error: ..."` as a tool result. The model can see what went wrong and try a different filename or tool instead of the assistant crashing.
- **Secrets out of source**: `GROQ_API_KEY` is required by `llm.py`; `TAVILY_API_KEY` is optional and used by `tools.py`. Both are read from `.env` via `load_dotenv()`, and `.env` is listed in `.gitignore`. No key is stored in code or in `.env.example`.

## 8. Setup

1. Create a free Groq key at `https://console.groq.com` (no credit card for the Free plan). Optionally create a Tavily key if you prefer Tavily search over the keyless `ddgs` fallback.
2. Run these commands in Windows PowerShell from the folder containing `main.py` (in this checkout: `F:\Jarvis ai agent\jarvis`):

```powershell
cd "F:\Jarvis ai agent\jarvis"
py -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env
python main.py
```

If PowerShell blocks the activation script, run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` first.

3. Fill `.env` with your values:

```
GROQ_API_KEY=your_real_groq_key
TAVILY_API_KEY=
JARVIS_MODEL=qwen/qwen3.8-27b
```

`GROQ_API_KEY` is used by `openai.OpenAI(...)` in `llm.py` with `base_url="https://api.groq.com/openai/v1"`. `TAVILY_API_KEY` is optional: leave it blank to use `ddgs`, or paste a Tavily key to use the official SDK. If `JARVIS_MODEL` is unset, `llm.py` falls back to `qwen/qwen3.8-27b`. The first voice run downloads the Whisper `"small"` model automatically, and gTTS needs internet for spoken replies.

Groq's published free limits (November 2026) for `qwen/qwen3.8-27b`, `openai/gpt-oss-20b`, and `openai/gpt-oss-120b` are 30 requests/minute, 1,000 requests/day, 8,000 tokens/minute, and 200,000 tokens/day per organization. Check your console for exact limits.

## 9. Known limitations

- A Groq API key and internet access are still required; this is a free tier, not an offline model. The `GROQ_API` alias is accepted in code, but `.env.example` documents `GROQ_API_KEY`.
- `TAVILY_API_KEY` is optional. Without it, `web_search` uses `ddgs`, which is an unofficial scraper of DuckDuckGo results: it can be rate-limited, return empty results, or change behavior if DuckDuckGo changes its pages.
- `gTTS` requires internet access, and there is no offline text-to-speech fallback. Whisper `"small"` can be slow on CPU; `"base"` is suggested in the source comment as an alternative.
- `confirm.py` uses `input()`, so the permission prompt still needs the keyboard even in voice mode; this is intentional but easy to forget.
- `history` is a module-level list in `agent.py`, so conversation history lasts only for the current session and is lost when the process exits; there is no persistent memory.
- The default `MODEL` value `qwen/qwen3.8-27b` supports parallel tool calls. `openai/gpt-oss-20b` is faster but does not support parallel tool use. A custom `JARVIS_MODEL` value is not validated before the first request.
- Groq rate limits are per model and shared by the whole organization; HTTP 429 is possible during bursts. `agent.py` returns a plain `"Error: ..."` string for API failures rather than retrying with backoff.
- `requirements.txt` pins no versions and declares no Python version. `pygame-ce` is used instead of `pygame` because `pygame` 2.6.1 failed to build on Python 3.14 in this checkout.
- `TOOL_SCHEMAS` and `TOOL_FUNCTIONS` are maintained separately. Forgetting either one produces a tool the model cannot call, or an `"Error: ..."` result from `dispatch()` for an unknown name.
- The agent loop is capped at `MAX_TOOL_TURNS = 8`. A request that legitimately needs more rounds returns "Jarvis stopped after too many tool calls. Please try a smaller request." and the partial tool results stay in `history`.
- `max_tokens=1024` caps each Groq response, and any `stop_reason` other than `"tool_use"` (for example a token limit) is treated as a final answer, possibly truncated.
- `dispatch()` catches all `Exception`s broadly, so tracebacks are hidden and the model receives only `"Error: ..."`; this can hide bugs and cause retries.
- `web_search` tolerates missing `results`, `title`, `content`, or `body`, but an empty or unexpectedly shaped response yields an empty string rather than a useful error.
- `run_code` executes with the privileges of the user running Jarvis. `_safe_path()` and `confirm.py` reduce risk but do not isolate the process from the operating system, environment variables, disk, or network; `timeout=30` limits wall-clock time only.
- `run_code` leaves the generated script in `workspace/` after execution; nothing deletes it.
- `pygame.mixer.init()` is deferred to `speak()`, so text-only mode no longer needs an audio device, but speaking will still fail on a machine without one; `sounddevice` and `pygame-ce` can also need extra setup on Windows.
- Recording has no wake word: both start and stop are triggered by pressing Enter. Using speakers and a microphone together can cause echo; headphones are recommended.
- `record()` and `speak()` use `tempfile.mkstemp()` for unique names. The MP3 is removed after playback, but the recorded WAV is left in the temp folder and is not deleted.
- Replies are spoken only when `voice_on` is true; in text mode the answer is printed but not spoken.
- This checkout has a nested layout: the source files are inside the `jarvis/` git repository, while the parent folder tracks `jarvis` as a gitlink without a `.gitmodules` entry. Commits and the push described here apply to the inner repository; the parent gitlink is not updated by them.

## 10. Next steps

- **Phase 2 — Code**: already implemented as `run_code` with a workspace path check and `confirm.ask_permission()` approval. Remaining work could add a stronger OS-level sandbox, cleanup of generated scripts, and limits beyond `timeout=30`.
- **Phase 3 — PC control**: add mouse, keyboard, and application control, with explicit confirmation before every action.
- **Phase 4 — Calls**: connect Jarvis to voice calls or telephony so it can speak with the user outside the terminal.
- **Phase 5 — Recharge**: support recharge or payment flows with human approval at every irreversible step.
- **Phase 6 — Memory**: replace the in-memory `history` in `agent.py` with persistent storage and retrieval so Jarvis remembers across sessions.
