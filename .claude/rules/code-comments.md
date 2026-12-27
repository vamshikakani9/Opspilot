---
paths:
  - "backend/**"
  - "mcp_server/**"
  - "db/**"
  - "evaluations/**"
  - "frontend/src/**"
---

# Code comments

This is mandatory for every piece of code written or changed from now on, with no exceptions. It repeats the "Code comments" section of `CLAUDE.md`; if one changes, change both.

- Every function, method and class gets a comment of **at most two lines** (five only in the case below), placed directly above it (or as the first line of the body for Python docstrings).
- Line 1: **what** it does, in plain words, starting with a verb ("Sends…", "Validates…").
- Line 2 (optional): **why** it exists, or one important detail (side effect, error behaviour, constraint). Don't repeat the function name or parameter types.
- Add a one-line comment above a code block inside a function **only** when the logic isn't obvious (a business rule, a workaround, a security check). Never comment on obvious lines like `i += 1`.
- If something genuinely can't be explained in two lines (a tricky invariant, a security reason, a non-obvious workaround), you may use up to **five lines**. Use this only when needed; keep it as short as the explanation allows.
- Python: use a docstring. React/JS/TS: use a `//` comment or a short `/** */` JSDoc above the function or component.
- When you change a function's behaviour, update its comment in the same edit.
- Never leave commented-out code, TODOs without an owner, or comments that describe what changed ("fixed bug", "new version").
- Before finishing a change, check every function, method and class you added or edited against this list, test functions included.
