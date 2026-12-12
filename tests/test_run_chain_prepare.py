"""The `prepare` of each stack of an `economy` chain runs in the worktree of the tip before the chain gates of that stack (#376).

The chain verification runs the gates of each stack in the worktree of the ticket at the tip of the chain. The engine ran
`prepare` in that worktree only for the stack of the tip ticket. So the gates of another stack ran with no installed
dependencies. Each case calls `delegate.main` against a real temporary git repository, with the scripted adapter in the
place of the harness. The `prepare` commands add a line to an ignored marker file, so the file tells how often each ran.
"""

from pathlib import Path

import pytest

from .support import committed_repo, git, read_journal, read_journal_file, resume_main, run_main
from .support_run import cut_journal_after

PYTHON_PREPARE = "echo python >> python.marker"
DOCS_PREPARE = "echo docs >> docs.marker"
# The gate of the docs stack passes only in a tree where the `prepare` of the docs stack ran.
DOCS_GATE = "test -f docs.marker"

HEAD = """\
base-branch = "main"
run-branch = "run/demo"
mode = "economy"
adapter = "scripted"
keep-worktrees = true

[stacks.python]
specialist = "python-specialist"
verifier = "python-verifier"
gates = ["test -f feature.txt"]
prepare = ['{python}']
hotspots = ["LICENSE"]
gate-timeout = 600
agent-timeout = 600

[stacks.docs]
specialist = "docs-specialist"
verifier = "docs-verifier"
gates = ['{docs_gate}']
prepare = [{docs}]
hotspots = ["LICENSE"]
gate-timeout = 600
agent-timeout = 600
"""


def workflow(stacks: str, docs: tuple[str, ...] = (DOCS_PREPARE,)) -> str:
    """A workflow with one ticket for each letter of `stacks`: `p` is a ticket of the python stack, `d` of the docs stack.

    The tickets are a, b, c and so on, in that order, so the last ticket is the tip of the chain.
    """
    text = HEAD.format(python=PYTHON_PREPARE, docs_gate=DOCS_GATE, docs=", ".join(f"'{command}'" for command in docs))
    for ticket_id, letter in zip("abcd", stacks):
        stack = {"p": "python", "d": "docs"}[letter]
        text += f'\n[[tickets]]\nid = "{ticket_id}"\ntext = "Ticket {ticket_id} adds its file."\nstack = "{stack}"\nblocked-by = []\n'
    return text


pytestmark = pytest.mark.scripted_adapter(files_by_ticket={"a": {"feature.txt": "a\n"}, "b": {"b.txt": "b\n"}, "c": {"c.txt": "c\n"}})


def make_repo(tmp_path: Path, text: str) -> Path:
    """A real git repository on `main` with the workflow and a `.gitignore` that names the marker files."""
    return committed_repo(tmp_path / "repo", {"seed.txt": "seed\n", "workflow.toml": text, ".gitignore": "*.marker\n"})


def worktree_of(events: list[dict[str, object]], ticket_id: str) -> Path:
    return Path(str(next(e["worktree"] for e in events if e["event"] == "step-start" and e["ticket"] == ticket_id)))


def prepares_in(events: list[dict[str, object]], path: Path) -> list[tuple[object, ...]]:
    """The `prepare-start` and `prepare-result` events in the worktree `path`: the event, the stack, the command and the exit status."""
    return [
        (e["event"], e.get("stack"), e["command"], e.get("exit_status"))
        for e in events
        if e["event"] in ("prepare-start", "prepare-result") and e["tree"] == "worktree" and e["path"] == str(path)
    ]


def test_the_chain_gates_of_a_stack_that_is_not_the_stack_of_the_tip_run_after_that_stack_prepared_the_tip_worktree(tmp_path, capsys, scripted):
    repo = make_repo(tmp_path, workflow("pdp"))

    code, out, err = run_main(capsys, str(repo / "workflow.toml"), "--repo", str(repo))

    assert (code, err) == (0, "")
    events = read_journal(out)
    tip = worktree_of(events, "c")
    assert prepares_in(events, tip) == [
        ("prepare-start", "python", PYTHON_PREPARE, None),
        ("prepare-result", "python", PYTHON_PREPARE, 0),
        ("prepare-start", "docs", DOCS_PREPARE, None),
        ("prepare-result", "docs", DOCS_PREPARE, 0),
    ]
    docs_prepared = next(
        i for i, e in enumerate(events) if e["event"] == "prepare-result" and e.get("stack") == "docs" and e["path"] == str(tip)
    )
    docs_gate = next(i for i, e in enumerate(events) if e["event"] == "gate-start" and e["phase"] == "chain" and e["command"] == DOCS_GATE)
    assert docs_prepared < docs_gate
    assert (tip / "docs.marker").read_text() == "docs\n"
    assert scripted.fixup_calls == []
    assert [(e["stack"], e["verdict"]) for e in events if e["event"] == "verdict"] == [("python", "ACCEPT"), ("docs", "ACCEPT")]


