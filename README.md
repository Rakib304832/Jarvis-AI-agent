# Jarvis — Project README

## 1. What is Jarvis

Jarvis is a small Python personal assistant built around Claude's tool use: you type into the terminal or speak through a microphone, `main.py` passes your text to `agent.py`, and `agent.py` uses the shared client in `llm.py` to talk to Claude, which can request tools implemented in `tools.py`. This version can search the web with `web_search`, read and write files inside `workspace/`, run Python scripts with `run_code`, ask for human approval through `confirm.py` before writing or executing anything, keep a conversation going with in-memory `history`, and speak replies with `voice.py` when voice mode is enabled. All eight files requested for this review (`main.py`, `agent.py`, `llm.py`, `tools.py`, `confirm.py`, `voice.py`, `requirements.txt`, and `.env.example`) are present; none are missing. The real `.env` file is deliberately not present and must be created locally from `.env.example`.

## 2. System at a glance

```mermaid
flowchart TD
    U([User: typed text or speech]) -->|text| M[main.py]
    U -->|microphone audio| V[voice.py]
    V -->|text from speech_to_text| M
    M -->|ask user_text| A[agent.py]
    A -->|messages.create with TOOL_SCHEMAS and history| L[llm.py]
    L -->|Anthropic API request| C[(Claude)]
    C -->|tool_use blocks| A
    A -->|dispatch name and input| T[tools.py]
    T -->|ask_permission for write_file and run_code| P[confirm.py]
    P -->|y or n| T
    T -->|web_search| N[(Internet via Tavily)]
    T -->|read_file, write_file, run_code inside boundary| W[(workspace/)]
    T -->|tool_result string| A
    C -->|final text| A
    A -->|answer string| M
    M -->|speak answer in voice mode| V
    V -->|MP3 through gTTS and pygame| S([Speakers])
```

`agent.py` never imports `voice.py`: voice is an optional layer around the text agent, and raw audio never reaches Claude — only the text returned by `speech_to_text()` does.

## 3. Files and their relationships

| File name | Purpose | Calls which files | Called by which files |
|---|---|---|---|
| `main.py` | Terminal entry point and voice/text mode switch; reads input, calls `ask()`, prints the answer, and speaks it when voice mode is on. | `agent.py`, `voice.py` (lazy imports of `record`, `speech_to_text`, `speak`) | The user, by running `python main.py` |
| `agent.py` | Runs the tool-use loop, keeps `history`, and returns the final text for one user turn. | `llm.py`, `tools.py` | `main.py` |
| `llm.py` | Owns the single `client`, the `MODEL` name, and the `SYSTEM` prompt used for every Claude request. | No project files; uses `anthropic` and `python-dotenv`, and sends requests to the Anthropic API (Claude) | `agent.py` |
| `tools.py` | Declares `TOOL_SCHEMAS`, implements `web_search`, `read_file`, `write_file`, and `run_code`, and dispatches tool calls; it also owns the workspace boundary. | `confirm.py` | `agent.py` |
| `confirm.py` | Asks a keyboard `y`/`n` question before a file is written or code is run. | No project files; uses `input()` | `tools.py` (`write_file`, `run_code`) |
| `voice.py` | Records microphone audio, transcribes it with Whisper, and speaks replies with gTTS and pygame. | No project files; uses `sounddevice`, `numpy`, `soundfile`, `faster_whisper`, `gTTS`, and `pygame` | `main.py` (lazy import) |
| `requirements.txt` | Lists the nine Python libraries the project needs. | No project files | `python -m pip install -r requirements.txt` |
| `.env.example` | Template for `ANTHROPIC_API_KEY`, `TAVILY_API_KEY`, and `JARVIS_MODEL`. | No project files | The user, during setup |
| `.gitignore` | Keeps `.env`, `venv/`, `workspace/`, `__pycache__/`, and `*.mp3` out of git. | No project files | Git |
| `workspace/` | The only directory Jarvis is allowed to read from or write to; created by `tools.py` on import. | No project files | `tools.py` |
| `README.md` | This documentation; it explains the flow, the code, setup, and limitations without changing any source file. | No project files | Readers of the repository |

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

- **Capped agent loop**: `for _ in range(MAX_TOOL_TURNS)` calls `client.messages.create(...)` until Claude stops requesting tools, then returns a short message if the cap is reached.
- **Tool result chaining**: every `tool_use` block is answered with a `tool_result` carrying the same `tool_use_id`, appended to `history` as a user message.
- **In-memory conversation state**: `history` gives context to later turns, but is not saved to disk.

**Important sections**

