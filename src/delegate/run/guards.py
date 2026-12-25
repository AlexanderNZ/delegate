"""Guards that hold in every harness: no push from a worktree, no change to a hotspot path, and no change by a verifier.

The guards use version control only, through the version-control port, so they
hold when a harness has no hook or permission system of its own, or when a
headless run skips it.

The push guard sets the hooks directory of one worktree, and of no other checkout.
The directory that it names holds a `pre-push` hook that
refuses every push, and a wrapper for each other hook of the repository, so
those hooks still run in the worktree. It does not stop a push with the
`--no-verify` option, which skips every `pre-push` hook. The hook is a first
line, and so is the push guard of the harness (#369, ADR 0010).

The push guard also sends each push from the worktree to an address that
refuses it (`refuse_pushes` of the port), and it writes an ssh command, `ssh` in
the same directory, that connects only to fetch. `push_guard_environment` gives
the entry that makes each git process of an agent session use that command. So
a push over ssh stops in the ssh command, whatever the spelling of the git
command, the destination and the repository: `--no-verify`, a hooks setting on
the command line, `git send-pack` and `git-push` from the exec path do not
change it. A process can still remove the entry from its own environment, and
the ADR names this limit.

The hotspot guard compares the changed paths of a worktree with the hotspot
patterns of the stack. A pattern that ends with `/` names a directory and
matches every path below it. Any other pattern is matched against the whole
path with `fnmatch` rules, where `*` also matches `/`, and a pattern that names
a directory also matches every path below it.

The worktree invariant compares a snapshot of a worktree before and after a
verifier run. A snapshot holds the HEAD commit and, for each path that
the worktree has changed, the status code and a hash of the content of the file. So a
verifier that commits, that adds or deletes a file, or that rewrites a file that
was already changed or untracked, makes the snapshots differ. A file that the
repository ignores is not in the snapshot.
"""

from __future__ import annotations

import fnmatch
import hashlib
import os
import shlex
import shutil
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from ..ports.vcs import VcsError, VersionControl

PRE_PUSH_HOOK: str = """\
#!/bin/sh
echo "delegate: push refused: an engine worktree never pushes; the coordinator pushes" >&2
exit 1
"""


# The name of the ssh command in the hooks directory of a worktree. Git reads the variant of an ssh command from the
# last part of its path, and `ssh` gives the options of OpenSSH, so the command takes the arguments that ssh takes.
SSH_COMMAND_NAME: str = "ssh"

# The ssh command of `install_push_guard`. Its last argument is the remote command. It runs ssh only for a remote
# command that fetches: `git-upload-pack` or `git-upload-archive`, with the path of the repository in single quotes, as
# git writes it. It refuses a remote command with a separator, a substitution, a redirection or a new line, so that no
# second command can follow. It runs the ssh command that git runs for the engine: `{command}` (the `GIT_SSH_COMMAND` of
# the engine), else `core.sshCommand`, else `GIT_SSH`, else ssh.
_SSH_COMMAND: str = """\
#!/bin/sh
# delegate (#369): the ssh command of each agent session of a ticket. It connects only to fetch.
for request do :; done
case $request in
*[';&|$`<>()']*|*'
'*) ;;
"git-upload-pack '"*|"git upload-pack '"*|"git-upload-archive '"*|"git upload-archive '"*)
    command={command}
    [ -n "$command" ] || command=$(git config --get core.sshCommand) || command=
    [ -n "$command" ] && exec sh -c "$command \\"\\$@\\"" "$command" "$@"
    exec "${{GIT_SSH:-ssh}}" "$@" ;;
esac
echo "delegate: push refused: an agent session of the engine never pushes; the coordinator pushes" >&2
exit 1
"""


class GuardError(Exception):
    """A guard cannot be installed or checked. The message names the input at fault."""


class InvariantViolation(Exception):
    """A verifier changed the real worktree. The message names the worktree and each change."""

    def __init__(self, message: str, worktree: Path, head_before: str, head_after: str, changes: list[str]) -> None:
        super().__init__(message)
        self.worktree = worktree
        self.head_before = head_before
        self.head_after = head_after
        self.changes = changes


@dataclass(frozen=True)
class WorktreeSnapshot:
    """The HEAD commit of a worktree and the state of each path that the worktree has changed."""

    worktree: Path
    head: str
    paths: dict[str, str]

    def to_record(self) -> dict[str, object]:
        """The snapshot as the journal holds it in `verify-start`: the HEAD and the state of each path."""
        return {"head": self.head, "paths": dict(self.paths)}

    @classmethod
    def from_record(cls, worktree: Path, record: dict[str, object]) -> WorktreeSnapshot:
        """The snapshot that `to_record` made, for `worktree`."""
        paths = record["paths"]
        assert isinstance(paths, dict)
        return cls(worktree, str(record["head"]), {str(path): str(state) for path, state in paths.items()})


@dataclass(frozen=True)
class HotspotMatch:
    """A changed path and the hotspot pattern that it matches."""

    path: str
    pattern: str


@contextmanager
def _vcs_errors() -> Iterator[None]:
    """Turn a failure of the version-control port into a GuardError that names the directory where the command ran."""
    try:
        yield
    except VcsError as error:
        if error.operation is None or error.directory is None:
            raise GuardError(str(error)) from None
        raise GuardError(f"{error.operation} failed in {error.directory}: {error.cause}") from None


