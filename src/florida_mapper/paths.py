"""Project path resolution.

Command defaults used to be plain relative paths such as ``config/indicators.toml``, which
resolve against the current working directory. That works when a command is run from the
repository root and fails everywhere else, with an error that points at a missing file rather
than at the real cause. Defaults are now anchored to the repository instead, so a command
behaves the same from any directory.

A path the user passes explicitly is left alone and still resolves against the working
directory, which is what a command-line tool should do.
"""

from __future__ import annotations

from pathlib import Path

# src/florida_mapper/paths.py -> src/florida_mapper -> src -> repository root
_PACKAGE_DIR = Path(__file__).resolve().parent
_MARKER = "pyproject.toml"


def repository_root() -> Path:
    """Return the repository root, found by walking up for ``pyproject.toml``.

    Falls back to two levels above the package directory, which is the layout of this
    repository, and finally to the working directory if neither is recognisable.
    """
    for candidate in (_PACKAGE_DIR, *_PACKAGE_DIR.parents):
        if (candidate / _MARKER).is_file():
            return candidate
    fallback = _PACKAGE_DIR.parent.parent
    return fallback if fallback.is_dir() else Path.cwd()


def project_path(*parts: str) -> Path:
    """Build an absolute path inside the repository, for use as a command default."""
    return repository_root().joinpath(*parts)