- The user message is appended to `history` before the first Claude call.
- `response.content` is appended as an assistant message before checking `response.stop_reason`; otherwise Claude would lose its own tool requests from the context.
- If `response.stop_reason != "tool_use"`, the text blocks are joined with `"".join(b.text for b in response.content if b.type == "text")` and returned.
- Several `tool_use` blocks in one response are all run through `dispatch(block.name, block.input)`, and their results are appended together in one user message.
- `client.messages.create(...)` is wrapped in `try`/`except`, so an API exception is returned as `"Error: ..."` instead of crashing the terminal loop.

### llm.py

**Main objects**

- `client` — a single `anthropic.Anthropic()` instance created at import time.
- `MODEL` — model name from `JARVIS_MODEL`, defaulting to `claude-haiku-5-5`.
- `SYSTEM` — the shared system prompt asking Jarvis to reply in Bengali or English, use `web_search` and `run_code` when needed, stay inside `workspace`, and keep answers short.

**Design patterns**

- **Client singleton**: one client instance is reused for every request instead of creating a new connection per question.
- **Centralized configuration**: model and prompt live in one file, so `agent.py` does not hard-code them.

**Important sections**

- `load_dotenv()` runs at import, before `client` is created; a missing `ANTHROPIC_API_KEY` raises `RuntimeError` with a clear message.
- `MODEL` defaults to `claude-haiku-5-5`, which is a current Anthropic API ID; set `JARVIS_MODEL` in `.env` to override it.

### tools.py

**Main functions**

- `_safe_path(filename: str) -> Path` — resolves a filename and rejects a path outside `WORKSPACE`.
- `web_search(query: str) -> str` — calls `tavily.search(query=query, max_results=5)` and returns titles plus content using `.get()` for missing keys.
- `read_file(filename: str) -> str` — reads a UTF-8 file inside `workspace/`.
- `write_file(filename: str, content: str) -> str` — asks permission, then writes a UTF-8 file inside `workspace/`.
- `run_code(filename: str, code: str) -> str` — asks permission, writes a Python script inside `workspace/`, runs it with `sys.executable`, and returns the exit code plus output.
- `dispatch(name: str, args: dict) -> str` — looks up a tool, calls it, and converts exceptions into error strings.

**Main data**

- `WORKSPACE` — `Path(__file__).parent / "workspace"`, created with `mkdir(exist_ok=True)`.
- `tavily` — a `TavilyClient` built from `TAVILY_API_KEY`.
- `TOOL_SCHEMAS` — the tool definitions sent to Claude.
- `TOOL_FUNCTIONS` — the registry mapping tool names to real functions.

**Design patterns**

- **Tool registry / dispatch table**: `TOOL_SCHEMAS` describes tools to the model and `TOOL_FUNCTIONS` maps a name to a Python function; both must be updated together when adding a tool.
- **Path sandboxing**: `_safe_path()` uses `.resolve()` so paths such as `../secret.txt` are rejected.
- **Errors as data**: `dispatch()` catches `Exception` and returns `"Error: ..."` as a normal tool result, so Claude can react instead of the assistant crashing.
- **Permission gate at the call site**: `confirm.ask_permission()` is called inside `write_file` and `run_code`, not inside `dispatch()`.

**Important sections**

- `WORKSPACE.mkdir(exist_ok=True)`, `load_dotenv()`, and `TavilyClient(...)` run at import time; a missing `TAVILY_API_KEY` raises `RuntimeError` with a clear message instead of failing later inside a search.
- `_safe_path()` checks `WORKSPACE.resolve() not in path.parents and path != WORKSPACE.resolve()`, which allows files inside the workspace (and the workspace directory itself) only.
- `write_file` calls `ask_permission(f"Write to '{filename}'?")` before `path.write_text(content, encoding="utf-8")`.
- `run_code` calls `ask_permission(f"Write and run '{filename}'?")`, writes the script, then uses `subprocess.run([sys.executable, str(path)], cwd=WORKSPACE, capture_output=True, text=True, timeout=30)`; no shell is used.
- `web_search` sends only `title` and `content` from each result to the model to keep the context small, and treats a response without `results` as an empty search.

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

### requirements.txt

Declares `anthropic`, `tavily-python`, `python-dotenv`, `faster-whisper`, `sounddevice`, `numpy`, `soundfile`, `gTTS`, and `pygame`. No versions are pinned, so installs follow whatever the package index resolves.

### .env.example

Template containing `ANTHROPIC_API_KEY`, `TAVILY_API_KEY`, and `JARVIS_MODEL`. Copy it to `.env`, replace the placeholders with real values, and keep `.env` out of git.

### .gitignore

Ignores `.env`, `venv/`, `workspace/`, `__pycache__/`, and `*.mp3`, so keys, generated files, and caches are not committed.

### workspace/

The sandbox directory for Jarvis's files. `tools.py` creates it on import and `_safe_path()` limits every `read_file`, `write_file`, and `run_code` path to this location.

### README.md

This file: documentation of the flow, the code, setup, security, and limitations. It does not change or add comments in any source file.

