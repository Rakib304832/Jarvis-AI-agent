# Jarvis — Project README

## 1. What is Jarvis

Jarvis is a small Python personal assistant built around tool use and hands-free voice. You can type, say "Jarvis" followed by a request, or press `Ctrl+Shift+J`; `voice.py` detects when you start and stop speaking with voice activity detection, transcribes Bengali or English with `faster-whisper`, and `voice.speak()` answers aloud with `gTTS`. `main.py` runs a small `IDLE → LISTENING → THINKING → SPEAKING` loop. `agent.py` sends the request through the Groq-compatible adapter in `llm.py` and can call the tools in `tools.py`: `web_search` (Tavily when `TAVILY_API_KEY` is set, keyless `ddgs` otherwise), `read_file`, `write_file`, and `run_code` inside `workspace/`. `memory.py` stores a small local profile so Jarvis remembers you across sessions, while `confirm.py` still requires a typed `y/n` before any write or code execution — even in voice mode. A local `.env` holds the keys and is git-ignored.

## 2. System at a glance

```mermaid
flowchart TD
    U([User: typed text, wake word, or hotkey]) -->|text| M[main.py]
    U -->|speech| V[voice.py: VAD + Whisper]
    WK[wake.py: tiny Whisper + pynput] -->|activated| M
    V -->|transcribed text| M
    M -->|ask user_text| A[agent.py]
    A -->|SYSTEM + memory context| MEM[memory.py]
    A -->|messages.create with TOOL_SCHEMAS and history| L[llm.py]
    L -->|OpenAI-compatible request| G[(Groq API)]
    G -->|tool_calls converted to tool_use blocks| A
    A -->|dispatch name and input| T[tools.py]
    T -->|ask_permission for write_file and run_code| P[confirm.py]
    P -->|typed y or n, optionally spoken| T
    T -->|web_search with key: Tavily SDK| N1[(Tavily)]
    T -->|web_search without key: ddgs| N2[(DuckDuckGo)]
    T -->|read_file, write_file, run_code inside boundary| W[(workspace/)]
    T -->|tool_result string| A
    G -->|final text| A
    A -->|answer string + durable facts| M
    M -->|speak answer in voice mode| V
    V -->|cached MP3 through gTTS and pygame| S([Speakers])

    classDef user fill:#0969da,stroke:#0550ae,color:#ffffff;
    classDef core fill:#8250df,stroke:#6639ba,color:#ffffff;
    classDef voice fill:#bf8700,stroke:#9a6700,color:#ffffff;
    classDef brain fill:#1a7f37,stroke:#116329,color:#ffffff;
    classDef tools fill:#0e7490,stroke:#075985,color:#ffffff;
    classDef data fill:#6e7781,stroke:#57606a,color:#ffffff;
    classDef output fill:#bf3989,stroke:#a0216a,color:#ffffff;

    class U user;
    class M,A core;
    class V,WK voice;
    class L,MEM,G brain;
    class T,P tools;
    class N1,N2,W data;
    class S output;
```

`agent.py` never imports `voice.py`: voice is an optional layer around the text agent, and raw audio never reaches Groq — only transcribed text does. Memory writes are best-effort and never block an answer.

## 3. Files and their relationships

