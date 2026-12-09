"""Play sentences without blocking the UI thread.

One worker plays audio. A second worker synthesizes later sentences into a
small queue so the next sentence is usually ready before the current one
ends. Pause clears a gate inside the player, which keeps its sample cursor.
Stop and seek bump a generation counter so a late chunk from the old worker
is discarded. Synthesis itself cannot be cancelled mid-call; a seek waits for
the current call to finish, on the worker, before speaking the new sentence.
"""

from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from latin_reader_desktop.sentences import Sentence, spoken_text

log = logging.getLogger(__name__)

STOPPED = "stopped"
PLAYING = "playing"
PAUSED = "paused"

# How many synthesized sentences may wait while one is playing.
_AHEAD = 2

Synthesize = Callable[[str], tuple[object, int]]
PlayAudio = Callable[[object, int, threading.Event, threading.Event], None]


class Listener(Protocol):
    """Callbacks may run on the playback thread. Qt listeners should emit signals."""

    def sentence(self, index: int) -> None:
        """The sentence that is about to be heard."""

    def state(self, name: str) -> None:
        """``stopped``, ``playing``, or ``paused``."""

    def error(self, message: str) -> None:
        """Playback or synthesis failed. The engine then stops."""

    def finished(self) -> None:
        """The last sentence ended on its own. The next play starts at the top."""


@dataclass
class _Fail:
    message: str


class _Done:
    pass


@dataclass
class _Audio:
    index: int
    samples: object
    sample_rate: int
    epoch: int


_OK = "ok"
_STOPPED = "stopped"
_STALE = "stale"