## 5. Full request walkthrough

### Example A: "What is today's news?"

1. `main.py` reads the line with `input("You: ").strip()` and calls `ask(user_text)`.
2. `agent.py` appends `{"role": "user", "content": user_text}` to `history`, then calls `client.messages.create(...)` using `MODEL`, `SYSTEM`, `TOOL_SCHEMAS`, and `history` from `llm.py` and `tools.py`.
3. Claude returns a `tool_use` block for `web_search`. `agent.py` appends the assistant `response.content` to `history`, sees `stop_reason == "tool_use"`, and calls `dispatch("web_search", block.input)`.
4. `tools.dispatch` finds `web_search` in `TOOL_FUNCTIONS` and calls `web_search(query)`, which runs `tavily.search(query=query, max_results=5)` and returns joined titles and content from the internet.
5. `agent.py` wraps that string in a `tool_result` with the matching `tool_use_id`, appends it to `history` as a user message, and loops. Claude now sees the search result and returns final text.
6. `main.py` prints `Jarvis: {answer}`. If `voice_on` is true, it also calls `voice.speak(answer)`.

### Example B: "Write one line into workspace/notes.txt"

1. Steps 1–3 are the same, but Claude requests `write_file` with `filename` and `content`.
2. `tools.dispatch` calls `write_file(filename, content)`.
3. `_safe_path(filename)` calls `.resolve()` and rejects a path outside `WORKSPACE`, so `../secret.txt` fails here with `ValueError` (which `dispatch()` turns into an error string).
4. **Permission happens here**: `write_file` calls `confirm.ask_permission("Write to 'notes.txt'?")` before any write.
5. `confirm.py` prints the `⚠️` prompt and reads the keyboard. Without `y`/`yes`, `write_file` returns `"The user did not grant permission, so the file was not written."` and no file is touched.
6. With approval, `path.write_text(content, encoding="utf-8")` runs and `"'notes.txt' has been written."` is returned.
7. `agent.py` puts that string into `history` as a `tool_result`, and Claude produces the final answer that `main.py` prints.

### Example C: "Run a Python script that adds 2 and 3"

1. `agent.py` sends the request with the `SYSTEM` prompt from `llm.py`, which mentions `run_code`.
2. Claude requests `run_code` with a `filename` and the script in `code`.
3. `run_code` passes the filename through `_safe_path()` first.
4. **Permission happens here**: `run_code` calls `confirm.ask_permission("Write and run '<filename>'?")` before writing and executing. A refusal returns `"The user did not grant permission, so the code was not run."`
5. After approval, the script is written and `subprocess.run(...)` executes it with `cwd=WORKSPACE` and `timeout=30`. The returned string contains `Exit code:` plus combined stdout/stderr.
6. `agent.py` appends that as a `tool_result` and Claude gives the final answer.

## 6. How voice mode is added

Voice mode is an optional layer around the unchanged text agent. Typing `voice` in `main.py` toggles `voice_on`; from then on, `record()` waits for Enter, opens an `InputStream`, waits for a second Enter to stop, and saves a WAV file in the temp folder. `speech_to_text()` transcribes it and the resulting string goes to `ask(user_text)` exactly as if it had been typed. The answer is printed as usual and then passed to `speak()`, which creates an MP3 with gTTS and plays it through pygame.

`main.py` uses lazy imports for `voice.py` because that module creates `_whisper` at import time. Loading the Whisper `"small"` model takes several seconds, so text-only users would otherwise pay that cost at startup; `pygame.mixer.init()` is now called only inside `speak()`. `agent.py`, `llm.py`, `tools.py`, and `confirm.py` have no voice dependency and need no changes.

## 7. Security design

- **Folder boundary**: `WORKSPACE = Path(__file__).parent / "workspace"` and `_safe_path()` call `.resolve()` so `read_file`, `write_file`, and `run_code` stay inside `workspace/`; paths such as `../secret.txt` are rejected with `ValueError`.
- **Human permission**: `write_file` and `run_code` call `confirm.ask_permission()` before touching the filesystem or starting a process. A refusal returns a plain string and changes nothing.
- **Execution limits**: `run_code` uses `subprocess.run` with an argument list (no `shell=True`), sets `cwd=WORKSPACE`, captures output, and applies `timeout=30`. This is not a full operating-system sandbox.
- **Errors returned to the model**: `dispatch()` catches exceptions and returns `"Error: ..."` as a tool result. Claude can see what went wrong and try a different filename or tool instead of the assistant crashing.
- **Secrets out of source**: API keys are read from `.env` via `load_dotenv()`, and `.env` is listed in `.gitignore`. No key is stored in code or in `.env.example`; both `llm.py` and `tools.py` fail fast with `RuntimeError` if a required key is missing.

## 8. Setup