def install_push_guard(vcs: VersionControl, repo: Path, worktree: Path, hooks_dir: Path) -> None:
    """Make every push from `worktree` fail, and leave the main checkout and the other worktrees alone.

    `hooks_dir` is a directory that the engine owns, one for each worktree. It
    is made again on each call, so a second call (a resume) gives the same state.
    """
    # The hooks that the worktree used before: the repository's own, or the host's.
    with _vcs_errors():
        inherited = vcs.hooks_directory(worktree)
    if hooks_dir.exists():
        shutil.rmtree(hooks_dir)
    hooks_dir.mkdir(parents=True)
    if inherited.is_dir():
        for hook in sorted(inherited.iterdir()):
            if hook.name != "pre-push" and not hook.name.endswith(".sample") and hook.is_file() and os.access(hook, os.X_OK):
                wrapper = hooks_dir / hook.name
                wrapper.write_text(f"#!/bin/sh\nexec {shlex.quote(str(hook.resolve()))} \"$@\"\n")
                wrapper.chmod(0o755)
    pre_push = hooks_dir / "pre-push"
    pre_push.write_text(PRE_PUSH_HOOK)
    pre_push.chmod(0o755)
    ssh = hooks_dir / SSH_COMMAND_NAME
    ssh.write_text(_SSH_COMMAND.format(command=shlex.quote(os.environ.get("GIT_SSH_COMMAND", ""))))
    ssh.chmod(0o755)
    with _vcs_errors():
        vcs.use_hooks_directory(repo, worktree, hooks_dir)
        vcs.refuse_pushes(repo, worktree)


def push_guard_environment(hooks_dir: Path) -> dict[str, str]:
    """The environment entry that makes each git process of an agent session use the ssh command of `install_push_guard` (#369).

    The entry holds in each repository, not only in the worktree, so a push over ssh from the main checkout stops too.
    A process that does not get the entry, for example a gate, uses the ssh command of the engine.
    """
    return {"GIT_SSH_COMMAND": shlex.quote(str(hooks_dir / SSH_COMMAND_NAME))}


def _matches(path: str, pattern: str) -> bool:
    directory = pattern.rstrip("/")
    if pattern.endswith("/"):
        return path.startswith(directory + "/")
    return fnmatch.fnmatchcase(path, pattern) or path.startswith(directory + "/")


def changed_paths(vcs: VersionControl, worktree: Path, since: str, *, merge_base: bool) -> list[str]:
    """The paths that differ between `since` and the HEAD of the worktree, a rename counted as its old and its new path.

    With `merge_base` the comparison starts at the merge base of `since` and
    HEAD, so a `since` that moved on does not count. Raise GuardError when the version-control port fails.
    """
    with _vcs_errors():
        return vcs.changed_paths(worktree, since, from_merge_base=merge_base)


def hotspot_matches(paths: Sequence[str], patterns: Sequence[str]) -> list[HotspotMatch]:
    """Each path that matches a hotspot pattern, with the first pattern that it matches, in the order of `paths`."""
    found: list[HotspotMatch] = []
    for path in paths:
        pattern = next((p for p in patterns if _matches(path, p)), None)
        if pattern is not None:
            found.append(HotspotMatch(path, pattern))
    return found


def snapshot_worktree(vcs: VersionControl, worktree: Path) -> WorktreeSnapshot:
    """Record the HEAD and the changed paths of `worktree`, from one read (#348). Raise GuardError when the version-control port fails."""
    with _vcs_errors():
        state = vcs.worktree_state(worktree)
    head, changes = state.head, state.changes
    paths: dict[str, str] = {}
    for change in changes:
        file = worktree / change.path
        content = hashlib.sha1(file.read_bytes()).hexdigest() if file.is_file() else "none"
        paths[change.path] = f"{change.code} {content}"
    return WorktreeSnapshot(worktree, head, paths)


def _change(name: str, before: str | None, after: str | None) -> str:
    """One line for a path whose state differs: its status code before and after, or that its content changed."""
    code_before, code_after = ((state or "")[:2].strip() or "clean" for state in (before, after))
    if before is not None and after is not None and code_before == code_after:
        return f"{name}: content changed (status {code_after})"
    return f"{name}: status {code_before} -> {code_after}"


def check_worktree_unchanged(vcs: VersionControl, before: WorktreeSnapshot) -> WorktreeSnapshot:
    """Raise InvariantViolation, which names each change, when the worktree differs from the snapshot `before`. Else return the new snapshot."""
    after = snapshot_worktree(vcs, before.worktree)
    changes = [
        _change(name, before.paths.get(name), after.paths.get(name))
        for name in sorted({*before.paths, *after.paths})
        if before.paths.get(name) != after.paths.get(name)
    ]
    if after.head == before.head and not changes:
        return after
    parts = list(changes)
    if after.head != before.head:
        with _vcs_errors():
            moved = vcs.changed_paths(before.worktree, before.head, after.head)
        changes = [f"{path}: changed between the two HEAD commits" for path in moved] + changes
        parts = [f"HEAD moved from {before.head} to {after.head}", *changes]
    raise InvariantViolation(
        f"the verifier changed the real worktree {before.worktree}: " + "; ".join(parts),
        before.worktree, before.head, after.head, changes,
    )
