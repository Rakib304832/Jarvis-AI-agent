import os
import sys
import time

_ANNOUNCE = None


def set_announcer(callback):
    """Voice mode can inject voice.speak so the user hears the approval question."""
    global _ANNOUNCE
    _ANNOUNCE = callback


def _read_timed(prompt, timeout):
    """Windows keyboard reader with a timeout; falls back to plain input elsewhere."""
    print(f"[approval] {prompt}", end="", flush=True)
    try:
        import msvcrt
    except ImportError:
        return input("").strip().lower()

    answer = []
    began = time.monotonic()
    while time.monotonic() - began < timeout:
        if msvcrt.kbhit():
            char = msvcrt.getwch()
            if char in ("\r", "\n"):
                print()
                return "".join(answer).strip().lower()
            if char in ("\b", "\x08"):
                if answer:
                    answer.pop()
                    print("\b \b", end="", flush=True)
            else:
                answer.append(char)
                print(char, end="", flush=True)
        else:
            time.sleep(0.05)
    print("\n  (approval timed out)")
    return ""


def ask_permission(question: str) -> bool:
    prompt = f"{question} (y/n): "
    if _ANNOUNCE is not None:
        try:
            _ANNOUNCE(f"Permission needed. {question}. Please answer yes or no on the keyboard.")
        except Exception:
            pass
    timeout = float(os.getenv("JARVIS_APPROVAL_TIMEOUT", "30") or "30")
    try:
        if timeout > 0 and sys.stdin.isatty():
            answer = _read_timed(prompt, timeout)
        else:
            answer = input(f"[approval] {prompt}").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return False
    return answer in ("y", "yes")
