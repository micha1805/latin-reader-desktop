"""Voice sliders: speed, expressiveness, rhythm, and the two pauses.

Noise removal is a checkbox, on unless the user turns it off. It is not a
Piper parameter. The synthesis worker reads it with the other saved values.

Reset and a first launch use the pace Michel liked: Piper ``length_scale``
exactly 1.0 (not the value stored in the voice file), a quarter-second pause
after a comma, and a 0.6 second pause after a sentence. Expressiveness and
rhythm start from the voice file's ``inference`` values, which is what
Piper's ``SynthesisConfig`` uses when those fields are left unset. If the
file omits them, Piper's own fallbacks are 0.667 and 0.8.

Highlighting stays on the app's sentences. Commas are split only while
synthesizing, and the silence is part of that sentence's audio, so Pause and
Stop still land inside it.
"""

from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass
from pathlib import Path

from latin_reader_desktop.sentences import spoken_text

# Piper length_scale: above 1 is slower, below 1 is faster.
LENGTH_SCALE_MIN = 0.7
LENGTH_SCALE_MAX = 1.6
LENGTH_SCALE_DEFAULT = 1.0
SPEED_SLIDER_MAX = 900

# Piper falls back to these when the voice json has no inference values.
NOISE_SCALE_FALLBACK = 0.667
NOISE_W_FALLBACK = 0.8
NOISE_SCALE_MAX = 1.2
NOISE_W_MAX = 1.5

COMMA_PAUSE_DEFAULT = 0.25
COMMA_PAUSE_MAX = 1.0
SENTENCE_PAUSE_DEFAULT = 0.6
SENTENCE_PAUSE_MAX = 2.0

# DeepFilterNet after each sentence. On until the user turns it off.
NOISE_REMOVAL_DEFAULT = True

_KEY_LENGTH = "voice/length_scale"
_KEY_COMMA = "voice/comma_pause"
_KEY_SENTENCE = "voice/sentence_pause"
_KEY_NOISE = "voice/noise_scale"
_KEY_NOISE_W = "voice/noise_w_scale"
_KEY_NOISE_REMOVAL = "voice/noise_removal"

# A comma, then any closing quotes or brackets, then whitespace.
_CLAUSE_BREAK = re.compile(r",([\"'”’»›)\]}]*)\s+")


@dataclass(frozen=True, slots=True)
class ModelVoiceDefaults:
    """Expressiveness and rhythm taken from a voice file."""

    noise_scale: float
    noise_w_scale: float


@dataclass(frozen=True, slots=True)
class ResolvedVoice:
    """Numbers passed to Piper, the pauses, and whether DeepFilterNet runs after."""

    length_scale: float
    noise_scale: float
    noise_w_scale: float
    comma_pause: float
    sentence_pause: float
    noise_removal: bool


class DictStore:
    """In-memory stand-in for QSettings. Tests use this without a window."""

    def __init__(self, data: dict[str, str] | None = None) -> None:
        self.data: dict[str, str] = {} if data is None else data

    def get(self, key: str) -> str | None:
        value = self.data.get(key)
        return None if value is None else str(value)

    def set(self, key: str, value: str) -> None:
        self.data[key] = value

    def delete(self, key: str) -> None:
        self.data.pop(key, None)


class QtSettingsStore:
    """QSettings adapter. ``settings`` is a ``QSettings`` instance."""

    def __init__(self, settings: object) -> None:
        self._settings = settings

    def get(self, key: str) -> str | None:
        if not self._settings.contains(key):  # type: ignore[attr-defined]
            return None
        value = self._settings.value(key)  # type: ignore[attr-defined]
        if value is None or str(value).strip() == "":
            return None
        return str(value)

    def set(self, key: str, value: str) -> None:
        self._settings.setValue(key, value)  # type: ignore[attr-defined]
        self._settings.sync()  # type: ignore[attr-defined]

    def delete(self, key: str) -> None:
        self._settings.remove(key)  # type: ignore[attr-defined]
        self._settings.sync()  # type: ignore[attr-defined]


