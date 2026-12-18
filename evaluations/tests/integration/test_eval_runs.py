"""Eval results in the database and run_evals.py (BR-16). No Claude calls: the live runner is replaced by a stub."""
import pytest
import run_evals

from app import agent, db
from usage_tracking import eval_results


@pytest.fixture
def eval_rows():
    """Removes every eval_results row a test adds, whatever it adds."""
    before = db.query("SELECT ISNULL(MAX(id),0) AS m FROM eval_results")[0]["m"]
    yield
    db.execute("DELETE FROM eval_results WHERE id>?", (before,))


# ------------------------------------------------------------------ eval results
def test_a_recorded_eval_comes_back_as_accuracy_with_the_prompt_and_model(eval_rows):
    """Hits become fractions and the run is tied to the triage prompt version and model in use."""
    eval_results.record_triage(16, 15, 12)
    latest = eval_results.latest_triage()
    assert latest["cases"] == 16 and latest["category_accuracy"] == pytest.approx(15 / 16)
    assert latest["priority_accuracy"] == pytest.approx(0.75)
    assert latest["prompt_version"] == eval_results.active_version("triage") and latest["model"] == eval_results.MODEL


def test_the_newest_eval_wins(eval_rows):
    """Older runs stay stored but only the latest is shown."""
    eval_results.record_triage(10, 5, 5)
    eval_results.record_triage(10, 9, 8)
    assert eval_results.latest_triage()["category_accuracy"] == pytest.approx(0.9)


def test_recording_never_raises_if_the_database_fails(monkeypatch):
    """The eval already cost money, so a logging failure must not fail it."""
    monkeypatch.setattr(eval_results.db, "execute", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
    eval_results.record_triage(1, 1, 1)


def test_the_live_eval_test_records_its_score(make_ticket, monkeypatch, eval_rows):
    """Run with a stand-in for Claude that answers every case correctly: the score reaches the table."""
    from tests.evaluation import test_live_quality as live
    answers = {c["subject"]: {"category": c["category"] if isinstance(c["category"], str) else c["category"][0],
                              "priority": c["priority"][0], "sentiment": c.get("sentiment", "neutral")} for c in live.DATA["triage"]}
    monkeypatch.setattr(agent, "triage", lambda tid: answers[db.query("SELECT subject FROM tickets WHERE id=?", (tid,))[0]["subject"]])
    live.test_triage_accuracy(make_ticket)
    latest = eval_results.latest_triage()
    assert latest["cases"] == len(live.DATA["triage"]) and latest["category_accuracy"] == 1 and latest["priority_accuracy"] == 1


# ------------------------------------------------------------------ run_evals.py
@pytest.fixture
def runner(monkeypatch):
    """Replaces the eval status and the live run so run_evals can be driven without a database state or Claude."""
    calls = []
    state = {"due": True, "code": 0}
    base = {"current": {"model": "m", "prompt_version": "v4"}, "latest": None, "reason": "The triage eval has never been run."}
    monkeypatch.setattr(run_evals.eval_results, "eval_status", lambda: {**base, "due": state["due"]})
    monkeypatch.setattr(run_evals, "run_live", lambda: calls.append("live") or state["code"])
    return calls, state


def test_check_is_free_and_exits_1_when_an_eval_is_due(runner, capsys):
    """--check never runs Claude and its exit code says whether an eval is due."""
    calls, state = runner
    assert run_evals.main(["--check"]) == run_evals.DUE_EXIT and calls == []
    state["due"] = False
    assert run_evals.main(["--check"]) == 0 and calls == []
    assert "Up to date" in capsys.readouterr().out


def test_without_yes_it_shows_the_cost_and_spends_nothing(runner, capsys):
    """The paid call needs explicit confirmation."""
    calls, _ = runner
    assert run_evals.main([]) == run_evals.NOT_CONFIRMED_EXIT and calls == []
    out = capsys.readouterr().out
    assert "Estimated cost: $" in out and "Add --yes" in out


def test_with_yes_the_eval_runs_when_it_is_due(runner):
    """Confirmed and due means the live run happens."""
    calls, _ = runner
    assert run_evals.main(["--yes"]) == 0 and calls == ["live"]


def test_nothing_runs_when_nothing_changed_unless_forced(runner):
    """An up-to-date eval is not repeated, because every run costs money."""
    calls, state = runner
    state["due"] = False
    assert run_evals.main(["--yes"]) == 0 and calls == []
    assert run_evals.main(["--yes", "--force"]) == 0 and calls == ["live"]


def test_a_failed_or_below_floor_run_gives_a_failing_exit_code(runner, capsys):
    """CI or a person sees the failure."""
    _, state = runner
    state["code"] = 1
    assert run_evals.main(["--yes"]) == run_evals.FAILED_EXIT
    assert "under the floor" in capsys.readouterr().out


def test_the_runner_only_runs_the_triage_accuracy_test_with_live_evals_on(monkeypatch):
    """The command is narrow (one test) and sets RUN_LIVE_EVALS for it."""
    seen = {}

    def fake_run(cmd, cwd, env):
        seen.update(cmd=cmd, env=env)
        return type("P", (), {"returncode": 0})()

    monkeypatch.setattr(run_evals.subprocess, "run", fake_run)
    assert run_evals.run_live() == 0
    assert "test_triage_accuracy" in seen["cmd"] and "live" in seen["cmd"] and seen["env"]["RUN_LIVE_EVALS"] == "1"


def test_the_report_has_a_line_saying_whether_the_eval_is_due(monkeypatch):
    """run_report adds the eval status to every report without affecting PASS or FAIL."""
    import run_report
    assert run_report.eval_note().startswith(("DUE: ", "up to date: "))
    monkeypatch.setattr(run_evals.eval_results, "eval_status", lambda: (_ for _ in ()).throw(RuntimeError("x")))
    assert run_report.eval_note() == "status unavailable (RuntimeError)"
