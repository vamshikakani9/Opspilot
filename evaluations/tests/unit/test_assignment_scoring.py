"""Offline checks of the assignment rules and scoring (no database, no Claude). Source of truth: docs/assignment-scoring.md."""
import json
import re
from pathlib import Path

import pytest
import seed_demo_team

from app import assignment as a
from app import prompts

ROOT = Path(__file__).resolve().parents[3]
CASES = json.loads((ROOT / "evaluations/tests/evaluation/assignment_cases.json").read_text(encoding="utf-8"))
EXAMPLES = (ROOT / "backend/prompts/assign_examples" / f"{prompts.active_version('assign_examples')}.md").read_text(encoding="utf-8")


def P(username, role="ops_specialist", main=(), also=(), max_open=8, open_count=0, active=True, pid=None):
    """Builds a person for a test; the id defaults to a number derived from the name."""
    return a.Person(pid or abs(hash(username)) % 100000, username, role, frozenset(main), frozenset(also), max_open, open_count, active)


def team(loads: dict) -> list:
    """Builds the demo team from the seed definition with the given {username: [open, max]} loads."""
    people = []
    for i, (name, (max_open, main, also)) in enumerate(seed_demo_team.TEAM.items(), start=1):
        opened, cap = loads.get(name, [0, max_open])
        people.append(a.Person(i, name, "ops_lead" if name.startswith("sara") else "ops_specialist",
                               frozenset(main), frozenset(also), cap, opened))
    return people


def points(person, category="billing", priority="medium", resolver_id=None, people=None):
    """Scores one person and returns just the number."""
    return a.score(person, a.TicketFacts(category, priority, resolver_id), people or [person]).points


# ------------------------------------------------------------------ each factor on its own (a full person has no slot points)

def test_main_expertise_is_three_points():
    """Main expertise alone is worth +3."""
    assert points(P("x", main=["billing"], max_open=2, open_count=2)) == 3


def test_also_handles_is_one_point():
    """Being in the also-handles list alone is worth +1."""
    assert points(P("x", also=["billing"], max_open=2, open_count=2)) == 1


def test_a_category_that_is_not_covered_scores_nothing_from_expertise():
    """No expertise points when the category is not covered."""
    assert points(P("x", main=["shipping"], max_open=2, open_count=2)) == 0


def test_continuity_is_two_points_only_for_who_resolved_the_earlier_ticket():
    """Resolving the similar earlier ticket adds +2 for that person only."""
    me, other = P("me", also=["billing"], pid=1, max_open=2, open_count=2), P("other", also=["billing"], pid=2, max_open=2, open_count=2)
    assert points(me, resolver_id=1, people=[me, other]) == 3 and points(other, resolver_id=1, people=[me, other]) == 1


def test_each_free_slot_is_a_quarter_point():
    """Five free slots give 1.25 points on top of expertise."""
    assert points(P("x", main=["billing"], max_open=8, open_count=3)) == 3 + 1.25


def test_no_free_slots_gives_no_slot_points():
    """A full person gets nothing for capacity."""
    assert points(P("x", main=["billing"], max_open=8, open_count=8)) == 3


def test_over_capacity_never_gives_negative_slot_points():
    """A person above their maximum (a lead override) still gets zero, not a negative, for slots."""
    assert P("x", max_open=2, open_count=5).free == 0


@pytest.mark.parametrize("opened,expected", [(5, 0), (6, -1), (7, -1), (8, -1)])
def test_low_priority_penalty_starts_at_75_percent_of_capacity(opened, expected):
    """A low ticket costs a person at 6 of 8 or more one point; 5 of 8 is not busy."""
    p = P("x", max_open=8, open_count=opened)
    assert points(p, category="none", priority="low") == expected + (8 - opened) * 0.25


def test_the_penalty_is_only_for_low_priority():
    """Medium priority never gets the busy penalty."""
    assert points(P("x", max_open=8, open_count=7), category="none", priority="medium") == 0.25


# ------------------------------------------------------------------ the lead's urgent bonus (decision 21)

def lead_scenario(expert_open, **kw):
    """Returns (specialist expert, lead, people) for a technical ticket with the expert at the given load."""
    expert = P("expert", main=["technical"], max_open=8, open_count=expert_open, pid=1, **kw)
    lead = P("lead", role="ops_lead", main=["other"], also=["technical"], max_open=5, open_count=1, pid=2)
    return expert, lead, [expert, lead]


