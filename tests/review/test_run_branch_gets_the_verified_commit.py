"""The run branch moves only to the commit that the verifier copy held (#348, review of the speed stack).

#348 gave the HEAD of the worktree from the gates to the verify phase. The verifier copy is made from the ticket branch,
so a specialist that left its worktree on another branch, with more commits, made the run branch move to work that no
verifier saw. Since #370 the engine checks the branch of the worktree after the session: a worktree on another branch
fails the step before the hotspot check, the gates and the verifier, so the run branch moves to no commit of the step. The
case calls `delegate run` against a real temporary git repository with the scripted adapter.
"""

from __future__ import annotations

import json

from ..support import git, make_repo, read_journal, run_main, valid_report


def test_a_specialist_that_leaves_its_worktree_on_another_branch_moves_the_run_branch_to_no_commit(tmp_path, scripted, capsys):
    repo = make_repo(tmp_path)
    base_tip = git(repo, "rev-parse", "main").strip()

    def side_branch(request) -> None:
        # The specialist commits on its branch and then moves its worktree to another branch. The adapter then commits
        # its files on that other branch, so the HEAD of the worktree holds a commit that the ticket branch does not hold.
        (request.cwd / "feature.txt").write_text("feature\n")
        git(request.cwd, "add", "-A", environment=request.environment)
        git(request.cwd, "commit", "-q", "-m", "work on the ticket branch", environment=request.environment)
        git(request.cwd, "checkout", "-q", "-b", "side", environment=request.environment)

    scripted.on_specialist = side_branch
    scripted.files = {"side.txt": "side\n"}
    scripted.report_text = lambda request, head: json.dumps(valid_report("a", "run/demo-a", head))

    code, out, _ = run_main(capsys, str(repo / "workflow.toml"), "--repo", str(repo))
    events = read_journal(out)

    branch_tip = git(repo, "rev-parse", "run/demo-a").strip()
    side_tip = git(repo, "rev-parse", "side").strip()
    assert side_tip != branch_tip, "the case needs a HEAD of the worktree that is not the tip of the ticket branch"
    assert code == 1
    assert next(e for e in events if e["event"] == "step-end")["reason"].startswith(
        f"the worktree has the branch 'side' checked out, not the ticket branch 'run/demo-a' at its tip {branch_tip}; "
    )
    assert [e for e in events if e["event"] in ("verify-start", "run-branch-advance")] == []
    assert git(repo, "rev-parse", "run/demo").strip() == base_tip
