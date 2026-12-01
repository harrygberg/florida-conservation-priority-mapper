"""Command defaults must not depend on the working directory."""

from __future__ import annotations

import os
from pathlib import Path

from florida_mapper.paths import project_path, repository_root


def test_repository_root_contains_pyproject():
    root = repository_root()
    assert (root / "pyproject.toml").is_file()


def test_project_path_is_absolute_and_inside_the_repository():
    path = project_path("config", "indicators.toml")
    assert path.is_absolute()
    assert path.is_file()
    assert path.parent.parent == repository_root()


def test_defaults_resolve_from_any_working_directory(tmp_path):
    """Regression: defaults were relative, so a command run outside the repository root
    failed with a missing-file error that pointed away from the real cause."""
    original = Path.cwd()
    try:
        os.chdir(tmp_path)
        assert not (Path.cwd() / "config" / "indicators.toml").exists()
        from florida_mapper import pipeline, score

        for default in (pipeline.DEFAULT_CONFIG, score.DEFAULT_CONFIG):
            assert default.is_absolute()
            assert default.is_file(), f"{default} unreadable from {Path.cwd()}"
    finally:
        os.chdir(original)


def test_config_default_matches_the_shipped_file():
    from florida_mapper import pipeline
    from florida_mapper.scoring import load_indicator_config

    specs, _, _ = load_indicator_config(pipeline.DEFAULT_CONFIG)
    assert specs, "the default config must load and define indicators"
