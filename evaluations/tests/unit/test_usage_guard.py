"""Every Claude call must go through usage_tracking, or its tokens/cost/errors are never logged."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DIRECT = re.compile(r"\.messages\.(create|stream)\s*\(")
ALLOWED = {ROOT / "backend" / "usage_tracking" / "usage_logger.py"}


def _python_files():
    for folder in ("backend", "mcp_server"):
        for f in (ROOT / folder).rglob("*.py"):
            if ".venv" not in f.parts and "__pycache__" not in f.parts:
                yield f


def test_no_direct_claude_calls_outside_the_tracking_wrappers():
    offenders = []
    for f in _python_files():
        if f in ALLOWED:
            continue
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if DIRECT.search(line) and not line.lstrip().startswith(("#", '"""')):
                offenders.append(f"{f.relative_to(ROOT)}:{n}: {line.strip()}")
    assert not offenders, "Use tracked_create / atracked_create / tracked_stream instead:\n" + "\n".join(offenders)


def test_guard_actually_detects_a_direct_call():
    assert DIRECT.search("resp = client.messages.create(model=M)")
    assert DIRECT.search("async with aclient.messages.stream (x)")
    assert not DIRECT.search("tracked_create(client, 'x')")


def test_the_wrappers_themselves_are_where_calls_live():
    (wrapper_file,) = ALLOWED
    assert any(DIRECT.search(line) for line in wrapper_file.read_text(encoding="utf-8").splitlines())
