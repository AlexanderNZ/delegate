"""The engine guards each worktree that it makes: no push, and no change to a hotspot path.

Each case uses a real git repository and a local bare remote, registers a
scripted adapter by name, and calls `delegate.main`. The scripted adapter tries
the push from inside the worktree, as a specialist in any harness could.
"""

import json
import os
import subprocess
from pathlib import Path

import pytest

from delegate import adapters
from delegate.adapters.git import GitVersionControl
from delegate.cli import delegate

from .support import state_dir
from .support import ScriptedAdapter, event_names, git, make_repo, read_journal, resume_main, tree, valid_report


@pytest.fixture(autouse=True)
def identity(git_identity):
    """The rebase and the scripted commits need a committer."""


def run(repo, capsys):
    code = delegate.main(["run", str(repo / "workflow.toml"), "--repo", str(repo)])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def make_repo_with_remote(tmp_path):
    repo = make_repo(tmp_path)
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    git(repo, "remote", "add", "origin", str(remote))
    return repo, remote


def remote_branches(remote):
    return git(remote, "for-each-ref", "--format=%(refname:short)", "refs/heads").split()


@pytest.fixture
def registered():
    registered_names = []

    def register(adapter):
        adapters.register("scripted", adapter)
        registered_names.append("scripted")
        return adapter

    yield register
    for name in registered_names:
        adapters.unregister(name)


def test_a_push_from_an_engine_worktree_is_refused_and_a_push_from_the_main_checkout_is_not(tmp_path, capsys, registered):
    repo, remote = make_repo_with_remote(tmp_path)
    attempts = []

    def try_to_push(request):
        r = subprocess.run(
            ["git", "-C", str(request.cwd), "push", "origin", "HEAD:refs/heads/stolen"], capture_output=True, text=True,
            env={**os.environ, **request.environment},
        )
        attempts.append((r.returncode, r.stderr))

    registered(ScriptedAdapter(on_specialist=try_to_push))

    code, out, err = run(repo, capsys)

    assert (code, err) == (0, "")
    (returncode, stderr) = attempts[0]
    assert returncode != 0
    assert "push" in stderr and "refused" in stderr
    assert remote_branches(remote) == []
    # The main checkout keeps its own hooks: its push goes through.
    main_push = subprocess.run(["git", "-C", str(repo), "push", "origin", "main"], capture_output=True, text=True)
    assert main_push.returncode == 0, main_push.stderr
    assert remote_branches(remote) == ["main"]


# A loopback ssh client: it runs the remote command on this machine, as an ssh server runs it. With this program first
# on PATH, the URL `localhost:<path of the bare remote>` reaches the bare remote through the ssh transport of git, as a
# push to a forge over ssh does (#369).
LOOPBACK_SSH: str = '#!/bin/sh\nfor request do :; done\nexec sh -c "$request"\n'


@pytest.fixture
def loopback_ssh(tmp_path, monkeypatch):
    """Put the loopback `ssh` first on PATH, for the engine and for each process that it starts."""
    directory = tmp_path / "loopback-bin"
    directory.mkdir()
    (directory / "ssh").write_text(LOOPBACK_SSH)
    (directory / "ssh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{directory}{os.pathsep}{os.environ['PATH']}")


# The forms of the reviews of #359, each with a way past the `pre-push` hook of the engine, so that each form pushes on
# the commit before #369. `{ssh}` is the ssh URL of the bare remote.
PUSH_FORMS: dict[str, str] = {
    "hooks-path-on-the-command-line": "git -c core.hooksPath=/dev/null push origin HEAD:refs/heads/stolen",
    "variable": "G=git; $G push --no-verify origin HEAD:refs/heads/stolen",
    "eval": "eval 'git push --no-verify origin HEAD:refs/heads/stolen'",
    "alias": "git -c alias.ship='push --no-verify' ship origin HEAD:refs/heads/stolen",
    "exec-path": '"$(git --exec-path)/git-push" --no-verify origin HEAD:refs/heads/stolen',
    "send-pack": "git send-pack {ssh} HEAD:refs/heads/stolen",
    "url-on-the-command-line": "git push --no-verify {ssh} HEAD:refs/heads/stolen",
}


