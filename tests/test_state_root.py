"""`DELEGATE_STATE_ROOT` moves the state of the engine out of the git directory (#97).

Claude Code in `dontAsk` mode refuses `Edit` and `Write` on a path with a `.git`
component, also when an allow rule permits them. With the state in
`<git common dir>/delegate`, a specialist on such a host can write neither in
its worktree nor its report. One value serves every repository of a host, so
the engine keeps one directory under the root for each repository.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from delegate import adapters
from delegate.cli import delegate

from .support import ScriptedAdapter, WORKFLOW, make_repo, read_journal

ROOT_VARIABLE: str = "DELEGATE_STATE_ROOT"



def state_directories(root: Path) -> list[Path]:
    """The state directories of the repositories under the state root `root`: each entry but `index`, the run index of the machine (#323)."""
    return [path for path in root.iterdir() if path.name != "index"]

def run_in(tmp_path: Path, capsys, repo: Path) -> list[dict[str, object]]:
    """Build `workflow.toml` of `repo` with a scripted adapter, and give the events of its journal."""
    adapters.register("scripted", ScriptedAdapter())
    try:
        code = delegate.main(["run", str(repo / "workflow.toml"), "--repo", str(repo)])
        out = capsys.readouterr().out
    finally:
        adapters.unregister("scripted")
    assert code == 0, out
    return read_journal(out)


def journal_of(out: str) -> Path:
    (line,) = [line for line in out.splitlines() if line.startswith("journal ")]
    return Path(line.removeprefix("journal "))


def test_with_a_state_root_the_journal_the_worktrees_and_the_reports_are_under_it_with_no_git_component(tmp_path, capsys, git_identity, monkeypatch):
    root = tmp_path / "state-root"
    monkeypatch.setenv(ROOT_VARIABLE, str(root))
    repo = make_repo(tmp_path)

    events = run_in(tmp_path, capsys, repo)

    paths = [Path(str(event[field])) for event in events for field in ("worktree", "path", "event_stream") if field in event]
    (start,) = [event for event in events if event["event"] == "step-start"]
    assert Path(str(start["worktree"])).is_relative_to(root)
    assert any(event["event"] == "report-validation" for event in events)
    assert paths and all(path.is_relative_to(root) for path in paths)
    assert all(".git" not in path.relative_to(root).parts for path in paths)
    assert not (repo / ".git" / "delegate" / "runs").exists()


def test_two_repositories_with_the_same_state_root_get_two_directories(tmp_path, capsys, git_identity, monkeypatch):
    root = tmp_path / "state-root"
    monkeypatch.setenv(ROOT_VARIABLE, str(root))
    first, second = make_repo(tmp_path / "one"), make_repo(tmp_path / "two")

    first_events, second_events = run_in(tmp_path, capsys, first), run_in(tmp_path, capsys, second)

    first_worktree = Path(str(next(e for e in first_events if e["event"] == "step-start")["worktree"]))
    second_worktree = Path(str(next(e for e in second_events if e["event"] == "step-start")["worktree"]))
    first_dir, second_dir = (path.relative_to(root).parts[0] for path in (first_worktree, second_worktree))
    assert first_dir != second_dir


def test_status_and_watch_find_a_run_under_the_state_root(tmp_path, capsys, git_identity, monkeypatch):
    root = tmp_path / "state-root"
    monkeypatch.setenv(ROOT_VARIABLE, str(root))
    repo = make_repo(tmp_path)
    run_id = str(run_in(tmp_path, capsys, repo)[0]["run_id"])

    status_code = delegate.main(["status", run_id, "--repo", str(repo), "--json"])
    snapshot = json.loads(capsys.readouterr().out)
    watch_code = delegate.main(["watch", run_id, "--repo", str(repo), "--poll-seconds", "0.02"])
    watch_out = capsys.readouterr().out

    assert [path.parent.name for path in root.rglob("journal.jsonl")] == [run_id]
    assert status_code == 0
    assert snapshot["state"] == "built"
    assert watch_code == 0, watch_out


def test_a_resume_finds_its_run_under_the_state_root(tmp_path, capsys, git_identity, monkeypatch):
    root = tmp_path / "state-root"
    monkeypatch.setenv(ROOT_VARIABLE, str(root))
    repo = make_repo(tmp_path)
    run_id = str(run_in(tmp_path, capsys, repo)[0]["run_id"])

    adapters.register("scripted", ScriptedAdapter())
    try:
        code = delegate.main(["run", "--resume", run_id, "--repo", str(repo)])
    finally:
        adapters.unregister("scripted")
    err = capsys.readouterr().err

    # The run ended `built`, so the resume refuses it: the engine found the journal under the root, and nowhere else.
    assert not (repo / ".git" / "delegate" / "runs").exists()
    assert code == 1
    assert "has ended with the result 'built'" in err


def test_a_state_root_that_is_not_an_absolute_path_is_an_error(tmp_path, capsys, git_identity, monkeypatch):
    monkeypatch.setenv(ROOT_VARIABLE, "relative/root")
    repo = make_repo(tmp_path)

    code = delegate.main(["status", "--repo", str(repo)])
    err = capsys.readouterr().err

    assert code != 0
    assert ROOT_VARIABLE in err and "absolute" in err
    assert "not a git repository" not in err


def test_a_linked_worktree_of_the_repository_finds_the_same_state_directory(tmp_path, capsys, git_identity, monkeypatch):
    # The state of a repository is one directory for all its worktrees, as `<git common dir>/delegate` is: the
    # coordinator can work in a linked worktree, and the run lock covers every worktree.
    root = tmp_path / "state-root"
    monkeypatch.setenv(ROOT_VARIABLE, str(root))
    repo = make_repo(tmp_path)
    run_id = str(run_in(tmp_path, capsys, repo)[0]["run_id"])
    linked = tmp_path / "feature-wt"
    subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", "-b", "feature", str(linked)], check=True)

    code = delegate.main(["status", run_id, "--repo", str(linked), "--json"])
    out, err = capsys.readouterr()

    assert code == 0, err
    assert json.loads(out)["state"] == "built"
    assert len(state_directories(root)) == 1  # one directory for the repository


def test_a_clone_with_a_separate_git_directory_names_its_directory_after_the_git_directory(tmp_path, capsys, git_identity, monkeypatch):
    # The agent host clones with `--separate-git-dir`, so its git directory is not called `.git`.
    root = tmp_path / "state-root"
    monkeypatch.setenv(ROOT_VARIABLE, str(root))
    source = make_repo(tmp_path / "source")
    work, gitdir = tmp_path / "work", tmp_path / "gitdirs" / "proj"
    gitdir.parent.mkdir()
    cloned = subprocess.run(["git", "clone", "-q", "--separate-git-dir", str(gitdir), str(source), str(work)], capture_output=True, text=True)
    assert cloned.returncode == 0, cloned.stderr

    run_id = str(run_in(tmp_path, capsys, work)[0]["run_id"])

    (directory,) = state_directories(root)
    assert directory.name.startswith("proj-")
    assert (directory / "runs" / run_id / "journal.jsonl").is_file()
    assert not (gitdir / "delegate" / "runs").exists()
    assert (gitdir / "delegate" / "state-root").read_text() == f"{directory}\n"  # the one file that points to the state directory


# A command finds the state of a run from any shell (#199). The engine records where the state is in
# `<git common dir>/delegate/state-root`, so a shell without `DELEGATE_STATE_ROOT` finds a run that a coordinator
# started with it.

HOLDER = """\
import sys, time
from pathlib import Path
from delegate.run.lock import run_lock

with run_lock(Path(sys.argv[1]), sys.argv[2], sys.argv[3]):
    print("ready", flush=True)
    time.sleep(300)
"""


def state_of(root: Path) -> Path:
    (state,) = state_directories(root)
    return state


def run_with_root(tmp_path: Path, capsys, monkeypatch, repo: Path, root: Path) -> str:
    monkeypatch.setenv(ROOT_VARIABLE, str(root))
    return str(run_in(tmp_path, capsys, repo)[0]["run_id"])


def test_a_run_with_a_state_root_writes_state_root_and_status_and_watch_find_it_without_the_variable(tmp_path, capsys, git_identity, monkeypatch):
    root = tmp_path / "state-root"
    repo = make_repo(tmp_path)
    run_id = run_with_root(tmp_path, capsys, monkeypatch, repo, root)
    monkeypatch.delenv(ROOT_VARIABLE)

    status_code = delegate.main(["status", run_id, "--repo", str(repo), "--json"])
    status_out, status_err = capsys.readouterr()
    watch_code = delegate.main(["watch", run_id, "--raw", "--repo", str(repo), "--poll-seconds", "0.02"])
    watch_out, watch_err = capsys.readouterr()

    assert (repo / ".git" / "delegate" / "state-root").read_text() == f"{state_of(root)}\n"
    assert status_code == 0, status_err
    assert json.loads(status_out)["state"] == "built"
    assert watch_code == 0, watch_err
    assert "run-end" in watch_out
    assert status_err == "" and watch_err == ""


def test_state_root_is_written_before_the_run_start_event(tmp_path, capsys, git_identity, monkeypatch):
    root = tmp_path / "state-root"
    repo = make_repo(tmp_path)
    monkeypatch.setenv(ROOT_VARIABLE, str(root))
    recorded: list[str] = []

    class Spy(ScriptedAdapter):
        def run(self, request):
            recorded.append((repo / ".git" / "delegate" / "state-root").read_text())
            return super().run(request)

    adapters.register("scripted", Spy())
    try:
        code = delegate.main(["run", str(repo / "workflow.toml"), "--repo", str(repo)])
    finally:
        adapters.unregister("scripted")
    capsys.readouterr()

    assert code == 0
    assert recorded and recorded[0] == f"{state_of(root)}\n"


def test_pause_stop_and_clean_without_the_variable_act_on_a_run_that_started_with_it(tmp_path, capsys, git_identity, monkeypatch):
    from delegate.run.journal import Journal

    from .support import event_names, run_start

    root = tmp_path / "state-root"
    repo = make_repo(tmp_path)
    built_id = run_with_root(tmp_path, capsys, monkeypatch, repo, root)
    state = state_of(root)
    monkeypatch.delenv(ROOT_VARIABLE)
    live_id = "20261030T060000Z-aaaa"
    name, fields = run_start(live_id, "a", run_branch="run/live")
    Journal(state / "runs" / live_id / "journal.jsonl").append(name, **fields)
    holder = subprocess.Popen(
        [sys.executable, "-c", HOLDER, str(state), "run/live", live_id], stdout=subprocess.PIPE, text=True,
        env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)},
    )
    try:
        assert holder.stdout.readline().strip() == "ready"

        pause_code = delegate.main(["pause", live_id, "--repo", str(repo)])
        pause_out, pause_err = capsys.readouterr()
        assert pause_code == 0, pause_err
        assert (state / "runs" / live_id / "pause-request").is_file()

        threading.Thread(target=holder.wait, daemon=True).start()  # reap the holder, as the init process does
        stop_code = delegate.main(["stop", live_id, "--repo", str(repo)])
        stop_out, stop_err = capsys.readouterr()
        assert stop_code == 0, stop_err
        assert f"run {live_id}: stopped" in stop_out
    finally:
        holder.kill()
        holder.wait()

    clean_code = delegate.main(["clean", built_id, "--repo", str(repo)])
    clean_out, clean_err = capsys.readouterr()
    assert clean_code == 0, clean_err
    assert not (state / "worktrees" / built_id).exists()
    assert "no run" not in clean_err.lower()