def test_the_lead_gets_the_urgent_bonus_when_the_main_expert_is_full():
    """Expert full: the lead gets +2 on an urgent ticket."""
    _, lead, people = lead_scenario(8)
    assert points(lead, "technical", "urgent", people=people) == 1 + 2 + 1.0


def test_the_lead_gets_no_urgent_bonus_when_a_main_expert_has_capacity():
    """Expert has a slot: no bonus, so an available expert is not outscored."""
    _, lead, people = lead_scenario(6)
    assert points(lead, "technical", "urgent", people=people) == 1 + 1.0


def test_an_inactive_expert_does_not_block_the_bonus():
    """An expert who is on leave is not available, so the bonus applies."""
    _, lead, people = lead_scenario(0, active=False)
    assert points(lead, "technical", "urgent", people=people) == 1 + 2 + 1.0


def test_the_bonus_applies_to_a_category_nobody_mains():
    """For other, no specialist is a main expert, so an urgent ticket gets the bonus (the lead is main anyway)."""
    lead = P("lead", role="ops_lead", main=["other"], max_open=5, open_count=1)
    assert points(lead, "other", "urgent", people=[lead]) == 3 + 2 + 1.0


def test_the_bonus_needs_an_urgent_ticket_and_the_lead_role():
    """High priority gets no bonus, and a specialist never gets it."""
    expert, lead, people = lead_scenario(8)
    assert points(lead, "technical", "high", people=people) == 1 + 1.0
    spec = P("spec", also=["technical"], max_open=8, open_count=8, pid=3)
    assert points(spec, "technical", "urgent", people=[*people, spec]) == 1


def test_h3_the_old_rule_gave_the_lead_a_ticket_an_available_expert_should_get():
    """H3 before and after: the rule now gives Rahul 3.5 over Sara 2.0; the old rule would have made Sara 4.0."""
    people = team({**CASES["loads"]["held-out"], "rahul.ops": [6, 8], "sara.lead": [1, 5]})  # Meera is full, as in the brief
    ranked = a.rank(people, a.TicketFacts("technical", "urgent"))
    assert [(c.person.username, c.points) for c in ranked[:2]] == [("rahul.ops", 3.5), ("sara.lead", 2.0)]
    assert ranked[1].points + a.POINTS_URGENT_LEAD > ranked[0].points


# ------------------------------------------------------------------ hard rules, ties, nobody available

def test_eligible_applies_every_hard_rule():
    """Active, an ops role, covers the category and has a free slot."""
    ok = P("ok", main=["billing"])
    people = [ok, P("full", main=["billing"], open_count=8), P("off", main=["billing"], active=False),
              P("other", main=["shipping"]), P("cust", role="customer", main=["billing"])]
    assert [p.username for p in a.eligible(people, "billing")] == ["ok"]


def test_a_tie_goes_to_the_person_with_fewer_open_tickets():
    """Equal points: the person with fewer open tickets wins."""
    busy = P("busy", main=["billing"], max_open=8, open_count=4)
    calm = P("calm", main=["billing"], max_open=6, open_count=2)
    assert points(busy) == points(calm)
    assert a.rank([busy, calm], a.TicketFacts("billing", "medium"))[0].person.username == "calm"


def test_a_full_tie_is_decided_by_username_so_it_is_repeatable():
    """Same points and same load: alphabetical order decides."""
    x, y = P("bob", main=["billing"]), P("amy", main=["billing"])
    assert [c.person.username for c in a.rank([x, y], a.TicketFacts("billing"))] == ["amy", "bob"]


def test_nobody_with_capacity_means_needs_a_lead_with_a_reason():
    """H4: everyone who covers the category is full."""
    d = a.decide(team({"vikram.ops": [8, 8], "sara.lead": [5, 5]}), a.TicketFacts("shipping", "medium"))
    assert d.assignee is None and d.ranked == [] and d.reason == "no specialist for shipping has free capacity"


def test_a_category_nobody_active_covers_has_its_own_reason():
    """With no active person covering the category the reason says so."""
    d = a.decide([P("x", main=["billing"], active=False)], a.TicketFacts("billing"))
    assert d.assignee is None and "covers billing" in d.reason


