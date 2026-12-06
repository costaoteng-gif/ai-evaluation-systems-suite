"""Shared pytest fixtures for deterministic offline evaluation tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from ai_eval_suite.registry import SuiteRunner

FIXED_TIMESTAMP = "2026-12-06T00:00:00Z"


@pytest.fixture()
def runner() -> SuiteRunner:
    return SuiteRunner()


@pytest.fixture()
def fixed_timestamp() -> str:
    return FIXED_TIMESTAMP


@pytest.fixture()
def samples_dir() -> Path:
    return Path(__file__).resolve().parents[1] / "data" / "samples"
