"""Speech input, transcribed on this Mac with Whisper (MLX), driven by pauses.

Mic.events() yields, for each thing you say:
    ("start", None)    you started talking
    ("pause", text)    you paused for PAUSE_S: everything said so far (the agent asks Jev
                       whether it is a finished command)
    ("final", text)    you stayed quiet for END_S: what you said is over ("" if it was noise)
After acting on a pause, call mic.cut(): anything said after that is a new utterance.
The microphone keeps recording into a queue while the agent works, so nothing is lost.
"""

from __future__ import annotations

import collections
import os
import queue
from typing import Iterator

# whisper-base: 144 MB, about 0.13 s per partial on Apple Silicon (small: 481 MB, ~0.4 s).
WHISPER_MODEL = os.environ.get("WHISPER_MODEL", "mlx-community/whisper-base-mlx")


def _downloaded(model: str) -> bool:
    """Is the speech model on this Mac already (a folder, or in the Hugging Face cache)?"""
    if os.path.isdir(model):
        return True
    home = os.environ.get("HF_HOME") or os.path.join(
        os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "huggingface")
    snapshots = os.path.join(os.environ.get("HF_HUB_CACHE") or os.path.join(home, "hub"),
                             "models--" + model.replace("/", "--"), "snapshots")
    try:
        return any(os.path.exists(os.path.join(snapshots, s, "config.json"))
                   for s in os.listdir(snapshots))
    except OSError:
        return False


os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")  # quiet model-cache messages
if _downloaded(WHISPER_MODEL):  # Hugging Face is asked only for the first download
    os.environ.setdefault("HF_HUB_OFFLINE", "1")

import mlx_whisper  # noqa: E402
import numpy as np  # noqa: E402
import sounddevice as sd  # noqa: E402
RATE = 16_000
BLOCK_S = 0.05          # 50 ms audio blocks
PAUSE_S = float(os.environ.get("PAUSE_S", 0.5))  # quiet this long: transcribe, ask Jev
END_S = 1.2             # quiet this long: the utterance is over
MAX_S = 25              # longest utterance
MIN_SPEECH_S = 0.3      # ignore clicks and bumps shorter than this
LANGUAGE = os.environ.get("WHISPER_LANGUAGE", "en")  # fixed language: no guessing Chinese from noise

_prompt = ""


# Things on a screen people name: "close the tab" was heard as "close the step". Plain nouns,
# not commands, so noise that Whisper fills with its prompt can't become something to do.
SCREEN_WORDS = "Tabs, windows, folders, files, links, buttons, menus, the address bar."


def set_vocabulary(words: list[str]) -> None:
    """Names Whisper should expect (app names, and words for things on screen), so "Firefox"
    isn't heard as "fire forks" or "tab" as "step"."""
    global _prompt
    _prompt = "Open " + ", ".join(words)[:600] + ". " + SCREEN_WORDS


def warm_up() -> None:
    """Load the speech model now, so the first command isn't slow."""
    transcribe(np.zeros(RATE // 2, np.float32))


def transcribe(audio: np.ndarray) -> str:
    result = mlx_whisper.transcribe(audio.astype(np.float32), path_or_hf_repo=WHISPER_MODEL,
                                    condition_on_previous_text=False, language=LANGUAGE,
                                    initial_prompt=_prompt or None)
    segments = result.get("segments") or []
    # Whisper invents phrases like "Thank you." for noise; drop text it thinks isn't speech.
    if not segments or all(seg.get("no_speech_prob", 0) > 0.6 for seg in segments):
        return ""
    return result["text"].strip()


def _rms(block: np.ndarray) -> float:
    return float(np.sqrt(np.mean(block ** 2)))


class Mic:
    def __init__(self):
        self.blocks: queue.Queue[np.ndarray] = queue.Queue()
        self.stream = sd.InputStream(samplerate=RATE, channels=1, dtype="float32",
                                     blocksize=int(RATE * BLOCK_S),
                                     callback=lambda data, *_: self.blocks.put(data[:, 0].copy()))
        self.stream.start()
        noise = np.mean([_rms(self.blocks.get()) for _ in range(10)])  # 0.5 s of room noise
        self.threshold = max(noise * 3.0, 0.01)

    def cut(self) -> None:
        """The agent acted on what was said so far; start a new utterance."""
        self._cut = True

    def events(self) -> Iterator[tuple[str, str | None]]:
        print("Listening...")
        preroll: collections.deque = collections.deque(maxlen=6)  # 0.3 s before speech
        frames: list[np.ndarray] = []
        quiet = loud_s = 0.0
        fresh = False   # speech since the last transcription
        text = ""
        self._cut = False
        while True:
            # Take everything recorded so far (the agent may have been busy acting).
            pending = [self.blocks.get()]
            while not self.blocks.empty():
                pending.append(self.blocks.get_nowait())
            if self._cut:
                self._cut, frames, text = False, [], ""
                preroll.clear()
            for block in pending:
                loud = _rms(block) > self.threshold
                if not frames:
                    preroll.append(block)
                    if loud:
                        frames, quiet, loud_s, fresh, text = list(preroll), 0.0, 0.0, True, ""
                        yield "start", None
                    continue
                frames.append(block)
                if loud:
                    loud_s += BLOCK_S
                    quiet, fresh = 0.0, True
                else:
                    quiet += BLOCK_S
            if not frames or not self.blocks.empty():
                continue
            too_long = len(frames) * BLOCK_S >= MAX_S
            if loud_s < MIN_SPEECH_S:  # a click or bump, not speech
                if quiet >= END_S or too_long:
                    frames = []
                    preroll.clear()
                continue
            if fresh and (quiet >= PAUSE_S or too_long):
                fresh = False
                text = transcribe(np.concatenate(frames))
                yield "pause", text
            if self._cut:
                continue
            if quiet >= END_S or too_long:
                yield "final", text
                frames = []
                preroll.clear()
