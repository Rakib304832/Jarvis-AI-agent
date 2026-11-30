import argparse
import os
import sys
import threading

import confirm
import memory
from dotenv import load_dotenv
from agent import ask

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

load_dotenv()

EXIT_WORDS = {"exit", "quit", "বাহির", "বের হও"}
TEXT_WORDS = {"text", "text mode", "টেক্সট মোড"}


def _speak_cue(message):
    """Audible mode confirmation; only used from voice mode."""
    try:
        from voice import speak

        speak(message)
    except Exception as exc:
        print(f"  (could not speak cue: {exc})")


def run_text():
    confirm.set_announcer(None)
    print("Jarvis v2 is running. Type 'voice' for wake word mode, 'hotkey' for push-to-talk, 'exit' to quit.\n")
    while True:
        try:
            user_text = input("You: ").strip()
        except EOFError:
            print()
            return "exit"
        if not user_text:
            continue
        lower = user_text.lower()
        if lower in EXIT_WORDS:
            return "exit"
        if lower in {"voice", "wake"}:
            print("Voice mode: on (say 'Jarvis' to begin)")
            return "wake"
        if lower == "hotkey":
            print("Voice mode: on (hotkey to begin)")
            return "hotkey"
        if lower.startswith("forget memory"):
            memory.clear()
            print("Jarvis: Memory cleared.")
            continue
        answer = ask(user_text)
        print(f"Jarvis: {answer}\n")


def run_voice(mode):
    # Heavy audio/Whisper imports happen only when voice mode is requested.
    from voice import listen_utterance, speak, transcribe, warm_up
    from wake import HotkeyListener, wait_for_activation

    confirm.set_announcer(speak)
    # Two events: one asks for a new command, the other only interrupts audio.
    # Keeping them separate stops a barge-in press from being consumed twice.
    activation = threading.Event()
    interrupt = threading.Event()

    def _on_hotkey():
        activation.set()
        interrupt.set()

    def _clear_hotkey():
        activation.clear()
        interrupt.clear()

    hotkey = HotkeyListener(_on_hotkey)
    hotkey.start()
    print("Voice mode. Press the hotkey or say 'Jarvis' followed by your request.")
    print("Speak naturally; listening stops when you pause. Say 'text mode' or 'exit' anytime.\n")
    # Load VAD and Whisper models in the background so the first command is not delayed.
    threading.Thread(target=warm_up, daemon=True).start()

    try:
        while True:
            if mode == "hotkey" or activation.is_set():
                _clear_hotkey()
                print("🎤 Listening...")
                wav_path = listen_utterance(stop_event=interrupt, timeout_sec=8)
                if interrupt.is_set():
                    continue
                user_text = transcribe(wav_path)
            else:
                print("👂 Waiting for 'Jarvis'...")
                source, command = wait_for_activation(activation)
                if source == "hotkey":
                    _clear_hotkey()
                    print("🎤 Listening...")
                    wav_path = listen_utterance(stop_event=interrupt, timeout_sec=8)
                    if interrupt.is_set():
                        continue
                    user_text = transcribe(wav_path)
                elif command:
                    user_text = command  # the command came after the wake word
                else:
                    print("🎤 Go ahead...")
                    wav_path = listen_utterance(stop_event=interrupt, timeout_sec=8)
                    if interrupt.is_set():
                        continue
                    user_text = transcribe(wav_path)

            user_text = user_text.strip()
            print(f"You: {user_text}")
            if not user_text:
                continue
            lower = user_text.lower()
            if lower in EXIT_WORDS:
                return "exit"
            if lower in TEXT_WORDS:
                _speak_cue("Text mode on")
                print("Text mode: on")
                return "text"
            if lower.startswith("forget memory"):
                memory.clear()
                speak("Memory cleared.")
                continue

            answer = ask(user_text)
            print(f"Jarvis: {answer}\n")
            speak(answer, stop_event=interrupt)
    finally:
        hotkey.stop()
        confirm.set_announcer(None)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Jarvis personal assistant")
    parser.add_argument("--mode", choices=["text", "wake", "hotkey"], default=None)
    parser.add_argument("--text", action="store_true", help="start in typed-text mode")
    parser.add_argument("--wake", action="store_true", help="start hands-free with the wake word")
    parser.add_argument("--hotkey", action="store_true", help="start with global hotkey listening")
    parser.add_argument("--list-audio", action="store_true", help="list microphone devices and exit")
    args = parser.parse_args(argv)

    if args.list_audio:
        import sounddevice as sd

        print("Microphone inputs:")
        for index, info in enumerate(sd.query_devices()):
            if info["max_input_channels"] < 1:
                continue
            host = sd.query_hostapis(info["hostapi"])["name"]
            print(f"  {index}: {host} — {info['name']} (default {info['default_samplerate']:.0f} Hz)")
        return

    if args.text:
        mode = "text"
    elif args.wake:
        mode = "wake"
    elif args.hotkey:
        mode = "hotkey"
    else:
        mode = args.mode or os.getenv("JARVIS_MODE", "text")

    while mode in ("text", "wake", "hotkey"):
        mode = run_text() if mode == "text" else run_voice(mode)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nJarvis stopped.")
