import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.config import _is_placeholder

BACKEND = Path(__file__).resolve().parents[3] / "backend"


@pytest.mark.parametrize("value", ["", "   ", "sk-ant-...", "sk-ant-<placeholder>", "your-key-here", "changeme"])
def test_template_values_are_placeholders(value):
    assert _is_placeholder(value)


@pytest.mark.parametrize("value", ["sk-ant-api03-abcDEF123_-xyz", "sk-ant-admin01-AAAA"])
def test_real_looking_keys_are_not_placeholders(value):
    assert not _is_placeholder(value)


def _run_config(key):
    env = {**os.environ, "ANTHROPIC_API_KEY": key}
    code = "import os; from app import config; print(config.HAS_API_KEY, 'ANTHROPIC_API_KEY' in os.environ)"
    return subprocess.run([sys.executable, "-c", code], cwd=BACKEND, env=env, capture_output=True, text=True).stdout.split()


def test_placeholder_is_removed_from_environment_so_sdk_cannot_send_it():
    assert _run_config("sk-ant-...") == ["False", "False"]


def test_real_key_is_kept():
    assert _run_config("sk-ant-api03-realkey123") == ["True", "True"]