def first_run(repo: Path, capsys) -> str:
    """Run the workflow to its end, and return the run id."""
    code, out, err = run_main(capsys, str(repo / "workflow.toml"), "--repo", str(repo))
    assert (code, err) == (0, "")
    return str(next(e for e in read_journal(out) if e["event"] == "run-start")["run_id"])


def after_resume(repo: Path, run_id: str) -> list[dict[str, object]]:
    events = read_journal_file(repo, run_id)
    return events[max(i for i, e in enumerate(events) if e["event"] == "resume") :]


@pytest.mark.parametrize(
    ("docs", "cut", "again", "lines"),
    [
        # The journal ends after the result of the last command in the tip worktree: the tree holds what the commands made.
        pytest.param((DOCS_PREPARE,), ("prepare-result", 2), [], "docs\n", id="complete"),
        # The journal ends after the start of the second command in the tip worktree: the stop cut the prepare off.
        pytest.param(
            (DOCS_PREPARE, "echo second >> second.marker"), ("prepare-start", 4),
            [("prepare-result", "docs", DOCS_PREPARE, 0), ("prepare-result", "docs", "echo second >> second.marker", 0)],
            "docs\ndocs\n", id="stopped-part-way",
        ),
    ],
)
def test_a_resume_runs_the_prepare_of_a_stack_in_the_tip_worktree_again_only_when_the_journal_holds_no_complete_one(
    tmp_path, capsys, scripted, docs, cut, again, lines
):
    repo = make_repo(tmp_path, workflow("pdp", docs))
    run_id = first_run(repo, capsys)
    tip = worktree_of(read_journal_file(repo, run_id), "c")
    event, nth = cut
    cut_journal_after(repo, run_id, event, "b", nth)  # ticket b ends the docs stack: its own worktree has the first events of b
    git(repo, "update-ref", "refs/heads/run/demo", "main")  # the run branch as the stop left it: the chain did not move it
    scripted.verifier_calls.clear()

    code, out, err = resume_main(repo, capsys, run_id)

    assert (code, err) == (0, "")
    events = after_resume(repo, run_id)
    assert [p for p in prepares_in(events, tip) if p[0] == "prepare-result"] == again
    assert (tip / "docs.marker").read_text() == lines
    assert [(e["stack"], e["verdict"]) for e in events if e["event"] == "verdict"] == [("docs", "ACCEPT")]
    assert git(repo, "rev-parse", "run/demo").strip() == git(repo, "rev-parse", "run/demo-c").strip()


def test_a_chain_of_one_stack_gets_no_second_prepare_in_the_tip_worktree(tmp_path, capsys, scripted):
    repo = make_repo(tmp_path, workflow("ppp"))

    code, out, err = run_main(capsys, str(repo / "workflow.toml"), "--repo", str(repo))

    assert (code, err) == (0, "")
    events = read_journal(out)
    tip = worktree_of(events, "c")
    assert prepares_in(events, tip) == [("prepare-start", "python", PYTHON_PREPARE, None), ("prepare-result", "python", PYTHON_PREPARE, 0)]
    assert (tip / "python.marker").read_text() == "python\n"
    assert not (tip / "docs.marker").exists()


# A command that passes in the worktree of ticket b, and fails in the tip worktree, which holds the file of ticket c.
FAILS_AT_THE_TIP = "test ! -f c.txt"
LEAVES_A_FILE_AT_THE_TIP = "test ! -f c.txt || printf x > left.txt"


@pytest.mark.parametrize(
    ("command", "reason"),
    [
        pytest.param(FAILS_AT_THE_TIP, f"prepare failed: {FAILS_AT_THE_TIP}", id="command-fails"),
        pytest.param(
            LEAVES_A_FILE_AT_THE_TIP,
            "prepare left left.txt in the worktree; add them to .gitignore, or make prepare leave the worktree clean",
            id="worktree-not-clean",
        ),
    ],
)
def test_a_prepare_of_a_stack_that_fails_in_the_tip_worktree_fails_the_chain_verification_of_that_stack(
    tmp_path, capsys, scripted, command, reason
):
    repo = make_repo(tmp_path, workflow("pdp", (command,)))

    code, out, err = run_main(capsys, str(repo / "workflow.toml"), "--repo", str(repo))

    assert code == 1
    assert f"ticket b: {reason}" in err
    events = read_journal(out)
    ends = [(e["ticket"], e["state"], e.get("reason")) for e in events if e["event"] == "step-end"]
    assert ends[-1] == ("b", "failed", reason)
    assert not any(e["event"] == "gate-start" and e["command"] == DOCS_GATE for e in events)
    assert scripted.fixup_calls == [] and [call.agent for call in scripted.verifier_calls] == ["python-verifier"]
    assert git(repo, "rev-parse", "run/demo").strip() == git(repo, "rev-parse", "main").strip()
