import os
import anthropic
from dotenv import load_dotenv

# Read the key from .env; putting the key in code can leak it to GitHub
load_dotenv()

if not os.getenv("ANTHROPIC_API_KEY"):
    raise RuntimeError("ANTHROPIC_API_KEY is not set")

# The client is created once; opening a new connection for every question is slow
client = anthropic.Anthropic()
MODEL = os.getenv("JARVIS_MODEL", "claude-haiku-5-5")

# The system prompt is set in advance so Jarvis always follows the same rules
SYSTEM = """You are Jarvis, a helpful AI. Talk with the user in Bengali or English.
Use web_search when information is needed. Use run_code for small scripts. Only read, write or run files inside workspace.
Keep answers short, because long answers are annoying when spoken aloud."""