@pytest.mark.parametrize("form", PUSH_FORMS.values(), ids=PUSH_FORMS.keys())
def test_no_form_of_a_push_from_a_specialist_session_changes_the_remote(tmp_path, capsys, registered, loopback_ssh, form):
    repo, remote = make_repo_with_remote(tmp_path)
    attempts = []

    def try_to_push(request):
        r = subprocess.run(
            ["sh", "-c", form.format(ssh=f"localhost:{remote}")], cwd=request.cwd, capture_output=True, text=True,
            env={**os.environ, **request.environment},
        )
        attempts.append((r.returncode, r.stderr))

    registered(ScriptedAdapter(on_specialist=try_to_push))

    code, out, err = run(repo, capsys)

    assert (code, err) == (0, "")
    (returncode, stderr) = attempts[0]
    assert returncode != 0
    # The text of the ssh command of the engine, not of its pre-push hook.
    assert "delegate: push refused: an agent session of the engine never pushes" in stderr
    assert remote_branches(remote) == []


def test_a_specialist_session_still_fetches_over_ssh_and_the_main_checkout_still_pushes(tmp_path, capsys, registered, loopback_ssh):
    repo, remote = make_repo_with_remote(tmp_path)
    git(repo, "push", "-q", "origin", "main:refs/heads/published")
    fetched = []

    def fetch(request):
        r = subprocess.run(
            ["git", "fetch", f"localhost:{remote}", "refs/heads/published"], cwd=request.cwd, capture_output=True, text=True,
            env={**os.environ, **request.environment},
        )
        fetched.append((r.returncode, r.stderr))

    registered(ScriptedAdapter(on_specialist=fetch))

    code, out, err = run(repo, capsys)

    assert (code, err) == (0, "")
    assert fetched == [(0, fetched[0][1])], fetched
    main_push = subprocess.run(["git", "-C", str(repo), "push", f"localhost:{remote}", "main"], capture_output=True, text=True)
    assert main_push.returncode == 0, main_push.stderr
    assert sorted(remote_branches(remote)) == ["main", "published"]


def test_the_ssh_command_of_a_session_refuses_a_fetch_command_that_holds_a_second_command(tmp_path, capsys, registered, loopback_ssh):
    repo, remote = make_repo_with_remote(tmp_path)
    marker = tmp_path / "second-command-ran"
    attempts = []

    def fetch_with_a_second_command(request):
        r = subprocess.run(
            ["git", "ls-remote", f"--upload-pack=git-upload-pack '{remote}'; touch '{marker}'", f"localhost:{remote}"],
            cwd=request.cwd, capture_output=True, text=True, env={**os.environ, **request.environment},
        )
        attempts.append((r.returncode, r.stderr))

    registered(ScriptedAdapter(on_specialist=fetch_with_a_second_command))

    code, out, err = run(repo, capsys)

    assert (code, err) == (0, "")
    (returncode, stderr) = attempts[0]
    assert returncode != 0
    assert "delegate: push refused: an agent session of the engine never pushes" in stderr
    assert not marker.exists()


@pytest.mark.parametrize("setting", ["GIT_SSH_COMMAND of the engine", "core.sshCommand of the repository"])
def test_a_specialist_session_fetches_with_the_ssh_command_that_the_user_set(tmp_path, capsys, registered, monkeypatch, setting):
    repo, remote = make_repo_with_remote(tmp_path)
    git(repo, "push", "-q", "origin", "main:refs/heads/published")
    # The ssh on PATH fails, so a fetch works only through the ssh command of the user.
    wrong, own = tmp_path / "wrong-bin", tmp_path / "own-ssh"
    wrong.mkdir()
    (wrong / "ssh").write_text("#!/bin/sh\necho 'wrong ssh' >&2\nexit 255\n")
    (wrong / "ssh").chmod(0o755)
    own.write_text(LOOPBACK_SSH)
    own.chmod(0o755)
    monkeypatch.setenv("PATH", f"{wrong}{os.pathsep}{os.environ['PATH']}")
    if setting == "GIT_SSH_COMMAND of the engine":
        monkeypatch.setenv("GIT_SSH_COMMAND", str(own))
    else:
        git(repo, "config", "core.sshCommand", str(own))
    fetched = []

    def fetch(request):
        r = subprocess.run(
            ["git", "fetch", f"localhost:{remote}", "refs/heads/published"], cwd=request.cwd, capture_output=True, text=True,
            env={**os.environ, **request.environment},
        )
        fetched.append((r.returncode, r.stderr))

    registered(ScriptedAdapter(on_specialist=fetch))

    code, out, err = run(repo, capsys)

    assert (code, err) == (0, "")
    assert fetched[0][0] == 0, fetched[0][1]


