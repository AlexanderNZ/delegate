"""The verifier prose agrees with the toplevel rule of #106, and the break-a-copy recipe passes the guard (#113).

Since #106, both verifier guards deny a write in the git toplevel of the
working directory, also in a temp directory. The rendered verifier said that a
write in a temp directory is permitted, which is wider than the guard. Its
recipe also told the verifier to go to the copy first and remove the `.git`
entry of the copy after that. Then the copy is the git toplevel of the working
directory, and the guard denies the removal. The recipe now makes the copy and
removes its `.git` entry in one command, from the working directory of the
verifier, and goes to the copy only after that.

Each recipe test renders the example declaration, takes each step from the
rendered body or from the verifier brief in the order of the text, runs the
rendered Bash guard on it in bash, /bin/sh and zsh with the working directory
of that step, and then runs the step, as the harness does.

The recipe removes the `.git` entry with `rm -r`, not `rm -rf` (#149). A deny
rule for `rm -rf` in the user settings of a host refused the old form. `rm -r`
removes the pointer file of a worktree and the `.git` directory of a checkout.

In a `delegate run`, the engine makes the proof copy beside the temporary copy,
with no `.git` entry, before the verifier starts (#153). A host in `dontAsk`
mode refuses each recursive `cp` and `rm -r`, so the brief has no recipe: it
names the proof copy, and the verifier goes to it with `cd`.

OpenCode has no map rule for the tree under review (measured on OpenCode
1.15.10 on 2026-10-19), so the rendered OpenCode verifier and the enforcement
page state that limit.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from delegate import adapters
from delegate.cli import delegate
from delegate.definitions.guard import TREE_SEARCH_LIMIT
from delegate.definitions.validate import split_frontmatter
from delegate.run.brief import red_proof_copy, verifier_run_sections

from .pages import outside_the_package
from .support import ScriptedAdapter, committed_repo, git, make_repo, read_journal

ROOT = Path(__file__).resolve().parents[1]
ENFORCEMENT_PAGE = ROOT / "docs" / "explanation" / "the-enforcement-model-and-its-limits.md"
SKILL = ROOT / "skills" / "agent-definitions" / "SKILL.md"

#: Each shell that runs the Bash guard of the harness.
SHELLS = (
    "bash",
    "/bin/sh",
    pytest.param("zsh", marks=pytest.mark.skipif(shutil.which("zsh") is None, reason="zsh is not on PATH")),
)

#: The fixed temp prefixes of the guards, without a /private prefix.
TEMP_TEXT = ("/tmp/", "/var/folders/")

#: The toplevel rule of #106, as the rendered OpenCode verifier states it.
TOPLEVEL_RULE = "outside the git toplevel of your working directory"

#: The full rule of the Claude Code guards since #125, as the rendered verifier states it.
FULL_RULE = "in a temp directory, not inside a git tree, and not holding one"

#: The recipe of the rendered Claude Code verifier, in the order of the text. `<tree>` is the tree to copy, and
#: `/tmp/x` is a new temp path.
BODY_STEPS = ("cp -R <tree> /tmp/x && rm -r /tmp/x/.git", "cd /tmp/x")

#: The old form of the removal, which a deny rule for `rm -rf` refuses (#149).
RM_RF_GIT = re.compile(r"rm -rf \S*/\.git\b")


def _body(rendered: Path, harness: str) -> str:
    _fm, body, err = split_frontmatter((rendered / harness / "java-spring-verifier.md").read_text())
    assert err is None, err
    return body


def _section(text: str, title: str) -> str:
    """The text of the section `## <title>` of `text`, up to the next section."""
    return text.split(f"\n## {title}\n", 1)[1].split("\n## ", 1)[0]


def _bash_hook(rendered: Path) -> str:
    fm, _body, err = split_frontmatter((rendered / "claude-code" / "java-spring-verifier.md").read_text())
    assert err is None, err
    (entry,) = [e for e in fm["hooks"]["PreToolUse"] if e["matcher"] == "Bash"]
    return entry["hooks"][0]["command"]


def _without_private(path: str) -> str:
    return path[len("/private"):] if path.startswith("/private/") else path


@pytest.fixture
def base(tmp_path):
    """A real directory whose path starts with a fixed temp prefix as text, after a /private prefix is removed.

    The pytest temp directory has such a path on macOS and on a Linux CI host.
    A Nix build sandbox gives /build, so the directory then goes in /tmp.
    """
    path = Path(os.path.realpath(tmp_path))
    made = None
    if not _without_private(str(path)).startswith(TEMP_TEXT):
        if not os.access("/tmp", os.W_OK):
            pytest.skip("no writable directory with a fixed temp prefix")
        made = path = Path(os.path.realpath(tempfile.mkdtemp(dir="/tmp")))
    # The path as `mkdtemp` gives it on macOS, without the /private prefix of the real path. The guards take only
    # this spelling as a temp path.
    yield Path(_without_private(str(path)))
    if made is not None:
        shutil.rmtree(made, ignore_errors=True)


def _repository(base: Path) -> Path:
    return committed_repo(base / "main", {"app.py": "print('hi')\n"})


def _guard(hook: str, shell: str, command: str, cwd: Path, base: Path) -> subprocess.CompletedProcess:
    """Run the Bash guard on `command`, with `cwd` as the working directory of the session and of the process."""
    argv, executable = [shutil.which(shell) or shell, "-c", hook], None
    if shell == "/bin/sh" and sys.platform != "darwin":
        # The Linux Nix build sandbox's /bin/sh is busybox. Run bash as `sh`, the shell of a NixOS host.
        argv[0], executable = "sh", shutil.which("bash")
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(cwd)})
    return subprocess.run(
        argv, executable=executable, input=payload, capture_output=True, text=True,
        env={**os.environ, "TMPDIR": f"{base}/"}, cwd=cwd,
    )


def _follow(hook: str, shell: str, base: Path, start: Path, copy: Path, steps: list[str]) -> None:
    """Give each step to the guard, then run it. A `cd` moves the working directory of the next step."""
    cwd = start
    for command in steps:
        verdict = _guard(hook, shell, command, cwd, base)
        assert verdict.returncode == 0, (shell, str(cwd), command, verdict.stderr)
        # The harness gives the command no terminal on standard input, so `rm -r` does not ask before it removes a
        # read-only file, for example an object in a `.git` directory.
        ran = subprocess.run(["bash", "-c", command], cwd=cwd, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        assert ran.returncode == 0, (command, ran.stderr)
        if command.startswith("cd "):
            cwd = Path(command[len("cd "):])
    assert cwd == copy, "the recipe does not go to the copy"
    assert not (copy / ".git").exists(), "the copy keeps its .git entry"
    for command in (f"echo broken > {copy}/app.py", f"cat {copy}/app.py", f"rm {copy}/app.py"):
        verdict = _guard(hook, shell, command, cwd, base)
        assert verdict.returncode == 0, (shell, str(cwd), command, verdict.stderr)


def _in_order(text: str, steps: list[str]) -> None:
    positions = [text.find(f"`{step}`") for step in steps]
    assert -1 not in positions, (steps, positions)
    assert positions == sorted(positions), "the steps are not in the order of the recipe"


# --- The toplevel rule --------------------------------------------------------


def test_the_claude_code_verifier_states_the_full_rule_for_the_shell_and_for_the_write_tool(rendered):
    body = _body(rendered, "claude-code")

    for title in ("Your shell", "Your Write tool"):
        assert FULL_RULE in _section(body, title)
        # The guards look for the .git entry from each target, not only from the working directory (#125).
        assert "from each write target" in _section(body, title)
    # The old text gave the temp rule alone, which is wider than the guard.
    assert "a write whose every path argument is in a temp directory." not in body


def test_the_opencode_verifier_states_the_toplevel_rule_for_the_write_tool(rendered):
    assert TOPLEVEL_RULE in _section(_body(rendered, "opencode"), "Your write tool")


# --- The recipe ---------------------------------------------------------------


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize("kind", ["worktree", "checkout"])
def test_each_step_of_the_recipe_of_the_rendered_verifier_passes_the_guard(rendered, base, shell, kind):
    # The .git entry of a worktree is a pointer file, and the .git entry of a main checkout is a directory (#149).
    main = _repository(base)
    if kind == "worktree":
        tree = base / "wt"
        git(main, "worktree", "add", "-q", "-b", "feature", str(tree))
        assert (tree / ".git").is_file()
    else:
        tree = main
        assert (tree / ".git").is_dir()
    copy = base / "x"
    body = _section(_body(rendered, "claude-code"), "Your shell")
    _in_order(body, list(BODY_STEPS))

    steps = [step.replace("<tree>", str(tree)).replace("/tmp/x", str(copy)) for step in BODY_STEPS]
    _follow(_bash_hook(rendered), shell, base, tree, copy, steps)


@pytest.mark.parametrize("shell", SHELLS)
def test_each_step_of_the_recipe_of_the_verifier_brief_passes_the_guard(rendered, base, shell):
    # The engine clones the branch into <scratch>/copy, and the copy is the working directory of the verifier. The
    # engine also makes the proof copy beside it, with no `.git` entry, as `shutil.copytree` does here (#153).
    scratch = base / "delegate-verify-x"
    scratch.mkdir()
    copy = scratch / "copy"
    git(base, "clone", "-q", str(_repository(base)), str(copy))
    brief = verifier_run_sections(copy, scratch / "verdict.json", "full")
    proof = red_proof_copy(copy)
    shutil.copytree(copy, proof, symlinks=True, ignore=shutil.ignore_patterns(".git"))
    steps = [f"cd {proof}"]
    _in_order(brief, steps)

    _follow(_bash_hook(rendered), shell, base, copy, proof, steps)


def _files(tree: Path) -> list[str]:
    """The relative paths of the files of `tree`, outside a `.git` entry at its top."""
    return sorted(p.relative_to(tree).as_posix() for p in tree.rglob("*") if p.is_file() and p.relative_to(tree).parts[0] != ".git")


def test_the_engine_makes_the_proof_copy_adds_it_to_the_session_and_removes_it_when_the_verifier_ends(tmp_path, capsys):
    # The report of #153: a dontAsk host refuses `cp -R` and `rm -r`, so the verifier could not make its proof copy.
    # The engine makes it before the verifier starts. The verifier breaks it and writes a note beside its report.
    seen: dict[str, object] = {}

    def red_proof(request):
        proof = red_proof_copy(request.cwd)
        seen["proof"] = proof
        seen["exists"] = proof.is_dir()
        seen["git_entry"] = (proof / ".git").exists()
        seen["files"] = (_files(proof), _files(request.cwd))
        seen["added"] = request.added_directories
        (proof / "feature.txt").write_text("broken by the verifier\n")
        (request.report_path.parent / "notes.txt").write_text("the red proof\n")

    scripted = ScriptedAdapter(during_verifier=red_proof)
    adapters.register("scripted", scripted)
    try:
        repo = make_repo(tmp_path)
        code = delegate.main(["run", str(repo / "workflow.toml"), "--repo", str(repo)])
        out, err = capsys.readouterr()
    finally:
        adapters.unregister("scripted")

    assert (code, err) == (0, "")
    assert (seen["exists"], seen["git_entry"]) == (True, False)
    in_proof, in_copy = seen["files"]
    assert "feature.txt" in in_copy
    assert in_proof == in_copy
    # The scratch directory of the session follows the proof copy (#227).
    assert seen["added"][0] == seen["proof"] and len(seen["added"]) == 2
    assert not seen["proof"].exists()
    journal = [line.removeprefix("journal ") for line in out.splitlines() if line.startswith("journal ")]
    evidence = Path(journal[0]).parent / "verifier" / "a"
    assert (evidence / "notes.txt").read_text() == "the red proof\n"
    kept = sorted(p.relative_to(evidence).as_posix() for p in evidence.rglob("*"))
    assert not [name for name in kept if name.endswith("feature.txt") or name.endswith("workflow.toml")], kept
    assert read_journal(out)[-1]["event"] == "run-end"


def test_the_brief_names_the_proof_copy_and_holds_no_cp_and_no_rm(tmp_path):
    # The report of #153: the verifier goes to the proof copy that the engine made. It needs no `cp` and no `rm`.
    copy = tmp_path / "copy"
    for mode, engine_gates in (("full", False), ("fix-up", False), ("full", True)):
        brief = verifier_run_sections(copy, tmp_path / "verdict.json", mode, engine_gates=engine_gates)

        assert f"`{red_proof_copy(copy)}`" in brief
        assert f"`cd {red_proof_copy(copy)}`" in brief
        assert "no `.git` entry" in brief
        assert not re.findall(r"\bcp -R\b|\bcp -r\b|\brm -r", brief), brief


@pytest.mark.parametrize("shell", SHELLS)
def test_the_guard_denies_the_removal_of_the_git_entry_after_a_cd_to_the_copy(rendered, base, shell):
    # The old order of the recipe: the copy is the git toplevel of the working directory when the removal comes.
    tree = base / "wt"
    git(_repository(base), "worktree", "add", "-q", "-b", "feature", str(tree))
    copy = base / "x"
    shutil.copytree(tree, copy)

    verdict = _guard(_bash_hook(rendered), shell, f"rm -r {copy}/.git", copy, base)

    assert verdict.returncode == 2, verdict.stderr
    assert (copy / ".git").exists()


def test_the_brief_and_the_rendered_verifiers_remove_the_git_entry_with_rm_r_not_rm_rf(rendered, tmp_path):
    # The report of #149: the user settings of a host deny `Bash(rm -rf *)`, so the old recipe was refused there.
    copy = tmp_path / "copy"
    brief = verifier_run_sections(copy, tmp_path / "verdict.json", "full")
    claude_code = _section(_body(rendered, "claude-code"), "Your shell")

    # The brief removes nothing: the engine makes the proof copy with no `.git` entry (#153).
    assert "rm -r" not in brief
    assert "rm -r /tmp/x/.git`" in claude_code
    for text in (brief, *(path.read_text() for path in sorted(rendered.glob("*/*.md")))):
        assert not RM_RF_GIT.findall(text)


# The docs, the skills and the committed agents are outside the package source, as in a Nix build.
@outside_the_package
def test_no_page_skill_or_committed_agent_removes_the_git_entry_with_rm_rf():
    # The changelog keeps the old form in the entries of past versions, so it is not in this list.
    places = [
        *ROOT.glob("docs/**/*.md"), *ROOT.glob("skills/**/*.md"),
        *ROOT.glob(".claude/agents/*.md"), *ROOT.glob(".opencode/agents/*.md"),
    ]
    assert places
    found = {path.relative_to(ROOT).as_posix(): RM_RF_GIT.findall(path.read_text()) for path in places}

    assert not {name: hits for name, hits in found.items() if hits}


def test_the_body_tells_the_verifier_not_to_go_to_the_copy_first(rendered):
    # The brief of a run gives a proof copy that the engine made, so only the rendered recipe removes a `.git` entry.
    assert "copy before you remove its `.git` entry" in _section(_body(rendered, "claude-code"), "Your shell")


# --- OpenCode -----------------------------------------------------------------


def test_the_opencode_verifier_states_that_its_maps_cannot_deny_the_tree_through_a_link(rendered):
    section = _section(_body(rendered, "opencode"), "Your write tool")

    assert "symbolic link" in section
    assert "OpenCode 1.15.10" in section
    assert "2026-10-19" in section


# The docs are outside the package source, as in a Nix build.
@outside_the_package
def test_the_enforcement_page_states_the_opencode_limit_with_its_evidence():
    section = ENFORCEMENT_PAGE.read_text().split("## The limits of the guards", 1)[1]
    (item,) = [line for line in section.splitlines() if "the real path of the project" in line]

    assert "OpenCode 1.15.10" in item
    assert "2026-10-19" in item
    assert "/var/folders" in item


# --- The limit of the walk (#132) ----------------------------------------------


def _states_the_walk_limit(text: str, removes: bool = True) -> None:
    """`text` states the limit of the walk in one sentence, and what to do about a large temp copy.

    With `removes`, the verifier can remove a temp path, so the sentence also tells it to remove a large copy in parts.
    """
    (sentence,) = [s for s in re.split(r"(?<=\.) ", text) if f"at most {TREE_SEARCH_LIMIT} directories" in s]
    assert "temp copy in place" in sentence, sentence
    # No source shows that the system removes temp directories, so the sentence does not claim it (#160).
    assert "the system removes" not in sentence, sentence
    if removes:
        assert f"one directory at a time, each with fewer than {TREE_SEARCH_LIMIT} directories" in sentence, sentence


def test_the_rendered_verifiers_and_the_brief_state_the_limit_of_the_walk(rendered, tmp_path):
    # The report of #132: no rendered verifier stated that the walk reads at most 2000 directories, so a verifier did
    # not know why the guard denied the removal of its own large temp copy.
    _states_the_walk_limit(_section(_body(rendered, "claude-code"), "Your shell"))
    # The OpenCode map has no rm and no mv rule, so that verifier only leaves its copy in place.
    _states_the_walk_limit(_section(_body(rendered, "opencode"), "Your shell"), removes=False)
    _states_the_walk_limit(verifier_run_sections(tmp_path / "copy", tmp_path / "verdict.json", "full"))


# The docs and the skill are outside the package source, as in a Nix build.
@outside_the_package
def test_the_enforcement_page_and_the_skill_state_the_limit_of_the_walk():
    _states_the_walk_limit(ENFORCEMENT_PAGE.read_text())
    _states_the_walk_limit(SKILL.read_text())


# --- The copy cannot be made (#152) ----------------------------------------------

#: The words that start the rule for a verifier that cannot make the copy of a red proof, or whose proof copy is missing.
NO_COPY = re.compile(r"cannot make the (?:second )?copy|the proof copy is missing")

#: The parts of the rule (#152), each in the text that follows the words of the case.
NO_COPY_RULE = (
    "do not break a check, a test or a file in",
    "the worktree under review",
    "do not make the red proof",
    "`unverified`",
    "the refused command and its message",
    # A gate can write build output, so the gates are not read-only checks (#160).
    "can still run",
    "build output",
    "source file",
    "the work under review",
    # Only the engine of a `delegate run` checks the worktree (#160).
    "In a `delegate run`, the engine checks that",
    # A page links the glossary term, as `[**worktree invariant**](...)`.
    "worktree invariant",
)

#: The sentence of the rule (#152) for a verifier that no engine runs: a person or a coordinator spawns it (#160).
OUTSIDE_A_RUN = "Outside a run, the rule is the same, and nothing checks it."

AGENT_DELEGATION_SKILL = ROOT / "skills" / "agent-delegation" / "SKILL.md"
COMMITTED_VERIFIERS = (ROOT / ".claude" / "agents" / "delegate-verifier.md", ROOT / ".opencode" / "agents" / "delegate-verifier.md")


def _states_the_no_copy_rule(text: str, outside_a_run: bool = True) -> None:
    """`text` states the rule of #152 in the paragraph or list item that holds the words of the case.

    The text of each case goes from the words "cannot make the copy" to the end of the paragraph or of the list item,
    with each run of white space as one space, because a skill wraps its lines.
    """
    cases = [
        " ".join(re.split(r"\n\s*\n|\n(?=\d+\. |- )", text[match.start():], maxsplit=1)[0].split())
        for match in NO_COPY.finditer(text)
    ]
    assert cases, "the text does not state the case of a copy that cannot be made"
    rule = (*NO_COPY_RULE, OUTSIDE_A_RUN) if outside_a_run else NO_COPY_RULE
    missing = [[part for part in rule if part not in case] for case in cases]
    assert [] in missing, list(zip(cases, missing))


def test_the_brief_and_the_rendered_verifiers_state_the_rule_when_the_copy_cannot_be_made(rendered, tmp_path):
    # The report of #152: Claude Code refused `cp -R` and `rm -r` on a host, and a verifier that could not make its
    # copy ran its checks in the worktree under review.
    # The brief is the brief of a `delegate run`, so it has no case outside a run.
    _states_the_no_copy_rule(verifier_run_sections(tmp_path / "copy", tmp_path / "verdict.json", "full"), outside_a_run=False)
    _states_the_no_copy_rule(
        verifier_run_sections(tmp_path / "copy", tmp_path / "verdict.json", "fix-up", engine_gates=True), outside_a_run=False
    )
    for harness in ("claude-code", "opencode"):
        _states_the_no_copy_rule(_section(_body(rendered, harness), "Your shell"))


# The docs, the skills and the committed agents are outside the package source, as in a Nix build.
@outside_the_package
@pytest.mark.parametrize(
    "path",
    [ENFORCEMENT_PAGE, SKILL, AGENT_DELEGATION_SKILL, *COMMITTED_VERIFIERS],
    ids=lambda path: path.relative_to(ROOT).as_posix(),
)
def test_the_enforcement_page_the_skills_and_the_committed_verifiers_state_the_rule_when_the_copy_cannot_be_made(path):
    _states_the_no_copy_rule(path.read_text())


# --- The verifier prose is exact (#160) ----------------------------------------

#: The sentences that #160 replaced. Each one stated more than is true: git rejects `--outp=` for `log`, `show` and
#: `diff`, no engine checks a verifier that a person spawns, no source shows that the system removes temp directories,
#: and a gate can write build output.
OLD_SENTENCES = (
    "each prefix of it that git can accept",
    "some git versions accept a unique prefix",
    "the system removes temp directories",
    "as read-only checks",
    "and the engine checks that you left it as it was",
    "and the engine checks that the verifier left it as it was",
)

#: The rule of the git output option, as the rendered Claude Code verifier states it.
GIT_OUTPUT_RULE = "the hook denies `--output` and each prefix of it down to `--o`, whether or not git accepts that prefix"


def _holds_no_old_sentence(text: str) -> None:
    flat = " ".join(text.split())
    assert [old for old in OLD_SENTENCES if old in flat] == [], flat


def test_the_brief_and_the_rendered_verifiers_hold_none_of_the_old_sentences(rendered, tmp_path):
    # The report of #160: a consumer verifier found three sentences that are not exact.
    for mode, engine_gates in (("full", False), ("fix-up", True)):
        _holds_no_old_sentence(verifier_run_sections(tmp_path / "copy", tmp_path / "verdict.json", mode, engine_gates=engine_gates))
    for path in sorted(rendered.rglob("*")):
        if path.is_file():
            _holds_no_old_sentence(path.read_text())


def test_the_rendered_claude_code_verifier_states_that_the_guard_is_stricter_than_git(rendered):
    section = " ".join(_section(_body(rendered, "claude-code"), "Your shell").split())

    assert GIT_OUTPUT_RULE in section, section


# The docs, the skills and the committed agents are outside the package source, as in a Nix build.
@outside_the_package
@pytest.mark.parametrize(
    "path",
    [ENFORCEMENT_PAGE, SKILL, AGENT_DELEGATION_SKILL, *COMMITTED_VERIFIERS],
    ids=lambda path: path.relative_to(ROOT).as_posix(),
)
def test_the_enforcement_page_the_skills_and_the_committed_verifiers_hold_none_of_the_old_sentences(path):
    _holds_no_old_sentence(path.read_text())


# The skill is outside the package source, as in a Nix build.
@outside_the_package
def test_the_skill_states_that_the_git_output_rule_is_stricter_than_git():
    flat = " ".join(SKILL.read_text().split())

    assert "each prefix of it down to `--o`, alone or with `=<path>`, whether or not git accepts that prefix" in flat


@pytest.mark.parametrize("shell", SHELLS)
def test_the_verifier_brief_names_the_nix_develop_form_with_the_copy_and_the_guard_permits_it_in_the_proof_copy(rendered, base, shell):
    # The proof copy has no .git entry, so Nix copies it whole into the Nix store on each command there (#381). The
    # brief tells the verifier to give the temporary copy, a git tree, as the flake reference.
    scratch = base / "delegate-verify-x"
    scratch.mkdir()
    copy = scratch / "copy"
    git(base, "clone", "-q", str(_repository(base)), str(copy))
    proof = red_proof_copy(copy)
    shutil.copytree(copy, proof, symlinks=True, ignore=shutil.ignore_patterns(".git"))
    brief = verifier_run_sections(copy, scratch / "verdict.json", "full")
    hook = _bash_hook(rendered)

    assert f"`nix develop {copy} -c <command>`" in brief
    assert "`unverified`" in brief.split(f"nix develop {copy} -c", 1)[1].split("\n", 1)[0]
    assert _guard(hook, shell, f"nix develop {copy} -c ./gradlew test", proof, base).returncode == 0
    denied = _guard(hook, shell, "nix develop -c ./gradlew test", proof, base)
    assert denied.returncode == 2, denied.stderr
    assert "no .git entry" in denied.stderr


@pytest.mark.parametrize("shell", SHELLS)
def test_the_rendered_verifier_names_the_nix_develop_form_with_the_tree_and_the_guard_permits_it_in_the_copy(rendered, base, shell):
    # The copy of step 1 has no .git entry, so a nix command there copies it into the Nix store (#381).
    tree = _repository(base)
    copy = base / "x"
    body = _section(_body(rendered, "claude-code"), "Your shell")
    hook = _bash_hook(rendered)
    steps = [step.replace("<tree>", str(tree)).replace("/tmp/x", str(copy)) for step in BODY_STEPS]
    _follow(hook, shell, base, tree, copy, steps)

    assert "`nix develop <tree> -c <command>`" in body
    assert _guard(hook, shell, f"nix develop {tree} -c ./gradlew test", copy, base).returncode == 0
    denied = _guard(hook, shell, "nix flake check", copy, base)
    assert denied.returncode == 2, denied.stderr
    assert "no .git entry" in denied.stderr
