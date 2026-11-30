import os
import subprocess
import sys
from pathlib import Path
from dotenv import load_dotenv
from tavily import TavilyClient
from confirm import ask_permission

# File operations are restricted to this folder. Generated scripts run through
# _sandbox_runner.py so they cannot write outside it, use the network, or spawn processes.
WORKSPACE = Path(__file__).parent / "workspace"
WORKSPACE.mkdir(exist_ok=True)
SANDBOX_RUNNER = Path(__file__).parent / "_sandbox_runner.py"

load_dotenv()

api_key = os.getenv("TAVILY_API_KEY")
tavily = TavilyClient(api_key=api_key) if api_key else None

# These descriptions tell Claude what each tool does and what input it needs
TOOL_SCHEMAS = [
    {
        "name": "web_search",
        "description": "Searches the internet for recent information. Use it for news or factual questions.",
        "input_schema": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "The search terms"}},
            "required": ["query"],
        },
    },
    {
        "name": "read_file",
        "description": "Reads a file inside the workspace folder and returns its content.",
        "input_schema": {
            "type": "object",
            "properties": {"filename": {"type": "string"}},
            "required": ["filename"],
        },
    },
    {
        "name": "write_file",
        "description": "Writes a file inside the workspace folder. The user's permission is asked first.",
        "input_schema": {
            "type": "object",
            "properties": {
                "filename": {"type": "string"},
                "content": {"type": "string"},
            },
            "required": ["filename", "content"],
        },
    },
    {
        "name": "run_code",
        "description": "Writes a sandboxed Python script inside workspace and runs it. The script can only write inside workspace and cannot use the network or start processes. The user's permission is asked first.",
        "input_schema": {
            "type": "object",
            "properties": {
                "filename": {"type": "string"},
                "code": {"type": "string"},
            },
            "required": ["filename", "code"],
        },
    },
]


def _safe_path(filename: str) -> Path:
    # resolve() catches tricks like "../" — for example "../secret.txt" cannot escape the workspace
    path = (WORKSPACE / filename).resolve()
    if WORKSPACE.resolve() not in path.parents and path != WORKSPACE.resolve():
        raise ValueError("Files outside the workspace are not allowed")
    return path


def web_search(query: str) -> str:
    if tavily is not None:
        result = tavily.search(
            query=query,
            max_results=5,
            search_depth="advanced",
            include_favicon=True,
            include_usage=True,
        )
        # Only the essential parts are sent, so the context stays small and costs less
        return "\n\n".join(f"{r.get('title', '')}\n{r.get('content', '')}" for r in result.get("results", []))
    from ddgs import DDGS
    results = DDGS().text(query, max_results=5)
    return "\n\n".join(f"{r.get('title', '')}\n{r.get('body', '')}" for r in results)


def read_file(filename: str) -> str:
    return _safe_path(filename).read_text(encoding="utf-8")


def write_file(filename: str, content: str) -> str:
    path = _safe_path(filename)
    # Human permission comes before writing, because a bad write is hard to undo
    if not ask_permission(f"Write to '{filename}'?"):
        return "The user did not grant permission, so the file was not written."
    path.write_text(content, encoding="utf-8")
    return f"'{filename}' has been written."


def run_code(filename: str, code: str) -> str:
    path = _safe_path(filename)
    if not ask_permission(f"Write and run '{filename}'?"):
        return "The user did not grant permission, so the code was not run."
    path.write_text(code, encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(SANDBOX_RUNNER), str(WORKSPACE), str(path)],
        cwd=WORKSPACE,
        capture_output=True,
        text=True,
        timeout=30,
    )
    output = (result.stdout + result.stderr).strip()
    return f"Exit code: {result.returncode}\n{output}" if output else f"Exit code: {result.returncode}"


# A lookup table from name to the real function; the model names the tool, and this maps it to the function
TOOL_FUNCTIONS = {
    "web_search": web_search,
    "read_file": read_file,
    "write_file": write_file,
    "run_code": run_code,
}


def dispatch(name: str, args: dict) -> str:
    # If a tool fails, the error text is returned so the model can see it and try to fix things itself
    try:
        return TOOL_FUNCTIONS[name](**args)
    except Exception as e:
        return f"Error: {e}"