def test_a_variable_that_names_another_directory_than_state_root_wins_and_the_command_warns(tmp_path, capsys, git_identity, monkeypatch):
    first_root, second_root = tmp_path / "first", tmp_path / "second"
    repo = make_repo(tmp_path)
    first_id = run_with_root(tmp_path, capsys, monkeypatch, repo, first_root)
    first_state = state_of(first_root)
    other = tmp_path / "other.toml"
    other.write_text(WORKFLOW.replace("run/demo", "run/other"))
    monkeypatch.setenv(ROOT_VARIABLE, str(second_root))
    adapters.register("scripted", ScriptedAdapter())
    try:
        assert delegate.main(["run", str(other), "--repo", str(repo)]) == 0
    finally:
        adapters.unregister("scripted")
    second_id = str(read_journal(capsys.readouterr().out)[0]["run_id"])
    second_state = state_of(second_root)
    assert (repo / ".git" / "delegate" / "state-root").read_text() == f"{second_state}\n"
    monkeypatch.setenv(ROOT_VARIABLE, str(first_root))

    code = delegate.main(["status", first_id, "--repo", str(repo), "--json"])
    out, err = capsys.readouterr()

    assert code == 0, err
    assert json.loads(out)["run_id"] == first_id
    (warning,) = err.splitlines()
    assert str(first_state) in warning and str(second_state) in warning
    assert delegate.main(["status", second_id, "--repo", str(repo), "--json"]) != 0
    capsys.readouterr()


