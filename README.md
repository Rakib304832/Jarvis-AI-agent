# Jarvis v1 — Text + Voice Assistant

## 1. What is Jarvis

Jarvis is a small Python personal assistant built around Claude's tool use. In this version you can talk (voice) or type (text): input is accepted from the terminal or from a microphone, replies are always printed as text, and in voice mode they are also spoken aloud. Jarvis can search the web with `tavily-python`, read and write files only inside `workspace/`, and asks for your permission before any file is written or run. Phase 2 adds `run_code`, which writes a Python script into the workspace and executes it after confirmation. Speech-to-text runs locally with `faster-whisper` (Bengali and English), while text-to-speech uses `gTTS` and `pygame` for playback. The target interpreter is Python 3.12.10.

## 2. System at a glance

```
  typed text ──────────────────────►┌──────────┐
  spoken audio ──► voice.py ─text─►│  main.py  │
                                   └────┬─────┘
                                        │ ask(user_text)
                                        ▼
                                 ┌─────────────┐
                                 │  agent.py   │
                                 │  (history)  │
                                 └──┬───────┬──┘
                                    │       │
              ┌─────────────────────┘       └──────────────────────┐
              ▼                                                    ▼
       ┌─────────────┐                                     ┌──────────────┐
       │   llm.py    │───► Anthropic API (Claude)           │   tools.py   │
       │   client    │                                      │ TOOL_SCHEMAS │
       │   MODEL     │                                      │ dispatch()   │
       │   SYSTEM    │                                      └──┬────┬───┬──┘
       └─────────────┘                                         │    │   │
                                                  web_search ───┘    │   ├──► write_file ──► confirm.py ──► workspace/
                                                     read_file ─────┘   └──► run_code ──► confirm.py ──► workspace/ ──► Python subprocess

  main.py ──(lazy import)──► voice.py ──► record() ──► mic ──► temp .wav ──► speech_to_text() ──► text
  main.py ──(lazy import)──► voice.py ──► speak(answer) ──► gTTS ──► temp .mp3 ──► pygame ──► speakers
```

`main.py` is the only file that knows about voice mode. `agent.py` never imports `voice.py` — it only receives text and returns text.

## 3. Files and their relationships

| File name | Purpose | Calls which files | Called by which files |
|---|---|---|---|
| `main.py` | Terminal entry point and mode switch. It reads typed or spoken input, calls `ask()`, prints the reply, and speaks it when voice mode is on. | `agent.py`, `voice.py` (lazy import) | The user, by running `python main.py` |
| `agent.py` | Core loop that sends the conversation to Claude, runs requested tools, and returns the final text. It keeps `history` for the current process. | `llm.py`, `tools.py` | `main.py` |
| `llm.py` | Holds the single Anthropic `client`, the `MODEL` name, and the `SYSTEM` prompt. Changing the model means editing this file only. | No project files; uses `anthropic` and `python-dotenv` | `agent.py` |
| `tools.py` | Defines `TOOL_SCHEMAS`, implements `web_search`, `read_file`, `write_file` and `run_code`, and routes calls through `dispatch()`. It also owns the workspace boundary. | `confirm.py` | `agent.py` |
| `confirm.py` | Asks a keyboard y/n question before a file is written or run. Keeping it separate makes the permission policy easy to change. | No project files; uses `input()` | `tools.py` (`write_file`, `run_code`) |
| `voice.py` | Records from the microphone, transcribes with Whisper, and speaks replies with gTTS and pygame. | No project files; uses `sounddevice`, `numpy`, `soundfile`, `faster_whisper`, `gTTS`, `pygame` | `main.py` (lazy import) |
| `requirements.txt` | Lists the nine Python libraries the project needs. | No project files | `pip install -r requirements.txt` |
| `.env.example` | Template for the API keys and model name. Copy it to `.env` and fill in real values. | No project files | The user, during setup |
| `.gitignore` | Keeps `.env`, `venv/`, `workspace/`, `__pycache__/` and `*.mp3` out of git. | No project files | Git |
| `workspace/` | The only directory Jarvis is allowed to read from or write to. Created automatically by `tools.py` on import. | No project files | `tools.py` |

## 4. Details of each file

### main.py

**Main functions**

- `main()` — runs the terminal loop: read input, handle the `voice` and `exit` commands, call `ask()`, print the answer, and speak it when voice mode is on.

**Design patterns**

- **Lazy import**: `from voice import record, speech_to_text` and `from voice import speak` appear inside the loop, not at the top of the file. `voice.py` loads a Whisper model at import time, which is slow, so text-only users never pay that cost.

**Important sections**

