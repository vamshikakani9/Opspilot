"""Stores and reads the result of the live triage eval, for the Usage dashboard's accuracy figure."""
import logging

from app import db
from app.config import MODEL
from app.prompts import active_version

log = logging.getLogger(__name__)


def record_triage(cases: int, category_hits: int, priority_hits: int) -> None:
    """Saves one triage eval run with the model and prompt version in use. Never raises, like usage logging,
    so a database problem cannot fail an eval that already cost money."""
    try:
        db.execute("INSERT eval_results (suite, model, prompt_version, cases, category_hits, priority_hits) VALUES ('triage',?,?,?,?,?)",
                   (MODEL, active_version("triage"), cases, category_hits, priority_hits))
    except Exception:
        log.exception("could not record the triage eval result")


def status_from(latest: dict | None, model: str, prompt_version: str) -> dict:
    """Decides whether the triage eval is due: never run, or the triage prompt version or the model differs from the
    run that produced the latest result. Pure, so the rule can be tested without a database."""
    base = {"current": {"model": model, "prompt_version": prompt_version}, "latest": latest}
    if latest is None:
        return {**base, "due": True, "reason": "The triage eval has never been run."}
    if latest["prompt_version"] != prompt_version:
        return {**base, "due": True, "reason": f"The triage prompt changed ({latest['prompt_version']} to {prompt_version}) since the last eval."}
    if latest["model"] != model:
        return {**base, "due": True, "reason": f"The model changed ({latest['model']} to {model}) since the last eval."}
    return {**base, "due": False, "reason": "The latest eval matches the current triage prompt and model."}


def eval_status() -> dict:
    """The eval-due decision for the prompt version and model in use right now."""
    return status_from(latest_triage(), MODEL, active_version("triage"))


def latest_triage() -> dict | None:
    """Returns the newest triage eval as accuracy fractions with when it ran, or None if it has never been run."""
    rows = db.query("SELECT TOP 1 created_at, model, prompt_version, cases, category_hits, priority_hits "
                    "FROM eval_results WHERE suite='triage' AND cases>0 ORDER BY id DESC")
    if not rows:
        return None
    r = rows[0]
    return {"ran_at": str(r["created_at"]), "model": r["model"], "prompt_version": r["prompt_version"], "cases": r["cases"],
            "category_accuracy": r["category_hits"] / r["cases"], "priority_accuracy": r["priority_hits"] / r["cases"]}