| File name | Purpose | Calls which files | Called by which files |
|---|---|---|---|
| `main.py` | Terminal/voice mode switch and state loop; reads typed or spoken input, calls `ask()`, prints the answer, and speaks it in voice mode. | `agent.py`, `voice.py`, `wake.py`, `confirm.py`, `memory.py` | The user, by running `python main.py` |
| `agent.py` | Runs the tool-use loop, keeps a bounded recent-turn history, adds memory context, and returns the final text for one user turn. | `llm.py`, `tools.py`, `memory.py` | `main.py` |
| `llm.py` | Owns the shared Groq client adapter, the `MODEL` name, and the `SYSTEM` prompt; converts between the agent's block format and Groq's OpenAI-compatible format. | No project files; uses `openai` and `python-dotenv`, and sends requests to the Groq API | `agent.py`, `memory.py` |
| `tools.py` | Declares `TOOL_SCHEMAS`, implements `web_search`, `read_file`, `write_file`, and `run_code`, and dispatches tool calls; it also owns the workspace boundary. | `confirm.py`, `_sandbox_runner.py`; uses `tavily-python` and lazily `ddgs` | `agent.py` |
| `_sandbox_runner.py` | Executes generated scripts with an audit hook that limits writes to `workspace/`, reads to the workspace/Python installation, and blocks network/process access. | No project files; uses `runpy` and `sys.addaudithook` | `tools.py` (`run_code`) |
| `confirm.py` | Asks a keyboard `y`/`n` question before a file is written or code is run; can also speak the question through an injected announcer. | No project files; uses `input()`/`msvcrt` | `tools.py` (`write_file`, `run_code`), `main.py` |
| `voice.py` | Streams microphone audio with VAD, transcribes with `faster-whisper`, spots the wake word with a tiny model, and speaks replies with cached gTTS audio and pygame. | No project files; uses `sounddevice`, `numpy`, `soundfile`, `faster_whisper`, `gTTS`, `pygame-ce`, optional `silero-vad` | `main.py`, `wake.py` |
| `wake.py` | Global hotkey listener (`pynput`) and wake-word loop that returns the command spoken after "Jarvis". | `voice.py` | `main.py` |
| `memory.py` | Saves a small local profile and rolling summary in `memory/profile.json` and injects it into later prompts. | `llm.py` | `agent.py`, `main.py` |
| `requirements.txt` | Lists the Python libraries the project needs, including `pynput` and `silero-vad`. | No project files | `python -m pip install -r requirements.txt` |
| `.env.example` | Template for keys and voice/memory settings (`JARVIS_MODE`, `JARVIS_HOTKEY`, `JARVIS_SILENCE_MS`, etc.). | No project files | The user, during setup |
| `.gitignore` | Keeps `.env`, `venv/`, `workspace/`, `memory/`, `logs/`, caches, and audio files out of git. | No project files | Git |
| `workspace/` | The only user-data directory Jarvis tools may read from or write to (generated scripts may also import from the Python installation); created by `tools.py` on import. | No project files | `tools.py` |
| `README.md` | This documentation; it explains the flow, the code, setup, security, and limitations. | No project files | Readers of the repository |

## 4. Details of each file

### main.py

**Main functions**

- `main()` — runs the terminal loop: read typed or spoken input, handle `exit` and `voice`, call `ask(user_text)`, print the answer, and call `speak(answer)` only when voice mode is on.

**Design patterns**

- **Lazy import**: `from voice import record, speech_to_text` and `from voice import speak` are inside the loop, not at module level, so text-only sessions avoid loading the heavy model in `voice.py`.
- **Mode switch / state loop**: `--text`, `--wake`, `--hotkey` (or `JARVIS_MODE`) choose the start mode; `--list-audio` prints microphone options and exits. Typing `voice`/`hotkey` switches modes at runtime, and `exit` quits. Voice mode cycles `IDLE → LISTENING → THINKING → SPEAKING → IDLE`.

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
- **Bounded conversation state**: `history` holds the active turn; finished turns are compacted to text pairs and capped by `JARVIS_HISTORY_TURNS`. Durable facts live in `memory/profile.json`.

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

- `listen_utterance(stop_event=None)` — opens the first working microphone input (trying the configured device, the default device at 16 kHz and at its native rate, then other input devices/host APIs), resamples chunks to 16 kHz, runs cached VAD on 512-sample frames, starts recording on speech and stops after `JARVIS_SILENCE_MS` (default 1000 ms) of quiet, then writes a 16 kHz WAV to the temp folder. `stop_event` allows hotkey/barge-in interruption; a failed open pauses for 5 seconds instead of printing errors in a tight loop.
- `_open_input(callback)` — tries `JARVIS_AUDIO_DEVICE` / `JARVIS_AUDIO_RATE` / `JARVIS_AUDIO_HOSTAPI` first, then the last working config, the default device at 16 kHz and its native rate, and finally every other input device. It prints the chosen device and gives actionable guidance if all attempts fail.
- `_resample_to_16k(samples, rate)` — converts native-rate chunks to 16 kHz so VAD and Whisper keep their expected frame timing.
- `transcribe(wav_path, short=False)` — reads the WAV with `soundfile` and passes a float32 array to Whisper. Uses the lazy `tiny` model for wake-word spotting or the lazy main model (`JARVIS_STT_MODEL`, default `base`) for full commands. `beam_size=1` keeps it fast.
- `contains_wake_word(text)` — matches `jarvis` / `jar` / `জার্ভি` / `জার্ভিস` / `জার্ভিজ` and returns the text spoken after the wake word.
- `warm_up()` — preloads the wake model and VAD in a background thread; the main STT model loads lazily on the first full command so a background download cannot block that command.
- `spoken_text(text)` — strips markdown, code fences, links, and audio disclaimers before speech.
- `speak(text, stop_event=None)` — picks `bn` or `en` for gTTS, caches the MP3 by content hash, plays it with `pygame`, and can stop playback when the hotkey is pressed.
- `record()` / `speech_to_text()` — thin backwards-compatible aliases.

