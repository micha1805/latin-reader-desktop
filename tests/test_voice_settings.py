"""Clause pauses, silence length, and voice-setting defaults."""

from __future__ import annotations

import json

import pytest

from latin_reader_desktop.voice_settings import (
    COMMA_PAUSE_DEFAULT,
    LENGTH_SCALE_DEFAULT,
    NOISE_REMOVAL_DEFAULT,
    NOISE_SCALE_FALLBACK,
    NOISE_W_FALLBACK,
    SENTENCE_PAUSE_DEFAULT,
    SPEED_SLIDER_MAX,
    DictStore,
    ModelVoiceDefaults,
    VoicePreferences,
    audio_plan,
    clauses_for_synthesis,
    concat_with_silence,
    fallback_model_defaults,
    format_amount,
    format_seconds,
    format_speed,
    length_scale_to_slider,
    model_defaults_from_config,
    model_defaults_from_path,
    silence_sample_count,
    slider_to_length_scale,
    slider_to_unit,
    speed_percent,
    split_clauses,
    unit_to_slider,
)


def test_clauses_split_after_commas_and_keep_a_closing_quote() -> None:
    assert split_clauses("Veni, vidi, vici.") == ["Veni,", "vidi,", "vici."]
    assert split_clauses('Dixit," inquit Caesar.') == ['Dixit,"', "inquit Caesar."]
    assert split_clauses("Factum est,) deinde.") == ["Factum est,)", "deinde."]
    assert split_clauses("Vēnit,\nvidi.") == ["Vēnit,", "vidi."]
    assert split_clauses("No comma here.") == ["No comma here."]
    assert split_clauses("a,b") == ["a,b"]
    assert split_clauses("  \n") == []


def test_zero_comma_pause_keeps_the_sentence_in_one_piece() -> None:
    text = 'Dixit," inquit, deinde abiit.'
    assert clauses_for_synthesis(text, 0) == [text]
    assert clauses_for_synthesis(text, 0.25) == ['Dixit,"', "inquit,", "deinde abiit."]


def test_silence_sample_counts() -> None:
    assert silence_sample_count(0.25, 16000) == 4000
    assert silence_sample_count(0.6, 22050) == 13230
    assert silence_sample_count(0.25, 22050) == int(round(0.25 * 22050))
    assert silence_sample_count(0, 22050) == 0
    assert silence_sample_count(-1, 22050) == 0
    assert silence_sample_count(0.6, 0) == 0


def test_sentence_buffer_places_silence_between_clauses_and_after_the_sentence() -> None:
    samples = concat_with_silence(
        [[1, 2], [3], [4]],
        sample_rate=16000,
        comma_pause=0.25,
        sentence_pause=0.5,
    )
    comma = silence_sample_count(0.25, 16000)
    sentence = silence_sample_count(0.5, 16000)
    assert samples[:2] == [1, 2]
    assert samples[2 : 2 + comma] == [0] * comma
    assert samples[2 + comma] == 3
    assert samples[3 + comma : 3 + 2 * comma] == [0] * comma
    assert samples[3 + 2 * comma] == 4
    assert samples[4 + 2 * comma :] == [0] * sentence
    assert len(samples) == 4 + 2 * comma + sentence


def test_one_clause_has_only_the_sentence_pause() -> None:
    plan = audio_plan(1, 22050, comma_pause=0.25, sentence_pause=0.6)
    assert plan == [("clause", 0), ("silence", silence_sample_count(0.6, 22050))]
    assert audio_plan(2, 22050, comma_pause=0, sentence_pause=0) == [("clause", 0), ("clause", 1)]


def test_first_launch_matches_the_reference_pace_and_ignores_model_length_scale() -> None:
    defaults = model_defaults_from_config(
        {"inference": {"noise_scale": 0.4, "noise_w": 0.55, "length_scale": 1.4}}
    )
    prefs = VoicePreferences(DictStore(), defaults)
    voice = prefs.resolved()
    assert voice.length_scale == LENGTH_SCALE_DEFAULT == 1.0
    assert voice.comma_pause == COMMA_PAUSE_DEFAULT == 0.25
    assert voice.sentence_pause == SENTENCE_PAUSE_DEFAULT == 0.6
    assert voice.noise_scale == 0.4
    assert voice.noise_w_scale == 0.55
    assert voice.noise_removal is NOISE_REMOVAL_DEFAULT is True


def test_missing_inference_values_use_piper_fallbacks() -> None:
    assert model_defaults_from_config({}) == fallback_model_defaults()
    assert model_defaults_from_config({"inference": {}}) == ModelVoiceDefaults(
        NOISE_SCALE_FALLBACK, NOISE_W_FALLBACK
    )
    assert NOISE_SCALE_FALLBACK == 0.667
    assert NOISE_W_FALLBACK == 0.8