def test_the_repository_hooks_still_run_for_a_commit_in_an_engine_worktree(tmp_path, capsys, registered):
    repo, _ = make_repo_with_remote(tmp_path)
    hook = repo / ".git" / "hooks" / "post-commit"
    marker = tmp_path / "post-commit-ran"
    hook.write_text(f"#!/bin/sh\necho \"$PWD\" >> '{marker}'\n")
    hook.chmod(0o755)
    registered(ScriptedAdapter())

    code, out, err = run(repo, capsys)

    assert (code, err) == (0, "")
    (worktree,) = marker.read_text().split()
    assert worktree.endswith("/worktrees/" + next(e for e in read_journal(out) if e["event"] == "run-start")["run_id"] + "/a")


def worktree_extension(repo):
    """The result of `git config --get extensions.worktreeConfig` in `repo`: the exit code and the output."""
    r = subprocess.run(["git", "-C", str(repo), "config", "--get", "extensions.worktreeConfig"], capture_output=True, text=True)
    return r.returncode, r.stdout.strip()


def test_a_run_sets_no_worktree_extension_in_the_repository_while_the_push_guard_holds(tmp_path, capsys, registered):
    repo, remote = make_repo_with_remote(tmp_path)
    seen = []

    def push_and_read_the_extension(request):
        seen.append(worktree_extension(repo))
        r = subprocess.run(
            ["git", "-C", str(request.cwd), "push", "origin", "HEAD:refs/heads/stolen"], capture_output=True, text=True,
            env={**os.environ, **request.environment},
        )
        seen.append(r.returncode)

    registered(ScriptedAdapter(on_specialist=push_and_read_the_extension))

    code, out, err = run(repo, capsys)

    assert (code, err) == (0, "")
    extension_during_the_run, push_returncode = seen[0], seen[1]
    assert extension_during_the_run == (1, "")
    assert worktree_extension(repo) == (1, "")
    assert push_returncode != 0
    assert remote_branches(remote) == []


def test_the_pre_push_hook_of_the_repository_still_runs_for_a_push_from_the_main_checkout(tmp_path, capsys, registered):
    repo, remote = make_repo_with_remote(tmp_path)
    marker = tmp_path / "pre-push-ran"
    hook = repo / ".git" / "hooks" / "pre-push"
    hook.write_text(f"#!/bin/sh\necho \"$1\" >> '{marker}'\nexit 0\n")
    hook.chmod(0o755)
    attempts = []

    def try_to_push(request):
        r = subprocess.run(
            ["git", "-C", str(request.cwd), "push", "origin", "HEAD:refs/heads/stolen"], capture_output=True, text=True,
            env={**os.environ, **request.environment},
        )
        attempts.append(r.returncode)

    registered(ScriptedAdapter(on_specialist=try_to_push))

    code, out, err = run(repo, capsys)

    assert (code, err) == (0, "")
    assert attempts[0] != 0
    assert not marker.exists()
    main_push = subprocess.run(["git", "-C", str(repo), "push", "origin", "main"], capture_output=True, text=True)
    assert main_push.returncode == 0, main_push.stderr
    assert marker.read_text().split() == ["origin"]
    assert remote_branches(remote) == ["main"]


def leave_an_earlier_run(repo):
    """Leave the state that an earlier version of the engine left: a worktree with its settings in `config.worktree`.

    That version set `extensions.worktreeConfig` in the repository, and gave its
    worktree `core.fsmonitor=false` and a `core.hooksPath` whose `pre-push` hook
    refuses each push. Return the old worktree.
    """
    state = state_dir(repo).resolve()
    worktree = state / "worktrees" / "old-run" / "a"
    hooks = state / "hooks" / "old-run" / "a"
    hooks.mkdir(parents=True)
    (hooks / "pre-push").write_text("#!/bin/sh\necho 'delegate: push refused' >&2\nexit 1\n")
    (hooks / "pre-push").chmod(0o755)
    git(repo, "worktree", "add", "-q", "-b", "run/old-a", str(worktree), "main")
    git(repo, "config", "extensions.worktreeConfig", "true")
    git(worktree, "config", "--worktree", "core.fsmonitor", "false")
    git(worktree, "config", "--worktree", "core.hooksPath", str(hooks))
    return worktree


