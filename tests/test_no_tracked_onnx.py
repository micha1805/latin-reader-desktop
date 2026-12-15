"""The Piper voice is copyrighted and must never be committed or bundled."""

from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_models_readme_exists_and_no_onnx_is_tracked() -> None:
    assert (ROOT / "models" / "README.md").is_file()
    output = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
    tracked = [item for item in output.decode("utf-8").split("\0") if item]
    banned = [
        item
        for item in tracked
        if item.endswith(".onnx") or item.endswith(".onnx.json") or ".onnx" in Path(item).name
    ]
    assert banned == []
    model_files = [item for item in tracked if item.startswith("models/")]
    assert set(model_files) <= {"models/README.md"}


def test_gitignore_blocks_voice_files_anywhere_and_keeps_the_models_readme() -> None:
    ignored = [
        "models/orberg.onnx",
        "models/orberg.onnx.json",
        "voice.onnx",
        "notes/voice.onnx.json",
        "deep-filter",
        "deep-filter-0.5.6-aarch64-apple-darwin",
    ]
    kept = ["models/README.md", "README.md", "run.sh", "latin_reader_desktop/noise_filter.py"]
    for path in ignored:
        assert _is_ignored(path), path
    for path in kept:
        assert not _is_ignored(path), path


def test_pyinstaller_spec_drops_onnx_files_and_does_not_name_the_voice() -> None:
    spec = (ROOT / "latin_reader.spec").read_text(encoding="utf-8")
    script = (ROOT / "build_mac_app.sh").read_text(encoding="utf-8")
    assert 'endswith(".onnx")' in spec
    assert "soxr" in spec
    assert "deep-filter" in spec
    assert "orberg" not in spec
    assert "models/" not in spec
    assert "The voice model is not inside the app." in script


def _is_ignored(path: str) -> bool:
    result = subprocess.run(
        ["git", "check-ignore", "-q", path],
        cwd=ROOT,
        check=False,
    )
    return result.returncode == 0
