"""Generated README blocks must match what the code really prints."""

from __future__ import annotations

import importlib.util

from conftest import ROOT


def _builder():
    spec = importlib.util.spec_from_file_location(
        "build_readme", ROOT / "scripts" / "build_readme.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_readme_blocks_are_current():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert _builder().update(readme) == readme, "run python scripts/build_readme.py"
    assert "<!-- sample-output:start -->" in readme and "<!-- graph:start -->" in readme


def test_readme_lists_the_sample_and_install_line():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    b = _builder()
    assert b.planted() in readme and b.victims() in readme and b.decoys() in readme
    assert "pip install pipetriage\n" in readme
    assert 'pip install "pipetriage[openai]"' in readme
    assert (
        "[![PyPI](https://img.shields.io/pypi/v/pipetriage)](https://pypi.org/project/pipetriage/)"
        in readme
    )
    assert "not on PyPI yet" not in readme
    assert "not affiliated" in readme
    assert "https://shaikbasha1437.github.io/pipetriage/" in readme
