"""A fix-up round that red gates start can end with no commit, and the gates then run again on the same commit (#377).

Red gates can have a cause outside the code, for example a dependency that is not installed. The fix-up specialist can
then remove the cause and commit nothing. The engine does not refuse such a round: the journal records
`fixup-no-commit`, and the gates run again on the same commit. Green gates go on to the verifier, red gates use the
next round. A fix-up round that a REJECT starts must still add a commit.

Each case writes a workflow into a real temporary git repository and calls `delegate.main`. The scripted adapter plays
the specialists, the fix-up specialists and the verifiers. The gates run in the real shell. The repository ignores
`deps.ok`, so a fix-up specialist that writes that file changes the result of the gate and adds no commit.
"""

from delegate.cli import delegate

from .support import WORKFLOW, committed_repo, git, read_journal

FINDING = "FINDING-6310 the header row is missing"

# The gate of the chain cases: red until the worktree holds `deps.ok`, a file that git ignores.
NEEDS_DEPS = "test -f deps.ok || { echo RED-GATE-6021 deps.ok is missing; exit 1; }"

ECONOMY = """\
base-branch = "main"
run-branch = "run/demo"
mode = "economy"
adapter = "scripted"
keep-worktrees = true

[stacks.python]
specialist = "python-specialist"
verifier = "python-verifier"
gates = ['{gate}']
hotspots = ["LICENSE"]
gate-timeout = 600
agent-timeout = 600

[[tickets]]
id = "a"
text = "Ticket a adds its file."
stack = "python"
blocked-by = []

[[tickets]]
id = "b"
text = "Ticket b adds its file."
stack = "python"
blocked-by = ["a"]
"""


def repo_with(tmp_path, workflow: str):
    """A real git repository on `main` that holds `workflow.toml`, and a `.gitignore` that names `deps.ok`."""
    return committed_repo(tmp_path / "repo", {"seed.txt": "seed\n", ".gitignore": "deps.ok\n", "workflow.toml": workflow})


def economy_repo(tmp_path, gate: str):
    return repo_with(tmp_path, ECONOMY.format(gate=gate))


def assure_repo(tmp_path, gate: str):
    return repo_with(tmp_path, WORKFLOW.replace('gates = ["test -f feature.txt"]', f"gates = ['{gate}']"))


def run(repo, capsys):
    code = delegate.main(["run", str(repo / "workflow.toml"), "--repo", str(repo)])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def tip(repo, ref):
    return git(repo, "rev-parse", ref).strip()


def of(events, kind, *fields):
    return [tuple(e[field] for field in fields) for e in events if e["event"] == kind]


def test_a_chain_fixup_that_makes_the_red_gates_green_with_no_commit_goes_on_to_the_full_verifier(tmp_path, capsys, scripted):
    scripted.fixup_files, scripted.fixup_commit = {"deps.ok": "installed\n"}, False
    repo = economy_repo(tmp_path, NEEDS_DEPS)

    code, out, err = run(repo, capsys)

    assert (code, err) == (0, "")
    red_tip = tip(repo, "run/demo-b")
    assert len(scripted.fixup_calls) == 1 and "RED-GATE-6021 deps.ok is missing" in scripted.fixup_calls[0].prompt
    events = read_journal(out)
    assert of(events, "fixup-refused", "round") == []
    assert of(events, "fixup-start", "round", "rejected_commit", "trigger") == [(1, red_tip, "gates-red")]
    assert of(events, "fixup-no-commit", "ticket", "round", "commit") == [("b", 1, red_tip)]
    # The gates ran again on the same commit, and were green.
    assert of(events, "gate-result", "round", "commit", "green") == [(0, red_tip, False), (1, red_tip, True)]
    # With no fix-up commit, the verifier is the full pass of the chain, as with no fix-up round.
    (verifier,) = scripted.verifier_calls
    assert verifier.prompt.startswith("## Task") and "## Findings under verification" not in verifier.prompt
    assert of(events, "verdict", "mode", "verdict") == [("full", "ACCEPT")]
    assert tip(repo, "run/demo") == red_tip
    assert of(events, "run-end", "result") == [("built",)]


