"""Clean one synthesized sentence with DeepFilterNet before it is played.

DeepFilterNet 0.5.6 is the ``deep-filter`` program, not a Python library. The
program already contains its model, so this app does not ship PyTorch and does
not download weights. The listening setup that this follows resamples to
48 kHz first (that is the rate DeepFilterNet works at), runs ``deep-filter -D``
to compensate for filter delay, then peak-limits so the result does not clip.

``-D`` also shortens the file by about 30 ms. That gap is filled with silence
so the comma pause and the sentence pause keep the length the sliders set.

If the program is missing or a sentence cannot be cleaned, the original audio
is returned and a warning is logged. Playback is never stopped because of
noise removal. Call this from the synthesis worker, not the UI thread.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import wave
from pathlib import Path

from latin_reader_desktop.model_locator import application_support_dir

log = logging.getLogger(__name__)

DEEP_FILTER_RATE = 48000
EXPECTED_VERSION = "0.5.6"
# Just under full scale. deep-filter writes 16-bit samples, and anything past
# full scale is clipped inside that program.
PEAK_CEILING = 0.99
_INT16_SCALE = 32767.0
# -D trims about 30 ms. Allow a little extra for the last incomplete hop.
_MAX_TRIM_SECONDS = 0.1
_VERSION_RE = re.compile(r"\b0\.5\.6\b")
_MISSING_MESSAGE = (
    "DeepFilterNet noise removal is off because the deep-filter program was not found. "
    "Sentences will play without it. Install deep-filter 0.5.6 and put it in "
    "~/Library/Application Support/LatinReader/deep-filter, or on PATH. See the README."
)

_notice_lock = threading.Lock()
_missing_logged = False
_seen_binaries: set[str] = set()


class _FilterFailed(Exception):
    """The sentence could not be cleaned. The caller plays the original audio."""


def clear_noise_removal_notices() -> None:
    """Allow the one-time noise-removal messages to be logged again.

    The running app keeps those messages to one line. Tests reset them so each
    case can see the warning.
    """
    global _missing_logged
    with _notice_lock:
        _missing_logged = False
        _seen_binaries.clear()


def find_deep_filter(home: Path | None = None) -> Path | None:
    """Return the ``deep-filter`` program, or None when it is not installed.

    Search order:

    1. ``DEEP_FILTER`` when it points at an executable file.
    2. ``~/Library/Application Support/LatinReader/deep-filter``
    3. ``deep-filter`` on ``PATH``
    """
    root = Path.home() if home is None else home
    candidates: list[Path] = []
    override = os.environ.get("DEEP_FILTER", "").strip()
    if override:
        candidates.append(Path(override).expanduser())
    candidates.append(application_support_dir(root) / "deep-filter")
    found = shutil.which("deep-filter")
    if found:
        candidates.append(Path(found))
    for candidate in candidates:
        if _is_executable(candidate):
            return candidate
    return None


def apply_noise_removal(samples: object, sample_rate: int, enabled: bool) -> tuple[object, int]:
    """Clean ``samples`` when noise removal is on. Otherwise return them unchanged."""
    if not enabled:
        return samples, sample_rate
    return clean_sentence(samples, sample_rate)


def clean_sentence(
    samples: object,
    sample_rate: int,
    *,
    binary: str | os.PathLike[str] | None = None,
    home: Path | None = None,
) -> tuple[object, int]:
    """Return ``(int16 samples, sample_rate)`` after DeepFilterNet, or the original audio.

    The returned rate is 48 kHz when cleaning succeeds. Failures keep the rate
    ``sample_rate`` came in with.
    """
    try:
        return _clean_sentence(samples, sample_rate, binary=binary, home=home)
    except _FilterFailed as exc:
        log.warning(
            "DeepFilterNet noise removal failed (%s). Playing this sentence without it.",
            exc,
        )
        return samples, sample_rate
    except Exception:
        log.warning(
            "DeepFilterNet noise removal failed. Playing this sentence without it.",
            exc_info=True,
        )
        return samples, sample_rate


def peak_limit(audio: object, ceiling: float = PEAK_CEILING):
    """Scale ``audio`` down so its peak is at most ``ceiling``. Quiet audio is left as it is."""
    import numpy as np

    samples = np.asarray(audio, dtype=np.float32)
    if samples.size == 0:
        return samples
    peak = float(np.max(np.abs(samples)))
    if peak <= ceiling or peak == 0.0:
        return samples
    return np.ascontiguousarray(samples * (np.float32(ceiling) / np.float32(peak)))


def _clean_sentence(
    samples: object,
    sample_rate: int,
    *,
    binary: str | os.PathLike[str] | None,
    home: Path | None,
) -> tuple[object, int]:
    import numpy as np

    if int(sample_rate) <= 0:
        raise _FilterFailed(f"the voice returned a sample rate of {sample_rate}")
    audio = _to_float(np, samples)
    if audio.size == 0:
        return samples, sample_rate

    program = Path(binary) if binary is not None else find_deep_filter(home)
    if program is None or not _is_executable(program):
        _warn_missing()
        return samples, sample_rate

    _note_binary(program)
    at_model_rate = _resample(audio, int(sample_rate), DEEP_FILTER_RATE)
    limited = peak_limit(at_model_rate)
    cleaned = _run_deep_filter(program, limited)
    restored = _restore_length(cleaned, len(limited))
    pcm = _float_to_int16(np, peak_limit(restored))
    return pcm, DEEP_FILTER_RATE


def _warn_missing() -> None:
    global _missing_logged
    with _notice_lock:
        if _missing_logged:
            return
        _missing_logged = True
    log.warning("%s", _MISSING_MESSAGE)


def _note_binary(binary: Path) -> None:
    key = str(binary)
    with _notice_lock:
        if key in _seen_binaries:
            return
        _seen_binaries.add(key)
    version = _version_text(binary)
    if _VERSION_RE.search(version):
        log.info("Noise removal is using deep-filter %s at %s.", EXPECTED_VERSION, binary)
        return
    if version:
        log.warning(
            "Noise removal expected deep-filter %s, but %s reports %r. It will still be used.",
            EXPECTED_VERSION,
            binary,
            version,
        )
        return
    log.warning(
        "Could not read the deep-filter version at %s. Noise removal will still try to run.",
        binary,
    )


def _version_text(binary: Path) -> str:
    try:
        proc = subprocess.run(
            [str(binary), "-V"],
            check=False,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    text = proc.stdout.decode("utf-8", errors="replace")
    if not text.strip():
        text = proc.stderr.decode("utf-8", errors="replace")
    return text.strip()


def _run_deep_filter(binary: Path, audio) -> object:
    """Write a 48 kHz wav, run ``deep-filter -D``, and return float samples."""
    import numpy as np

    timeout = max(30.0, (len(audio) / DEEP_FILTER_RATE) * 5.0 + 15.0)
    with tempfile.TemporaryDirectory(prefix="latin-reader-df-") as folder:
        work = Path(folder)
        source = work / "sentence.wav"
        output_dir = work / "out"
        output_dir.mkdir()
        _write_wav(source, _float_to_int16(np, audio), DEEP_FILTER_RATE)
        try:
            proc = subprocess.run(
                [str(binary), "-D", "-o", str(output_dir), str(source)],
                check=False,
                capture_output=True,
                stdin=subprocess.DEVNULL,
                cwd=work,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise _FilterFailed(f"deep-filter took longer than {timeout:.0f} seconds") from exc
        except OSError as exc:
            raise _FilterFailed(str(exc)) from exc
        if proc.returncode != 0:
            detail = _process_error(proc)
            raise _FilterFailed(detail or f"deep-filter exited with status {proc.returncode}")
        enhanced = output_dir / source.name
        if not enhanced.is_file():
            raise _FilterFailed("deep-filter did not write an output file")
        cleaned, rate = _read_wav(np, enhanced)
    if rate != DEEP_FILTER_RATE:
        raise _FilterFailed(f"deep-filter returned {rate} Hz audio")
    return cleaned


def _restore_length(cleaned, target: int):
    """Put back the short tail ``-D`` trims, when the loss is only that delay."""
    import numpy as np

    audio = np.asarray(cleaned, dtype=np.float32).reshape(-1)
    if target <= 0:
        return audio
    missing = target - int(audio.size)
    max_trim = int(round(_MAX_TRIM_SECONDS * DEEP_FILTER_RATE))
    if audio.size == 0 or missing > max_trim or audio.size * 2 < target:
        raise _FilterFailed(
            f"deep-filter returned {audio.size} samples for {target} samples of audio"
        )
    if missing > 0:
        audio = np.pad(audio, (0, missing))
    elif missing < 0:
        audio = audio[:target]
    return np.ascontiguousarray(audio, dtype=np.float32)


def _resample(audio, orig_rate: int, new_rate: int):
    if orig_rate == new_rate:
        return audio
    try:
        import soxr
    except ImportError as exc:
        raise _FilterFailed(
            "the soxr library is not installed. From this project's folder run "
            "pip install -r requirements.txt"
        ) from exc
    import numpy as np

    converted = soxr.resample(np.ascontiguousarray(audio, dtype=np.float32), orig_rate, new_rate)
    return np.ascontiguousarray(converted, dtype=np.float32)


def _to_float(np, samples: object):
    raw = np.asarray(samples).reshape(-1)
    if raw.size == 0:
        return np.zeros(0, dtype=np.float32)
    if raw.dtype.kind == "f":
        return np.ascontiguousarray(raw, dtype=np.float32)
    return np.ascontiguousarray(raw, dtype=np.float32) / np.float32(_INT16_SCALE)


def _float_to_int16(np, audio):
    limited = np.clip(np.asarray(audio, dtype=np.float32), -1.0, 1.0)
    scaled = np.round(limited * np.float32(_INT16_SCALE))
    return np.ascontiguousarray(scaled, dtype=np.int16)


def _write_wav(path: Path, pcm, sample_rate: int) -> None:
    with wave.open(str(path), "w") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(pcm.tobytes())


def _read_wav(np, path: Path):
    with wave.open(str(path), "r") as handle:
        rate = int(handle.getframerate())
        channels = int(handle.getnchannels())
        width = int(handle.getsampwidth())
        frames = handle.readframes(handle.getnframes())
    if width != 2:
        raise _FilterFailed(f"deep-filter returned {width * 8}-bit audio")
    if not frames:
        return np.zeros(0, dtype=np.float32), rate
    pcm = np.frombuffer(frames, dtype="<i2")
    if channels > 1:
        pcm = pcm.reshape(-1, channels)[:, 0]
    audio = pcm.astype(np.float32) / np.float32(_INT16_SCALE)
    return np.ascontiguousarray(audio), rate


def _process_error(proc: subprocess.CompletedProcess[bytes]) -> str:
    text = proc.stderr.decode("utf-8", errors="replace").strip()
    if not text:
        text = proc.stdout.decode("utf-8", errors="replace").strip()
    if len(text) > 500:
        text = text[-500:]
    return text


def _is_executable(path: Path) -> bool:
    try:
        return path.is_file() and os.access(path, os.X_OK)
    except OSError:
        return False
