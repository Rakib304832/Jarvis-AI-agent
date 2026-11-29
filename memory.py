import json
import os
import re
import threading
from pathlib import Path

from llm import MODEL, client

MEMORY_FILE = Path(__file__).parent / "memory" / "profile.json"
_LOCK = threading.Lock()
_TURNS = 0

DEFAULT_PROFILE = {
    "name": "",
    "language": "",
    "facts": [],
    "summary": "",
}

EXTRACT_SYSTEM = """You update a small memory file for a personal assistant.
Read the conversation turn and return ONLY compact JSON with these keys:
{"name": string or "", "language": string or "", "facts": [short durable facts], "summary": short summary}
Rules: keep only stable facts (preferences, name, recurring projects). Never store secrets, API keys, passwords, or one-off questions. Keep the summary under 500 characters. If nothing new, return empty name/language/facts and an unchanged summary."""


def enabled():
    return os.getenv("JARVIS_MEMORY_ENABLED", "1").strip().lower() not in (
        "0",
        "false",
        "no",
        "off",
    )


def load():
    with _LOCK:
        try:
            data = json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
    profile = dict(DEFAULT_PROFILE)
    for key in DEFAULT_PROFILE:
        if key in data:
            profile[key] = data[key]
    if not isinstance(profile["facts"], list):
        profile["facts"] = []
    profile["facts"] = [str(fact) for fact in profile["facts"] if str(fact).strip()]
    return profile


def save(profile):
    with _LOCK:
        MEMORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        temp = MEMORY_FILE.with_suffix(".tmp")
        temp.write_text(
            json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        os.replace(temp, MEMORY_FILE)


def clear():
    with _LOCK:
        try:
            MEMORY_FILE.unlink()
        except FileNotFoundError:
            pass


def context_text():
    """Short profile text added to the system prompt."""
    if not enabled():
        return ""
    profile = load()
    lines = []
    if profile["name"]:
        lines.append(f"The user's name is {profile['name']}.")
    if profile["language"]:
        lines.append(f"Prefer {profile['language']} when the user does not specify a language.")
    if profile["facts"]:
        lines.append("Remembered facts: " + "; ".join(profile["facts"][-12:]))
    if profile["summary"]:
        lines.append("Recent context: " + str(profile["summary"])[:800])
    if not lines:
        return ""
    return "MEMORY (use it when relevant; do not mention it unless asked):\n" + "\n".join(lines)


def _merge(profile, update):
    for key in ("name", "language", "summary"):
        value = str(update.get(key, "") or "").strip()
        if value:
            profile[key] = value[:1200]
    facts = update.get("facts", [])
    if isinstance(facts, list):
        existing = [fact.lower() for fact in profile["facts"]]
        for fact in facts:
            fact = str(fact).strip()
            if fact and fact.lower() not in existing:
                profile["facts"].append(fact[:300])
                existing.append(fact.lower())
    profile["facts"] = profile["facts"][-20:]
    profile["summary"] = str(profile["summary"])[:1200]


def maybe_update(user_text, answer):
    """Extract durable facts every few turns; never break the conversation on failure."""
    global _TURNS
    if not enabled():
        return
    _TURNS += 1
    every = int(os.getenv("JARVIS_MEMORY_EVERY", "3") or "3")
    asked_to_remember = bool(re.search(r"\b(remember|forget|মনে রাখ|মনে আছে)\b", user_text or "", re.I))
    if every > 0 and _TURNS % every != 0 and not asked_to_remember:
        return
    if re.search(r"\bforget (me|everything|memory)\b", user_text or "", re.I):
        clear()
        return
    payload = json.dumps(
        {
            "current_profile": load(),
            "user": user_text,
            "assistant": answer,
        },
        ensure_ascii=False,
    )
    try:
        response = client.messages.create(
            model=MODEL,
            max_tokens=400,
            system=EXTRACT_SYSTEM,
            messages=[{"role": "user", "content": payload}],
        )
        text = "".join(
            block.text for block in response.content if getattr(block, "type", None) == "text"
        )
        update = json.loads(re.sub(r"^```(?:json)?|```$", "", text.strip()))
        if isinstance(update, dict):
            profile = load()
            _merge(profile, update)
            save(profile)
    except Exception:
        # Memory is best-effort; an API error must not stop Jarvis from answering.
        pass