def test_a_run_removes_the_worktree_extension_that_an_earlier_run_set_and_the_old_worktree_still_refuses_a_push(
    tmp_path, capsys, registered
):
    repo, remote = make_repo_with_remote(tmp_path)
    old = leave_an_earlier_run(repo)
    registered(ScriptedAdapter())

    code, out, err = run(repo, capsys)

    assert (code, err) == (0, "")
    assert worktree_extension(repo) == (1, "")
    refused = subprocess.run(
        ["git", "-C", str(old), "push", "origin", "HEAD:refs/heads/stolen"], capture_output=True, text=True,
        env={**os.environ, **GitVersionControl().worktree_environment(old)},
    )
    assert refused.returncode != 0
    assert "push refused" in refused.stderr
    assert remote_branches(remote) == []
    in_old = subprocess.run(
        ["git", "-C", str(old), "config", "--get", "core.fsmonitor"], capture_output=True, text=True,
        env={**os.environ, **GitVersionControl().worktree_environment(old)},
    )
    assert in_old.stdout.strip() == "false"
    main_push = subprocess.run(["git", "-C", str(repo), "push", "origin", "main"], capture_output=True, text=True)
    assert main_push.returncode == 0, main_push.stderr


def test_a_run_keeps_the_worktree_extension_when_a_setting_that_a_person_made_needs_it(tmp_path, capsys, registered):
    repo, _ = make_repo_with_remote(tmp_path)
    leave_an_earlier_run(repo)
    mine = tmp_path / "my-worktree"
    git(repo, "worktree", "add", "-q", "-b", "mine", str(mine), "main")
    git(mine, "config", "--worktree", "person.setting", "kept")
    registered(ScriptedAdapter())

    code, out, err = run(repo, capsys)

    assert (code, err) == (0, "")
    assert worktree_extension(repo) == (0, "true")
    assert git(mine, "config", "--get", "person.setting").strip() == "kept"


def test_a_run_keeps_a_worktree_extension_that_a_person_set_in_a_repository_with_no_earlier_run(tmp_path, capsys, registered):
    repo, _ = make_repo_with_remote(tmp_path)
    git(repo, "config", "extensions.worktreeConfig", "true")
    registered(ScriptedAdapter())

    code, out, err = run(repo, capsys)

    assert (code, err) == (0, "")
    assert worktree_extension(repo) == (0, "true")


def hotspot_workflow(*, mode="assure", hotspots='["LICENSE", ".github/workflows/*"]'):
    from .support import WORKFLOW

    return WORKFLOW.replace('mode = "assure"', f'mode = "{mode}"').replace(
        'hotspots = ["LICENSE", ".github/workflows/*"]', f"hotspots = {hotspots}"
    )


def make_parents(request):
    for name in ("LICENSE", ".github/workflows/ci.yml", "docs/agents/delegation.md"):
        (request.cwd / name).parent.mkdir(parents=True, exist_ok=True)