Run these commands in Windows PowerShell from the folder containing `main.py` (in this checkout: `F:\Jarvis ai agent\jarvis`):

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

Fill `.env` with real values:

```
ANTHROPIC_API_KEY=your_real_anthropic_key
TAVILY_API_KEY=your_real_tavily_key
JARVIS_MODEL=claude-haiku-5-5
```

`ANTHROPIC_API_KEY` is used by `anthropic.Anthropic()` in `llm.py`, and `TAVILY_API_KEY` is used by `TavilyClient` in `tools.py`; either one missing raises `RuntimeError` with a clear message at import. If `JARVIS_MODEL` is unset, `llm.py` falls back to `claude-haiku-5-5`. The first voice run downloads the Whisper `"small"` model automatically.

## 9. Known limitations

- `confirm.py` uses `input()`, so the permission prompt still needs the keyboard even in voice mode; this is intentional but easy to forget.
- `gTTS` requires internet access, and there is no offline text-to-speech fallback. Whisper `"small"` can be slow on CPU; `"base"` is suggested in the source comment as an alternative.
- `history` is a module-level list in `agent.py`, so conversation history lasts only for the current session and is lost when the process exits; there is no persistent memory.
- The default `MODEL` value `claude-haiku-5-5` is a current Anthropic API ID, but the code does not validate a custom `JARVIS_MODEL` value before sending the first request.
- `requirements.txt` pins no versions and declares no Python version, so compatibility with a specific interpreter (for example Python 3.12.10) is not enforced anywhere in the project.
- Both `llm.py` and `tools.py` now call `load_dotenv()` themselves, so `.env` is loaded regardless of import order; only the keys named in `.env.example` are supported.
- `TOOL_SCHEMAS` and `TOOL_FUNCTIONS` are maintained separately. Forgetting either one produces a tool the model cannot call, or an `"Error: ..."` result from `dispatch()` for an unknown name.
- The agent loop is capped at `MAX_TOOL_TURNS = 8`. A request that legitimately needs more rounds returns "Jarvis stopped after too many tool calls. Please try a smaller request." and the partial tool results stay in `history`.
- `max_tokens=1024` caps each Claude response, and any `stop_reason` other than `"tool_use"` (for example a token limit) is treated as a final answer, possibly truncated.
- `dispatch()` catches all `Exception`s broadly, so tracebacks are hidden and the model receives only `"Error: ..."`; this can hide bugs and cause retries.
- `web_search` now tolerates missing `results`, `title`, or `content`, but an empty or unexpectedly shaped response yields an empty string rather than a useful error.
- Both API keys are checked at import time. A missing `ANTHROPIC_API_KEY` or `TAVILY_API_KEY` raises `RuntimeError` before the assistant starts, which is clear but means text-only use also needs the Tavily key.
- `run_code` executes with the privileges of the user running Jarvis. `_safe_path()` and `confirm.py` reduce risk but do not isolate the process from the operating system, environment variables, disk, or network; `timeout=30` limits wall-clock time only.
- `run_code` leaves the generated script in `workspace/` after execution; nothing deletes it.
- `pygame.mixer.init()` is deferred to `speak()`, so text-only mode no longer needs an audio device, but speaking will still fail on a machine without one; `sounddevice` and `pygame` can also need extra setup on Windows.
- Recording has no wake word: both start and stop are triggered by pressing Enter. Using speakers and a microphone together can cause echo; headphones are recommended.
- `record()` and `speak()` now use `tempfile.mkstemp()` for unique names. The MP3 is removed after playback, but the recorded WAV is left in the temp folder and is not deleted.
- Replies are spoken only when `voice_on` is true; in text mode the answer is printed but not spoken.
- Verification used `py_compile` and stubbed `anthropic` and `tavily` clients; no live API call was made because real `ANTHROPIC_API_KEY` and `TAVILY_API_KEY` values are not present in this checkout.
- This checkout has a nested layout: the source files are inside the `jarvis/` git repository, while the parent folder tracks `jarvis` as a gitlink without a `.gitmodules` entry. Commits and the push described here apply to the inner repository; the parent gitlink is not updated by them.

## 10. Next steps

- **Phase 2 — Code**: already implemented as `run_code` with a workspace path check and `confirm.ask_permission()` approval. Remaining work could add a stronger OS-level sandbox, cleanup of generated scripts, and limits beyond `timeout=30`.
- **Phase 3 — PC control**: add mouse, keyboard, and application control, with explicit confirmation before every action.
- **Phase 4 — Calls**: connect Jarvis to voice calls or telephony so it can speak with the user outside the terminal.
- **Phase 5 — Recharge**: support recharge or payment flows with human approval at every irreversible step.
- **Phase 6 — Memory**: replace the in-memory `history` in `agent.py` with persistent storage and retrieval so Jarvis remembers across sessions.
