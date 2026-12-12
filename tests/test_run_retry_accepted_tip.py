"""`--retry` of an `economy` chain whose tip ticket is in a stack that the chain verification accepted (#378).

The chain has the order a, b, c. The tickets a and c are in the stack `python`, and b is in the stack `docs`, so the tip
ticket c is in `python`. The verification accepts `python` and then fails `docs` at its chain gates. It fails only b, so
the tip ticket c stays built. The retry of b goes on with the verification of the chain: `python` keeps its ACCEPT,
`docs` runs its gates and a fresh verifier on the same tip, and the run branch moves to the tip. When the tip ticket is
in `docs` too, the verification fails it, and only the retry of the tip goes on, as before.

`delegate status` follows the same rule (#379): after the retry of b, the chain row of `python` shows the ACCEPT that
it keeps, and the verifier brief of `docs` names a commit of the coordinator on the branch of the tip.

Each case calls `delegate.main` against a real temporary git repository, with the scripted adapter in the place of the
harness.
"""

import json

from delegate.cli import delegate

from .support import (
    HEAD, commit_head, event_names, git, journal_path, make_repo, read_journal, read_journal_file, resume_main, run_main, state_dir,
    ticket, tree, valid_report,
)
from .support_run import healthy

# The chain gate of the stack `docs` is red while this file exists in the directory of the test.
RED = "docs-gate-red"


def stack_ticket(ticket_id: str, stack: str) -> str:
    return ticket(ticket_id).replace('stack = "python"', f'stack = "{stack}"')


def docs_chain(tmp_path, capsys, tip_stack: str = "python", docs_gate: str | None = None):
    """Run the chain a (python), b (docs), c (`tip_stack`) to its end. Return the repository, the run id and the stdout.

    The gate of `docs` is `docs_gate`, or by default a gate that is red while the file `RED` exists.
    """
    gate = docs_gate or f"test ! -f {tmp_path / RED}"
    docs = (
        '[stacks.docs]\nspecialist = "docs-specialist"\nverifier = "docs-verifier"\n'
        f'gates = ["{gate}"]\nhotspots = ["LICENSE"]\ngate-timeout = 600\nagent-timeout = 600\n'
    )
    economy = HEAD.replace('mode = "assure"', 'mode = "economy"')
    repo = make_repo(tmp_path, economy + docs + ticket("a") + stack_ticket("b", "docs") + stack_ticket("c", tip_stack))
    code, out, err = run_main(capsys, str(repo / "workflow.toml"), "--repo", str(repo))
    assert code == 1, err
    run_id = next(e for e in read_journal(out) if e["event"] == "run-start")["run_id"]
    return repo, run_id, out


def docs_red_once(tmp_path, capsys, scripted, tip_stack: str = "python"):
    """Run `docs_chain` with the `docs` gate red in the first run only. Return the repository, the run id and the stdout."""
    (tmp_path / RED).write_text("the docs gate is red while this file exists\n")
    repo, run_id, out = docs_chain(tmp_path, capsys, tip_stack)
    (tmp_path / RED).unlink()
    healthy(scripted, "ACCEPT")
    return repo, run_id, out


def after_retry(events):
    """The events from the newest `retry` event on."""
    names = event_names(events)
    return events[len(names) - 1 - names[::-1].index("retry") :]


def retry_lines(out: str) -> list[str]:
    return [line for line in out.splitlines() if line.startswith("retry with ")]