def test_the_decision_explains_the_winning_score():
    """The reason shows each factor and the total."""
    d = a.decide(team(dict(CASES["loads"]["few-shot"])), a.TicketFacts("billing", "high"))
    assert d.assignee.username == "anita.ops" and "+3 main expertise" in d.reason and "= 4.25" in d.reason


# ------------------------------------------------------------------ the validator

@pytest.mark.parametrize("username,category,message", [
    ("nobody", "billing", "is not an ops user"),
    ("cust", "billing", "is not an ops user"),
    ("off", "billing", "is not active"),
    ("ok", "shipping", "does not cover shipping"),
    ("full", "billing", "is at capacity (8/8)"),
])
def test_the_validator_rejects_each_invalid_pick_with_a_reason(username, category, message):
    """Unknown, customer, inactive, uncovered and full assignees are all refused."""
    people = [P("ok", main=["billing"]), P("full", main=["billing"], open_count=8), P("off", main=["billing"], active=False),
              P("cust", role="customer", main=["billing"])]
    r = a.validate(people, username, category)
    assert not r.ok and message in r.reason


def test_the_validator_accepts_a_valid_pick():
    """A covered category with a free slot passes."""
    assert a.validate([P("ok", main=["billing"])], "ok", "billing").ok


# ------------------------------------------------------------------ the few-shot scenarios and H1-H5

@pytest.mark.parametrize("case", CASES["cases"], ids=[c["id"] for c in CASES["cases"]])
def test_every_scenario_gives_the_expected_scores_and_assignee(case):
    """Few-shot scenarios and held-out cases H1-H5 pass with the rule-based scorer, with the exact scores in the brief."""
    loads = {**CASES["loads"][case["set"]], **case.get("loads", {})}
    people = team(loads)
    resolver = next((p.id for p in people if p.username == case["resolver"]), None)
    d = a.decide(people, a.TicketFacts(case["category"], case["priority"], resolver))
    assert {c.person.username: c.points for c in d.ranked} == case["scores"]
    assert (d.assignee.username if d.assignee else None) == case["expected"]


def _examples():
    """Splits the few-shot file into its numbered examples."""
    return re.split(r"\nExample \d+\n", EXAMPLES)[1:]


def test_the_few_shot_file_has_the_five_examples():
    """Five examples, as the brief says."""
    assert len(_examples()) == 5


@pytest.mark.parametrize("block", _examples(), ids=[f"example {i}" for i in range(1, 6)])
def test_the_prompt_examples_agree_with_the_code(block):
    """Each example's roster matches the seed team and its answer is what the scorer picks (the file and code cannot drift)."""
    line = re.search(r"Available now: (.*)", block).group(1)
    full = re.search(r"At capacity, not selectable: (.*)", block).group(1)
    entries = re.findall(r"(\w+\.\w+) \(main: ([^;)]*)(?:; also: ([^)]*))?\) (\d+)/(\d+)", line + "; " + full)
    people, resolver_name = [], re.search(r"resolved [\w ]+ by (\w+\.\w+)", block)
    for i, (name, main, also, opened, cap) in enumerate(entries, start=1):
        max_open, t_main, t_also = seed_demo_team.TEAM[name]
        assert main.split(", ") == list(t_main) and int(cap) == max_open
        if also and also != "every category":  # the full-capacity line leaves "also" out
            assert also.split(", ") == list(t_also)
        people.append(a.Person(i, name, "ops_lead" if name.startswith("sara") else "ops_specialist", frozenset(t_main), frozenset(t_also),
                               max_open, int(opened)))
    answer = json.loads(re.search(r"Answer: (\{.*\})", block).group(1))
    resolver = next((p.id for p in people if resolver_name and p.username == resolver_name.group(1)), None)
    d = a.decide(people, a.TicketFacts(answer["category"], answer["priority"], resolver))
    if answer["category"] == "other":   # this example predates "Other goes to a specialist": the code overrules the lead's pick (see decisions.md)
        assert d.assignee.role == "ops_specialist" and not a.validate(people, answer["assignee"], "other").ok
        return
    assert d.assignee.username == answer["assignee"]