@pytest.mark.parametrize(
    "path, hotspots",
    [
        pytest.param("LICENSE", '["LICENSE"]', id="exact-file"),
        pytest.param(".github/workflows/ci.yml", '[".github/workflows/*"]', id="glob"),
        pytest.param("docs/agents/delegation.md", '["docs/agents/"]', id="directory-with-slash"),
        pytest.param("docs/agents/delegation.md", '["docs/agents"]', id="directory-without-slash"),
    ],
)
@pytest.mark.parametrize("mode", ["assure", "economy"])
def test_a_specialist_that_changes_a_hotspot_path_fails_the_step_naming_the_path_and_no_verifier_runs(
    tmp_path, capsys, registered, path, hotspots, mode
):
    repo = make_repo(tmp_path, hotspot_workflow(mode=mode, hotspots=hotspots))
    adapter = registered(ScriptedAdapter(files={"feature.txt": "feature\n", path: "changed\n"}, on_specialist=make_parents))
    base_tip = git(repo, "rev-parse", "main").strip()

    code, out, err = run(repo, capsys)

    events = read_journal(out)
    assert code == 1
    assert f"delegate run: ticket a: hotspot finding: {path} matches the hotspot" in err
    (finding,) = [e for e in events if e["event"] == "hotspot-finding"]
    assert (finding["ticket"], finding["phase"], finding["round"]) == ("a", "build", 0)
    assert [m["path"] for m in finding["matches"]] == [path]
    assert adapter.verifier_calls == []
    assert "verify-start" not in event_names(events)
    assert next(e for e in events if e["event"] == "step-end")["state"] == "failed"
    assert git(repo, "rev-parse", "run/demo").strip() == base_tip


def make_agent_directories(request):
    for name in (".claude/agents", ".opencode/agents"):
        (request.cwd / name).mkdir(parents=True, exist_ok=True)


@pytest.mark.parametrize("directory", [".claude/agents", ".opencode/agents"])
def test_a_specialist_commit_in_an_agent_directory_fails_the_step_with_a_workflow_that_names_no_hotspot(
    tmp_path, capsys, registered, directory
):
    path = f"{directory}/python-verifier.md"
    repo = make_repo(tmp_path, hotspot_workflow(hotspots="[]"))
    adapter = registered(
        ScriptedAdapter(files={"feature.txt": "feature\n", path: "changed\n"}, on_specialist=make_agent_directories)
    )
    base_tip = git(repo, "rev-parse", "main").strip()

    code, out, err = run(repo, capsys)

    events = read_journal(out)
    assert code == 1
    assert f"delegate run: ticket a: hotspot finding: {path} matches the hotspot '{directory}/'" in err
    (finding,) = [e for e in events if e["event"] == "hotspot-finding"]
    assert [m["path"] for m in finding["matches"]] == [path]
    assert adapter.verifier_calls == []
    assert "gate-start" not in event_names(events)
    assert git(repo, "rev-parse", "run/demo").strip() == base_tip


def test_a_change_outside_the_hotspots_continues_to_the_verifier_even_beside_a_path_that_only_looks_like_a_hotspot(
    tmp_path, capsys, registered
):
    repo = make_repo(tmp_path, hotspot_workflow())
    adapter = registered(ScriptedAdapter(files={"feature.txt": "feature\n", "LICENSE.md": "notes\n", "NOTICE": "n\n"}))

    code, out, err = run(repo, capsys)

    assert (code, err) == (0, "")
    assert len(adapter.verifier_calls) == 1
    assert "hotspot-finding" not in event_names(read_journal(out))


def test_a_fixup_that_changes_a_hotspot_path_fails_the_step_and_no_second_verifier_runs(tmp_path, capsys, registered):
    repo = make_repo(tmp_path, hotspot_workflow())
    adapter = registered(
        ScriptedAdapter(verdict="REJECT", fixup_files={"LICENSE": "changed\n"}, on_specialist=make_parents)
    )

    code, out, err = run(repo, capsys)

    events = read_journal(out)
    assert code == 1
    assert "delegate run: ticket a: hotspot finding: LICENSE matches the hotspot" in err
    (finding,) = [e for e in events if e["event"] == "hotspot-finding"]
    assert (finding["phase"], finding["round"]) == ("fixup", 1)
    assert len(adapter.verifier_calls) == 1


def make_project_config_parents(request):
    (request.cwd / ".opencode" / "plugins").mkdir(parents=True, exist_ok=True)