def test_settings_persist_and_reset_restores_the_reference_pace(tmp_path) -> None:
    path = tmp_path / "orberg.onnx.json"
    path.write_text(
        json.dumps({"inference": {"noise_scale": 0.4, "noise_w": 0.2, "length_scale": 1.3}}),
        encoding="utf-8",
    )
    defaults = model_defaults_from_path(path)
    store = DictStore()
    prefs = VoicePreferences(store, defaults)
    prefs.set_length_scale(1.5)
    prefs.set_noise_scale(1.1)
    prefs.set_noise_w_scale(1.4)
    prefs.set_comma_pause(0.9)
    prefs.set_sentence_pause(1.5)
    prefs.set_noise_removal(False)

    again = VoicePreferences(store, defaults)
    voice = again.resolved()
    assert voice.length_scale == pytest.approx(1.5)
    assert voice.noise_scale == pytest.approx(1.1)
    assert voice.noise_w_scale == pytest.approx(1.4)
    assert voice.comma_pause == pytest.approx(0.9)
    assert voice.sentence_pause == pytest.approx(1.5)
    assert voice.noise_removal is False

    again.reset()
    restored = VoicePreferences(store, defaults).resolved()
    assert restored.length_scale == 1.0
    assert restored.comma_pause == 0.25
    assert restored.sentence_pause == 0.6
    assert restored.noise_scale == 0.4
    assert restored.noise_w_scale == 0.2
    assert restored.noise_removal is True


def test_a_missing_or_broken_voice_json_falls_back(tmp_path) -> None:
    assert model_defaults_from_path(tmp_path / "missing.onnx.json") == fallback_model_defaults()
    broken = tmp_path / "broken.onnx.json"
    broken.write_text("{", encoding="utf-8")
    assert model_defaults_from_path(broken) == fallback_model_defaults()


def test_speed_slider_left_is_slower_and_the_middle_of_normal_is_100_percent() -> None:
    assert slider_to_length_scale(0) == pytest.approx(1.6)
    assert slider_to_length_scale(SPEED_SLIDER_MAX) == pytest.approx(0.7)
    assert slider_to_length_scale(length_scale_to_slider(1.0)) == pytest.approx(1.0)
    assert speed_percent(1.0) == 100
    assert speed_percent(1.6) < 100
    assert speed_percent(0.7) > 100
    assert format_speed(1.0) == "100%"
    assert format_seconds(0.25) == "0.25 s"
    assert format_seconds(0.6) == "0.60 s"
    assert format_amount(0.667) == "0.667"
    assert format_amount(0.8) == "0.8"
    assert unit_to_slider(0.25, 1.0, 100) == 25
    assert slider_to_unit(60, 2.0, 200) == pytest.approx(0.6)


def test_qsettings_store_remembers_values_without_a_window(tmp_path) -> None:
    pytest.importorskip("PySide6.QtCore")
    from PySide6.QtCore import QCoreApplication, QSettings

    from latin_reader_desktop.voice_settings import QtSettingsStore

    if QCoreApplication.instance() is None:
        QCoreApplication([])
    ini = tmp_path / "voice.ini"
    store = QtSettingsStore(QSettings(str(ini), QSettings.Format.IniFormat))
    defaults = ModelVoiceDefaults(0.5, 0.3)
    prefs = VoicePreferences(store, defaults)
    assert prefs.resolved().length_scale == 1.0
    assert prefs.resolved().noise_removal is True
    prefs.set_sentence_pause(1.25)
    prefs.set_length_scale(1.2)
    prefs.set_noise_removal(False)

    reloaded = VoicePreferences(
        QtSettingsStore(QSettings(str(ini), QSettings.Format.IniFormat)),
        defaults,
    )
    voice = reloaded.resolved()
    assert voice.length_scale == pytest.approx(1.2)
    assert voice.sentence_pause == pytest.approx(1.25)
    assert voice.comma_pause == pytest.approx(0.25)
    assert voice.noise_scale == pytest.approx(0.5)
    assert voice.noise_removal is False
    reloaded.reset()
    reset = VoicePreferences(
        QtSettingsStore(QSettings(str(ini), QSettings.Format.IniFormat)),
        defaults,
    ).resolved()
    assert reset.length_scale == 1.0
    assert reset.sentence_pause == pytest.approx(0.6)
    assert reset.noise_w_scale == pytest.approx(0.3)
    assert reset.noise_removal is True
