import hashlib
import os
import queue
import re
import tempfile
import threading
import time
import warnings
from pathlib import Path

# Keep voice-mode output clean on Python 3.14 / Windows.
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
warnings.filterwarnings("ignore", message="`torch.jit.load` is not supported.*")
warnings.filterwarnings("ignore", message="`huggingface_hub` cache-system uses symlinks.*")
warnings.filterwarnings("ignore", message=".*unauthenticated requests.*")

import numpy as np
import pygame
import sounddevice as sd
import soundfile as sf
from faster_whisper import WhisperModel
from gtts import gTTS

SAMPLE_RATE = 16000  # Whisper expects 16 kHz audio
FRAME_SAMPLES = 512  # Silero VAD works in 512-sample frames at 16 kHz
PRE_SPEECH_SECONDS = 0.25

# Models load lazily so text-only startup and the first "Jarvis" check stay fast.
_main_model = None
_wake_model = None
_vad = None
_MODEL_LOCK = threading.Lock()
_VAD_LOCK = threading.Lock()

# Cached speech files live in the OS temp folder, never in the repository.
_TTS_DIR = Path(tempfile.gettempdir()) / "jarvis_tts"
_TTS_DIR.mkdir(exist_ok=True)
_TTS_CACHE_SIZE = 30


def _get_main_model():
    """Load the full-transcription model only when it is actually needed."""
    global _main_model
    if _main_model is None:
        with _MODEL_LOCK:
            if _main_model is None:
                name = os.getenv("JARVIS_STT_MODEL", "base")
                try:
                    _main_model = WhisperModel(name, device="cpu", compute_type="int8")
                except Exception as exc:
                    print(f"  STT model '{name}' unavailable ({exc}); trying 'tiny'.")
                    _main_model = WhisperModel("tiny", device="cpu", compute_type="int8")
    return _main_model


def _get_vad(silence_ms):
    global _vad
    if _vad is None:
        with _VAD_LOCK:
            if _vad is None:
                _vad = _Vad(silence_ms)
    return _vad


def warm_up():
    """Preload the wake model and VAD; the main STT model loads on first command."""
    for loader in (
        _get_wake_model,
        lambda: _get_vad(float(os.getenv("JARVIS_SILENCE_MS", "1000"))),
    ):
        try:
            loader()
        except Exception:
            pass


_WAKE_RE = re.compile(
    r"(?:hey|hi|ok|okay|ওকে)?\s*(?:\bjar(?:vis)?\b|জার্ভি(?:স|জ)?|জারভি(?:স|জ)?)",
    re.IGNORECASE,
)

# Backstop: if the model ever emits an "I can't generate audio" disclaimer,
# don't read it aloud. The system prompt is the real fix.
_META_AUDIO_RE = re.compile(
    r"can(?:not|'t) (?:generate|produce|create) (?:actual )?audio"
    r"|unable to (?:generate|produce|create) (?:actual )?audio"
    r"|text-to-speech feature|please let your app|read my replies"
    r"|অডিও তৈরি|টেক্সট-টু-স্পিচ",
    re.IGNORECASE,
)


def _get_wake_model():
    """A tiny Whisper model is enough to spot the wake word in either language."""
    global _wake_model
    if _wake_model is None:
        name = os.getenv("JARVIS_WAKE_MODEL", "tiny")
        try:
            _wake_model = WhisperModel(name, device="cpu", compute_type="int8")
        except Exception as exc:
            print(f"  Wake model '{name}' unavailable ({exc}); using the main model.")
            _wake_model = _get_main_model()
    return _wake_model


class _Vad:
    """Speech detector: Silero when available, adaptive volume threshold otherwise."""

    def __init__(self, silence_ms):
        self.silence_ms = silence_ms
        self.model = None
        self.torch = None
        try:
            import torch
            from silero_vad import load_silero_vad

            self.model = load_silero_vad()
            self.torch = torch
        except Exception:
            # Offline installs (or a model download failure) still work with the fallback.
            self.model = None
        self.noise = 0.002

    def is_speech(self, frame):
        if self.model is not None:
            try:
                pcm = (np.clip(frame, -1.0, 1.0) * 32767).astype(np.int16)
                tensor = self.torch.from_numpy(pcm)
                with self.torch.no_grad():
                    probability = self.model(tensor, SAMPLE_RATE)
                if hasattr(probability, "detach"):
                    probability = probability.detach()
                return float(probability) >= 0.5
            except Exception:
                self.model = None  # fall back for the rest of this session
        rms = float(np.sqrt(np.mean(np.square(frame))))
        threshold = max(0.008, self.noise * 3.5)
        if rms < threshold:
            self.noise = 0.98 * self.noise + 0.02 * rms
            return False
        return True