def test_an_assure_fixup_of_red_gates_with_no_commit_goes_on_to_the_scoped_verifier_of_the_reject(tmp_path, capsys, scripted):
    scripted.verdict_sequence = ["REJECT", "ACCEPT"]
    scripted.verdict_findings = [FINDING]

    def second_fixup_commits_nothing(request):
        if "## Findings to fix" in request.prompt and len(scripted.fixup_calls) == 1:
            scripted.fixup_files, scripted.fixup_commit = {"deps.ok": "installed\n"}, False

    scripted.on_specialist = second_fixup_commits_nothing
    # Green on the build, red after the first fix-up until the worktree holds `deps.ok`.
    repo = assure_repo(tmp_path, "test ! -f fixup-1.txt || " + NEEDS_DEPS)

    code, out, err = run(repo, capsys)

    assert (code, err) == (0, "")
    built, fixup = git(repo, "rev-list", "--reverse", "main..run/demo-a").split()
    events = read_journal(out)
    assert of(events, "fixup-refused", "round") == []
    assert of(events, "fixup-start", "round", "rejected_commit", "trigger") == [(1, built, "reject"), (2, fixup, "gates-red")]
    assert of(events, "fixup-no-commit", "ticket", "round", "commit") == [("a", 2, fixup)]
    assert of(events, "gate-result", "round", "commit", "green") == [(0, built, True), (1, fixup, False), (2, fixup, True)]
    # The scoped verifier of the REJECT reads the delta from the commit that it rejected: the commit of the first fix-up.
    full, scoped = scripted.verifier_calls
    assert scoped.prompt.startswith("## Findings under verification") and FINDING in scoped.prompt
    delta = scoped.prompt.split("## Delta")[1].split("## Gates")[0]
    assert f"git diff {built}..run/demo-a" in delta and "+++ b/fixup-1.txt" in delta
    assert of(events, "verdict", "mode", "round", "verdict") == [("full", 0, "REJECT"), ("fix-up", 2, "ACCEPT")]
    assert tip(repo, "run/demo") == fixup


def test_chain_fixups_with_no_commit_and_gates_that_stay_red_use_the_rounds_and_fail_the_chain_with_the_red_gates(
    tmp_path, capsys, scripted
):
    scripted.fixup_files, scripted.fixup_commit = {}, False
    gate = "test -f never.txt"
    repo = economy_repo(tmp_path, gate)
    main_tip = tip(repo, "main")

    code, out, err = run(repo, capsys)

    assert code == 1 and "Traceback" not in err
    red_tip = tip(repo, "run/demo-b")
    assert len(scripted.fixup_calls) == 2 and scripted.verifier_calls == []
    events = read_journal(out)
    assert of(events, "fixup-refused", "round") == []
    assert of(events, "fixup-start", "round", "trigger") == [(1, "gates-red"), (2, "gates-red")]
    assert of(events, "fixup-no-commit", "round", "commit") == [(1, red_tip), (2, red_tip)]
    assert of(events, "gate-result", "round", "commit", "green") == [(0, red_tip, False), (1, red_tip, False), (2, red_tip, False)]
    reasons = dict(of(events, "step-end", "ticket", "reason"))
    for ticket in "ab":
        assert reasons[ticket] == f"gates red on the tip of the chain after 2 fix-up rounds: {gate}"
    assert tip(repo, "run/demo") == main_tip


def test_an_assure_fixup_of_red_gates_with_no_commit_at_the_last_round_fails_the_step_with_the_red_gates(tmp_path, capsys, scripted):
    scripted.verdict = "REJECT"
    scripted.verdict_findings = [FINDING]

    def second_fixup_commits_nothing(request):
        if "## Findings to fix" in request.prompt and len(scripted.fixup_calls) == 1:
            scripted.fixup_files, scripted.fixup_commit = {}, False

    scripted.on_specialist = second_fixup_commits_nothing
    gate = "test ! -f fixup-1.txt"
    repo = assure_repo(tmp_path, gate)
    main_tip = tip(repo, "main")

    code, out, err = run(repo, capsys)

    assert code == 1 and "Traceback" not in err
    built, fixup = git(repo, "rev-list", "--reverse", "main..run/demo-a").split()
    assert len(scripted.fixup_calls) == 2 and len(scripted.verifier_calls) == 1
    events = read_journal(out)
    assert of(events, "fixup-refused", "round") == []
    assert of(events, "fixup-no-commit", "round", "commit") == [(2, fixup)]
    assert of(events, "gate-result", "round", "commit", "green") == [(0, built, True), (1, fixup, False), (2, fixup, False)]
    assert of(events, "step-end", "state", "reason") == [("failed", f"gates red after 2 fix-up rounds: {gate}")]
    assert tip(repo, "run/demo") == main_tip


