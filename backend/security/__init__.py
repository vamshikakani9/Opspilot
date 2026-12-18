"""Handling of untrusted and sensitive text: untrusted.py marks other people's text as data for Claude,
redaction.py removes card numbers and secrets before text leaves the app or reaches the audit log.
No imports from app/, so lower layers (db, usage_tracking) can use it."""
