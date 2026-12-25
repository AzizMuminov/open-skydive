"""Speech input, transcribed on this Mac with Whisper (MLX), driven by pauses.

Mic.events() yields, for each thing you say:
    ("start", None)    you started talking
    ("early", text)    you were quiet for EARLY_S: everything said so far, transcribed now, so
                       the agent can ask Jev during the pause (only ask: acting waits for
                       "pause"). Not sent if EARLY_S >= PAUSE_S.
    ("pause", text)    you paused for PAUSE_S: everything said so far (the agent asks Jev
                       whether it is a finished command, and acts if so). After an "early",
                       nothing was said since, so it is that text: Whisper doesn't run again
    ("final", text)    you stayed quiet for END_S: what you said is over ("" if it was noise)
    ("typed", text)    words from the Mac app's text field (say): they are complete as they are
If you speak again after "early", that pause doesn't come: the next "early" and "pause" come
at your next pause. After acting on a pause, call mic.cut(): anything said after that is a new
utterance. The microphone keeps recording into a queue while the agent works, so nothing is lost.

Mic(source) takes the audio from elsewhere, for tests and demos: a .wav file, or a file of raw
16 kHz mono signed 16-bit little-endian PCM named .raw, .pcm or .s16, is played at real-time
pace (other audio files, such as m4a or AIFF, are refused: convert them to WAV); a FIFO (named
pipe) is read as its writer sends, so the writer must send in real time, silence (zeros) included,
as pauses are timed in audio; an iterable of float32 blocks is taken as needed (tests). As with
the microphone, the first 0.5 s is taken as room noise, so start with silence. When the audio
ends, it is as if you then stayed quiet: the "pause" and "final" of what you said last come at
once, and events() ends.
"""

from __future__ import annotations

import collections
import os
import queue
import stat
import struct
import threading
import time
from typing import Iterable, Iterator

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

import clock  # noqa: E402

RATE = 16_000
BLOCK_S = 0.05          # 50 ms audio blocks
BLOCK = int(RATE * BLOCK_S)
PAUSE_S = float(os.environ.get("PAUSE_S", 0.5))  # quiet this long: act on what was said
# quiet this long: transcribe, and the agent asks Jev ahead of the pause (EARLY_S >= PAUSE_S:
# not ahead, everything at the pause)
EARLY_S = float(os.environ.get("EARLY_S", 0.2))
END_S = 1.2             # quiet this long: the utterance is over
MAX_S = 25              # longest utterance
MIN_SPEECH_S = 0.3      # ignore clicks and bumps shorter than this
DEAD_S = 2.0            # not one block for this long, not even a quiet one: the microphone has gone
LANGUAGE = os.environ.get("WHISPER_LANGUAGE", "en")  # fixed language: no guessing Chinese from noise

_prompt = ""


# Things on a screen people name ("close the tab" was heard as "close the step"), and words for
# sums ("What's 18 times 24?" was heard as "What's 18x24?"). Plain words, not commands, so
# noise that Whisper fills with its prompt can't become something to do.
SCREEN_WORDS = ("Tabs, windows, folders, files, links, buttons, menus, the address bar, "
                "times, plus, minus, divided by.")


_room = None  # (Whisper's tokenizer, how many tokens of the prompt it keeps), once loaded


