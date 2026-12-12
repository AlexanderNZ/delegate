"""The feed of `delegate watch` has a line of its own for `fixup-no-commit` (#380).

A fix-up round that red gates started can end with no commit (#377). The journal then records `fixup-no-commit`, and the
gates run again on the same commit. The feed shows the copy-deck text `W1.feed.fixupNoCommit`, "fix-up round {round}
made no commit", and not the name of the event. In the verification of an `economy` chain, the line names the stack, as
the line of `fixup-start` does.

A case writes the journal of a run in the state directory of a real temporary git repository and calls
`delegate.main(["watch", ...])`. The terminal, the clock and the time zone are faked, as in `test_watch_live`.
"""

from __future__ import annotations

import pytest

from .support import bare_repo, frames
from .support_watch_live import PYTEST, Run, watch

# The commands of each case use the fake clock of the case (#297): its helpers set it.
pytestmark = pytest.mark.usefixtures("clock")

RED_TIP = "2" * 40


def fixup_round(run: Run, start: float, end: float, ticket: str, round_number: int, trigger: str, **chain: object) -> None:
    """A fix-up round of `ticket` from `start` to `end`: its start, its agent, its result and a valid report."""
    stream = run.stream(f"{ticket}.fixup-{round_number}.stream.jsonl")
    run.add(start, "fixup-start", ticket=ticket, round=round_number, rejected_commit=RED_TIP,
            findings_file=str(run.dir / "findings" / f"{ticket}.fixup-{round_number}.md"), agent="python-specialist",
            tier="strong", model="m", trigger=trigger, **chain)
    run.add(start, "agent-start", ticket=ticket, role="fix-up", round=round_number, event_stream=stream)
    run.add(end, "fixup-result", ticket=ticket, round=round_number, exit_status=0, end_state="finished", session_id="s",
            event_stream=stream)
    run.add(end, "fixup-report", ticket=ticket, round=round_number, valid=True,
            path=str(run.dir / "reports" / f"{ticket}.fixup-{round_number}.json"), reason=None, status="committed",
            blocked_reason=None)


def chain_gate(run: Run, start: float, end: float, ticket: str, round_number: int, green: bool) -> None:
    log = run.dir / "gates" / ticket / f"chain-{round_number}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text("")
    run.add(start, "gate-start", ticket=ticket, round=round_number, phase="chain", command=PYTEST, gate_log=str(log))
    run.add(end, "gate-result", ticket=ticket, round=round_number, phase="chain", command=PYTEST, commit=RED_TIP,
            exit_status=0 if green else 1, green=green, output_tail="ok")


def test_a_chain_fixup_round_with_no_commit_has_the_feed_text_and_names_the_stack_not_the_kind_of_the_event(
    tmp_path, monkeypatch, local_zone
):
    local_zone("NZT-13")
    repo = bare_repo(tmp_path)
    run = Run(repo, "a", "b", mode="economy")
    for ticket, start in (("a", 0), ("b", 600)):
        run.step_start(start, ticket)
        run.agent(start, start + 300, ticket, "specialist", run.stream(f"{ticket}.specialist.stream.jsonl"))
        run.report(start + 300, ticket)
        run.add(start + 300, "step-end", ticket=ticket, state="built", reason=None)
    chain = {"stack": "python", "tickets": ["a", "b"]}
    # The verifier of the chain rejects, the fix-up of the REJECT commits, and the gates of the chain are red on its commit.
    run.verify(1000, 1200, "b", "REJECT", chain=["a", "b"])
    fixup_round(run, 1200, 1500, "b", 1, "reject", **chain)
    chain_gate(run, 1500, 1560, "b", 1, green=False)
    # The fix-up of the red gates removes a cause outside the code and makes no commit. The gates run again, green.
    fixup_round(run, 1560, 1800, "b", 2, "gates-red", **chain)
    run.add(1800, "fixup-no-commit", ticket="b", round=2, commit=RED_TIP, **chain)
    chain_gate(run, 1800, 1860, "b", 2, green=True)
    run.add(1860, "run-end", result="failed", built=["a"], failed=["b"], skipped=[])

    code, out = watch(repo, monkeypatch)

    assert code == 1
    (last,) = frames(out)
    feed = last[last.index("─" * 200) + 1:]
    assert "fixup-no-commit" not in out
    assert [line for line in feed if "fix-up round" in line] == [
        "16:20  stack python  fix-up round 1 started",
        "16:26  stack python  fix-up round 2 started",
        "16:30  stack python  fix-up round 2 made no commit",
    ]


def test_an_assure_fixup_round_with_no_commit_has_the_feed_text_with_the_ticket_as_its_subject(tmp_path, monkeypatch, local_zone):
    local_zone("NZT-13")
    repo = bare_repo(tmp_path)
    run = Run(repo, "a")
    run.step_start(0, "a")
    run.agent(0, 300, "a", "specialist", run.stream("a.specialist.stream.jsonl"))
    run.report(300, "a")
    run.gate(300, 360, "a", PYTEST, green=False)
    fixup_round(run, 360, 600, "a", 1, "gates-red")
    run.add(600, "fixup-no-commit", ticket="a", round=1, commit=RED_TIP)
    run.add(660, "run-end", result="failed", built=[], failed=["a"], skipped=[])

    code, out = watch(repo, monkeypatch)

    assert code == 1
    (last,) = frames(out)
    assert "16:10  #a   fix-up round 1 made no commit" in last
    assert "fixup-no-commit" not in out