def listen_utterance(stop_event=None, timeout_sec=None, silence_ms=None):
    """Record one utterance without any key presses. Returns a WAV path or ''.

    Listening starts when speech is detected and stops after `silence_ms` of quiet.
    If stop_event is set (for example by the hotkey), listening ends immediately.
    """
    timeout = float(os.getenv("JARVIS_LISTEN_TIMEOUT", "12")) if timeout_sec is None else timeout_sec
    silence = float(os.getenv("JARVIS_SILENCE_MS", "1000")) if silence_ms is None else silence_ms
    max_seconds = max(float(os.getenv("JARVIS_MAX_UTTERANCE", "30")), timeout)

    audio_queue = queue.Queue()

    def callback(indata, frame_count, time_info, status):
        audio_queue.put(indata[:, 0].copy())

    vad = _get_vad(silence)
    pre_speech = []
    frames = []
    pending = np.empty(0, dtype="float32")
    started = False
    last_voice = 0.0
    began = time.monotonic()

    try:
        with sd.InputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="float32", callback=callback
        ):
            while True:
                if stop_event is not None and stop_event.is_set():
                    return ""
                while not audio_queue.empty():
                    chunk = audio_queue.get_nowait()
                    pre_speech.append(chunk)
                    if len(pre_speech) > int(PRE_SPEECH_SECONDS * SAMPLE_RATE / 512) + 2:
                        pre_speech.pop(0)
                    pending = np.concatenate((pending, chunk))
                while pending.size >= FRAME_SAMPLES:
                    frame = pending[:FRAME_SAMPLES]
                    pending = pending[FRAME_SAMPLES:]
                    if vad.is_speech(frame):
                        if not started:
                            started = True
                            frames = list(pre_speech)  # keep a little audio before the first word
                        frames.append(frame)
                        last_voice = time.monotonic()
                    elif started:
                        frames.append(frame)  # keep natural pauses inside a sentence
                now = time.monotonic()
                if started and now - last_voice >= silence / 1000:
                    break
                if not started and now - began >= timeout:
                    return ""
                if now - began >= max_seconds:
                    break
                time.sleep(0.02)
    except Exception as exc:
        print(f"  Microphone error: {exc}")
        return ""

    if not frames:
        return ""
    audio = np.concatenate(frames)
    if audio.size < SAMPLE_RATE / 5:  # ignore clicks and very short noise
        return ""
    fd, path = tempfile.mkstemp(suffix=".wav", prefix="jarvis_")
    os.close(fd)
    sf.write(path, audio, SAMPLE_RATE)
    return path


def transcribe(wav_path, short=False):
    if not wav_path:
        return ""
    # faster-whisper 1.2.1 calls av.open(..., metadata_errors="ignore"), but av 19.x
    # removed that argument. Passing a float32 array skips that decoder entirely.
    try:
        audio, sample_rate = sf.read(wav_path, dtype="float32")
    except Exception as exc:
        print(f"  Audio read error: {exc}")
        return ""
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    if sample_rate != SAMPLE_RATE and len(audio) > 1:
        count = max(1, int(round(len(audio) * SAMPLE_RATE / sample_rate)))
        positions = np.linspace(0, len(audio) - 1, count)
        audio = np.interp(positions, np.arange(len(audio)), audio).astype("float32")
    model = _get_wake_model() if short else _get_main_model()
    try:
        segments, _ = model.transcribe(audio, language=None, beam_size=1)
        return " ".join(segment.text.strip() for segment in segments).strip()
    except Exception as exc:
        print(f"  Transcription error: {exc}")
        return ""


def contains_wake_word(text):
    """Return (matched, text_without_wake_word)."""
    match = _WAKE_RE.search(text or "")
    if not match:
        return False, text or ""
    remainder = text[: match.start()] + " " + text[match.end() :]
    remainder = re.sub(r"\s+", " ", remainder).strip(" \t\n,.!?।:-")
    return True, remainder


def spoken_text(text):
    """Make a reply safe and short enough to speak aloud."""
    text = re.sub(r"```.*?```", "", text or "", flags=re.DOTALL)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = re.sub(r"(?m)^\s*[#>*]+\s*", "", text)
    text = re.sub(r"\*\*|__|\*|~", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    sentences = re.split(r"(?<=[.!?।])\s+", text)
    sentences = [s.strip() for s in sentences if s.strip() and not _META_AUDIO_RE.search(s)]
    return " ".join(sentences)[:1200]


def _clean_tts_cache():
    files = sorted(
        _TTS_DIR.glob("jarvis_tts_*.mp3"), key=lambda p: p.stat().st_mtime, reverse=True
    )
    for old in files[_TTS_CACHE_SIZE:]:
        try:
            old.unlink()
        except OSError:
            pass


def speak(text, stop_event=None):
    text = spoken_text(text)
    if not text:
        return
    lang = "bn" if any("\u0980" <= ch <= "\u09ff" for ch in text) else "en"
    key = hashlib.sha1((lang + "\n" + text).encode("utf-8")).hexdigest()[:20]
    mp3 = _TTS_DIR / f"jarvis_tts_{key}_{lang}.mp3"
    if not mp3.exists():
        try:
            gTTS(text=text, lang=lang).save(str(mp3))
        except Exception as exc:
            print(f"  Speech error: {exc}")
            return
    try:
        pygame.mixer.init()
        pygame.mixer.music.load(str(mp3))
        pygame.mixer.music.play()
        while pygame.mixer.music.get_busy():
            if stop_event is not None and stop_event.is_set():
                pygame.mixer.music.stop()
                break
            pygame.time.wait(100)
    except Exception as exc:
        print(f"  Playback error: {exc}")
    finally:
        if pygame.mixer.get_init():
            pygame.mixer.music.unload()
            pygame.mixer.quit()
        _clean_tts_cache()


# Backwards-compatible names used by older code and documentation.
def record():
    return listen_utterance()


def speech_to_text(wav_path):
    return transcribe(wav_path)
