"""Voice lookup order: project models, Application Support, then the remembered file."""

from __future__ import annotations

from pathlib import Path

from latin_reader_desktop.model_locator import (
    candidate_onnx_paths,
    config_path_for,
    resolve_voice,
    source_repo_root,
)


def _touch_voice(directory: Path, name: str = "orberg.onnx") -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    onnx = directory / name
    onnx.write_bytes(b"not a real model")
    config_path_for(onnx).write_text("{}", encoding="utf-8")
    return onnx


def test_source_checkout_prefers_the_project_models_folder(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    home = tmp_path / "home"
    project = _touch_voice(repo / "models")
    _touch_voice(home / "Library" / "Application Support" / "LatinReader")
    remembered = _touch_voice(tmp_path / "picked", "other.onnx")

    found = resolve_voice(repo_root=repo, home=home, from_source=True, remembered=remembered)

    assert found is not None
    assert found.onnx == project
    assert found.config == config_path_for(project)


def test_application_support_is_used_when_the_project_folder_is_empty(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    home = tmp_path / "home"
    (repo / "models").mkdir(parents=True)
    support = _touch_voice(home / "Library" / "Application Support" / "LatinReader")
    remembered = _touch_voice(tmp_path / "picked", "other.onnx")

    found = resolve_voice(repo_root=repo, home=home, from_source=True, remembered=remembered)

    assert found is not None
    assert found.onnx == support


def test_remembered_path_is_the_last_resort(tmp_path: Path) -> None:
    remembered = _touch_voice(tmp_path / "picked", "custom.onnx")

    found = resolve_voice(
        repo_root=tmp_path / "repo",
        home=tmp_path / "home",
        from_source=True,
        remembered=remembered,
    )

    assert found is not None
    assert found.onnx == remembered


def test_frozen_app_skips_the_project_folder(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    home = tmp_path / "home"
    _touch_voice(repo / "models")
    support = _touch_voice(home / "Library" / "Application Support" / "LatinReader")

    found = resolve_voice(repo_root=repo, home=home, from_source=False, remembered=None)

    assert found is not None
    assert found.onnx == support


def test_onnx_without_its_json_is_skipped(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    models = repo / "models"
    models.mkdir(parents=True)
    (models / "orberg.onnx").write_bytes(b"model")
    remembered = _touch_voice(tmp_path / "picked", "other.onnx")

    found = resolve_voice(repo_root=repo, home=tmp_path / "home", from_source=True, remembered=remembered)

    assert found is not None
    assert found.onnx == remembered


def test_candidate_order_is_models_then_application_support_then_remembered(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    home = tmp_path / "home"
    remembered = tmp_path / "picked" / "custom.onnx"

    paths = candidate_onnx_paths(
        repo_root=repo, home=home, from_source=True, remembered=remembered
    )

    assert paths == [
        repo / "models" / "orberg.onnx",
        home / "Library" / "Application Support" / "LatinReader" / "orberg.onnx",
        remembered,
    ]


def test_source_checkout_root_is_this_repo() -> None:
    root = source_repo_root()
    assert root is not None
    assert (root / "run.sh").is_file()
    assert (root / "models" / "README.md").is_file()


def test_candidate_order_without_a_source_tree_has_no_models_folder(tmp_path: Path) -> None:
    home = tmp_path / "home"
    paths = candidate_onnx_paths(repo_root=tmp_path, home=home, from_source=False, remembered=None)
    assert paths == [home / "Library" / "Application Support" / "LatinReader" / "orberg.onnx"]
