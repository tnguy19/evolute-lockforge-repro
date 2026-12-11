import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from evolute.io import read_aiger, read_bench  # noqa: E402


@pytest.fixture(scope="session")
def c17():
    return read_bench(ROOT / "benchmarks/iscas/c17.bench")


@pytest.fixture(scope="session")
def log2s():
    return read_aiger(ROOT / "benchmarks/scaled/log2_s.aig")


@pytest.fixture(scope="session")
def mults():
    return read_aiger(ROOT / "benchmarks/scaled/multiplier_s.aig")