def test_a_chain_fixup_of_a_reject_with_no_commit_is_still_refused(tmp_path, capsys, scripted):
    scripted.verdict = "REJECT"
    scripted.verdict_findings = [FINDING]
    scripted.fixup_files, scripted.fixup_commit = {}, False
    repo = economy_repo(tmp_path, "true")
    main_tip = tip(repo, "main")

    code, out, err = run(repo, capsys)

    assert code == 1 and "no fix-up to verify" in err
    assert len(scripted.fixup_calls) == 1 and len(scripted.verifier_calls) == 1
    events = read_journal(out)
    assert of(events, "fixup-no-commit", "round") == []
    (refused,) = [e for e in events if e["event"] == "fixup-refused"]
    assert (refused["ticket"], refused["round"]) == ("b", 1) and "no fix-up to verify" in refused["reason"]
    assert tip(repo, "run/demo") == main_tip


def test_a_chain_fixup_of_red_gates_with_no_commit_that_leaves_a_change_fails_the_chain_and_no_gate_runs_on_the_change(
    tmp_path, capsys, scripted
):
    # `notes.txt` is not ignored: the gates would run on a tree that is not the commit (#176).
    scripted.fixup_files, scripted.fixup_commit = {"notes.txt": "a note\n"}, False
    repo = economy_repo(tmp_path, NEEDS_DEPS)

    code, out, err = run(repo, capsys)

    assert code == 1 and "Traceback" not in err
    events = read_journal(out)
    assert of(events, "fixup-no-commit", "round") == [] and of(events, "fixup-refused", "round") == []
    assert of(events, "gate-result", "round", "green") == [(0, False)]
    assert scripted.verifier_calls == []
    reasons = dict(of(events, "step-end", "ticket", "reason"))
    assert "`notes.txt`" in reasons["b"] and "no gate ran" in reasons["b"]


# The words of the fix-up brief after red gates for a cause outside the code (#380). A brief after a REJECT does not have them.
OUTSIDE_THE_CODE = "When the cause of a red gate is outside the code, for example a dependency that is not installed in the worktree"


def rejected_commit_section(prompt: str) -> str:
    return prompt.split("## Rejected commit")[1].split("\n## ")[0]


def test_a_chain_fixup_with_no_commit_names_the_stack_and_the_tickets_and_its_brief_says_a_cause_outside_the_code_needs_no_commit(
    tmp_path, capsys, scripted
):
    scripted.fixup_files, scripted.fixup_commit = {"deps.ok": "installed\n"}, False
    repo = economy_repo(tmp_path, NEEDS_DEPS)

    code, out, err = run(repo, capsys)

    assert (code, err) == (0, "")
    red_tip = tip(repo, "run/demo-b")
    (no_commit,) = [e for e in read_journal(out) if e["event"] == "fixup-no-commit"]
    assert (no_commit["ticket"], no_commit["round"], no_commit["commit"]) == ("b", 1, red_tip)
    assert (no_commit["stack"], no_commit["tickets"]) == ("python", ["a", "b"])
    (fixup,) = scripted.fixup_calls
    section = rejected_commit_section(fixup.prompt)
    assert OUTSIDE_THE_CODE in section
    assert "make no commit" in section and f"The engine then runs the gates again on `{red_tip}`." in section


def test_an_assure_fixup_with_no_commit_has_no_chain_fields_and_only_the_brief_after_red_gates_says_a_cause_outside_the_code(
    tmp_path, capsys, scripted
):
    scripted.verdict_sequence = ["REJECT", "ACCEPT"]
    scripted.verdict_findings = [FINDING]

    def second_fixup_commits_nothing(request):
        if "## Findings to fix" in request.prompt and len(scripted.fixup_calls) == 1:
            scripted.fixup_files, scripted.fixup_commit = {"deps.ok": "installed\n"}, False

    scripted.on_specialist = second_fixup_commits_nothing
    repo = assure_repo(tmp_path, "test ! -f fixup-1.txt || " + NEEDS_DEPS)

    code, out, err = run(repo, capsys)

    assert (code, err) == (0, "")
    _, fixup = git(repo, "rev-list", "--reverse", "main..run/demo-a").split()
    (no_commit,) = [e for e in read_journal(out) if e["event"] == "fixup-no-commit"]
    assert (no_commit["ticket"], no_commit["round"], no_commit["commit"]) == ("a", 2, fixup)
    assert "stack" not in no_commit and "tickets" not in no_commit
    after_reject, after_red_gates = scripted.fixup_calls
    assert "A verifier rejected the commit" in rejected_commit_section(after_reject.prompt)
    assert OUTSIDE_THE_CODE not in after_reject.prompt
    assert "The gates of the engine are red" in rejected_commit_section(after_red_gates.prompt)
    assert OUTSIDE_THE_CODE in rejected_commit_section(after_red_gates.prompt)
