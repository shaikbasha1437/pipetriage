from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))


@pytest.fixture()
def sample():
    from pipetriage.sample import bundle

    return bundle()


def tiny(**over):
    """A three-node chain a -> b -> c with clean metrics; override parts per test."""
    b = {
        "incident": {"id": "T-1", "title": "tiny", "run_date": "2026-12-07"},
        "nodes": [
            {"id": "a", "tier": 2, "sla_hours": 6},
            {"id": "b", "tier": 2, "sla_hours": 6},
            {"id": "c", "tier": 3, "sla_hours": 6},
        ],
        "edges": ["a -> b", ["b", "c"]],
        "runs": [{"node": n, "status": "success"} for n in "abc"],
        "metrics": [],
    }
    b.update(over)
    return b