def refused(repo, capsys, run_id, scripted, ticket_id, *words, flags=()):
    """Retry `ticket_id` with `flags`, and check that the command exits 1, names the words, and changes nothing. Return stderr."""
    before = journal_path(repo, run_id).read_bytes()
    tips = git(repo, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads")

    code, out, err = resume_main(repo, capsys, run_id, "--retry", ticket_id, *flags)

    assert code == 1 and "Traceback" not in err
    assert all(word in err for word in words), err
    assert journal_path(repo, run_id).read_bytes() == before
    assert git(repo, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads") == tips
    assert scripted.calls == [] and scripted.fixup_calls == [] and scripted.verifier_calls == []
    return err


def test_a_retry_of_the_failed_docs_ticket_runs_the_docs_gates_again_on_the_same_tip_and_moves_the_run_branch(
    tmp_path, capsys, scripted
):
    repo, run_id, _ = docs_red_once(tmp_path, capsys, scripted)
    first = read_journal_file(repo, run_id)
    assert [(e["stack"], e["verdict"]) for e in first if e["event"] == "verdict"] == [("python", "ACCEPT")]
    assert (sorted(first[-1]["built"]), first[-1]["failed"]) == (["a", "c"], ["b"])
    tip = git(repo, "rev-parse", "run/demo-c").strip()
    assert git(repo, "rev-parse", "run/demo").strip() != tip

    code, out, err = resume_main(repo, capsys, run_id, "--retry", "b")

    assert (code, err) == (0, ""), err
    events = read_journal_file(repo, run_id)
    retried = after_retry(events)
    assert {k: retried[0][k] for k in ("ticket", "phase", "revived")} == {"ticket": "b", "phase": "chain", "revived": []}
    # Only the docs gate runs, on the tip of the first run, and only the docs verifier starts: python keeps its ACCEPT.
    assert [(e["phase"], e["commit"], e["green"]) for e in retried if e["event"] == "gate-result"] == [("chain", tip, True)]
    assert [call.agent for call in scripted.verifier_calls] == ["docs-verifier"]
    assert scripted.calls == [] and scripted.continuation_calls == [] and scripted.fixup_calls == []
    assert git(repo, "rev-parse", "run/demo").strip() == tip
    end = events[-1]
    assert (end["event"], end["result"], sorted(end["built"]), end["failed"]) == ("run-end", "built", ["a", "b", "c"], [])


def test_the_end_of_the_run_names_the_retry_of_the_failed_docs_ticket_and_its_dry_run_gives_the_phase_chain(tmp_path, capsys, scripted):
    repo, run_id, out = docs_red_once(tmp_path, capsys, scripted)

    short = run_id.rsplit("-", 1)[-1]
    assert retry_lines(out) == [f"retry with delegate run --resume {short} --retry b"]
    code, out, err = run_main(capsys, "--resume", short, "--retry", "b", "--repo", str(repo), "--dry-run")
    assert (code, err) == (0, ""), err
    assert "retry b: phase chain" in out.splitlines()


def test_a_retry_of_the_built_tip_ticket_is_refused_and_names_the_retry_of_the_failed_docs_ticket(tmp_path, capsys, scripted):
    repo, run_id, _ = docs_red_once(tmp_path, capsys, scripted)

    refused(repo, capsys, run_id, scripted, "c", "ticket 'c'", "it is built", "--retry b")


def test_a_second_retry_after_the_docs_gates_failed_again_still_keeps_the_accept_of_python(tmp_path, capsys, scripted):
    (tmp_path / RED).write_text("the docs gate is red while this file exists\n")
    repo, run_id, _ = docs_chain(tmp_path, capsys)
    scripted.verifier_calls.clear()  # the fix-up calls stay: each new fix-up then writes a new file
    code, out, err = resume_main(repo, capsys, run_id, "--retry", "b")
    assert code == 1 and scripted.verifier_calls == [], err
    assert read_journal_file(repo, run_id)[-1]["failed"] == ["b"]
    (tmp_path / RED).unlink()
    healthy(scripted, "ACCEPT")

    code, out, err = resume_main(repo, capsys, run_id, "--retry", "b")

    assert (code, err) == (0, ""), err
    assert [call.agent for call in scripted.verifier_calls] == ["docs-verifier"]
    assert git(repo, "rev-parse", "run/demo").strip() == git(repo, "rev-parse", "run/demo-c").strip()
    assert read_journal_file(repo, run_id)[-1]["result"] == "built"


def test_a_retry_of_the_failed_docs_ticket_is_refused_when_a_docs_fix_up_on_the_tip_changed_a_hotspot(tmp_path, capsys, scripted):
    # The docs gate stays red, and the fix-up specialist changes the hotspot LICENSE on the tip: a hotspot finding fails b.
    scripted.fixup_files = {"LICENSE": "changed by the fix-up\n"}
    repo, run_id, _ = docs_chain(tmp_path, capsys, docs_gate="test -f no-such-file")
    first = read_journal_file(repo, run_id)
    assert "hotspot-finding" in event_names(first) and first[-1]["failed"] == ["b"]
    healthy(scripted, "ACCEPT")

    refused(repo, capsys, run_id, scripted, "b", "ticket 'b'", "hotspot finding: LICENSE")


def test_a_retry_of_the_failed_docs_ticket_with_a_coordinator_commit_on_the_tip_branch_moves_the_run_branch_to_it(
    tmp_path, capsys, scripted
):  # and the brief of the docs verifier names the commit (#379)
    # The docs gate is red until LICENSE holds the render. The fix-up specialist reports partial: only the coordinator renders.
    scripted.fixup_files = {}
    scripted.fixup_report_text = lambda request, head: json.dumps(
        valid_report("b", "run/demo-c", head, status="partial", blocked_reason="LICENSE is a hotspot; the coordinator renders it")
    )
    repo, run_id, out = docs_chain(tmp_path, capsys, docs_gate="grep -qx rendered LICENSE")
    short = run_id.rsplit("-", 1)[-1]
    assert retry_lines(out) == [f"retry with delegate run --resume {short} --retry b --coordinator-commit <sha>"]
    worktree = state_dir(repo) / "worktrees" / run_id / "c"
    (worktree / "LICENSE").write_text("rendered\n")
    git(worktree, "add", "-A")
    render = commit_head(worktree, "-m", "chore: render LICENSE")[0]
    healthy(scripted, "ACCEPT")
    scripted.fixup_report_text = None

    code, out, err = resume_main(repo, capsys, run_id, "--retry", "b", "--coordinator-commit", render)

    assert (code, err) == (0, ""), err
    events = read_journal_file(repo, run_id)
    retried = after_retry(events)
    assert {k: retried[0][k] for k in ("ticket", "phase", "coordinator_commit", "coordinator_paths")} == {
        "ticket": "b", "phase": "chain", "coordinator_commit": render, "coordinator_paths": ["LICENSE"],
    }
    assert [(e["phase"], e["commit"], e["green"]) for e in retried if e["event"] == "gate-result"] == [("chain", render, True)]
    (verifier,) = scripted.verifier_calls
    assert verifier.agent == "docs-verifier"
    named = section(verifier.prompt, COORDINATOR_SECTION)
    assert f"`{render}`" in named and "`LICENSE`" in named
    assert git(repo, "rev-parse", "run/demo").strip() == render
    assert {"a.txt", "b.txt", "c.txt", "LICENSE"} <= set(tree(repo, "run/demo"))
    assert (events[-1]["result"], sorted(events[-1]["built"])) == ("built", ["a", "b", "c"])


def test_when_the_tip_ticket_is_in_the_failed_stack_only_the_retry_of_the_tip_goes_on_and_the_end_of_the_run_names_it(
    tmp_path, capsys, scripted
):
    repo, run_id, out = docs_red_once(tmp_path, capsys, scripted, tip_stack="docs")
    first = read_journal_file(repo, run_id)
    assert (first[-1]["built"], sorted(first[-1]["failed"])) == (["a"], ["b", "c"])

    short = run_id.rsplit("-", 1)[-1]
    assert retry_lines(out) == [f"retry with delegate run --resume {short} --retry c"]
    refused(repo, capsys, run_id, scripted, "b", "ticket 'b'", "ticket 'c' is at the tip of the chain", "--retry c")


def docs_verifier_gives_no_report(tmp_path, capsys, scripted):
    """Run `docs_chain` with green gates, where the docs verifier writes no valid report: b fails with no chain fix-up.

    Then commit a change of the hotspot LICENSE on the branch of the tip ticket c, after the step of c. Return the
    repository, the run id and the worktree of c.
    """
    scripted.verifier_report_text = lambda request: "not a report" if request.agent == "docs-verifier" else None
    repo, run_id, _ = docs_chain(tmp_path, capsys, docs_gate="true")
    first = read_journal_file(repo, run_id)
    assert first[-1]["failed"] == ["b"] and "fixup-start" not in event_names(first)
    worktree = state_dir(repo) / "worktrees" / run_id / "c"
    (worktree / "LICENSE").write_text("changed on the branch of the tip\n")
    git(worktree, "add", "-A")
    commit_head(worktree, "-m", "change LICENSE on the branch of the tip")
    scripted.verifier_report_text = None
    healthy(scripted, "ACCEPT")
    return repo, run_id, worktree


def test_a_retry_of_the_failed_docs_ticket_is_refused_when_a_commit_on_the_tip_branch_after_the_tip_step_changes_a_hotspot(
    tmp_path, capsys, scripted
):
    repo, run_id, _ = docs_verifier_gives_no_report(tmp_path, capsys, scripted)

    refused(repo, capsys, run_id, scripted, "b", "ticket 'b'", "hotspot finding: LICENSE")


def test_a_coordinator_commit_does_not_hide_an_earlier_commit_on_the_tip_branch_that_changes_a_hotspot(tmp_path, capsys, scripted):
    repo, run_id, worktree = docs_verifier_gives_no_report(tmp_path, capsys, scripted)
    (worktree / "LICENSE").write_text("rendered\n")
    git(worktree, "add", "-A")
    render = commit_head(worktree, "-m", "chore: render LICENSE")[0]

    refused(
        repo, capsys, run_id, scripted, "b", "ticket 'b'", "hotspot finding: LICENSE", f"coordinator commit {render}",
        flags=("--coordinator-commit", render),
    )


COORDINATOR_SECTION = "## Commit of the coordinator"


def section(prompt: str, heading: str) -> str:
    """The text of the section `heading` of a brief, to the next heading of the same level."""
    assert heading in prompt, prompt
    return prompt.split(heading, 1)[1].split("\n## ", 1)[0]


def status_of(repo, capsys) -> tuple[dict, list[str]]:
    """The JSON snapshot and the lines of the report of `delegate status` for the newest run."""
    reports = []
    for extra in (["--json"], []):
        code = delegate.main(["status", "--repo", str(repo), *extra])
        captured = capsys.readouterr()
        assert (code, captured.err) == (0, ""), captured.err
        reports.append(captured.out)
    return json.loads(reports[0]), reports[1].splitlines()


def chain_rows(snap: dict) -> list[tuple[str, str, str | None]]:
    return [(chain["stack"], chain["state"], chain["verdict"]) for chain in snap["chains"]]


def ticket_verdicts(lines: list[str]) -> dict[str, str | None]:
    """The verdict cell of each ticket row (a, b, c) of the status table, or None when the row has no ACCEPT and no REJECT."""
    rows = {line.split()[2]: line for line in lines if line.split()[:1] in (["1"], ["2"], ["3"])}
    return {t: next((v for v in ("ACCEPT", "REJECT") if v in row.split()), None) for t, row in rows.items()}


def test_after_the_retry_of_the_failed_docs_ticket_status_shows_the_chain_of_python_accepted_with_the_accept_it_keeps(
    tmp_path, capsys, scripted
):
    repo, run_id, _ = docs_red_once(tmp_path, capsys, scripted)
    code, out, err = resume_main(repo, capsys, run_id, "--retry", "b")
    assert (code, err) == (0, ""), err

    snap, lines = status_of(repo, capsys)

    assert sorted(chain_rows(snap)) == [("docs", "accepted", "ACCEPT"), ("python", "accepted", "ACCEPT")]
    (python_row,) = [line for line in lines if "python" in line and "run/demo" not in line]
    assert "accepted" in python_row and "ACCEPT" in python_row
    assert ticket_verdicts(lines) == {"a": "ACCEPT", "b": "ACCEPT", "c": "ACCEPT"}


def test_after_the_retry_of_the_tip_in_the_failed_stack_status_shows_the_chain_of_the_new_pass_only(tmp_path, capsys, scripted):
    repo, run_id, _ = docs_red_once(tmp_path, capsys, scripted, tip_stack="docs")
    code, out, err = resume_main(repo, capsys, run_id, "--retry", "c")
    assert (code, err) == (0, ""), err
    # The retry of the tip keeps no ACCEPT: python runs a fresh verifier in the new pass.
    assert [call.agent for call in scripted.verifier_calls] == ["python-verifier", "docs-verifier"]
    retried = after_retry(read_journal_file(repo, run_id))

    snap, _ = status_of(repo, capsys)

    assert sorted(chain_rows(snap)) == [("docs", "accepted", "ACCEPT"), ("python", "accepted", "ACCEPT")]
    assert sorted((e["stack"], e["verdict"]) for e in retried if e["event"] == "verdict") == [("docs", "ACCEPT"), ("python", "ACCEPT")]
