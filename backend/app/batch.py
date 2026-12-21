"""Triages every ticket still 'new' with one Message Batches job: half price, results usually within an hour.
The job lives in the triage_batches table, so a restart does not lose it; resume() picks unfinished jobs back up."""
import json
import threading
import time

from llm import client as claude
from llm.errors import translate

from . import agent, config, cost_cap, db

MAX_PER_RUN = 200  # caps the spend of a single click; run it again for the rest
POLL_SECONDS = 30
MAX_POLL_FAILURES = 5  # consecutive failed status checks before giving up on collecting results
MAX_ERRORS_KEPT = 20
ID_PREFIX = "ticket-"

_lock = threading.Lock()


class Busy(RuntimeError):
    """Raised when a batch is already in progress."""


class CostCapReached(Busy):
    """Raised when the daily automatic analysis cost cap leaves no room for the batch (shown as a 409)."""


def _idle() -> dict:
    """Returns the state shown when no job has ever run."""
    return {"running": False, "total": 0, "processed": 0, "done": 0, "failed": 0, "skipped": 0,
            "stopped_reason": None, "errors": [], "started_at": None, "finished_at": None}


def _shape(row: dict) -> dict:
    """Converts a triage_batches row to the API shape."""
    return {"running": row["status"] == "processing", "total": row["total"], "processed": row["processed"],
            "done": row["done"], "failed": row["failed"], "skipped": row["skipped"],
            "stopped_reason": row["stopped_reason"], "errors": json.loads(row["errors"] or "[]"),
            "started_at": row["started_at"], "finished_at": row["finished_at"]}


def _latest() -> dict | None:
    """Returns the newest job row, or None."""
    rows = db.query("SELECT TOP 1 * FROM triage_batches ORDER BY id DESC")
    return rows[0] if rows else None


def status() -> dict:
    """Returns the state of the current or last job."""
    row = _latest()
    return _shape(row) if row else _idle()


def pending_ids() -> list[int]:
    """Lists the oldest tickets still waiting for triage, up to the per-run cap."""
    rows = db.query(f"SELECT TOP ({MAX_PER_RUN}) id FROM tickets WHERE status='new' ORDER BY id")
    return [r["id"] for r in rows]


def _audit(action: str, detail: str) -> None:
    """Records a job event in the audit log; a logging failure must never stop the job."""
    try:
        db.audit("api", action, detail)
    except Exception:  # noqa: BLE001
        pass


def start(ids: list[int] | None = None) -> tuple[dict, int | None]:
    """Submits the tickets as one batch and returns the job state and its row id (None if there was nothing to send).
    Raises Busy if a job is in progress; a Claude error while submitting propagates and creates no job."""
    with _lock:
        latest = _latest()
        if latest and latest["status"] == "processing":
            raise Busy("A batch analysis is already running.")
        ids = pending_ids() if ids is None else list(ids)
        if ids and cost_cap.reached():
            raise CostCapReached("The daily automatic analysis cost cap is reached. Nothing was submitted; try again tomorrow (UTC) or raise DAILY_AUTO_COST_CAP_USD.")
        left = config.DAILY_AUTO_COST_CAP_USD - cost_cap.spent_today()
        if ids and cost_cap.projected_batch(len(ids)) > left:
            raise CostCapReached(f"This batch of {len(ids)} tickets is projected to cost more than the ${max(left, 0):.2f} left of today's "
                                 "automatic analysis cap. Nothing was submitted.")
        requests, versions, skipped = {}, set(), 0
        for tid in ids:
            try:
                request, pv = agent.triage_request(tid)
            except Exception:  # noqa: BLE001  (the ticket was deleted since it was listed)
                skipped += 1
                continue
            requests[f"{ID_PREFIX}{tid}"] = request
            versions.add(pv)
        if not requests:
            return {**_idle(), "total": len(ids), "skipped": skipped}, None
        submitted = claude.submit_batch("auto_triage", requests)
        job = db.execute("INSERT triage_batches (anthropic_batch_id, prompt_version, total, skipped) VALUES (?,?,?,?)",
                         (submitted.id, ",".join(sorted(versions)), len(ids), skipped))
    _audit("batch_triage_started", f"tickets={len(requests)} batch={submitted.id}")
    return status(), job


def _collect(job: dict) -> None:
    """Applies every result of an ended batch to its ticket and closes the job.
    A ticket triaged by hand in the meantime is skipped; a bad or failed result is recorded and the rest carry on."""
    done, failed, skipped, errors = 0, 0, job["skipped"], []
    for custom_id, message, error in claude.batch_results(job["anthropic_batch_id"], "auto_triage"):
        tid = int(custom_id.removeprefix(ID_PREFIX))
        rows = db.query("SELECT status FROM tickets WHERE id=?", (tid,))
        if not rows or rows[0]["status"] != "new":
            skipped += 1
            continue
        try:
            if error:
                raise ValueError(error)
            agent.apply_triage(tid, message.content, job["prompt_version"] or "")
            done += 1
        except Exception as e:  # noqa: BLE001
            failed += 1
            if len(errors) < MAX_ERRORS_KEPT:
                errors.append({"ticket_id": tid, "reason": error or translate(e).detail})
    db.execute("UPDATE triage_batches SET status='ended', processed=total, done=?, failed=?, skipped=?, errors=?, "
               "finished_at=SYSUTCDATETIME() WHERE id=?", (done, failed, skipped, json.dumps(errors), job["id"]))
    _audit("batch_triage_finished", f"done={done} failed={failed} skipped={skipped} total={job['total']}")


def _give_up(job: dict, reason: str) -> None:
    """Closes a job whose results could not be collected; the batch itself stays available at Anthropic."""
    db.execute("UPDATE triage_batches SET status='ended', stopped_reason=?, finished_at=SYSUTCDATETIME() WHERE id=?",
               (reason[:400], job["id"]))
    _audit("batch_triage_finished", f"stopped batch={job['anthropic_batch_id']} reason={reason[:200]}")


def run(job_id: int | None) -> None:
    """Waits for the batch to end, then collects its results; never raises.
    Tolerates a few failed status checks in a row (network blips) before giving up."""
    if job_id is None:
        return
    failures, job = 0, None
    while True:
        try:
            rows = db.query("SELECT * FROM triage_batches WHERE id=?", (job_id,))
            if not rows or rows[0]["status"] != "processing":
                return
            job = rows[0]
            batch = claude.batch_status(job["anthropic_batch_id"])
            if batch.processing_status == "ended":
                _collect(job)
                return
            c = batch.request_counts
            ready = sum(getattr(c, k, 0) or 0 for k in ("succeeded", "errored", "canceled", "expired"))
            db.execute("UPDATE triage_batches SET processed=? WHERE id=?", (ready, job_id))
            failures = 0
        except Exception as e:  # noqa: BLE001
            failures += 1
            if failures >= MAX_POLL_FAILURES and job:
                try:
                    _give_up(job, f"Could not collect the results: {translate(e).detail} "
                                  f"(batch {job['anthropic_batch_id']} is still held by Anthropic).")
                except Exception:  # noqa: BLE001
                    pass
                return
        time.sleep(POLL_SECONDS)


def resume() -> None:
    """Restarts the wait for any job left unfinished by a restart, in a background thread."""
    try:
        rows = db.query("SELECT id FROM triage_batches WHERE status='processing'")
    except Exception:  # noqa: BLE001
        return
    for r in rows:
        threading.Thread(target=run, args=(r["id"],), daemon=True).start()