- `load_dotenv()` is called here, but only after the module-level imports have already run. The actual early environment load comes from `llm.py` (see Known limitations).
- The `voice` command toggles `voice_on`; the `exit` command breaks the loop. Empty input is skipped with `continue`.

### agent.py

**Main functions**

- `ask(user_text: str) -> str` — performs one full user turn, including any number of tool calls, and returns the final text.

**Main state**

- `history: list` — module-level conversation history shared by every call to `ask()` in the current process.

**Design patterns**

- **Agent loop**: `while True` repeatedly calls `client.messages.create(...)` until Claude stops asking for tools.
- **Tool result chaining**: each `tool_use` block is answered with a `tool_result` block carrying the same `tool_use_id`, appended to `history` as a user message.

**Important sections**

- The user message is appended before the first Claude call.
- The assistant's `response.content` is appended to `history` before checking `stop_reason`; otherwise Claude loses the tool requests from its own context.
- If `stop_reason != "tool_use"`, the text blocks are joined and returned as the final answer.
- Several tool requests in one response are all dispatched, and their results are appended together in one user message.

### llm.py

**Main objects**

- `client` — one `anthropic.Anthropic()` instance created at import time.
- `MODEL` — model name read from `JARVIS_MODEL`, defaulting to `claude-haiku-5-5`.
- `SYSTEM` — the system prompt that tells Jarvis to answer in Bengali or English, use `web_search` and `run_code` when needed, stay inside `workspace`, and keep answers short.

**Design patterns**

- **Client singleton**: one client is shared by every request from `agent.py` instead of opening a new connection per question.

**Important sections**

- `load_dotenv()` runs at import, before `client` is created and before `tools.py` reads `TAVILY_API_KEY`.

### tools.py

**Main functions**

- `_safe_path(filename: str) -> Path` — resolves a filename and rejects any path outside `WORKSPACE`.
- `web_search(query: str) -> str` — searches with `tavily.search(query=query, max_results=5)` and returns titles plus content.
- `read_file(filename: str) -> str` — reads a UTF-8 file inside `workspace/`.
- `write_file(filename: str, content: str) -> str` — asks permission, then writes a UTF-8 file inside `workspace/`.
- `run_code(filename: str, code: str) -> str` — asks permission, writes a Python script inside `workspace/`, runs it with `sys.executable`, and returns the exit code plus output.
- `dispatch(name: str, args: dict) -> str` — looks up a tool by name, calls it, and turns exceptions into error strings.

**Main data**

- `WORKSPACE` — `Path(__file__).parent / "workspace"`, created with `mkdir(exist_ok=True)`.
- `tavily` — `TavilyClient` built from `TAVILY_API_KEY`.
- `TOOL_SCHEMAS` — the tool definitions sent to Claude.
- `TOOL_FUNCTIONS` — the registry mapping tool names to real functions.

**Design patterns**

- **Tool registry / dispatch table**: `TOOL_SCHEMAS` describes the tools to the model; `TOOL_FUNCTIONS` maps a name to a Python function. Both must be updated together when adding a tool.
- **Path sandboxing**: `_safe_path()` calls `.resolve()` so tricks such as `../secret.txt` are rejected.
- **Errors as data**: `dispatch()` catches any exception and returns `"Error: ..."` as a normal tool result, so Claude can react instead of the program crashing.

**Important sections**

- The permission check happens inside `write_file` before `path.write_text(...)`, and inside `run_code` before both writing and executing, not in `dispatch()`.
- `run_code` calls `subprocess.run([sys.executable, str(path)], cwd=WORKSPACE, capture_output=True, text=True, timeout=30)`. No shell is used, and the 30-second timeout prevents a runaway script from hanging the assistant.
- `web_search` sends only `title` and `content` to the model to keep the context small.

### confirm.py

**Main functions**

- `ask_permission(question: str) -> bool` — prints a `⚠️` prompt, reads the keyboard answer, and returns `True` only for `y` or `yes`.

**Important sections**

- The function is deliberately keyboard-based: even in voice mode, a written confirmation is required before a file is written or code is run.

### voice.py

**Main functions**

- `record() -> str` — waits for Enter, records microphone chunks through a nested `callback`, writes a 16 kHz WAV file in the temp folder, and returns its path.
- `speech_to_text(wav_path: str) -> str` — transcribes with `language=None` so Whisper detects Bengali or English, then joins the segments.
- `speak(text: str) -> None` — chooses `bn` or `en` for gTTS from the presence of Bengali characters, saves an MP3, plays it with `pygame`, and waits until playback finishes.

**Main data**

- `SAMPLE_RATE = 16000` — the rate Whisper expects.
- `_whisper` — one `WhisperModel("small", device="cpu", compute_type="int8")` loaded at import.

**Design patterns**

