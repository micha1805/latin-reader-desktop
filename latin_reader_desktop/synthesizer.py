"""Load a Piper voice once and synthesize one sentence at a time.

Piper's own ``synthesize`` also splits on punctuation. This wrapper joins
those chunks back into one buffer so the player's pause cursor stays inside
the sentence the UI highlighted. A short silence is appended so two sentences
do not run into each other.
"""

from __future__ import annotations

import logging
from pathlib import Path

from latin_reader_desktop.model_locator import VoiceModel
from latin_reader_desktop.sentences import spoken_text

log = logging.getLogger(__name__)

_GAP_SECONDS = 0.12


class PiperSynthesizer:
    """One loaded ``PiperVoice``. Safe to call from a single worker at a time."""

    def __init__(self, model: VoiceModel) -> None:
        voice_cls = _import_piper_voice()
        log.info("loading Piper voice %s", model.onnx)
        self.model_path: Path = model.onnx
        self._voice = voice_cls.load(
            str(model.onnx),
            config_path=str(model.config),
            use_cuda=False,
        )

    def synthesize(self, text: str):
        """Return ``(int16 mono samples, sample_rate)`` for one sentence."""
        import numpy as np

        text = spoken_text(text)
        if not text:
            return np.zeros(0, dtype=np.int16), 22050

        parts = []
        sample_rate = 22050
        for chunk in self._voice.synthesize(text):
            sample_rate = int(chunk.sample_rate)
            samples = np.asarray(chunk.audio_int16_array).reshape(-1)
            parts.append(np.ascontiguousarray(samples, dtype=np.int16))
        if not parts:
            return np.zeros(0, dtype=np.int16), sample_rate
        audio = np.concatenate(parts)
        gap = int(sample_rate * _GAP_SECONDS)
        if gap > 0:
            audio = np.concatenate([audio, np.zeros(gap, dtype=np.int16)])
        return audio, sample_rate


def _import_piper_voice():
    try:
        from piper_tts import PiperVoice
    except ImportError:
        try:
            from piper import PiperVoice
        except ImportError as exc:
            raise RuntimeError(
                "The Piper speech library is not installed. In Terminal, go to this "
                "project's folder and run: pip install -r requirements.txt"
            ) from exc
    return PiperVoice
