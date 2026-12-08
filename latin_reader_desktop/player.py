"""Play 16-bit mono PCM through the default output device.

Pause stops advancing the sample cursor and writes silence, so resume
continues mid-sentence. Stop aborts the device buffer and returns at once.
``sounddevice`` is imported on the first play so tests can import the rest of
the package without PortAudio.
"""

from __future__ import annotations

import logging
import threading

log = logging.getLogger(__name__)


def play_pcm(
    samples: object,
    sample_rate: int,
    run_event: threading.Event,
    stop_event: threading.Event,
) -> None:
    """Block until ``samples`` have been played, or ``stop_event`` is set.

    ``run_event`` clear means pause. The cursor does not move while paused.
    ``samples`` is an int16 numpy array, or a float array in the range -1..1.
    """
    try:
        import numpy as np
        import sounddevice as sd
    except OSError as exc:
        raise RuntimeError(
            "The sound library could not be loaded. From this project's folder run "
            "pip install -r requirements.txt, then try Play again."
        ) from exc

    mono = _as_int16(np, samples)
    if mono.size == 0 or stop_event.is_set():
        return
    if sample_rate <= 0:
        raise RuntimeError(f"The voice returned a sample rate of {sample_rate}.")

    cursor = 0
    cursor_lock = threading.Lock()

    def callback(outdata, frames, _time_info, status) -> None:
        nonlocal cursor
        if status:
            log.warning("audio status: %s", status)
        if stop_event.is_set():
            outdata.fill(0)
            raise sd.CallbackAbort
        if not run_event.is_set():
            outdata.fill(0)
            return
        with cursor_lock:
            end = cursor + frames
            chunk = mono[cursor:end]
            count = int(chunk.shape[0])
            if count:
                outdata[:count, 0] = chunk
            if count < frames:
                outdata[count:, 0] = 0
                cursor = len(mono)
                raise sd.CallbackStop
            cursor = end

    try:
        stream = sd.OutputStream(
            samplerate=sample_rate,
            channels=1,
            dtype="int16",
            callback=callback,
            blocksize=512,
            latency="low",
        )
    except Exception as exc:
        raise RuntimeError(
            "Could not open the sound output. Check that the Mac has a working speaker "
            "or headphone output, then try Play again."
        ) from exc

    try:
        stream.start()
        while not stop_event.is_set() and stream.active:
            stop_event.wait(0.03)
    finally:
        _close_stream(stream, abort=stop_event.is_set())


def _as_int16(np, samples: object):
    array = np.asarray(samples)
    if array.dtype.kind == "f":
        array = np.clip(array, -1.0, 1.0)
        array = (array * 32767.0).astype(np.int16)
    else:
        array = np.ascontiguousarray(array, dtype=np.int16)
    return np.ascontiguousarray(array.reshape(-1))


def _close_stream(stream, *, abort: bool) -> None:
    try:
        if abort:
            stream.abort()
        else:
            stream.stop()
    except Exception:
        log.debug("stopping the audio stream failed", exc_info=True)
    try:
        stream.close()
    except Exception:
        log.debug("closing the audio stream failed", exc_info=True)