- **One-time model load**: `_whisper` is created once at module import instead of on every sentence.
- **Lazy import from `main.py`**: the expensive import happens only when voice mode is used.

**Important sections**

- The nested `callback` collects small microphone chunks into `frames`; `np.concatenate(frames)` produces the final audio.
- `pygame.mixer.init()` runs at import time.
- `speak()` polls `pygame.mixer.music.get_busy()` so replies do not overlap.

### requirements.txt

Declares `anthropic`, `tavily-python`, `python-dotenv`, `faster-whisper`, `sounddevice`, `numpy`, `soundfile`, `gTTS`, and `pygame`. Install them with `python -m pip install -r requirements.txt`.

### .env.example

Template containing `ANTHROPIC_API_KEY`, `TAVILY_API_KEY`, and `JARVIS_MODEL`. Copy it to `.env` and replace the placeholder values; `.env` is git-ignored.

### .gitignore

Ignores `.env`, `venv/`, `workspace/`, `__pycache__/`, and `*.mp3` so keys, generated audio, and dependencies are never committed.

### workspace/

The sandbox directory for Jarvis's files. `tools.py` creates it at import, and `_safe_path()` restricts every read and write to this location.

## 5. Full request walkthrough

### Example A: "What is today's news in Bangladesh?"

1. `main.py` reads the line with `input()` and calls `ask(user_text)`.
2. `agent.py` appends the user message to `history`, then calls `client.messages.create()` with `MODEL`, `SYSTEM`, `TOOL_SCHEMAS`, and `history`.
3. Claude returns a `tool_use` block for `web_search`. `agent.py` appends the assistant block to `history`, sees `stop_reason == "tool_use"`, and calls `dispatch("web_search", {...})`.
4. `tools.dispatch` looks the name up in `TOOL_FUNCTIONS` and runs `web_search`, which calls `tavily.search(query=query, max_results=5)` and returns titles plus content.
5. `agent.py` wraps that string in a `tool_result` with the matching `tool_use_id`, appends it to `history` as a user message, and loops. Claude now sees the result and returns final text.
6. `main.py` prints the text. If `voice_on` is true, it calls `voice.speak(answer)`.

### Example B: "Write one line into workspace/notes.txt"

1. Steps 1–3 are the same, but Claude requests `write_file`.
2. `dispatch` runs `tools.write_file(filename, content)`.
3. `_safe_path(filename)` calls `.resolve()` and rejects a path outside `WORKSPACE`, so `../secret.txt` would fail here.
4. **Permission happens here**: `write_file` calls `confirm.ask_permission("Write to 'notes.txt'?")`.
5. `confirm.py` prints the `⚠️` prompt and reads from the keyboard. If the answer is not `y`/`yes`, `write_file` returns `"The user did not grant permission, so the file was not written."` and no file is touched.
6. Otherwise `path.write_text(content, encoding="utf-8")` runs and the success string is returned.
7. That string becomes a `tool_result` in `history`, so Claude knows whether the write succeeded.

### Example C: "Run a Python script that adds 2 and 3"

1. `agent.py` sends the request with the updated `SYSTEM` prompt from `llm.py`, which mentions `run_code`.
2. Claude requests `run_code` with a `filename` and the script in `code`.
3. `tools.run_code()` passes the filename through `_safe_path()`, so a path outside `workspace/` is rejected first.
4. **Permission happens here**: `run_code` calls `confirm.ask_permission("Write and run '<filename>'?")`. A non-`y` answer returns `"The user did not grant permission, so the code was not run."`
5. After approval, the script is written with `path.write_text(code, encoding="utf-8")`, then `subprocess.run(...)` executes it with `sys.executable`, `cwd=WORKSPACE`, and `timeout=30`.
6. `run_code` returns `Exit code: 0` plus any combined stdout/stderr. `agent.py` puts that into `history` as a `tool_result`, and Claude gives the final answer.

## 6. How voice mode is added

Voice mode is an optional layer around the unchanged text agent. Type `voice` in `main.py` to toggle `voice_on`; from then on, `record()` waits for Enter, starts an `InputStream`, waits for a second Enter to stop, and saves a WAV file. `speech_to_text()` transcribes it and hands the resulting string to `ask()` exactly as if you had typed it. The answer is printed as usual and then passed to `speak()`, which converts it to an MP3 with gTTS and plays it through pygame.

`main.py` uses lazy imports for `voice.py` because that module creates `_whisper` and calls `pygame.mixer.init()` at import time. Loading the Whisper "small" model takes several seconds, so text-only sessions would otherwise start slowly. The rest of the system — `agent.py`, `llm.py`, `tools.py`, `confirm.py` — has no dependency on voice and needs no changes.

