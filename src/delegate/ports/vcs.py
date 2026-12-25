"""The version-control port: the interface that the engine drives to keep the work of a run.

The engine speaks of branches, commits, worktrees and rebases. It never names a
command of the tool that keeps them. An adapter in `delegate.adapters`
implements the interface, and the command-line driver hands it to the engine.
A test passes the real adapter on a temporary repository, or any object with
the same methods.

A `ref` is the name of a branch or the id of a commit. A `repo` is the path of
the main checkout, or of any directory inside it. A `worktree` is the path of
a working directory that the port made with `ensure_worktree`.

Every operation that fails raises `VcsError`. The message gives the cause.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable

# The three outcomes of a rebase.
REBASED: str = "rebased"
CONFLICT: str = "conflict"
FAILED: str = "failed"
REBASE_STATUSES: tuple[str, ...] = (REBASED, CONFLICT, FAILED)


class VcsError(RuntimeError):
    """An operation of the port failed. The message names the operation and the cause.

    A backend that runs a command also gives the parts of the message: the command
    (`operation`), the directory where it ran (`directory`) and the reason (`cause`).
    A caller that must name the directory in its own message reads them.
    """

    def __init__(
        self, message: str, *, operation: str | None = None, directory: Path | None = None, cause: str | None = None
    ) -> None:
        super().__init__(message)
        self.operation = operation
        self.directory = directory
        self.cause = cause


@dataclass(frozen=True)
class Commit:
    """One commit: its id and the first line of its message."""

    id: str
    subject: str


@dataclass(frozen=True)
class PathChange:
    """One path of a checkout that differs from its newest commit, and how it differs.

    `code` is the two-letter state of the path: the first letter is the state in
    the staging area, the second is the state in the working directory, and a
    space means no change there. `??` is a path that no commit holds.
    """

    code: str
    path: str


@dataclass(frozen=True)
class WorktreeState:
    """The commit that a worktree has checked out, and each path that differs from it, read at one moment (#348).

    `branch` is the name of the branch that the worktree has checked out, or None for a detached HEAD (#370).
    """

    head: str
    changes: list[PathChange]
    branch: str | None = None


@dataclass(frozen=True)
class RebaseResult:
    """What a rebase gave back. `status` is one of REBASE_STATUSES.

    `conflicts` holds the paths that the two sides changed in different ways, and
    it is not empty only for `CONFLICT`. `detail` holds the reason when the
    rebase did not start or did not end, and it is empty for `REBASED`.
    A rebase that stops is undone: the branch and the worktree hold the state
    from before the rebase.
    """

    status: str
    conflicts: tuple[str, ...] = ()
    detail: str = ""

    def __post_init__(self) -> None:
        if self.status not in REBASE_STATUSES:
            raise ValueError(f"rebase status {self.status!r} is not one of: {', '.join(REBASE_STATUSES)}")


@runtime_checkable
class VersionControl(Protocol):
    """The interface of a version-control adapter."""

    def repository_root(self, path: Path) -> Path:
        """The top directory of the checkout that holds `path`."""
        ...

    def shared_data_directory(self, path: Path) -> Path:
        """The absolute path of the directory that the main checkout and all its worktrees share.

        The engine keeps its state beside the data of the repository, so that a
        worktree and the main checkout find the same state.
        """
        ...

    def repository_paths(self, path: Path) -> tuple[Path, Path]:
        """The top directory of the checkout that holds `path`, and the shared data directory, from one look-up.

        The two values are those of `repository_root` and `shared_data_directory`. A command looks them up one time (#239).
        """
        ...

    def branch_exists(self, repo: Path, branch: str) -> bool:
        """Tell whether a branch of that name exists. A tag of that name does not count."""
        ...

    def branch_tips(self, repo: Path) -> dict[str, str]:
        """Each local branch with the id of its newest commit, from one read (#347). A tag does not count.

        A check of many branches reads them here one time, and does not ask `branch_exists` for each branch.
        """
        ...

    def branches_held_by(self, repo: Path, holder: str) -> frozenset[str]:
        """The local branches whose newest commit the branch `holder` holds, from one read (#347). `holder` holds itself.

        Raise VcsError when there is no branch `holder`.
        """
        ...

    def default_branch(self, repo: Path) -> str | None:
        """The name of the default branch of the repository (#267), or None when it has none.

        The default branch is the local branch that the default branch of the remote names. When the repository
        records no such name, it is the branch that the main checkout holds. Return None when the local branch that
        the remote names does not exist, or when the main checkout holds no branch.
        """
        ...

    def create_branch(self, repo: Path, branch: str, start: str) -> None:
        """Make the branch `branch` at `start`, with no checkout. Raise VcsError when the branch exists."""
        ...

    def branch_tip(self, repo: Path, branch: str) -> str:
        """The id of the newest commit of the branch. Raise VcsError when there is no such branch."""
        ...

    def commit_of(self, path: Path, ref: str) -> str:
        """The id of the commit that `ref` names. Raise VcsError when it names no commit."""
        ...

    def head_commit(self, worktree: Path) -> str:
        """The id of the commit that the worktree has checked out."""
        ...

    def ensure_worktree(self, repo: Path, worktree: Path, branch: str, start: str) -> None:
        """Make a worktree at `worktree` with `branch` checked out, or reuse the one that is there.

        A branch that does not exist starts at `start`. A worktree that a killed
        run left is reused as it is, except that a rebase which the kill stopped
        is undone. The worktree starts no background watcher of the file system,
        and the setting that stops one holds for this worktree only.
        Raise VcsError when `worktree` holds another branch.
        """
        ...

    def remove_worktree(self, repo: Path, worktree: Path) -> None:
        """Remove the worktree, its directory whatever it holds, and the settings that the port made for it. The branch stays."""
        ...

    def delete_branch(self, repo: Path, branch: str, holder: str) -> bool:
        """Delete the branch `branch` when the branch `holder` holds its newest commit, with the safe delete of the tool.

        Return True when the branch went. Return False, and keep the branch as
        it was, when `holder` does not hold its newest commit. The commits of a
        branch that the port deletes are never lost. Raise VcsError when the
        tool refuses the delete for another cause, for example a branch that a
        worktree has checked out.
        """
        ...

    def discard_branch(self, repo: Path, branch: str) -> None:
        """Delete the branch `branch` whatever it holds: the commits that no other branch holds are lost (#201).

        The abandon of a run uses it for the branches of a run that the owner ended. Raise VcsError when the
        branch does not exist, or when the tool refuses the delete, for example a branch that a worktree has checked out.
        """
        ...

    def discard_branches(self, repo: Path, branches: Sequence[str]) -> None:
        """Delete each branch of `branches` whatever it holds, with one call of the tool (#347). Do nothing for no branch.

        Raise VcsError when the tool refuses to delete one of them. The tool then deletes the others: a caller that
        needs to know which branch stayed reads the branches again.
        """
        ...

    def prune_worktrees(self, repo: Path) -> None:
        """Remove the records of the worktrees whose directory does not exist. A worktree whose directory exists stays."""
        ...

    def rebase_onto(self, worktree: Path, onto: str) -> RebaseResult:
        """Put the commits of the worktree's branch on top of `onto`.

        A conflict or a refusal gives a result, not an error, and leaves the
        worktree as it was before.
        """
        ...

    def commits_since(self, path: Path, since: str, until: str | None = None) -> list[Commit]:
        """The commits that `until` holds and `since` does not, newest first.

        `until` is the commit that `path` has checked out when it is None.
        """
        ...

    def changed_paths(
        self, path: Path, since: str, until: str | None = None, *, from_merge_base: bool = False, follow_renames: bool = False
    ) -> list[str]:
        """The paths whose content differs between `since` and `until`, in the order of their names.

        `until` is the commit that `path` has checked out when it is None. With
        `from_merge_base` the comparison starts at the newest commit that both
        hold, so the work that `since` gained on its own does not count. A
        renamed path counts as its old name and its new name. With
        `follow_renames` it counts as its new name only. Raise VcsError when a
        name is no commit.
        """
        ...

    def diff_text(self, path: Path, since: str, until: str, *, from_merge_base: bool = False) -> str:
        """The text of the changes between `since` and `until`, as a reader sees them, exactly as the tool wrote it.

        `from_merge_base` is as in `changed_paths`. The text is empty when
        nothing differs. Raise VcsError when a name is no commit.
        """
        ...

    def diff_stat(self, path: Path, since: str, until: str, *, from_merge_base: bool = False) -> str:
        """The summary of the changes between `since` and `until`: one line for each changed path with its count of changed lines (#292).

        `from_merge_base` is as in `changed_paths`. The summary is the stat of the tool, exactly as the tool wrote it, and it is
        empty when nothing differs. Raise VcsError when a name is no commit.
        """
        ...

    def uncommitted_changes(self, worktree: Path) -> list[PathChange]:
        """Each path of the worktree that differs from its newest commit, one entry for each file.

        A new file in a new directory is listed as a file. A path that the
        repository ignores is not listed. A rename is two entries. The order is
        the order of the paths.
        """
        ...

    def worktree_state(self, worktree: Path) -> WorktreeState:
        """The id of the commit that the worktree has checked out, its uncommitted changes and its branch, from one read (#348).

        The first two values are those of `head_commit` and `uncommitted_changes`. A caller that needs both asks here, and a
        backend that starts a process for each read starts one. The branch is None for a detached HEAD (#370). Raise
        VcsError when the worktree has no commit.
        """
        ...

    def restore_tracked(self, worktree: Path) -> None:
        """Put each tracked path of the worktree, and the index, back to the commit that the worktree has checked out.

        A path that the commit does not hold and that is not staged stays as it is, and so does a path that the
        repository ignores. HEAD does not move.
        """
        ...

    def hooks_directory(self, worktree: Path) -> Path:
        """The absolute path of the directory whose hooks run for the worktree."""
        ...

    def use_hooks_directory(self, repo: Path, worktree: Path, hooks: Path) -> None:
        """Keep the setting that makes the hooks in the directory `hooks` run for `worktree`, and for no other checkout of the repository.

        The port writes the setting to a file of the worktree and not to the configuration of the repository. It takes
        effect for a process that gets `worktree_environment(worktree)`.
        """
        ...

    def refuse_pushes(self, repo: Path, worktree: Path) -> None:
        """Keep the setting that sends each push from `worktree` to an address that refuses it, and for no other checkout (#369).

        The setting holds for each spelling of the push command, and for a destination that the command names, because
        the tool applies it to each push address. The port writes the setting to the same file of the worktree as
        `use_hooks_directory`, and it takes effect for a process that gets `worktree_environment(worktree)`.
        """
        ...

    def worktree_environment(self, worktree: Path) -> dict[str, str]:
        """The environment entries that make the settings of `worktree` hold for a process that the engine starts for it (#221).

        A process that gets the entries, added to the environment of the engine, reads the settings of the worktree:
        no watcher of the file system, and the hooks of `use_hooks_directory`. A process in another checkout reads
        none of them. The entries go after the entries of the same kind that the environment of the engine holds, and
        they do not replace them. The port writes nothing to the configuration of the repository. Raise VcsError when
        the environment of the engine holds an entry of this kind that the tool cannot read.
        """
        ...

    def is_ancestor(self, repo: Path, ancestor: str, descendant: str) -> bool:
        """Tell whether the commit `descendant` holds the commit `ancestor`. A commit holds itself."""
        ...

    def fast_forward_branch(self, repo: Path, branch: str, to_commit: str, tip: str | None = None) -> bool:
        """Move the branch to `to_commit` when the branch holds only commits that `to_commit` holds.

        Return True when the branch moved. Return False, and leave the branch
        where it is, when it holds a commit that `to_commit` does not hold, or
        when `to_commit` names no commit.
        Raise VcsError when there is no such branch.

        `tip` is the id of the newest commit of the branch, when the caller read it already (#239). The port then does
        not read it again, and moves the branch only while the branch is at `tip`: raise VcsError when it is not.
        """
        ...

    def make_verifier_copy(self, repo: Path, copy: Path, branch: str, base: str, *, tip: str | None = None) -> None:
        """Make a self-contained copy of the repository at `copy`, with `branch` checked out and `base` at its place.

        The copy has its own data and no link to `repo`, so that its user can
        break it and cannot reach `repo` through it. The copy shares no file with
        `repo`, also no object file, so a write in place to a file of the copy
        does not change `repo` (#371). The copy starts no background watcher of
        the file system.

        Each call makes a new copy, also for a later round of the same ticket: a copy that lives from round to round
        could show content that `repo` does not hold (#349). `copy` is absent when it is called.

        `tip` is the id of the newest commit of `branch` in `repo`, when the caller read it already. The copy then holds
        `tip` on `branch`, also when the branch moved after the read, so the caller knows the commit that the user of the
        copy sees. With None the copy holds the newest commit of `branch`.
        """
        ...

    def make_scratch_repository(self, path: Path) -> None:
        """Make `path` a new repository with one commit (#219), for a session that needs a working directory and no work.

        The commit holds no file, and it needs no identity of the user. The repository has no remote and no link to
        another repository, and it starts no background watcher of the file system. `path` is empty or absent when it is
        called. A failure leaves nothing behind that the call made.
        """
        ...

    def stop_file_watcher(self, path: Path) -> None:
        """Stop the background watcher of the file system for the checkout at `path`, before its directory goes.

        A watcher outlives its directory. This is a clean-up and it is quiet:
        nothing to stop, or a path that is no checkout, is not an error.
        """
        ...
