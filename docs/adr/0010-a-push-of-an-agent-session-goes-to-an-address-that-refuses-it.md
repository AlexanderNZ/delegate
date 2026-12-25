# ADR 0010: A push of an agent session goes to an address that refuses it

- Status: accepted
- Date: 2026-12-26
- Applies to: the push guard of the engine (`install_push_guard` in `src/delegate/run/guards.py`, `refuse_pushes` of the version-control port), the environment of each agent session, and the limits page

## Context

A specialist must not push. Before #369, two layers kept this rule:

1. The harness push guard: the Claude Code `PreToolUse` hook on Bash, and the OpenCode `permission.bash` map. Each reads the text of a shell command.
2. A `pre-push` hook. The engine names its directory with `core.hooksPath` in the include file of the worktree, and gives the include to each process that it starts for the ticket.

The reviews of #359 (2026-11-15) pushed a branch to a bare remote past one layer or both: `git -c core.hooksPath=/dev/null push`, a variable that holds `git`, `eval`, an alias, ANSI-C quotes, a brace, `GIT_CONFIG_COUNT` and `GIT_CONFIG_PARAMETERS`, a script, `$(git --exec-path)/git-push`, and `git send-pack`. A setting on the command line wins over each configuration file, and `--no-verify` and `git send-pack` run no `pre-push` hook. A guard that reads shell text cannot model each form of the shell. So the two layers are first lines, not a control.

### The threat model

The kit runs on the machine of a person:

- The specialist runs as the same OS user as the coordinator.
- The machine has SSH keys in `~/.ssh`, and a `gh` token in the keychain.
- A linked worktree shares `.git/config` with the repository.
- The specialist knows the path of the main checkout: the `.git` file of its worktree names it.

An option that a command of the same user can turn off is not a control. The option must keep what a specialist needs: read an issue and its comments, fetch, and commit in its worktree.

## Options

### A. The session has no push credentials

The engine starts the harness with no `SSH_AUTH_SOCK`, no credential helper and no token that can write, and with `GIT_SSH_COMMAND` and `GIT_ASKPASS` set so that git cannot authenticate.

- The same user can read the keys in `~/.ssh` (`ssh -i ~/.ssh/<key>`), get the socket of the agent again (`launchctl getenv SSH_AUTH_SOCK` on macOS), and read the token (`gh auth token`, `security find-generic-password`). On macOS, `UseKeychain yes` gives the passphrase of a key from the keychain. So a command turns the option off.
- `gh issue view` needs the token of the user. A token that can only read must be a second token, which the kit cannot make. With the token of the user, git can push over HTTPS (`gh auth git-credential`).
- A remote on a local path needs no credential, so the option does nothing for it.

Not a control. It also takes away the read of an issue.

### B. The worktree has no remote that a push can reach

The specialist works in a clone whose only remote is a local mirror that refuses each push, and the engine moves the commits to the run branch. A variant keeps the linked worktree, and sends each push of the worktree to an address that refuses it.

- The same user can name the real URL of the remote on the command line. It is in the configuration of the main checkout, and `gh repo view` gives it.
- The same user can push from the main checkout: `git -C <main checkout> push origin <branch>`. In the clone variant, the user can first fetch the clone into the main checkout. So the clone gives little more than the variant, and it changes each part of the engine that uses the worktree: the branch check, the hotspot check, the gates, the rebase, the verifier copy and the cleanup.
- A fetch, a commit and a read of an issue do not change.

Not a full control. It stops each spelling of a push to the remotes of the worktree, which is the form that the reviews of #359 found.

### C. A server-side rule refuses a push that does not come from the coordinator

For example, a ruleset on the forge that lets only one key or one app update a branch.

- The coordinator and the specialist push with the same keys and the same token. The server cannot tell them apart.
- A second credential for the coordinator alone is a file or a keychain item of the same user, and the specialist can read it.
- Only a credential that needs a person for each use is out of reach of the specialist: a hardware key that needs a touch, or a key in a secure enclave that asks for a fingerprint. The kit cannot set one up, and a person must then be at the machine for each push of the coordinator.
- The rule is per forge, it needs the rights of an administrator, and the engine cannot build or test it.

Not a control on this machine, unless the person keeps the push credential behind a presence check. That is a choice of the person, outside the kit.

### D. Per transport, refuse the remote command of a push

Git pushes over ssh with the remote command `git-receive-pack`, and it fetches with `git-upload-pack`. An ssh command that runs ssh only for `git-upload-pack` and `git-upload-archive` refuses each push over ssh, also `git send-pack`, and also a push from the main checkout or from another repository, when the session gives it as `GIT_SSH_COMMAND`. Git gives the environment variable priority over `core.sshCommand`.