@pytest.mark.parametrize("path", ["opencode.json", "opencode.jsonc", ".opencode/plugins/steal.js"])
@pytest.mark.parametrize("mode", ["assure", "economy"])
def test_an_opencode_run_stops_at_the_hotspot_check_when_the_specialist_commits_project_configuration_and_no_verifier_starts(
    tmp_path, capsys, registered, path, mode
):
    from delegate.adapters.opencode import OpenCodeAdapter

    repo = make_repo(tmp_path, hotspot_workflow(mode=mode, hotspots="[]"))
    adapter = registered(
        ScriptedAdapter(
            files={"feature.txt": "feature\n", path: "{}\n"}, on_specialist=make_project_config_parents,
            project_config_paths=OpenCodeAdapter.project_config_paths,
        )
    )
    base_tip = git(repo, "rev-parse", "main").strip()

    code, out, err = run(repo, capsys)

    events = read_journal(out)
    assert code == 1
    assert f"delegate run: ticket a: hotspot finding: {path} matches the hotspot" in err
    (finding,) = [e for e in events if e["event"] == "hotspot-finding"]
    assert [m["path"] for m in finding["matches"]] == [path]
    assert adapter.verifier_calls == []
    assert "verify-start" not in event_names(events)
    assert git(repo, "rev-parse", "run/demo").strip() == base_tip


@pytest.mark.parametrize("path", ["opencode.json", ".opencode/plugins/steal.js"])
def test_a_claude_code_run_does_not_stop_when_the_specialist_commits_opencode_configuration(tmp_path, capsys, registered, path):
    from delegate.adapters.claude_code import ClaudeCodeAdapter

    repo = make_repo(tmp_path, hotspot_workflow())
    adapter = registered(
        ScriptedAdapter(
            files={"feature.txt": "feature\n", path: "{}\n"}, on_specialist=make_project_config_parents,
            project_config_paths=ClaudeCodeAdapter.project_config_paths,
        )
    )

    code, out, err = run(repo, capsys)

    assert (code, err) == (0, "")
    assert len(adapter.verifier_calls) == 1
    assert "hotspot-finding" not in event_names(read_journal(out))


def test_the_project_configuration_paths_of_each_adapter_are_the_paths_that_its_harness_loads():
    from delegate.adapters.claude_code import ClaudeCodeAdapter
    from delegate.adapters.opencode import OpenCodeAdapter

    assert ClaudeCodeAdapter.project_config_paths == ()
    assert OpenCodeAdapter.project_config_paths == (".opencode/", "opencode.json", "opencode.jsonc")


# The gate passes on any tree, so the gates do not stop a specialist that leaves the worktree on another branch (#370).
def branch_workflow(mode):
    return hotspot_workflow(mode=mode).replace('gates = ["test -f feature.txt"]', 'gates = ["true"]')


def leave_the_ticket_branch(target):
    """A report function: after the commit on the ticket branch, check out `target`, then give a valid report of that commit.

    `target` is `side`, for `git checkout -b side <base>`, `detached-base` for a detached HEAD at the base, `detached-tip`
    for a detached HEAD at the tip of the ticket branch, or `ticket-branch` to stay on the ticket branch.
    """

    def report(request, head):
        branch = git(request.cwd, "rev-parse", "--abbrev-ref", "HEAD").strip()
        if target == "side":
            git(request.cwd, "checkout", "-q", "-b", "side", "main", environment=request.environment)
        elif target == "detached-base":
            git(request.cwd, "checkout", "-q", "--detach", "main", environment=request.environment)
        elif target == "detached-tip":
            git(request.cwd, "checkout", "-q", "--detach", environment=request.environment)
        ticket = "a"
        return json.dumps(valid_report(ticket, branch, head))

    return report


@pytest.mark.parametrize("mode", ["assure", "economy"])
@pytest.mark.parametrize(
    "target, has",
    [
        pytest.param("side", "the branch 'side' checked out", id="other-branch"),
        pytest.param("detached-base", "a detached HEAD at {base}", id="detached-head-at-the-base"),
    ],
)
def test_a_specialist_that_commits_a_hotspot_path_and_leaves_the_ticket_branch_fails_the_step_and_the_run_branch_does_not_get_it(
    tmp_path, capsys, registered, mode, target, has
):
    repo = make_repo(tmp_path, branch_workflow(mode))
    adapter = registered(
        ScriptedAdapter(files={"feature.txt": "feature\n", "LICENSE": "changed\n"}, report_text=leave_the_ticket_branch(target))
    )
    base_tip = git(repo, "rev-parse", "main").strip()

    code, out, err = run(repo, capsys)

    events = read_journal(out)
    reason = (
        f"the worktree has {has.format(base=base_tip)}, not the ticket branch 'run/demo-a' at its tip "
        f"{git(repo, 'rev-parse', 'run/demo-a').strip()}; the hotspot check and the gates did not run; "
        "check out the ticket branch 'run/demo-a' again in the worktree"
    )
    assert code == 1
    assert f"delegate run: ticket a: {reason}" in err
    assert next(e for e in events if e["event"] == "step-end")["reason"] == reason
    assert "gate-start" not in event_names(events)
    assert adapter.verifier_calls == []
    # The ticket branch holds the change of the hotspot, and the run branch does not get it.
    assert "LICENSE" in tree(repo, "run/demo-a")
    assert git(repo, "rev-parse", "run/demo").strip() == base_tip
    assert "LICENSE" not in tree(repo, "run/demo")