**Main data**

- `SAMPLE_RATE = 16000`, `FRAME_SAMPLES = 512`.
- `_main_model` — lazy `WhisperModel`, model name from `JARVIS_STT_MODEL` (default `base`), falls back to `tiny` if unavailable.
- `_wake_model` — lazy `tiny` model for wake word spotting.
- `_vad` — one cached Silero/volume detector, created once instead of per utterance.

**Design patterns**

- **Lazy loading + warm-up**: no Whisper model is loaded at import. `main.py` starts `warm_up()` in a daemon thread when voice mode begins.
- **VAD with fallback**: `_Vad` uses `silero-vad` when importable and a self-calibrating volume threshold otherwise, so an offline install still works.
- **Array-based decoding**: avoids the `av.open(metadata_errors=...)` incompatibility with `av 19.x`.
- **Audio caching**: MP3s are stored in `%TEMP%\jarvis_tts` with a 30-file cap; WAV recordings are temporary.

**Important sections**

- No Enter key presses are needed: speech boundaries are detected automatically.
- Microphone input is ignored while Jarvis speaks via the speaking loop and hotkey stop event; headphones reduce echo.
- `pygame.mixer.init()` and `quit()` are wrapped in `try`/`finally`, so a missing audio device does not break imports.

### requirements.txt

Declares `openai`, `tavily-python`, `ddgs`, `python-dotenv`, `faster-whisper`, `sounddevice`, `numpy`, `soundfile`, `gTTS`, `pygame-ce`, `pynput`, and `silero-vad`, pinned to the versions tested with this release so library drift does not silently break startup. `pygame-ce` provides the same `import pygame` API and has wheels for newer Python versions. `pynput` supplies the global hotkey; `silero-vad` improves speech-boundary detection (the code falls back to a volume threshold if it cannot load).

### .env.example

Template containing the keys plus `JARVIS_MODE`, `JARVIS_WAKE_WORD`, `JARVIS_HOTKEY`, `JARVIS_LISTEN_TIMEOUT`, `JARVIS_SILENCE_MS`, `JARVIS_MAX_UTTERANCE`, `JARVIS_STT_MODEL`, optional `JARVIS_AUDIO_DEVICE` / `JARVIS_AUDIO_RATE` / `JARVIS_AUDIO_HOSTAPI`, `JARVIS_MEMORY_ENABLED`, `JARVIS_MEMORY_EVERY`, `JARVIS_HISTORY_TURNS`, and `JARVIS_APPROVAL_TIMEOUT`. Copy it to `.env`, add a free Groq key, optionally add a Tavily key, and keep `.env` out of git.

### .gitignore

Ignores `.env`, `venv/`, `workspace/`, `memory/`, `logs/`, `__pycache__/`, `*.mp3`, and `*.wav`, so keys, personal memory, generated files, and caches are not committed.

### workspace/

The sandbox directory for Jarvis's files. `tools.py` creates it on import and `_safe_path()` limits every `read_file`, `write_file`, and `run_code` path to this location.

### README.md

This file: documentation of the flow, the code, setup, security, and limitations. It does not change or add comments in any source file.

## 5. Full request walkthrough

### Example A: "What is today's news?"

