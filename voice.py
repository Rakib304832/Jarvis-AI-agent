import os
import tempfile
import numpy as np
import sounddevice as sd
import soundfile as sf
from faster_whisper import WhisperModel
from gtts import gTTS
import pygame

SAMPLE_RATE = 16000  # Whisper expects 16kHz; other rates give worse results

# The model loads once; reloading it for every sentence would waste several seconds each time
# The "small" model runs on CPU and is reasonably good for Bengali; if it's slow, use "base"
_whisper = WhisperModel("small", device="cpu", compute_type="int8")
pygame.mixer.init()


def record() -> str:
    # Start and stop are both triggered by Enter, because there is no wake word yet
    input("🎤 Press Enter to start recording...")
    frames = []

    def callback(indata, frame_count, time, status):
        # Small chunks arrive from the microphone; they are collected here
        frames.append(indata.copy())

    with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", callback=callback):
        input("   Speak, then press Enter to stop...")

    audio = np.concatenate(frames)
    path = os.path.join(tempfile.gettempdir(), "jarvis_input.wav")
    sf.write(path, audio, SAMPLE_RATE)
    return path


def speech_to_text(wav_path: str) -> str:
    # language=None lets Whisper detect Bengali or English on its own
    segments, _ = _whisper.transcribe(wav_path, language=None)
    return " ".join(s.text.strip() for s in segments)


def speak(text: str) -> None:
    # Pick the pronunciation by language: Bengali if Bengali characters appear, otherwise English
    lang = "bn" if any("\u0980" <= ch <= "\u09ff" for ch in text) else "en"
    mp3 = os.path.join(tempfile.gettempdir(), "jarvis_reply.mp3")
    gTTS(text, lang=lang).save(mp3)

    pygame.mixer.music.load(mp3)
    pygame.mixer.music.play()
    # Wait until playback finishes, otherwise the next question starts and the audio overlaps
    while pygame.mixer.music.get_busy():
        pygame.time.wait(100)
