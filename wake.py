import os
import re
import threading

from voice import contains_wake_word, listen_utterance, transcribe

DEFAULT_HOTKEY = "<ctrl>+<shift>+j"


def _normalize_hotkey(value):
    """Accept both 'ctrl+shift+j' and pynput's '<ctrl>+<shift>+j'."""
    value = (value or DEFAULT_HOTKEY).strip()
    for name in ("ctrl", "shift", "alt", "cmd"):
        value = re.sub(rf"(?<!<)\b{name}\b(?!>)", f"<{name}>", value, flags=re.IGNORECASE)
    return value


class HotkeyListener:
    """Global fallback trigger; it only sets an event, never runs agent code itself."""

    def __init__(self, callback, hotkey=None):
        self.callback = callback
        self.hotkey = _normalize_hotkey(hotkey or os.getenv("JARVIS_HOTKEY", DEFAULT_HOTKEY))
        self.listener = None
        self.ok = False

    def start(self):
        try:
            from pynput import keyboard

            self.listener = keyboard.GlobalHotKeys({self.hotkey: self.callback})
            self.listener.daemon = True
            self.listener.start()
            self.ok = True
            print(f"  Hotkey: {self.hotkey}")
        except Exception as exc:
            print(f"  Hotkey unavailable ({exc}); wake word still works.")
        return self.ok

    def stop(self):
        if self.listener is not None:
            try:
                self.listener.stop()
            except Exception:
                pass


def wait_for_activation(stop_event=None):
    """Wait for the wake word in speech. Returns ('wake', command_text).

    If stop_event is set by the hotkey, returns ('hotkey', '') immediately.
    """
    wake_word = os.getenv("JARVIS_WAKE_WORD", "jarvis")
    while True:
        if stop_event is not None and stop_event.is_set():
            return "hotkey", ""
        wav_path = listen_utterance(stop_event=stop_event, timeout_sec=30)
        if stop_event is not None and stop_event.is_set():
            return "hotkey", ""
        if not wav_path:
            continue
        spoken = transcribe(wav_path, short=True)
        matched, remainder = contains_wake_word(spoken)
        if matched:
            return "wake", remainder
        # Background speech is ignored; keep listening for the wake word.
        if spoken:
            print(f"  (heard '{spoken}' — waiting for '{wake_word}')")
