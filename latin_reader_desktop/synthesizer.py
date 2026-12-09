"""Load a Piper voice once and synthesize one sentence at a time.

Piper's own ``synthesize`` also splits on sentence punctuation. This wrapper
joins those chunks so the player's pause cursor stays inside the sentence the
UI highlighted. Commas are a separate, optional split: each clause is
synthesized on its own and silence is inserted between them. The sentence
pause is silence at the end of the same buffer, so Pause and Stop still work
while that silence is playing.
"""

from __future__ import annotations

import logging
from pathlib import Path

from latin_reader_desktop.model_locator import VoiceModel
from latin_reader_desktop.voice_settings import (
    DictStore,
    ResolvedVoice,
    VoicePreferences,
    audio_plan,
    clauses_for_synthesis,
    fallback_model_defaults,
)

log = logging.getLogger(__name__)


class PiperSynthesizer:
    """One loaded ``PiperVoice``. Safe to call from a single worker at a time."""

    def __init__(self, model: VoiceModel) -> None:
        voice_cls = _import_piper_voice()
        self._config_cls = _import_synthesis_config()
        log.info("loading Piper voice %s", model.onnx)
        self.model_path: Path = model.onnx
        self._voice = voice_cls.load(
            str(model.onnx),
            config_path=str(model.config),
            use_cuda=False,
        )

    def synthesize(self, text: str, voice: ResolvedVoice | None = None):
        """Return ``(int16 mono samples, sample_rate)`` for one sentence."""
        import numpy as np

        if voice is None:
            voice = VoicePreferences(DictStore(), fallback_model_defaults()).resolved()

        clauses = clauses_for_synthesis(text, voice.comma_pause)
        if not clauses:
            return np.zeros(0, dtype=np.int16), 22050

        clause_audio = []
        sample_rate = 22050
        for clause in clauses:
            audio, sample_rate = self._speak_clause(np, clause, voice)
            clause_audio.append(audio)

        pieces = []
        for kind, value in audio_plan(
            len(clause_audio),
            sample_rate,
            voice.comma_pause,
            voice.sentence_pause,
        ):
            if kind == "clause":
                pieces.append(clause_audio[value])
            else:
                pieces.append(np.zeros(value, dtype=np.int16))
        if not pieces:
            return np.zeros(0, dtype=np.int16), sample_rate
        return np.concatenate(pieces), sample_rate

    def _speak_clause(self, np, text: str, voice: ResolvedVoice):
        config = self._config_cls(
            length_scale=voice.length_scale,
            noise_scale=voice.noise_scale,
            noise_w_scale=voice.noise_w_scale,
        )
        parts = []
        sample_rate = 22050
        for chunk in self._voice.synthesize(text, syn_config=config):
            sample_rate = int(chunk.sample_rate)
            samples = np.asarray(chunk.audio_int16_array).reshape(-1)
            parts.append(np.ascontiguousarray(samples, dtype=np.int16))
        if not parts:
            return np.zeros(0, dtype=np.int16), sample_rate
        if len(parts) == 1:
            return parts[0], sample_rate
        return np.concatenate(parts), sample_rate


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


def _import_synthesis_config():
    try:
        from piper_tts import SynthesisConfig
    except ImportError:
        try:
            from piper import SynthesisConfig
        except ImportError as exc:
            raise RuntimeError(
                "The Piper speech library is not installed. In Terminal, go to this "
                "project's folder and run: pip install -r requirements.txt"
            ) from exc
    return SynthesisConfig