## 7. Security design

- **Folder boundary**: `WORKSPACE = Path(__file__).parent / "workspace"` and `_safe_path()` use `.resolve()` to ensure `read_file`, `write_file` and `run_code` stay inside `workspace/`. Path tricks such as `../` are rejected with `ValueError`.
- **Human permission**: every `write_file` call goes through `confirm.ask_permission()` before writing, and every `run_code` call goes through it before writing and executing. A refusal returns a plain string and changes nothing.
- **Execution limits**: `run_code` uses `subprocess.run` with an argument list (no `shell=True`), sets `cwd=WORKSPACE`, captures output, and applies `timeout=30`. This limits accidental damage and runaway scripts, but it is not a full operating-system sandbox.
- **Errors returned to the model**: `dispatch()` catches exceptions and returns `"Error: ..."` as a tool result. Claude can see what went wrong and try a different filename or tool instead of crashing the assistant.
- **Secrets out of source**: API keys are read from `.env` via `load_dotenv()`, and `.env` is listed in `.gitignore`. No key is stored in code.

## 8. Setup

Run these commands in Windows PowerShell from the `jarvis/` folder:

```powershell
py -3.12 -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env
python main.py
```

If PowerShell blocks the activation script, run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` first.

Fill `.env` with:

```
ANTHROPIC_API_KEY=your_real_anthropic_key
TAVILY_API_KEY=your_real_tavily_key
JARVIS_MODEL=claude-haiku-5-5
```

The first voice run downloads the Whisper "small" model automatically, which can take a while.

## 9. Known limitations

- The original folder was empty; this project and this README were created from the code and specifications supplied in the request. `.env.example` was missing from that specification and was reconstructed from the `.env` snippet, and `.env` itself was never created because real keys must be supplied by the user.
- Local verification used Python 3.14.7, while the requested target is Python 3.12.10. The setup commands above target 3.12.10.
- `JARVIS_MODEL=claude-haiku-5-5` should be checked against a currently valid Anthropic model ID before the first run.
- Replies are spoken only when `voice_on` is true in `main.py`. In text mode the answer is printed but not spoken, despite the general description that replies come both as text and speech.
- `confirm.py` uses `input()`, so the permission prompt still needs the keyboard even in voice mode. This is intentional but worth remembering.
- `gTTS` requires internet access; there is no offline text-to-speech fallback such as Piper.
- Whisper "small" can be slow on CPU. Change `"small"` to `"base"` in `voice.py` if needed.
- Using laptop speakers and a microphone together can cause echo; headphones are recommended.
- `history` is a module-level list in `agent.py`, so it lasts only for the current session and is lost when the process exits. There is no persistent memory.
- Environment loading order is subtle: `agent.py` imports `llm.py` before `tools.py`, so `load_dotenv()` in `llm.py` runs before `tools.py` builds `TavilyClient(api_key=os.getenv("TAVILY_API_KEY"))`. The `load_dotenv()` call in `main.py` happens after imports. Reordering these imports could break the search tool.
- `TOOL_SCHEMAS` and `TOOL_FUNCTIONS` are maintained separately; forgetting to update either one produces a missing tool or an `"Error: ..."` result from `dispatch()`.
- `voice.py` calls `pygame.mixer.init()` at import, so a machine without a working audio device may fail when voice mode is first enabled.
- Installing `sounddevice` and `pygame` on Windows can require extra system setup.
- Recording has no wake word: both start and stop are triggered by pressing Enter.
- `max_tokens=1024` caps the length of each Claude response, which may truncate long answers.
- `run_code` executes with the privileges of the user running Jarvis. The workspace boundary and permission prompt reduce risk but do not isolate the process from the operating system, network, or environment variables.
- `run_code` writes the script to disk before running it, so a script file remains in `workspace/` after execution; the tool does not delete it.
- The `timeout=30` in `run_code` limits wall-clock time only. It does not limit memory, disk usage, or network access.
- The permission prompt for `run_code` is also keyboard-based, so voice mode still requires the keyboard before code executes.

## 10. Next steps

- **Phase 2 — Code**: implemented. `run_code` writes a Python script into `workspace/` and runs it with `sys.executable` after `confirm.ask_permission()` approval. Future work could add a stronger OS-level sandbox.
- **Phase 3 — PC control**: add mouse, keyboard, and application control, guarded by explicit confirmations for every action.
- **Phase 4 — Calls**: connect Jarvis to voice calls or telephony so it can speak with the user outside the terminal.
- **Phase 5 — Recharge**: support recharge or payment flows with human approval at every irreversible step.
- **Phase 6 — Memory**: replace the in-memory `history` with persistent storage and retrieval so Jarvis remembers across sessions.
