"""Find the Piper voice without ever fetching or storing it in git.

When the app is run from a source checkout, the search order is:

1. ``<repo>/models/orberg.onnx`` (and ``orberg.onnx.json`` beside it)
2. ``~/Library/Application Support/LatinReader/orberg.onnx``
3. The ``.onnx`` file the user last picked, if the ``.onnx.json`` beside it exists

The built ``.app`` is frozen, so it skips the project ``models`` folder. The
voice is not packaged into the app.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

ONNX_NAME = "orberg.onnx"
APP_SUPPORT_DIRNAME = "LatinReader"


@dataclass(frozen=True, slots=True)
class VoiceModel:
    """A Piper ONNX file and the JSON config Piper expects beside it."""

    onnx: Path
    config: Path

    @property
    def label(self) -> str:
        return self.onnx.name


def application_support_dir(home: Path) -> Path:
    """Mac location for the voice files. Created by the app when it starts."""
    return home / "Library" / "Application Support" / APP_SUPPORT_DIRNAME


def config_path_for(onnx: Path) -> Path:
    """Piper's config name: ``model.onnx`` -> ``model.onnx.json``."""
    return Path(str(onnx) + ".json")


def running_from_source() -> bool:
    """True when this process is a source checkout, not a frozen ``.app``."""
    return source_repo_root() is not None


def source_repo_root() -> Path | None:
    """Repository root when launched from a source checkout, else ``None``."""
    if getattr(sys, "frozen", False):
        return None
    root = Path(__file__).resolve().parents[1]
    if (root / "run.sh").is_file() and (root / "models").is_dir():
        return root
    return None


def candidate_onnx_paths(
    *,
    repo_root: Path | None,
    home: Path,
    from_source: bool,
    remembered: Path | None,
) -> list[Path]:
    """Voice files to try, in priority order. Missing files stay in the list."""
    paths: list[Path] = []
    if from_source and repo_root is not None:
        paths.append(repo_root / "models" / ONNX_NAME)
    paths.append(application_support_dir(home) / ONNX_NAME)
    if remembered is not None:
        paths.append(remembered)
    return paths


def resolve_voice(
    *,
    repo_root: Path | None,
    home: Path,
    from_source: bool,
    remembered: Path | None,
) -> VoiceModel | None:
    """Return the first candidate that has both the ONNX file and its JSON."""
    for onnx in candidate_onnx_paths(
        repo_root=repo_root,
        home=home,
        from_source=from_source,
        remembered=remembered,
    ):
        model = voice_at(onnx)
        if model is not None:
            return model
    return None


def voice_at(onnx: Path) -> VoiceModel | None:
    """Build a :class:`VoiceModel` if ``onnx`` and its JSON config both exist."""
    if not onnx.is_file():
        return None
    config = config_path_for(onnx)
    if not config.is_file():
        return None
    return VoiceModel(onnx=onnx, config=config)


def display_path(path: Path, home: Path | None = None) -> str:
    """Shorten a path under the home directory for the status line."""
    home = Path.home() if home is None else home
    try:
        relative = path.resolve().relative_to(home.resolve())
    except ValueError:
        return str(path)
    return "~/" + relative.as_posix()
