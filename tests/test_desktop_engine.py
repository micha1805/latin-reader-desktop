"""Playback queue: order, pause, stop, seek, and synthesis ahead of the speaker."""

from __future__ import annotations

import threading
import time

from latin_reader_desktop.engine import Engine
from latin_reader_desktop.sentences import split_sentences


class _Listener:
    def __init__(self) -> None:
        self.states: list[str] = []
        self.errors: list[str] = []
        self.done = threading.Event()
        self.stopped = threading.Event()
        self._lock = threading.Lock()

    def sentence(self, index: int) -> None:
        return None

    def state(self, name: str) -> None:
        with self._lock:
            self.states.append(name)
        if name == "stopped":
            self.stopped.set()

    def error(self, message: str) -> None:
        with self._lock:
            self.errors.append(message)

    def finished(self) -> None:
        self.done.set()


def _wait_until(predicate, timeout: float = 2.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("timed out waiting for playback")


def test_plays_from_the_selected_sentence_to_the_end() -> None:
    played: list[str] = []
    listener = _Listener()

    def synthesize(text: str):
        assert threading.current_thread().name != "MainThread"
        return text, 22050

    def play(samples, _rate, run_event, stop_event) -> None:
        assert run_event.wait(timeout=2)
        if stop_event.is_set():
            return
        played.append(samples)

    sentences = split_sentences("Aaa. Bbb. Ccc.")
    engine = Engine(synthesize, play, listener)
    try:
        engine.prepare(sentences, 1)
        engine.play()
        assert listener.done.wait(timeout=3)
        assert played == ["Bbb.", "Ccc."]
        assert listener.errors == []
    finally:
        engine.shutdown()


def test_synthesis_of_the_next_sentence_starts_while_the_first_is_playing() -> None:
    calls: list[str] = []
    second_ready = threading.Event()
    listener = _Listener()

    def synthesize(text: str):
        calls.append(text)
        if len(calls) >= 2:
            second_ready.set()
        return text, 22050

    def play(samples, _rate, _run_event, stop_event) -> None:
        if samples == "Aaa.":
            assert second_ready.wait(timeout=2)
        if stop_event.is_set():
            return

    engine = Engine(synthesize, play, listener)
    try:
        engine.prepare(split_sentences("Aaa. Bbb. Ccc."), 0)
        engine.play()
        assert listener.done.wait(timeout=3)
        assert calls[0] == "Aaa."
        assert "Bbb." in calls
    finally:
        engine.shutdown()


def test_pause_holds_the_clip_and_resume_finishes_it() -> None:
    listener = _Listener()
    events: list[tuple[str, str]] = []
    started = threading.Event()
    release = threading.Event()

    def synthesize(text: str):
        return text, 22050

    def play(samples, _rate, run_event, stop_event) -> None:
        events.append(("start", samples))
        started.set()
        saw_pause = False
        while not release.is_set():
            if stop_event.is_set():
                events.append(("stopped", samples))
                return
            if not run_event.is_set():
                if not saw_pause:
                    events.append(("paused", samples))
                    saw_pause = True
                run_event.wait(0.05)
                continue
            if saw_pause:
                events.append(("resumed", samples))
                saw_pause = False
            time.sleep(0.01)
        if stop_event.is_set():
            events.append(("stopped", samples))
            return
        events.append(("done", samples))

    engine = Engine(synthesize, play, listener)
    try:
        engine.prepare(split_sentences("Aaa. Bbb."), 0)
        engine.play()
        assert started.wait(timeout=2)
        engine.pause()
        _wait_until(lambda: ("paused", "Aaa.") in events)
        engine.play()
        _wait_until(lambda: ("resumed", "Aaa.") in events)
        release.set()
        assert listener.done.wait(timeout=3)
        assert ("done", "Aaa.") in events
        assert ("done", "Bbb.") in events
        assert events.index(("paused", "Aaa.")) < events.index(("resumed", "Aaa."))
        assert listener.errors == []
    finally:
        release.set()
        engine.shutdown()


def test_stop_does_not_continue_to_the_next_sentence() -> None:
    listener = _Listener()
    events: list[tuple[str, str]] = []
    started = threading.Event()

    def synthesize(text: str):
        return text, 22050

    def play(samples, _rate, _run_event, stop_event) -> None:
        events.append(("start", samples))
        started.set()
        while not stop_event.is_set():
            stop_event.wait(0.01)
        events.append(("stopped", samples))

    engine = Engine(synthesize, play, listener)
    try:
        engine.prepare(split_sentences("Aaa. Bbb."), 0)
        engine.play()
        assert started.wait(timeout=2)
        engine.stop()
        _wait_until(lambda: ("stopped", "Aaa.") in events)
        if engine._thread is not None:
            engine._thread.join(timeout=2)
        assert ("start", "Bbb.") not in events
        assert not listener.done.is_set()
        assert engine.index == 0
    finally:
        engine.shutdown()


def test_seek_while_paused_starts_the_new_sentence_on_play() -> None:
    listener = _Listener()
    events: list[tuple[str, str]] = []
    started = threading.Event()
    release = threading.Event()

    def synthesize(text: str):
        return text, 22050

    def play(samples, _rate, run_event, stop_event) -> None:
        events.append(("start", samples))
        if samples == "Aaa.":
            started.set()
        saw_pause = False
        while not release.is_set():
            if stop_event.is_set():
                events.append(("stopped", samples))
                return
            if not run_event.is_set():
                saw_pause = True
                run_event.wait(0.05)
                continue
            if saw_pause:
                events.append(("resumed", samples))
                saw_pause = False
            time.sleep(0.01)
        if stop_event.is_set():
            events.append(("stopped", samples))
            return
        events.append(("done", samples))

    engine = Engine(synthesize, play, listener)
    try:
        engine.prepare(split_sentences("Aaa. Bbb."), 0)
        engine.play()
        assert started.wait(timeout=2)
        engine.pause()
        _wait_until(lambda: engine.state == "paused")
        engine.seek(1)
        engine.play()
        _wait_until(lambda: ("start", "Bbb.") in events)
        assert ("resumed", "Aaa.") not in events
        release.set()
        assert listener.done.wait(timeout=3)
    finally:
        release.set()
        engine.shutdown()


def test_soft_wrapped_sentence_is_spoken_as_one_sentence() -> None:
    played: list[str] = []
    listener = _Listener()

    def synthesize(text: str):
        return text, 22050

    def play(samples, _rate, run_event, stop_event) -> None:
        assert run_event.wait(timeout=2)
        if stop_event.is_set():
            return
        played.append(samples)

    source = "Arma\nvirumque canō. Trōiae\nquī prīmus."
    engine = Engine(synthesize, play, listener)
    try:
        engine.prepare(split_sentences(source), 0)
        engine.play()
        assert listener.done.wait(timeout=3)
        assert played == ["Arma virumque canō.", "Trōiae quī prīmus."]
        assert listener.errors == []
    finally:
        engine.shutdown()


def test_changing_voice_settings_resynthesizes_queued_sentences() -> None:
    calls: list[str] = []
    played: list[str] = []
    first_playing = threading.Event()
    release = threading.Event()
    listener = _Listener()

    def synthesize(text: str):
        calls.append(text)
        return text, 22050

    def play(samples, _rate, _run_event, stop_event) -> None:
        played.append(samples)
        if samples == "Aaa.":
            first_playing.set()
            while not release.is_set() and not stop_event.is_set():
                stop_event.wait(0.01)
        if stop_event.is_set():
            return

    engine = Engine(synthesize, play, listener)
    try:
        engine.prepare(split_sentences("Aaa. Bbb."), 0)
        engine.play()
        assert first_playing.wait(timeout=2)
        _wait_until(lambda: "Bbb." in calls)
        engine.invalidate_lookahead()
        _wait_until(lambda: calls.count("Bbb.") >= 2)
        release.set()
        assert listener.done.wait(timeout=3)
        assert played == ["Aaa.", "Bbb."]
        assert listener.errors == []
    finally:
        release.set()
        engine.shutdown()


def test_seek_while_playing_jumps_to_that_sentence() -> None:
    listener = _Listener()
    events: list[tuple[str, str]] = []
    started = threading.Event()
    release = threading.Event()

    def synthesize(text: str):
        return text, 22050

    def play(samples, _rate, _run_event, stop_event) -> None:
        events.append(("start", samples))
        if samples == "Aaa.":
            started.set()
        while not release.is_set() and not stop_event.is_set():
            stop_event.wait(0.01)
        if stop_event.is_set():
            events.append(("stopped", samples))
            return
        events.append(("done", samples))

    sentences = split_sentences("Aaa. Bbb. Ccc.")
    engine = Engine(synthesize, play, listener)
    try:
        engine.prepare(sentences, 0)
        engine.play()
        assert started.wait(timeout=2)
        engine.seek(2)
        _wait_until(lambda: ("start", "Ccc.") in events)
        assert ("start", "Bbb.") not in events
        release.set()
        assert listener.done.wait(timeout=3)
    finally:
        release.set()
        engine.shutdown()