class Engine:
    """Sentence playlist with pause, stop, and seek."""

    def __init__(self, synthesize: Synthesize, play_audio: PlayAudio, listener: Listener) -> None:
        self._synthesize_fn = synthesize
        self._play_audio = play_audio
        self._listener = listener
        self._sentences: list[Sentence] = []
        self._index = 0
        self._state = STOPPED
        self._generation = 0
        self._lock = threading.Lock()
        self._synth_lock = threading.Lock()
        # Only one clip may hold the sound device. A seek can start the next
        # worker while the previous clip is still aborting.
        self._play_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._run_event = threading.Event()
        self._run_event.set()
        self._thread: threading.Thread | None = None
        self._settings_epoch = 0
        self._heard_index = -1

    @property
    def state(self) -> str:
        with self._lock:
            return self._state

    @property
    def index(self) -> int:
        with self._lock:
            return self._index

    def prepare(self, sentences: list[Sentence], index: int) -> None:
        """Set the playlist. Ignored while audio is playing or paused."""
        with self._lock:
            if self._state != STOPPED:
                return
            self._sentences = list(sentences)
            self._index = _clamp(index, len(self._sentences))

    def play(self) -> None:
        """Start at the current sentence, or resume a paused clip."""
        with self._lock:
            if self._state == PLAYING:
                return
            if self._state == PAUSED and self._thread is not None and self._thread.is_alive():
                self._state = PLAYING
                self._run_event.set()
                self._listener.state(PLAYING)
                return
            if not self._sentences:
                return
            self._index = _clamp(self._index, len(self._sentences))
            self._generation += 1
            generation = self._generation
            start = self._index
            sentences = list(self._sentences)
            self._stop_event = threading.Event()
            self._run_event = threading.Event()
            self._run_event.set()
            stop_event = self._stop_event
            run_event = self._run_event
            self._state = PLAYING
            thread = threading.Thread(
                target=self._loop,
                args=(generation, start, sentences, stop_event, run_event),
                name="reader-play",
                daemon=True,
            )
            self._thread = thread
        self._listener.state(PLAYING)
        thread.start()

    def pause(self) -> None:
        """Freeze the sample cursor inside the current sentence."""
        with self._lock:
            if self._state != PLAYING:
                return
            self._state = PAUSED
            self._run_event.clear()
        self._listener.state(PAUSED)

    def stop(self) -> None:
        """Drop the current audio and keep the sentence index where it is."""
        with self._lock:
            if self._state == STOPPED:
                return
            self._stop_event.set()
            self._run_event.set()
            self._generation += 1
            self._state = STOPPED
        self._listener.state(STOPPED)

    def seek(self, index: int) -> None:
        """Move the play position to ``index``.

        While playing, audio restarts at the start of that sentence. While
        paused, the position moves and audio stays paused. While stopped, only
        the position changes.
        """
        with self._lock:
            count = len(self._sentences)
            index = _clamp(index, count)
            self._index = index
            was_playing = self._state == PLAYING
            was_paused = self._state == PAUSED
            if self._state != STOPPED:
                self._stop_event.set()
                self._run_event.set()
                self._generation += 1
                self._state = PAUSED if was_paused else STOPPED
                # Detach the worker that is shutting down. Play must start the
                # new sentence, not try to resume the clip that was just stopped.
                self._thread = None
        if was_playing:
            self.play()
        elif was_paused:
            self._listener.state(PAUSED)
        self._listener.sentence(index)

    def invalidate_lookahead(self) -> None:
        """Drop queued sentences so the next ones use the new voice settings.

        The sentence already playing is left as it is, including a pause that
        is part of its buffer. Sentences synthesized ahead of it are made again.
        """
        with self._lock:
            self._settings_epoch += 1

    def settings_epoch(self) -> int:
        with self._lock:
            return self._settings_epoch

    def shutdown(self) -> None:
        """Stop audio and wait briefly for the worker to leave the sound device."""
        with self._lock:
            thread = self._thread
        self.stop()
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=3)

    def _loop(
        self,
        generation: int,
        start: int,
        sentences: list[Sentence],
        stop_event: threading.Event,
        run_event: threading.Event,
    ) -> None:
        with self._lock:
            if generation == self._generation:
                self._heard_index = start - 1
        audio_q: queue.Queue[object] = queue.Queue(maxsize=_AHEAD)
        producer = threading.Thread(
            target=self._produce,
            args=(generation, start, sentences, stop_event, audio_q),
            name="reader-synth",
            daemon=True,
        )
        producer.start()
        failed = False
        try:
            self._consume(generation, stop_event, run_event, audio_q, producer)
        except Exception as exc:  # noqa: BLE001 - show synthesis/audio failures in the window
            failed = True
            log.exception("playback failed")
            self._listener.error(str(exc) or exc.__class__.__name__)
        finally:
            stop_for_producer = stop_event.is_set() or failed or generation != self._generation
            if stop_for_producer:
                stop_event.set()
            producer.join(timeout=5)
            natural = not stop_event.is_set() and not failed
            with self._lock:
                if generation != self._generation:
                    return
                self._state = STOPPED
                if natural:
                    self._index = 0
            self._listener.state(STOPPED)
            if natural:
                self._listener.finished()

    def _produce(
        self,
        generation: int,
        start: int,
        sentences: list[Sentence],
        stop_event: threading.Event,
        audio_q: queue.Queue[object],
    ) -> None:
        try:
            last_audible = start - 1
            for index in range(start, len(sentences)):
                if spoken_text(sentences[index].text):
                    last_audible = index
            queued_epoch = self.settings_epoch()
            index = start
            while True:
                if stop_event.is_set() or generation != self._generation:
                    return
                if index > last_audible:
                    with self._lock:
                        heard = self._heard_index
                        epoch = self._settings_epoch
                    restart = max(start, heard + 1)
                    if epoch != queued_epoch and restart <= last_audible:
                        index = restart
                        continue
                    if heard >= last_audible:
                        return
                    stop_event.wait(0.05)
                    continue
                text = spoken_text(sentences[index].text)
                if not text:
                    index += 1
                    continue
                epoch = self.settings_epoch()
                with self._synth_lock:
                    if stop_event.is_set() or generation != self._generation:
                        return
                    if self.settings_epoch() != epoch:
                        index = self._restart_index(start, last_audible)
                        continue
                    log.info("synthesizing sentence %s (%s characters)", index + 1, len(text))
                    samples, sample_rate = self._synthesize_fn(text)
                if stop_event.is_set() or generation != self._generation:
                    return
                if self.settings_epoch() != epoch:
                    index = self._restart_index(start, last_audible)
                    continue
                result = _put(
                    audio_q,
                    _Audio(index, samples, sample_rate, epoch),
                    stop_event,
                    generation,
                    self,
                    epoch,
                )
                if result == _STALE:
                    index = self._restart_index(start, last_audible)
                    continue
                if result != _OK:
                    return
                queued_epoch = epoch
                if self.settings_epoch() != epoch:
                    index = self._restart_index(start, last_audible)
                    continue
                index += 1
        except Exception as exc:  # noqa: BLE001 - delivered to the player thread
            log.exception("synthesis failed")
            _put(audio_q, _Fail(str(exc) or exc.__class__.__name__), stop_event, generation, self, None)
        finally:
            _put(audio_q, _Done(), stop_event, generation, self, None)

    def _restart_index(self, start: int, last_audible: int) -> int:
        """First sentence that has not started playing, after a settings change."""
        with self._lock:
            heard = self._heard_index
        restart = max(start, heard + 1)
        if restart > last_audible:
            return last_audible + 1
        return restart

    def _consume(
        self,
        generation: int,
        stop_event: threading.Event,
        run_event: threading.Event,
        audio_q: queue.Queue[object],
        producer: threading.Thread,
    ) -> None:
        while not stop_event.is_set() and generation == self._generation:
            try:
                item = audio_q.get(timeout=0.1)
            except queue.Empty:
                if producer.is_alive():
                    continue
                try:
                    item = audio_q.get_nowait()
                except queue.Empty:
                    return
            if isinstance(item, _Done):
                return
            if isinstance(item, _Fail):
                raise RuntimeError(item.message)
            if not isinstance(item, _Audio):
                continue
            if item.epoch != self.settings_epoch():
                continue
            with self._lock:
                if generation != self._generation:
                    return
                if item.epoch != self._settings_epoch:
                    continue
                self._index = item.index
                self._heard_index = item.index
            self._listener.sentence(item.index)
            with self._play_lock:
                if stop_event.is_set() or generation != self._generation:
                    return
                self._play_audio(item.samples, item.sample_rate, run_event, stop_event)
            if stop_event.is_set() or generation != self._generation:
                return


def _put(
    audio_q: queue.Queue[object],
    item: object,
    stop_event: threading.Event,
    generation: int,
    engine: Engine,
    epoch: int | None,
) -> str:
    while not stop_event.is_set() and generation == engine._generation:
        if epoch is not None and engine.settings_epoch() != epoch:
            return _STALE
        try:
            audio_q.put(item, timeout=0.05)
            return _OK
        except queue.Full:
            if epoch is not None:
                _drop_stale(audio_q, engine.settings_epoch())
            continue
    return _STOPPED


def _drop_stale(audio_q: queue.Queue[object], epoch: int) -> None:
    """Remove look-ahead audio that was synthesized with old voice settings."""
    kept: list[object] = []
    while True:
        try:
            item = audio_q.get_nowait()
        except queue.Empty:
            break
        if isinstance(item, _Audio) and item.epoch != epoch:
            continue
        kept.append(item)
    for item in kept:
        try:
            audio_q.put_nowait(item)
        except queue.Full:
            break


def _clamp(index: int, count: int) -> int:
    if count <= 0:
        return 0
    if index < 0:
        return 0
    if index >= count:
        return count - 1
    return index
