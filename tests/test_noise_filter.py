"""DeepFilterNet post-filter: resample, peak limit, and a missing program."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from latin_reader_desktop.noise_filter import (
    DEEP_FILTER_RATE,
    PEAK_CEILING,
    apply_noise_removal,
    clean_sentence,
    clear_noise_removal_notices,
    find_deep_filter,
    peak_limit,
)

np = pytest.importorskip("numpy")


@pytest.fixture(autouse=True)
def _fresh_notices():
    clear_noise_removal_notices()
    yield
    clear_noise_removal_notices()


def test_peak_limit_turns_down_a_hot_signal_and_leaves_a_quiet_one() -> None:
    hot = np.array([1.5, -1.2, 0.2], dtype=np.float32)
    limited = peak_limit(hot)
    assert float(np.max(np.abs(limited))) == pytest.approx(PEAK_CEILING)
    quiet = np.array([0.2, -0.1], dtype=np.float32)
    assert np.array_equal(peak_limit(quiet), quiet)
    assert peak_limit(np.zeros(0, dtype=np.float32)).size == 0


def test_turning_noise_removal_off_does_not_run_the_program(monkeypatch) -> None:
    def boom(*_args, **_kwargs):
        raise AssertionError("deep-filter should not run")

    monkeypatch.setattr("latin_reader_desktop.noise_filter.subprocess.run", boom)
    audio = np.array([1000, -1000, 500], dtype=np.int16)
    out, rate = apply_noise_removal(audio, 22050, enabled=False)
    assert rate == 22050
    assert out is audio


def test_a_missing_program_returns_the_original_audio_and_warns_once(monkeypatch, tmp_path, caplog) -> None:
    monkeypatch.delenv("DEEP_FILTER", raising=False)
    monkeypatch.setattr("latin_reader_desktop.noise_filter.shutil.which", lambda _name: None)
    audio = np.array([1000, -2000, 3000], dtype=np.int16)
    with caplog.at_level("WARNING"):
        first, rate = clean_sentence(audio, 22050, home=tmp_path)
        second, second_rate = clean_sentence(audio, 22050, home=tmp_path)
    assert first is audio
    assert second is audio
    assert rate == 22050
    assert second_rate == 22050
    warnings = [record.message for record in caplog.records if record.levelname == "WARNING"]
    assert len(warnings) == 1
    assert "deep-filter" in warnings[0]


def test_a_failing_program_returns_the_original_audio(tmp_path, caplog) -> None:
    binary = _script(
        tmp_path / "deep-filter",
        """
import sys
if "-V" in sys.argv:
    print("deep_filter 0.5.6")
    raise SystemExit(0)
print("cannot clean", file=sys.stderr)
raise SystemExit(1)
""",
    )
    audio = np.array([1000, -1000, 1000, -1000], dtype=np.int16)
    with caplog.at_level("WARNING"):
        out, rate = clean_sentence(audio, 48000, binary=binary)
    assert out is audio
    assert rate == 48000
    assert any("without it" in record.message for record in caplog.records)


def test_clean_resamples_to_48k_limits_peaks_and_keeps_the_length(monkeypatch, tmp_path) -> None:
    pytest.importorskip("soxr")
    peak_path = tmp_path / "input_peak.txt"
    monkeypatch.setenv("FAKE_PEAK_PATH", str(peak_path))
    binary = _script(tmp_path / "deep-filter", _FAKE_FILTER)
    audio = np.full(2205, 32767, dtype=np.int16)
    cleaned, rate = clean_sentence(audio, 22050, binary=binary)
    assert rate == DEEP_FILTER_RATE
    import soxr

    resampled = soxr.resample(np.full(len(audio), 1.0, dtype=np.float32), 22050, DEEP_FILTER_RATE)
    assert len(cleaned) == len(resampled)
    assert cleaned.dtype == np.int16
    assert int(np.max(np.abs(cleaned))) <= int(round(PEAK_CEILING * 32767))
    assert int(peak_path.read_text(encoding="utf-8")) <= int(round(PEAK_CEILING * 32767))


def test_empty_audio_and_a_bad_sample_rate_stay_unchanged(caplog) -> None:
    empty = np.zeros(0, dtype=np.int16)
    out, rate = clean_sentence(empty, 22050, binary="/no/such/deep-filter")
    assert out is empty
    assert rate == 22050
    clip = np.array([1, -1], dtype=np.int16)
    with caplog.at_level("WARNING"):
        bad, bad_rate = clean_sentence(clip, 0, binary="/no/such/deep-filter")
    assert bad is clip
    assert bad_rate == 0
    assert any("without it" in record.message for record in caplog.records)


def test_resample_keeps_the_duration() -> None:
    soxr = pytest.importorskip("soxr")
    source = np.linspace(-0.4, 0.4, 2205, dtype=np.float32)
    converted = soxr.resample(source, 22050, DEEP_FILTER_RATE)
    assert abs(len(converted) / DEEP_FILTER_RATE - len(source) / 22050) < 0.001


def test_program_search_order(monkeypatch, tmp_path) -> None:
    support = tmp_path / "Library" / "Application Support" / "LatinReader"
    support.mkdir(parents=True)
    installed = _script(support / "deep-filter", "#!/bin/sh\nexit 0\n")
    on_path = _script(tmp_path / "on-path", "#!/bin/sh\nexit 0\n")
    override = _script(tmp_path / "override", "#!/bin/sh\nexit 0\n")
    monkeypatch.setattr("latin_reader_desktop.noise_filter.shutil.which", lambda _name: str(on_path))

    monkeypatch.delenv("DEEP_FILTER", raising=False)
    assert find_deep_filter(tmp_path) == installed

    monkeypatch.setenv("DEEP_FILTER", str(override))
    assert find_deep_filter(tmp_path) == override

    installed.chmod(stat.S_IRUSR | stat.S_IWUSR)
    monkeypatch.delenv("DEEP_FILTER", raising=False)
    assert find_deep_filter(tmp_path) == on_path

    monkeypatch.setattr("latin_reader_desktop.noise_filter.shutil.which", lambda _name: None)
    assert find_deep_filter(tmp_path) is None


def test_a_different_version_still_runs_and_warns(monkeypatch, tmp_path, caplog) -> None:
    binary = _script(
        tmp_path / "deep-filter",
        """