1. `main.py` reads typed input, or in voice mode gets text from the wake word/hotkey flow and VAD-based recording, then calls `ask(user_text)`.
2. `agent.py` appends `{"role": "user", "content": user_text}` to `history`, adds `memory.context_text()` to `SYSTEM`, then calls `client.messages.create(...)` using `MODEL`, `SYSTEM`, `TOOL_SCHEMAS`, and `history`.
3. `llm.py` converts `TOOL_SCHEMAS` and `history` into Groq's OpenAI-compatible request, and Groq returns `tool_calls` for `web_search`.
4. `_response_to_blocks()` converts those into `tool_use` blocks with `stop_reason == "tool_use"`. `agent.py` appends the assistant blocks to `history` and calls `dispatch("web_search", block.input)`.
5. `tools.dispatch` finds `web_search` in `TOOL_FUNCTIONS`. With `TAVILY_API_KEY`, `web_search` calls `tavily.search(query=query, max_results=5, search_depth="advanced", include_favicon=True, include_usage=True)`; without it, `web_search` calls `DDGS().text(query, max_results=5)`.
6. `agent.py` wraps the result string in a `tool_result` with the matching `tool_use_id`, appends it to `history` as a user message, and loops. `llm.py` converts that history into a `role="tool"` message, and Groq returns final text.
7. `main.py` prints `Jarvis: {answer}`. In voice mode it also calls `voice.speak(answer)`, while `memory.maybe_update()` saves durable facts in a background thread so the reply is not delayed.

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

## 6. How hands-free voice works

Voice mode is still an optional layer around the text agent. Start it with `python main.py --wake`, `--hotkey`, or by typing `voice` in text mode.

1. **Activation:** in wake mode, `wake.wait_for_activation()` records short utterances and transcribes them with a tiny Whisper model. If the text contains "Jarvis" / "জার্ভিস", whatever follows becomes the command. Pressing `Ctrl+Shift+J` (or `JARVIS_HOTKEY`) sets an event that interrupts recording and starts a command directly.
2. **Listening:** `voice.listen_utterance()` starts recording when VAD hears speech and stops after a short pause; no key presses are needed. `stop_event` allows the hotkey to interrupt at any time.
3. **Understanding:** the WAV is transcribed with the lazily loaded Whisper `base` model (configurable via `JARVIS_STT_MODEL`) in Bengali or English, and the text goes to `ask()` exactly as if it had been typed.
4. **Answering:** the answer is printed and passed to `speak()`, which cleans markdown, chooses `bn` or `en`, caches the gTTS MP3, and plays it with pygame. Pressing the hotkey while speaking stops playback (barge-in).
5. **Approvals:** `main.py` injects `speak` into `confirm.py`, so a permission question is spoken aloud — but approval still requires a typed `y`/`n` within `JARVIS_APPROVAL_TIMEOUT` seconds.
6. **Mode cues:** voice mode starts a background warm-up instead of speaking a blocking "Voice mode on" cue, so the mic is never gated by your own startup audio. Saying `text mode` speaks "Text mode on" once and then stays silent.

The system prompt explicitly tells the model that the app handles text-to-speech, so it should never claim it cannot generate audio or ask you to enable TTS. `voice.spoken_text()` also drops such disclaimers as a safety net if they slip through.

`main.py` imports `voice.py`/`wake.py` lazily, and `voice.py` now loads no Whisper model at import time. When voice mode starts, `warm_up()` preloads the wake model and VAD in a background thread while you are still speaking; the main STT model loads on the first full command. Text-only sessions pay no audio/AI-model startup cost. The agent, LLM adapter, and tools remain independent of audio.

## 7. Security design