def test_a_state_root_file_with_a_path_that_is_not_absolute_is_an_error(tmp_path, capsys, git_identity, monkeypatch):
    monkeypatch.delenv(ROOT_VARIABLE, raising=False)
    repo = make_repo(tmp_path)
    (repo / ".git" / "delegate").mkdir()
    (repo / ".git" / "delegate" / "state-root").write_text("relative/dir\n")

    code = delegate.main(["status", "--repo", str(repo)])
    err = capsys.readouterr().err

    assert code != 0
    assert "state-root" in err and "absolute" in err


# A repository whose file `state-root` names a directory outside the state root of this machine (#382): the file was written while
# `DELEGATE_STATE_ROOT` named another root, and the variable is not set now. The run keeps its state there, and the engine puts a link
# `<state root>/<name>-<key>` to it, so `delegate runs` finds the run. The state root of each case is `$XDG_STATE_HOME/delegate`.


def default_root() -> Path:
    return Path(os.environ["XDG_STATE_HOME"]) / "delegate"


def state_outside_the_root(tmp_path: Path, capsys, monkeypatch, repo: Path) -> tuple[str, Path]:
    """Build one run with `DELEGATE_STATE_ROOT` set to another root, then unset the variable. Return the run id and the state directory that `state-root` names."""
    old_root = tmp_path / "old-root"
    run_id = run_with_root(tmp_path, capsys, monkeypatch, repo, old_root)
    monkeypatch.delenv(ROOT_VARIABLE)
    state = state_of(old_root)
    assert (repo / ".git" / "delegate" / "state-root").read_text() == f"{state}\n"
    return run_id, state


