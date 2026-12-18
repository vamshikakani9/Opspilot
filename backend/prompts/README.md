# Prompts

Every prompt sent to the Claude API lives here as `<name>/<version>.md`.

- Never edit a released version. Copy it to the next version (`v2.md`) and edit that.
- `manifest.json` sets the active version of each prompt.
- Override one at runtime with env var `PROMPT_VERSION_<NAME>` (e.g. `PROMPT_VERSION_TRIAGE=v2`) to A/B test without a code change.
- Templates use `{{variable}}` placeholders; a missing variable raises an error.
- The version used is recorded in `audit_log` for triage and drafting.