def prompt_room():
    """The tokenizer mlx_whisper encodes the prompt with, and how many of the prompt's tokens
    it keeps: only the last n_text_ctx // 2 - 1 (223 for every Whisper model; mlx_whisper's
    DecodingTask._get_initial_tokens), so a longer prompt loses its beginning."""
    global _room
    if _room is None:
        import mlx.core as mx
        from mlx_whisper.tokenizer import get_tokenizer
        from mlx_whisper.transcribe import ModelHolder
        model = ModelHolder.get_model(WHISPER_MODEL, mx.float16)  # loaded once, for transcribe()
        tokenizer = get_tokenizer(model.is_multilingual, num_languages=model.num_languages,
                                  language=LANGUAGE, task="transcribe")
        _room = (tokenizer, model.dims.n_text_ctx // 2 - 1)
    return _room


def prompt_tokens(prompt: str) -> int:
    """How many tokens Whisper makes of `prompt`, encoded as mlx_whisper does."""
    return len(prompt_room()[0].encode(" " + prompt.strip()))


def set_vocabulary(words: Iterable[str]) -> None:
    """Names Whisper should expect (the apps likely to be named, and words for things on
    screen), so "Firefox" isn't heard as "fire forks" or "tab" as "step". Most likely last:
    Whisper keeps only the end of its prompt, so whole names are left out from the front until
    it fits. Only likely ones: with all the apps installed, Whisper heard app names nobody said
    ("Open Calculator. What's 8 plus 5?" as "Open Calculator, WhatsApp, 8 Plus 5.")."""
    global _prompt
    names = list(dict.fromkeys(w for w in reversed(list(words)) if w))[::-1]  # each at its last
    keep = prompt_room()[1]

    def prompt(k: int) -> str:  # without the first k names
        return ("Open " + ", ".join(names[k:]) + ". " if names[k:] else "") + SCREEN_WORDS

    lo, hi = 0, len(names)  # the fewest names to leave out (fewer names, fewer tokens)
    while lo < hi:
        mid = (lo + hi) // 2
        if prompt_tokens(prompt(mid)) <= keep:
            hi = mid
        else:
            lo = mid + 1
    _prompt = prompt(lo)


def warm_up() -> None:
    """Load the speech model now, so the first command isn't slow."""
    transcribe(np.zeros(RATE // 2, np.float32))


@clock.timed("speech")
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
    def __init__(self, source: str | os.PathLike | Iterable | None = None, listen: bool = True):
        """The microphone (source None), or audio from elsewhere for tests and demos: a path
        (a .wav file, or raw 16 kHz mono 16-bit PCM named .raw, at real-time pace, or a FIFO as
        its writer sends) or an iterable of float32 blocks. listen=False: the microphone stays
        off until listen(True)."""
        self.blocks: queue.Queue[np.ndarray | str | None] = queue.Queue()  # str: typed words,
        #                                                                    None: the audio ended
        self.stream = None
        self.wanted = source is None and listen
        self.lock = threading.Lock()    # the microphone is switched on another thread
        self.room: list | None = None   # the loudness of the room, while it is measured anew
        self.threshold = 0.01
        self.t0: float | None = None  # when the audio of a file began playing (wall clock)
        self.spoke: float | None = None  # when the last word ended, as events() last saw it
        self._pull: Iterator[np.ndarray] | None = None
        if source is None:
            if not listen:
                return
            self._open()
        elif isinstance(source, (str, os.PathLike)):
            audio = _open_audio(os.fspath(source))  # a FIFO waits here for its writer
            threading.Thread(target=self._feed, args=audio, daemon=True,
                             name="voice-input").start()
        else:
            self._pull = _blocks(source)
        room = []
        while len(room) < 10:  # 0.5 s of room noise
            block = self._take()
            if block is None:  # the audio ended already
                if self._pull is None:
                    self.blocks.put(None)  # for events(), which then ends at once
                break
            room.append(block)
        self._set_threshold([_rms(b) for b in room])

    def _set_threshold(self, room: list[float]) -> None:
        self.threshold = max((float(np.mean(room)) if room else 0.0) * 3.0, 0.01)

    def _open(self) -> None:
        import sounddevice as sd  # only for the microphone
        self.stream = sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=BLOCK,
                                     callback=lambda data, *_: self.blocks.put(data[:, 0].copy()))
        self.stream.start()

    def _open_again(self) -> None:
        """The microphone that is there now. If there is none, the next try comes after DEAD_S."""
        import sounddevice as sd
        with self.lock:
            if not self.wanted:
                return
            stream, self.stream, self.room = self.stream, None, []
            try:
                if stream is not None:
                    stream.abort()
                    stream.close()
                sd._terminate()  # PortAudio looks for devices only as it starts
                sd._initialize()
                self._open()
            except Exception as e:
                print(f"The microphone isn't there: {e}")

    @property
    def on(self) -> bool:
        return self.wanted

    def listen(self, on: bool) -> None:
        """The microphone off, so that macOS shows it as off, or on again. Typed words come in either way."""
        with self.lock:
            if on and self.stream is None:
                self.room = []  # it is another room by now, or another microphone
                self._open()
            elif not on and self.stream is not None:
                stream, self.stream = self.stream, None
                stream.stop()
                stream.close()
            self.wanted = on

    def say(self, words: str) -> None:
        """Typed words, for events()."""
        self.blocks.put(words)

    def end(self) -> None:
        """Nothing comes any more: events() ends."""
        self.blocks.put(None)

    def _take(self) -> np.ndarray | None:
        """The next 50 ms of audio, waiting for it; None once the audio has ended."""
        if self._pull is not None:
            return next(self._pull, None)
        while True:
            try:
                return self.blocks.get(timeout=DEAD_S if self.wanted else None)
            except queue.Empty:  # the Mac slept, or the microphone was unplugged
                self._open_again()

    def _feed(self, f, channels: int, paced: bool, left: int | None, head: bytes) -> None:
        """Puts a file's or FIFO's audio into self.blocks 50 ms at a time, then None."""
        size = 2 * channels * BLOCK  # bytes in 50 ms
        self.t0 = time.time()
        k = 0
        try:
            while True:
                want = size - len(head) if left is None else min(size - len(head), left)
                data = head + (f.read(want) if want > 0 else b"")
                head = b""
                if left is not None:
                    left -= len(data)
                data = data[:len(data) - len(data) % (2 * channels)]
                if not data:
                    break
                block = np.frombuffer(data, "<i2").astype(np.float32) / 32768
                if channels > 1:
                    block = block.reshape(-1, channels).mean(axis=1)
                k += 1
                if paced:  # as a microphone would: each 50 ms once it has been "recorded"
                    wait = self.t0 + k * BLOCK_S - time.time()
                    if wait > 0:
                        time.sleep(wait)
                self.blocks.put(np.pad(block, (0, BLOCK - len(block))))
        except (OSError, ValueError) as e:
            print(f"Could not read the voice input: {e}")
        finally:
            f.close()
            self.blocks.put(None)

    def cut(self) -> None:
        """The agent acted on what was said so far; start a new utterance."""
        self._cut = True

    def events(self, over: threading.Event | None = None) -> Iterator[tuple[str, str | None]]:
        """What is said, as the module's description says. With `over`, only until that is set:
        a second one on another thread, while the agent works on a goal and the first waits."""
        if over is None:
            print("Listening...")
        preroll: collections.deque = collections.deque(maxlen=6)  # 0.3 s before speech
        frames: list[np.ndarray] = []
        quiet = loud_s = 0.0
        fresh = False   # speech since the last transcription
        early = False   # transcribed at EARLY_S: the pause comes with that text
        text = ""
        self._cut = False
        ended = False
        while not ended and not (over and over.is_set()):
            # Take everything recorded so far (the agent may have been busy acting).
            pending = [self._take()]
            while not self.blocks.empty():
                pending.append(self.blocks.get_nowait())
            for words in [b for b in pending if isinstance(b, str)]:
                self.spoke = time.time()
                yield "typed", words
            pending = [b for b in pending if not isinstance(b, str)]
            if pending and pending[-1] is None:  # the audio ended (a file or FIFO): these are the last
                ended = True
                pending.pop()
                if over:
                    self.blocks.put(None)  # for the one that waits, which ends then too
            if self._cut:
                self._cut, frames, text, early = False, [], "", False
                preroll.clear()
            for block in pending:
                if self.room is not None:  # the microphone was switched on again: 0.5 s of room noise
                    self.room.append(_rms(block))
                    if len(self.room) >= 10:
                        self._set_threshold(self.room)
                        self.room = None
                    continue
                loud = _rms(block) > self.threshold
                if not frames:
                    preroll.append(block)
                    if loud:
                        frames, quiet, loud_s, fresh, text = list(preroll), 0.0, 0.0, True, ""
                        yield "start", None
                    continue
                frames.append(block)
                if loud:  # rounded: 0.05 added ten times is just under 0.5
                    loud_s = round(loud_s + BLOCK_S, 3)
                    quiet, fresh = 0.0, True
                else:
                    quiet = round(quiet + BLOCK_S, 3)
            if ended:  # quiet from here on: what was said last is heard now, not lost
                quiet = max(quiet, END_S)
            if not frames or not self.blocks.empty():
                continue
            self.spoke = time.time() - quiet
            too_long = len(frames) * BLOCK_S >= MAX_S
            if loud_s < MIN_SPEECH_S:  # a click or bump, not speech
                if quiet >= END_S or too_long:
                    frames = []
                    preroll.clear()
                continue
            if fresh and (quiet >= min(EARLY_S, PAUSE_S) or too_long):
                fresh, early = False, True
                text = transcribe(np.concatenate(frames))
                if quiet < PAUSE_S and not too_long:
                    yield "early", text
            if early and not fresh and (quiet >= PAUSE_S or too_long):
                early = False
                yield "pause", text
            if self._cut:
                continue
            if quiet >= END_S or too_long:
                yield "final", text
                frames = []
                preroll.clear()


def _blocks(source: Iterable) -> Iterator[np.ndarray]:
    """Float32 audio in blocks of any length, as 50 ms blocks."""
    buf = np.zeros(0, np.float32)
    for b in source:
        buf = np.concatenate([buf, np.asarray(b, np.float32).reshape(-1)])
        while len(buf) >= BLOCK:
            yield buf[:BLOCK]
            buf = buf[BLOCK:]
    if len(buf):
        yield np.pad(buf, (0, BLOCK - len(buf)))


RAW = (".raw", ".pcm", ".s16")  # a file named so is raw PCM; any other must be WAV
# the first bytes of audio files that are neither WAV nor raw PCM
NOT_PCM = {b"FORM": "AIFF", b"caff": "CAF", b"fLaC": "FLAC", b"OggS": "Ogg", b"ID3": "MP3"}


def _open_audio(path: str) -> tuple:
    """Opens a file or FIFO of 16 kHz 16-bit audio (WAV, or raw little-endian PCM from a FIFO
    or a file named .raw, .pcm or .s16) at its first sample: (file, channels, paced, bytes of
    audio or None for all, bytes already read). A regular file is paced in real time; a FIFO's
    writer sets the pace. Other audio (m4a, AIFF, MP3...) is ValueError, not read as noise."""
    f = open(path, "rb")
    try:
        paced = stat.S_ISREG(os.fstat(f.fileno()).st_mode)
        head = f.read(12)
        if head[:4] != b"RIFF":
            other = "MP4" if head[4:8] == b"ftyp" else next(
                (k for magic, k in NOT_PCM.items() if head.startswith(magic)), None)
            if other or (paced and not path.lower().endswith(RAW)):
                raise ValueError(f"{path} is {other + ' audio' if other else 'not a WAV file'}: "
                                 "give WAV (or raw PCM in a file named .raw). Convert it: "
                                 "afconvert -f WAVE -d LEI16@16000 -c 1 IN OUT.wav")
            return f, 1, paced, None, head  # raw PCM: these are its first bytes
        if head[8:] != b"WAVE":
            raise ValueError(f"{path} is a RIFF file but not WAV audio.")
        fmt = None
        while True:
            kind, size = struct.unpack("<4sI", _read(f, 8))
            if kind == b"data":
                break
            body = _read(f, size + size % 2)  # chunks are padded to an even length
            if kind == b"fmt ":
                fmt = struct.unpack("<HHIIHH", body[:16])
        if fmt is None:
            raise ValueError(f"{path} has no WAV format chunk.")
        tag, channels, rate, _, _, bits = fmt
        if tag not in (1, 0xFFFE) or bits != 16 or rate != RATE or not channels:
            raise ValueError(f"{path} must be 16 kHz 16-bit PCM (it is {rate} Hz, {bits}-bit). "
                             "Convert it: ffmpeg -i IN -ar 16000 -ac 1 -c:a pcm_s16le OUT.wav")
        # a WAV written as a stream gives no length (0 or 0xFFFFFFFF): read to its end
        return f, channels, paced, size if paced and 0 < size < 0xFFFFFFFF else None, b""
    except BaseException:
        f.close()
        raise


def _read(f, n: int) -> bytes:
    data = f.read(n)
    if len(data) < n:
        raise ValueError("The audio ends inside its WAV header.")
    return data