import sys
if "-V" in sys.argv:
    print("deep_filter 0.4.0")
    raise SystemExit(0)
print("no", file=sys.stderr)
raise SystemExit(1)
""",
    )
    audio = np.array([1, -1, 1], dtype=np.int16)
    with caplog.at_level("WARNING"):
        out, rate = clean_sentence(audio, 48000, binary=binary)
    assert out is audio
    assert rate == 48000
    assert any("0.5.6" in record.message and "0.4.0" in record.message for record in caplog.records)


def test_an_installed_program_cleans_a_short_tone() -> None:
    binary = _installed_binary()
    if binary is None:
        pytest.skip("deep-filter 0.5.6 is not installed")
    rate_in = 22050
    times = np.arange(rate_in // 2) / rate_in
    tone = (0.2 * np.sin(2 * np.pi * 180 * times) * 32767).astype(np.int16)
    cleaned, rate = clean_sentence(tone, rate_in, binary=binary)
    assert rate == DEEP_FILTER_RATE
    expected = int(round(len(tone) * DEEP_FILTER_RATE / rate_in))
    assert abs(len(cleaned) - expected) <= 2
    assert cleaned.dtype == np.int16
    assert int(np.max(np.abs(cleaned))) <= int(round(PEAK_CEILING * 32767))


_FAKE_FILTER = """
import array
import os
import sys
import wave
from pathlib import Path

args = sys.argv[1:]
if "-V" in args or "--version" in args:
    print("deep_filter 0.5.6")
    raise SystemExit(0)
if "-D" not in args:
    print("missing -D", file=sys.stderr)
    raise SystemExit(2)
out_dir = Path(args[args.index("-o") + 1])
src = Path(args[-1])
with wave.open(str(src), "rb") as handle:
    rate = handle.getframerate()
    frames = handle.readframes(handle.getnframes())
if rate != 48000:
    print("expected 48000 Hz, got %s" % rate, file=sys.stderr)
    raise SystemExit(3)
samples = array.array("h")
samples.frombytes(frames)
peak = max((abs(sample) for sample in samples), default=0)
peak_path = os.environ.get("FAKE_PEAK_PATH")
if peak_path:
    Path(peak_path).write_text(str(peak), encoding="utf-8")
trim = 1440 if len(samples) > 1440 else 0
kept = samples[:-trim] if trim else samples
if len(kept) == 0:
    kept = array.array("h", [0])
kept[0] = 32767
out_dir.mkdir(parents=True, exist_ok=True)
with wave.open(str(out_dir / src.name), "wb") as handle:
    handle.setnchannels(1)
    handle.setsampwidth(2)
    handle.setframerate(rate)
    handle.writeframes(kept.tobytes())
"""


def _script(path: Path, body: str) -> Path:
    path.write_text("#!/usr/bin/env python3\n" + body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _installed_binary() -> Path | None:
    override = os.environ.get("DEEP_FILTER", "").strip()
    if override and os.access(override, os.X_OK):
        return Path(override)
    return None