- **Folder boundary**: `WORKSPACE = Path(__file__).parent / "workspace"` and `_safe_path()` call `.resolve()` so `read_file`, `write_file`, and `run_code` stay inside `workspace/`; paths such as `../secret.txt` are rejected with `ValueError`.
- **Human permission**: `write_file` and `run_code` call `confirm.ask_permission()` before touching the filesystem or starting a process. A refusal returns a plain string and changes nothing.
- **Execution sandbox**: `run_code` now runs scripts through `_sandbox_runner.py`, which installs a Python audit hook before executing the generated file. Writes are limited to `workspace/`; reads are limited to `workspace/` and the Python installation (so imports still work); network calls and starting child processes are blocked. It also uses `subprocess.run` with an argument list (no `shell=True`), `cwd=WORKSPACE`, captured output, and `timeout=30`. This is a strong guard against accidental or casual misuse, but it is not a full operating-system sandbox (native code could still bypass Python's audit hooks).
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
JARVIS_MODE=text
JARVIS_WAKE_WORD=jarvis
JARVIS_HOTKEY=<ctrl>+<shift>+j
JARVIS_SILENCE_MS=1000
JARVIS_STT_MODEL=base
JARVIS_MEMORY_ENABLED=1
```

4. Run it in the mode you want:

```powershell
python main.py            # text mode (or JARVIS_MODE from .env)
python main.py --wake     # hands-free wake word
python main.py --hotkey   # global hotkey push-to-talk
python main.py --list-audio  # show microphone indexes, host APIs, and rates
```

Say `Jarvis, what's the news?`, or press `Ctrl+Shift+J` and speak. Say `text mode` to return to typing, `forget memory` to clear the saved profile, and `exit` to quit.

`GROQ_API_KEY` is used by `openai.OpenAI(...)` in `llm.py` with `base_url="https://api.groq.com/openai/v1"`. `TAVILY_API_KEY` is optional: leave it blank to use `ddgs`, or paste a Tavily key to use the official SDK. If `JARVIS_MODEL` is unset, `llm.py` falls back to `qwen/qwen3.8-27b`. The first voice run downloads Whisper `"base"` (or `JARVIS_STT_MODEL`) and `"tiny"` for wake spotting automatically; models load lazily and are warmed up in the background; gTTS needs internet for spoken replies. Windows microphone access must be enabled for Python, and headphones are recommended to avoid echo.

Groq's published free limits (November 2026) for `qwen/qwen3.8-27b`, `openai/gpt-oss-20b`, and `openai/gpt-oss-120b` are 30 requests/minute, 1,000 requests/day, 8,000 tokens/minute, and 200,000 tokens/day per organization. Check your console for exact limits.

## 9. Known limitations

- A Groq API key and internet access are still required; this is a free tier, not an offline model. The `GROQ_API` alias is accepted in code, but `.env.example` documents `GROQ_API_KEY`.
- `TAVILY_API_KEY` is optional. Without it, `web_search` uses `ddgs`, which is an unofficial scraper of DuckDuckGo results: it can be rate-limited, return empty results, or change behavior if DuckDuckGo changes its pages.
- `gTTS` requires internet access, and there is no offline text-to-speech fallback. The default transcription model is `"base"` (about 2× faster than `"small"` on CPU); set `JARVIS_STT_MODEL=small` for better Bengali accuracy or `tiny` for maximum speed. `"tiny"` is always used for wake spotting.
- `confirm.py` still needs the keyboard even in voice mode; the question is now spoken aloud and times out after `JARVIS_APPROVAL_TIMEOUT` seconds, but approved actions require a typed `y`/`n` by design.
- Full conversation history is bounded and compacted to text turns; `memory/profile.json` stores durable facts and a rolling summary across sessions. It is local and git-ignored, but it is not encrypted. Memory updates run in a background thread, so quitting immediately after a reply may skip the final save.
- The default `MODEL` value `qwen/qwen3.8-27b` supports parallel tool calls. `openai/gpt-oss-20b` is faster but does not support parallel tool use. A custom `JARVIS_MODEL` value is not validated before the first request.
- Groq rate limits are per model and shared by the whole organization; HTTP 429 is still possible during bursts. `agent.py` retries once after 1 second, then quickly returns a spoken-friendly "I'm rate limited right now" message instead of sleeping for many seconds.
- `requirements.txt` pins no versions and declares no Python version. `pygame-ce` is used instead of `pygame` because `pygame` 2.6.1 failed to build on Python 3.14 in this checkout.
- `faster-whisper 1.2.1` expects `av.open(..., metadata_errors="ignore")`, which `av 19.x` removed. `voice.transcribe()` therefore reads the WAV with `soundfile` and passes a float32 NumPy array straight to Whisper, bypassing that decoder without downgrading `av`.
- `TOOL_SCHEMAS` and `TOOL_FUNCTIONS` are maintained separately. Forgetting either one produces a tool the model cannot call, or an `"Error: ..."` result from `dispatch()` for an unknown name.
- The agent loop is capped at `MAX_TOOL_TURNS = 8`. A request that legitimately needs more rounds returns "Jarvis stopped after too many tool calls. Please try a smaller request." and the partial tool results stay in `history`.
- `max_tokens=1024` caps each Groq response, and any `stop_reason` other than `"tool_use"` (for example a token limit) is treated as a final answer, possibly truncated.
- `dispatch()` catches all `Exception`s broadly, so tracebacks are hidden and the model receives only `"Error: ..."`; this can hide bugs and cause retries.
- `web_search` tolerates missing `results`, `title`, `content`, or `body`, but an empty or unexpectedly shaped response yields an empty string rather than a useful error.
- `run_code` executes with the privileges of the user running Jarvis. `_safe_path()`, `confirm.py`, and the audit-hook sandbox reduce risk but do not provide full OS isolation from native code or environment variables; `timeout=30` limits wall-clock time only.
- `run_code` leaves the generated script in `workspace/` after execution; nothing deletes it.
- `pygame.mixer.init()` is deferred to `speak()`, so text-only mode no longer needs an audio device, but speaking will still fail on a machine without one; `sounddevice`, `pynput`, and `pygame-ce` can also need extra setup or permissions on Windows.
- Windows microphone failures such as `PaErrorCode -9999` / `MME error 1` are usually a busy device, blocked microphone permission, or a driver that rejects 16 kHz. `voice.py` automatically retries other host APIs, devices, and native rates (resampling to 16 kHz), and prints the chosen device. Run `python main.py --list-audio` to see indexes, then set `JARVIS_AUDIO_DEVICE`, `JARVIS_AUDIO_RATE`, or `JARVIS_AUDIO_HOSTAPI` in `.env` to force one. Close apps using the mic exclusively and allow Python microphone access in Windows privacy settings if all attempts fail.
- Wake word spotting runs continuously while in wake mode and can misfire on similar-sounding words; the global hotkey is the reliable fallback. `JARVIS_WAKE_WORD` now changes the word that is actually detected (default `jarvis`, which also matches the Bengali spellings); background speech without the wake word is ignored.
- Using speakers and a microphone together can cause echo; headphones are recommended. VAD sensitivity (`JARVIS_SILENCE_MS`, `JARVIS_LISTEN_TIMEOUT`) may need tuning for your room.
- Recorded WAV files and cached MP3s live in the temp folder and are not deleted immediately; the MP3 cache is capped at 30 files.
- Replies are spoken only in voice modes; in text mode the answer is printed but not spoken.
- This checkout has a nested layout: the source files are inside the `jarvis/` git repository, while the parent folder tracks `jarvis` as a gitlink without a `.gitmodules` entry. Commits and pushes apply to the inner repository. The `main.py` one level above `jarvis/` is only a local launcher that reuses the inner venv; it is not part of the GitHub repo and is not needed after cloning (run `python main.py` from the cloned repo root instead).

## 10. Next steps

- **Phase 2 — Code**: already implemented as `run_code` with a workspace path check and `confirm.ask_permission()` approval. Remaining work could add a stronger OS-level sandbox, cleanup of generated scripts, and limits beyond `timeout=30`.
- **Phase 3 — PC control**: add mouse, keyboard, and application control, with explicit confirmation before every action.
- **Phase 4 — Calls**: connect Jarvis to voice calls or telephony so it can speak with the user outside the terminal.
- **Phase 5 — Recharge**: support recharge or payment flows with human approval at every irreversible step.
- **Phase 6 — Memory**: baseline implemented with `memory/profile.json`; next work could add retrieval over older conversations or a small local vector store.

## 11. Voice + memory acceptance checklist

1. `python main.py --wake`, say "Jarvis, what is today's news?" → Jarvis listens, prints, and speaks the answer in the language you used, with no key presses.
2. Press `Ctrl+Shift+J` → Jarvis starts listening even if the wake word was missed.
3. Ask a follow-up ("and tomorrow?") → the answer uses the previous turn's context.
4. Restart and ask "what do you remember about me?" → saved preferences/facts are used.
5. Ask Jarvis to write a file → the question is spoken, but only a typed `y` allows the write; `n` or a timeout changes nothing.
6. Background conversation that does not include the wake word does not trigger a reply; pressing the hotkey while Jarvis speaks stops playback.
7. `python main.py --text` still works exactly as before, and `exit` quits.