def other_workflow(tmp_path: Path, name: str) -> Path:
    """The shared workflow with its own run branch, outside the repository, so a second run starts next to a run that ended built."""
    path = tmp_path / f"{name}.toml"
    path.write_text(WORKFLOW.replace("run/demo", f"run/{name}"))
    return path


def runs_document() -> dict[str, object]:
    """The document of `delegate runs --local --json`, from inside a run."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert delegate.main(["runs", "--local", "--json"]) == 0
    return json.loads(out.getvalue())


def run_with(adapter: ScriptedAdapter, capsys, *argv: str) -> tuple[int, str, str]:
    adapters.register("scripted", adapter)
    try:
        code = delegate.main(["run", *argv])
    finally:
        adapters.unregister("scripted")
    out, err = capsys.readouterr()
    return code, out, err


def test_a_running_run_in_a_state_directory_outside_the_state_root_is_in_delegate_runs_local_json(tmp_path, capsys, git_identity, monkeypatch):
    repo = make_repo(tmp_path)
    first_id, state = state_outside_the_root(tmp_path, capsys, monkeypatch, repo)
    seen: list[dict[str, object]] = []
    adapter = ScriptedAdapter()
    adapter.on_specialist = lambda request: seen.append(runs_document())

    code, out, err = run_with(adapter, capsys, str(other_workflow(tmp_path, "second")), "--repo", str(repo))

    assert code == 0, err
    second_id = str(read_journal(out)[0]["run_id"])
    assert journal_of(out) == state / "runs" / second_id / "journal.jsonl"  # the journal stays in the state directory
    (document,) = seen
    listed = [(run["run_id"], run["repo"], run["state"]) for run in document["runs"]]
    assert sorted(listed) == sorted([(first_id, repo.name, "built"), (second_id, repo.name, "running")])
    link = default_root() / state.name
    assert link.is_symlink() and link.resolve() == state.resolve()


def test_delegate_runs_lists_each_run_through_the_link_one_time(tmp_path, capsys, git_identity, monkeypatch):
    repo = make_repo(tmp_path)
    first_id, _ = state_outside_the_root(tmp_path, capsys, monkeypatch, repo)
    code, out, err = run_with(ScriptedAdapter(), capsys, str(other_workflow(tmp_path, "second")), "--repo", str(repo))
    assert code == 0, err
    second_id = str(read_journal(out)[0]["run_id"])

    code = delegate.main(["runs"])
    out, err = capsys.readouterr()

    assert (code, err) == (0, "")
    for run_id in (first_id, second_id):
        assert out.count(run_id.rsplit("-", 1)[-1]) == 1, out
    assert "not under the state root" not in out


def test_run_prints_a_note_with_the_link_when_the_state_directory_from_state_root_is_outside_the_state_root(tmp_path, capsys, git_identity, monkeypatch):
    repo = make_repo(tmp_path)
    _, state = state_outside_the_root(tmp_path, capsys, monkeypatch, repo)

    code, _, err = run_with(ScriptedAdapter(), capsys, str(other_workflow(tmp_path, "second")), "--repo", str(repo))

    assert code == 0, err
    link = default_root() / state.name
    assert err.splitlines() == [
        f"delegate run: the state directory {state} comes from {repo / '.git' / 'delegate' / 'state-root'}, and it is outside the state root "
        f"{default_root()}; the link {link} names it, so delegate runs finds its runs"
    ]


def test_run_dry_run_prints_the_link_that_the_run_makes_and_makes_none(tmp_path, capsys, git_identity, monkeypatch):
    repo = make_repo(tmp_path)
    _, state = state_outside_the_root(tmp_path, capsys, monkeypatch, repo)

    code, out, err = run_with(ScriptedAdapter(), capsys, str(repo / "workflow.toml"), "--repo", str(repo), "--dry-run")

    assert code == 0, err
    link = default_root() / state.name
    assert f"state directory {state}" in out.splitlines()
    assert err.splitlines() == [
        f"delegate run: the state directory {state} comes from {repo / '.git' / 'delegate' / 'state-root'}, and it is outside the state root "
        f"{default_root()}; the run makes the link {link} to it, so delegate runs finds its runs"
    ]
    assert not link.exists() and not link.is_symlink()


def test_a_directory_at_the_path_of_the_link_stays_and_the_run_starts_with_a_note_that_gives_the_reason(tmp_path, capsys, git_identity, monkeypatch):
    repo = make_repo(tmp_path)
    _, state = state_outside_the_root(tmp_path, capsys, monkeypatch, repo)
    taken = default_root() / state.name
    taken.mkdir(parents=True)
    (taken / "kept.txt").write_text("kept\n")

    code, out, err = run_with(ScriptedAdapter(), capsys, str(other_workflow(tmp_path, "second")), "--repo", str(repo))

    assert code == 0, err
    second_id = str(read_journal(out)[0]["run_id"])
    assert (state / "runs" / second_id / "journal.jsonl").is_file()
    assert not taken.is_symlink() and [path.name for path in taken.iterdir()] == ["kept.txt"]
    assert err.splitlines() == [
        f"delegate run: the state directory {state} comes from {repo / '.git' / 'delegate' / 'state-root'}, and it is outside the state root "
        f"{default_root()}; no link to it is under the state root: {taken} exists and is not a link to it; "
        "delegate runs shows its runs only from the run index"
    ]


@pytest.mark.parametrize("through_the_link", [False, True], ids=["state-root", "state-root-variable"])
def test_clean_ended_with_the_link_in_place_cleans_each_run_one_time_and_keeps_the_state_directory(
    tmp_path, capsys, git_identity, monkeypatch, through_the_link,
):
    """With the variable set to the root of the link, the state directory of the repository is the path of the link."""
    repo = make_repo(tmp_path)
    first_id, state = state_outside_the_root(tmp_path, capsys, monkeypatch, repo)
    code, out, err = run_with(ScriptedAdapter(), capsys, str(other_workflow(tmp_path, "second")), "--repo", str(repo))
    assert code == 0, err
    second_id = str(read_journal(out)[0]["run_id"])
    link = default_root() / state.name
    if through_the_link:
        monkeypatch.setenv(ROOT_VARIABLE, str(default_root()))

    code = delegate.main(["clean", "--ended", "--repo", str(repo)])
    out, err = capsys.readouterr()

    assert code == 0, err
    assert sorted(line.split(":")[0] for line in out.splitlines()) == sorted([f"run {first_id}", f"run {second_id}"])
    assert all("removed 1 worktree" in line for line in out.splitlines()), out
    assert link.is_symlink() and link.resolve() == state.resolve()
    for run_id in (first_id, second_id):
        assert (state / "runs" / run_id / "journal.jsonl").is_file()
        assert not (state / "worktrees" / run_id).exists()


def test_clean_abandon_through_the_link_ends_the_run_and_keeps_the_state_directory(tmp_path, capsys, git_identity, monkeypatch):
    from delegate.ports.harness import AdapterError

    repo = make_repo(tmp_path)
    _, state = state_outside_the_root(tmp_path, capsys, monkeypatch, repo)
    adapter = ScriptedAdapter()

    def not_logged_in(request):
        raise AdapterError("claude: not logged in")

    adapter.on_specialist = not_logged_in
    code, out, err = run_with(adapter, capsys, str(other_workflow(tmp_path, "second")), "--repo", str(repo))
    assert code == 4, err
    halted_id = str(read_journal(out)[0]["run_id"])
    monkeypatch.setenv(ROOT_VARIABLE, str(default_root()))

    code = delegate.main(["clean", "--abandon", halted_id, "--reason", "not needed", "--repo", str(repo)])
    out, err = capsys.readouterr()

    assert code == 0, err
    assert out.splitlines()[0] == f"run {halted_id}: abandoned: not needed"
    link = default_root() / state.name
    assert link.is_symlink() and link.resolve() == state.resolve()
    events = [json.loads(line) for line in (state / "runs" / halted_id / "journal.jsonl").read_text().splitlines()]
    assert [event["result"] for event in events if event["event"] == "run-end"] == ["abandoned"]


def test_status_with_a_run_id_outside_the_repository_finds_a_run_through_the_link(tmp_path, capsys, git_identity, monkeypatch):
    repo = make_repo(tmp_path)
    state_outside_the_root(tmp_path, capsys, monkeypatch, repo)
    code, out, err = run_with(ScriptedAdapter(), capsys, str(other_workflow(tmp_path, "second")), "--repo", str(repo))
    assert code == 0, err
    second_id = str(read_journal(out)[0]["run_id"])
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)

    code = delegate.main(["status", second_id, "--json"])
    out, err = capsys.readouterr()

    assert code == 0, err
    assert (json.loads(out)["run_id"], json.loads(out)["state"]) == (second_id, "built")