class VoicePreferences:
    """Saved slider positions. Noise stays unset until the user moves it."""

    def __init__(self, store: DictStore | QtSettingsStore, model: ModelVoiceDefaults) -> None:
        self._store = store
        self._lock = threading.Lock()
        self._model = model
        self._length = _stored_float(store, _KEY_LENGTH, LENGTH_SCALE_DEFAULT, LENGTH_SCALE_MIN, LENGTH_SCALE_MAX)
        self._comma = _stored_float(store, _KEY_COMMA, COMMA_PAUSE_DEFAULT, 0.0, COMMA_PAUSE_MAX)
        self._sentence = _stored_float(
            store, _KEY_SENTENCE, SENTENCE_PAUSE_DEFAULT, 0.0, SENTENCE_PAUSE_MAX
        )
        self._noise = _optional_stored_float(store, _KEY_NOISE, 0.0, NOISE_SCALE_MAX)
        self._noise_w = _optional_stored_float(store, _KEY_NOISE_W, 0.0, NOISE_W_MAX)
        self._noise_removal = _stored_bool(store, _KEY_NOISE_REMOVAL, NOISE_REMOVAL_DEFAULT)

    def resolved(self) -> ResolvedVoice:
        """Current values. Unset noise fields use the voice file."""
        with self._lock:
            noise = self._model.noise_scale if self._noise is None else self._noise
            noise_w = self._model.noise_w_scale if self._noise_w is None else self._noise_w
            return ResolvedVoice(
                length_scale=self._length,
                noise_scale=noise,
                noise_w_scale=noise_w,
                comma_pause=self._comma,
                sentence_pause=self._sentence,
                noise_removal=self._noise_removal,
            )

    def set_model_defaults(self, model: ModelVoiceDefaults) -> bool:
        """Point unset noise sliders at a different voice file. Returns True if it changed."""
        with self._lock:
            if model == self._model:
                return False
            self._model = model
            return True

    def set_length_scale(self, value: float) -> None:
        self._set_required(_KEY_LENGTH, value, LENGTH_SCALE_MIN, LENGTH_SCALE_MAX, "_length")

    def set_noise_scale(self, value: float) -> None:
        self._set_optional(_KEY_NOISE, value, 0.0, NOISE_SCALE_MAX, "_noise")

    def set_noise_w_scale(self, value: float) -> None:
        self._set_optional(_KEY_NOISE_W, value, 0.0, NOISE_W_MAX, "_noise_w")

    def set_comma_pause(self, value: float) -> None:
        self._set_required(_KEY_COMMA, value, 0.0, COMMA_PAUSE_MAX, "_comma")

    def set_sentence_pause(self, value: float) -> None:
        self._set_required(_KEY_SENTENCE, value, 0.0, SENTENCE_PAUSE_MAX, "_sentence")

    def set_noise_removal(self, enabled: bool) -> None:
        enabled = bool(enabled)
        with self._lock:
            self._noise_removal = enabled
        self._store.set(_KEY_NOISE_REMOVAL, "1" if enabled else "0")

    def reset(self) -> None:
        """Restore the reference pace. Noise removal turns back on."""
        with self._lock:
            self._length = LENGTH_SCALE_DEFAULT
            self._comma = COMMA_PAUSE_DEFAULT
            self._sentence = SENTENCE_PAUSE_DEFAULT
            self._noise = None
            self._noise_w = None
            self._noise_removal = NOISE_REMOVAL_DEFAULT
        self._store.set(_KEY_LENGTH, _format_stored(LENGTH_SCALE_DEFAULT))
        self._store.set(_KEY_COMMA, _format_stored(COMMA_PAUSE_DEFAULT))
        self._store.set(_KEY_SENTENCE, _format_stored(SENTENCE_PAUSE_DEFAULT))
        self._store.delete(_KEY_NOISE)
        self._store.delete(_KEY_NOISE_W)
        self._store.set(_KEY_NOISE_REMOVAL, "1" if NOISE_REMOVAL_DEFAULT else "0")

    def _set_required(self, key: str, value: float, low: float, high: float, attr: str) -> None:
        value = _clamp(value, low, high)
        with self._lock:
            setattr(self, attr, value)
        self._store.set(key, _format_stored(value))

    def _set_optional(self, key: str, value: float, low: float, high: float, attr: str) -> None:
        value = _clamp(value, low, high)
        with self._lock:
            setattr(self, attr, value)
        self._store.set(key, _format_stored(value))