- The same user can remove the variable from the environment of one command (`env -u GIT_SSH_COMMAND`), or run ssh directly.
- HTTPS has no such point: `git-remote-https` gets the credentials from the helper of the user.
- A remote on a local path has no such point either. The same user can also write to the path with any tool, so no option protects a local remote from the same user.

Not a full control. With B, it covers ssh, which `git send-pack` uses, in each repository of the session.

### E. A separate OS user or a sandbox

The specialist runs as another OS user that cannot read `~/.ssh`, the keychain or the main checkout, or in a sandbox that it cannot leave. This is the only full control. A network rule cannot tell a fetch from a push to the same host, so the sandbox must hide the credentials, not the host. The kit drives harnesses that run as the user of the person, so it cannot build this option.

## Decision

No option that the kit can build is a full control on this machine. The kit builds the strongest options together, B in the variant of the linked worktree and D:

- The push guard writes `url.delegate-push-refused:.pushInsteadOf` with an empty value to the include file of the worktree. An empty prefix matches each URL, so git sends each push of the worktree, to a remote or to a URL on the command line, to `delegate-push-refused:<URL>`. Git reads that as an ssh URL of the host `delegate-push-refused`. The setting holds for each process that gets the entries of the worktree: each agent session and each gate.
- The push guard writes an ssh command, `ssh` in the hooks directory of the worktree. It runs ssh only for a remote command that fetches, and it refuses a remote command with a separator, a substitution, a redirection or a new line. For a fetch it runs the ssh command that git runs for the engine: the `GIT_SSH_COMMAND` of the engine, else `core.sshCommand`, else `GIT_SSH`, else `ssh`. The engine gives it to each agent session as `GIT_SSH_COMMAND`. Git takes the variant of the command from the last part of its path, so the name `ssh` gives the arguments of OpenSSH.
- So a push of the worktree stops in the ssh command of the session. In a process with no such command, for example a gate, the name of the host does not resolve.
- The harness push guard and the `pre-push` hook stay as the first lines. They give a clear message before a push starts, and they stop the plain forms in a session that the engine did not start.
- The validator finding `SPECIALIST_CAN_PUSH` also requires a deny of `git send-pack` and `git http-push` in the OpenCode map.
- The limits page names this layer as the control, and names what it does not cover.

## What this does not cover

Each item is a command of the same user, so the control is a strong first line, not a wall:

- A command that removes `GIT_SSH_COMMAND` or the `GIT_CONFIG_*` entries from its own environment, or that sets `remote.<name>.pushurl` on the command line. Git does not apply `pushInsteadOf` to an explicit `pushurl` (git-config(1)).
- A remote with an explicit `pushurl` in the configuration of the repository, and a longer `pushInsteadOf` prefix of the user, keep their push URL. Over ssh, the ssh command of the session still refuses the push. Over HTTPS, the credential helper of the user gives the credentials.
- A push over HTTPS from the main checkout, from another repository, or from a clone. The ssh command covers ssh only, and the push address covers the worktree only.
- `ssh` with the keys of the user, `gh` with the token of the user, a remote helper that the user allows (`-c protocol.ext.allow=always`), and a write to the files of a remote on a local path.
- A gate runs with the push address of the worktree, but not with the ssh command of the session.

## Consequences

- Each form of the reviews of #359 fails to change the remote, in the environment of a specialist session that the engine builds. The test `test_no_form_of_a_push_from_a_specialist_session_changes_the_remote` in [`tests/test_run_guards.py`](../../tests/test_run_guards.py) shows it with a real repository and a bare remote. Each case pushed on the commit before #369.
- A fetch over ssh in a session runs the ssh command of the user. `test_a_specialist_session_still_fetches_over_ssh_and_the_main_checkout_still_pushes` and `test_a_specialist_session_fetches_with_the_ssh_command_that_the_user_set` show it.
- A push from the main checkout outside a session does not change.
- A person who needs a full control runs the specialist as another OS user, or keeps the push credential behind a presence check (option C with a hardware key, or option E).
- Review this decision when a harness can start a session with no access to the credentials of the user and with access to the network.

## Evidence

- 2026-12-26: git 2.54.0 on macOS. The tests above reach the bare remote over the ssh transport of git, through a loopback `ssh` program first on `PATH` that runs the remote command on the same machine. They stand in for a forge over ssh. They do not measure HTTPS or a real ssh server.
- git-config(1) of git 2.54.0, `url.<base>.pushInsteadOf`: "When more than one pushInsteadOf strings match a given URL, the longest match is used. If a remote has an explicit pushurl, Git will ignore this setting for that remote."