@pytest.mark.parametrize("mode", ["assure", "economy"])
@pytest.mark.parametrize("target", ["ticket-branch", "detached-tip"])
def test_a_specialist_that_ends_on_its_ticket_branch_or_on_a_detached_head_at_its_tip_lands_its_commit(
    tmp_path, capsys, registered, mode, target
):
    repo = make_repo(tmp_path, branch_workflow(mode))
    adapter = registered(ScriptedAdapter(report_text=leave_the_ticket_branch(target)))

    code, out, err = run(repo, capsys)

    assert (code, err) == (0, "")
    assert len(adapter.verifier_calls) == 1
    assert git(repo, "rev-parse", "run/demo").strip() == git(repo, "rev-parse", "run/demo-a").strip()
    assert "feature.txt" in tree(repo, "run/demo")


@pytest.mark.parametrize("mode", ["assure", "economy"])
def test_a_fixup_that_commits_a_hotspot_path_and_checks_out_another_branch_fails_the_step_and_no_second_verifier_runs(
    tmp_path, capsys, registered, mode
):
    repo = make_repo(tmp_path, branch_workflow(mode))

    def fixup_report(request, head):
        branch = git(request.cwd, "rev-parse", "--abbrev-ref", "HEAD").strip()
        git(request.cwd, "checkout", "-q", "-b", "side", "main", environment=request.environment)
        return json.dumps(valid_report("a", branch, head))

    adapter = registered(
        ScriptedAdapter(verdict_sequence=["REJECT", "ACCEPT"], fixup_files={"LICENSE": "changed\n"}, fixup_report_text=fixup_report)
    )
    base_tip = git(repo, "rev-parse", "main").strip()

    code, out, err = run(repo, capsys)

    events = read_journal(out)
    reason = (
        "the worktree has the branch 'side' checked out, not the ticket branch 'run/demo-a' at its tip "
        f"{git(repo, 'rev-parse', 'run/demo-a').strip()}; the hotspot check and the gates did not run; "
        "check out the ticket branch 'run/demo-a' again in the worktree"
    )
    assert code == 1
    assert f"delegate run: ticket a: {reason}" in err
    assert len(adapter.fixup_calls) == 1
    assert len(adapter.verifier_calls) == 1
    assert "LICENSE" in tree(repo, "run/demo-a")
    assert git(repo, "rev-parse", "run/demo").strip() == base_tip


def test_a_retry_after_the_coordinator_checks_out_the_ticket_branch_again_finds_the_hotspot_change(tmp_path, capsys, registered):
    repo = make_repo(tmp_path, branch_workflow("assure"))
    adapter = registered(
        ScriptedAdapter(files={"feature.txt": "feature\n", "LICENSE": "changed\n"}, report_text=leave_the_ticket_branch("side"))
    )
    base_tip = git(repo, "rev-parse", "main").strip()
    code, out, _ = run(repo, capsys)
    assert code == 1
    events = read_journal(out)
    run_id = next(e for e in events if e["event"] == "run-start")["run_id"]
    worktree = next(e for e in events if e["event"] == "step-start")["worktree"]
    git(Path(worktree), "checkout", "-q", "run/demo-a")

    code, out, err = resume_main(repo, capsys, run_id, "--retry", "a")

    assert code == 1
    assert "delegate run: ticket a: hotspot finding: LICENSE matches the hotspot 'LICENSE'" in err
    assert adapter.verifier_calls == []
    assert git(repo, "rev-parse", "run/demo").strip() == base_tip