def model_defaults_from_config(config: dict) -> ModelVoiceDefaults:
    """Read ``inference.noise_scale`` and ``inference.noise_w`` from a voice json."""
    inference = config.get("inference")
    if not isinstance(inference, dict):
        inference = {}
    noise = inference.get("noise_scale", NOISE_SCALE_FALLBACK)
    # Piper's json names this noise_w. noise_w_scale is accepted if that is missing.
    if "noise_w" in inference:
        noise_w = inference.get("noise_w", NOISE_W_FALLBACK)
    else:
        noise_w = inference.get("noise_w_scale", NOISE_W_FALLBACK)
    return ModelVoiceDefaults(
        noise_scale=_clamp(_as_float(noise, NOISE_SCALE_FALLBACK), 0.0, NOISE_SCALE_MAX),
        noise_w_scale=_clamp(_as_float(noise_w, NOISE_W_FALLBACK), 0.0, NOISE_W_MAX),
    )


def model_defaults_from_path(path: Path) -> ModelVoiceDefaults:
    """Voice-file defaults, or Piper's fallbacks if the json cannot be read."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError):
        return ModelVoiceDefaults(NOISE_SCALE_FALLBACK, NOISE_W_FALLBACK)
    if not isinstance(data, dict):
        return ModelVoiceDefaults(NOISE_SCALE_FALLBACK, NOISE_W_FALLBACK)
    return model_defaults_from_config(data)


def fallback_model_defaults() -> ModelVoiceDefaults:
    """What SynthesisConfig uses when no voice file is loaded yet."""
    return ModelVoiceDefaults(NOISE_SCALE_FALLBACK, NOISE_W_FALLBACK)


def split_clauses(text: str) -> list[str]:
    """Split one sentence on commas. The comma and a following closing quote stay put.

    Whitespace after the comma, including a soft line break, is the break.
    ``hello,world`` has no space, so it stays one clause. A comma pause of
    zero should not call this: the sentence is synthesized in one piece.
    """
    text = spoken_text(text)
    if not text:
        return []
    clauses: list[str] = []
    last = 0
    for match in _CLAUSE_BREAK.finditer(text):
        end = match.start() + 1 + len(match.group(1))
        piece = text[last:end].strip()
        if piece:
            clauses.append(piece)
        last = match.end()
    tail = text[last:].strip()
    if tail:
        clauses.append(tail)
    return clauses


def clauses_for_synthesis(text: str, comma_pause: float) -> list[str]:
    """Clauses to synthesize. A zero comma pause keeps the sentence whole."""
    text = spoken_text(text)
    if not text:
        return []
    if comma_pause <= 0:
        return [text]
    return split_clauses(text)


def silence_sample_count(seconds: float, sample_rate: int) -> int:
    """How many mono samples of silence ``seconds`` is at ``sample_rate``."""
    if seconds <= 0 or sample_rate <= 0:
        return 0
    return int(round(float(seconds) * int(sample_rate)))


def audio_plan(
    clause_count: int,
    sample_rate: int,
    comma_pause: float,
    sentence_pause: float,
) -> list[tuple[str, int]]:
    """Order of clause audio and silence inside one sentence buffer.

    ``("clause", index)`` is spoken audio. ``("silence", count)`` is that many
    zero samples. Comma silence sits between clauses. Sentence silence is last.
    """
    plan: list[tuple[str, int]] = []
    for index in range(clause_count):
        plan.append(("clause", index))
        if index < clause_count - 1:
            count = silence_sample_count(comma_pause, sample_rate)
            if count:
                plan.append(("silence", count))
    count = silence_sample_count(sentence_pause, sample_rate)
    if count:
        plan.append(("silence", count))
    return plan


def concat_with_silence(
    clause_samples: list[list[int]],
    sample_rate: int,
    comma_pause: float,
    sentence_pause: float,
) -> list[int]:
    """Join clause samples and silence into the one buffer playback receives."""
    output: list[int] = []
    for kind, value in audio_plan(len(clause_samples), sample_rate, comma_pause, sentence_pause):
        if kind == "clause":
            output.extend(clause_samples[value])
        else:
            output.extend([0] * value)
    return output


def length_scale_to_slider(length_scale: float) -> int:
    """Slider position. 0 is slowest (left), ``SPEED_SLIDER_MAX`` is fastest (right)."""
    length_scale = _clamp(length_scale, LENGTH_SCALE_MIN, LENGTH_SCALE_MAX)
    span = LENGTH_SCALE_MAX - LENGTH_SCALE_MIN
    fraction = (LENGTH_SCALE_MAX - length_scale) / span
    return int(round(fraction * SPEED_SLIDER_MAX))


def slider_to_length_scale(slider: int) -> float:
    """Piper length_scale for a Speed slider position. Right is faster, so the scale is lower."""
    slider = max(0, min(SPEED_SLIDER_MAX, int(slider)))
    span = LENGTH_SCALE_MAX - LENGTH_SCALE_MIN
    length = LENGTH_SCALE_MAX - (slider / SPEED_SLIDER_MAX) * span
    return _clamp(length, LENGTH_SCALE_MIN, LENGTH_SCALE_MAX)


def speed_percent(length_scale: float) -> int:
    """100% when length_scale is 1. Higher means faster."""
    length_scale = _clamp(length_scale, LENGTH_SCALE_MIN, LENGTH_SCALE_MAX)
    return int(round(100 / length_scale))


def format_speed(length_scale: float) -> str:
    return f"{speed_percent(length_scale)}%"


def format_amount(value: float) -> str:
    text = f"{value:.3f}".rstrip("0")
    if text.endswith("."):
        text += "0"
    return text


def format_seconds(seconds: float) -> str:
    return f"{seconds:.2f} s"


def unit_to_slider(value: float, maximum: float, steps: int) -> int:
    value = _clamp(value, 0.0, maximum)
    if maximum <= 0:
        return 0
    return int(round(value / maximum * steps))


def slider_to_unit(slider: int, maximum: float, steps: int) -> float:
    slider = max(0, min(steps, int(slider)))
    if steps <= 0:
        return 0.0
    return _clamp(slider / steps * maximum, 0.0, maximum)


def _stored_bool(store: DictStore | QtSettingsStore, key: str, default: bool) -> bool:
    raw = store.get(key)
    if raw is None:
        return default
    text = raw.strip().lower()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    return default


def _stored_float(store: DictStore | QtSettingsStore, key: str, default: float, low: float, high: float) -> float:
    parsed = _read_float(store.get(key))
    if parsed is None:
        return default
    return _clamp(parsed, low, high)


def _optional_stored_float(
    store: DictStore | QtSettingsStore, key: str, low: float, high: float
) -> float | None:
    raw = store.get(key)
    if raw is None:
        return None
    parsed = _read_float(raw)
    if parsed is None:
        return None
    return _clamp(parsed, low, high)


def _read_float(raw: str | None) -> float | None:
    if raw is None or raw.strip() == "":
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def _as_float(value: object, default: float) -> float:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def _clamp(value: float, low: float, high: float) -> float:
    if value < low:
        return low
    if value > high:
        return high
    return float(value)


def _format_stored(value: float) -> str:
    return f"{value:.6f}"
