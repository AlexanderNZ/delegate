---
name: agent-delegation
description: Protocol for delegating implementation work to subagents — the
  coordinator/specialist/verifier role split, the delegation brief template,
  blind adversarial verification, and sequential merge. Use when spawning
  agents to implement work, planning multi-agent work, writing a delegation
  brief, or bootstrapping a repo's gates and its specialist-verifier pair.
  Repos may add a docs/agents/delegation.md with repo-specific gates.
---

# Agent delegation protocol

Portable protocol for handing implementation work to subagents. Repo-specific
gates (verification commands, hotspot files, read-first docs) live in that
repo's `docs/agents/delegation.md`, referenced from its CLAUDE.md; this skill
is the part that never changes.

## Before you delegate: is the repo set up?
If the repo has no `docs/agents/delegation.md`, do NOT guess the gates or skip
them — bootstrap it first (below), then delegate. Delegating without the repo's
gates is how an agent runs the wrong test and reports "done".

## Bootstrapping a repo's gates (interview the owner)
When there's no `docs/agents/delegation.md`, gather the slots the brief template
can't fill generically. Infer sensible defaults from the repo first (build tool,
test runner, CI config, deploy wiring) and ask the owner to confirm or correct —
a compact confirm-my-guesses prompt beats a blank interrogation. Elicit:
- **Verification gates** — the exact command(s) that prove a change is good
  here (typecheck / test / lint / build) and how to confirm at runtime (drive
  the flow, hit the endpoint). "What do you run before you'd trust a change?"
- **Test quality bar** — the coverage metric, if the repo has one (which
  assembly/scope, what threshold, how it's measured and where it's enforced),
  and what a *useful* test looks like here: what layer tests drive (public
  API vs internals), the regression-test rule for bug fixes (failing test
  first; mutation-verify backfilled tests by reverting the fix and watching
  them fail), and any surfaces that are exempt (e.g. presentation code).
  A coverage number without the useful-test definition invites
  implementation-mirroring tests that inflate the metric.
- **Breakage / stop rule** — what "red main" means here: does a push deploy? is
  there CI? what state halts further delegation until fixed?
- **Hotspots (single-writer)** — files or resources only the coordinator may
  touch: secrets, config, deploy scripts, schema/migrations, CI, shared live
  targets.
- **Read-first docs** — the governing docs an agent must read before touching
  this repo.
- **Issue tracker** — where tasks/specs live (Gitea `tea`? GitHub `gh`? none —
  solo repo?) and how to read/close them.
- **Model routing** — any local gateway or alias wrinkles.
- **Domain and stacks** — the repo's domain in one sentence, each technology
  stack it contains (e.g. Spring Boot backend, React frontend, Astro sales
  site), and the full set of skills per stack. A project agent must carry both
  the domain context and every stack skill its specialist needs. Agent
  definitions do not compose: a single-stack repo gets one pair with every
  skill; a monorepo gets one pair per stack, each self-sufficient. The domain
  rules a specialist must hold go into the prompt.
Write the answers verbatim into `docs/agents/delegation.md` (this skill's shape,
the repo's values), reference it from CLAUDE.md § Delegation, and if the repo is
a docs site, add it to the nav.

### Then emit the repo's agents, in the same pass
The delegation doc and the repo's agents are one artifact set. Emit both from
the same interview answers. The two cannot then drift apart.

The `agent-definitions` skill owns the declaration schema, the per-harness
templates, the tier table, and the finding codes. Read it before you run the
command below. Its targets are Claude Code and OpenCode. Codex is out of scope
and receives MCP configuration only.

One command writes the repo-context skill, the declaration beside it, and the
rendered pair. It validates the pair before it copies an agent file.

```bash
agent-definitions bootstrap --repo . --name <repo> --tier strong \
  --domain '<the domain, in one sentence>' \
  --skill <library-skill> --skill <another-library-skill> \
  --reference '`docs/agents/delegation.md` — the gates and the hotspots' \
  --reference '<another read-first document>' \
  --gate-command '<a gate command>' --gate-command '<another gate command>' \
  --prompt-file <the file with the repo domain rules> --max-turns 80
```

The interview answers are the arguments. Each `--skill` is a library skill; the
command puts `<repo>-context` first by itself. Each `--reference` is a
read-first document with a note, and the path is the first backticked word.
`--prompt-file` holds the repo's domain rules: the gates, the hotspots, the
stop rule, the tracker, and the output language — everything no harness
enforces. Run the command with `--dry-run` first, and read every file before it
lands.

A flag that the verifier may put after a gate, for example `--noEmit` or
`--project <value>`, goes in with `--gate-extra-flag '<flag>'`, once for each
flag; the command writes `gateExtraFlags` in the declaration. To make the
context skill current later, for example after `validate` gives
`LOAD_BLOCK_NOT_PLAIN` for a skill that an older `bootstrap` wrote, run the
command with `--skill-only` and the options of the command in the header
comment of the skill. It writes `SKILL.md` only, so a declaration that holds a
hand edit stays as it is.

Four rules the command applies for you:

1. **The context skill goes to `.claude/skills/<repo>-context/`.** Claude Code
   reads a project skill from that path and from nowhere else. The body of the
   skill reads the repo's reference documents at load time, so no copy of a
   document goes stale. Each read is one plain `git grep` command with a `:/`
   path, so it works from the repo root and from each subdirectory. OpenCode preloads no skill at all, so the OpenCode half
   of the pair tells the agent to load it.
2. **The declaration stays beside that skill**, at
   `.claude/skills/<repo>-context/agents.toml`. A later change to the repo's
   docs re-renders the pair from one file.
3. **The pair is validated in a temporary directory**, never in the harness
   directory. A project agents directory can hold hand-written files that fail
   the schema for reasons outside this bootstrap. A finding is a stop: the
   command prints it, exits 1, and writes no agent file. Correct the arguments
   and run the command again.
4. **Only `ok` copies.** Claude Code files go to `.claude/agents/`, OpenCode
   files to `.opencode/agents/`.

Commit the agent files, the context skill, and the declaration with the
delegation doc. A fresh clone then holds them, and a reviewer sees them. The
command does not touch `docs/agents/delegation.md`.

A `delegate run` session uses the sealed agent, not the committed files. At the
start of a run, the engine seals each agent from the main checkout, outside each
tree, and each session starts from that seal. A project agent in a tree does not
load its guard under `--print`, so the tree must not choose the agent. The
committed pair stays for the Agent tool of a coordinator. See
[ADR 0007](../../docs/adr/0007-the-engine-runs-each-agent-from-a-sealed-agent.md).

A repo that keeps its skills in a different directory is the exception. An
example is a configuration repo whose deploy step copies a `skills/` directory
into the home directories. No harness reads that directory as a project skill
path. In such a repo, pass `--skills-root <dir>` and commit a symlink beside
its neighbours: `.claude/skills/<repo>-context -> ../../<dir>/<repo>-context`.
`git add` the symlink; git stores it with mode 120000. Without that symlink the
harness never finds the skill, and the preload drops it in silence. The command
makes no symlink. Such a repo records the exception in its
`docs/agents/delegation.md`.

Names carry the repo prefix: the renderer writes `<repo>-specialist` and
`<repo>-verifier`. Claude Code replaces a global agent of the same name
entirely, so the prefix prevents that collision.

### Every project agent must be self-sufficient

Agent definitions do not compose. A harness loads one agent file per task. It
cannot combine a project agent with a global agent, merge two skill lists, or
layer a domain context onto a stack context at runtime. A project agent that
omits a stack skill forces the coordinator to choose: use the project agent and
lose the stack discipline, or use the global agent and lose the domain context.
Both choices produce worse work.

The rule: a project agent carries every skill the specialist needs for any task
it will receive. That means both the project's domain context and the
technology skills for its stack. Read the delegation doc's skill routing table
and the repo's stack. Every skill that appears for that stack goes into the
declaration. The result is one agent that knows the domain and the stack. The
global agents (`java-spring-specialist`, `react-specialist`) stay as fallbacks
for repos that have no project agent, or for generic cross-repo work.

### Single-stack repos

A repo with one stack keeps one pair. Its declaration lists the context skill
and every stack skill. No structural change is needed — just ensure the skills
list is complete.

### Per-stack agents for monorepos

A monorepo holds more than one technology stack. One agent cannot carry every
skill for every stack without bloating the context.

The pattern: one project agent per stack. Every agent in the repo shares the
same context skill, the same references, and the same tier. The agents differ
in their description, their skills list, and their prompt.

The suffix names the stack, not the project:

| Suffix | Stack |
|--------|-------|
| `-api` | a backend, for example Spring Boot |
| `-app` | a frontend, for example React |
| `-sales` | a sales or marketing site, for example Astro |

Each agent prepends `<repo>-context` to its skills list. The stack skills are
the same across every repo that uses that stack. Two repos `shop` and `blog`
with a Spring Boot backend get a `shop-api` and a `blog-api` with the same
stack skills; the only difference is the context skill and the prompt.

Keep one shared skill set for each suffix, and write it down once, where the
owner of the skill library keeps the delegation values. Each set holds the
design and test skills for that stack, the skill for the repo's issue tracker,
and the skills that the repo vendors for that stack.

A backend in a different framework (e.g. FastAPI) uses the `-api` suffix too.
It drops the framework-specific skills. The domain-design skills stay.

The `bootstrap` command writes one pair per run. For a monorepo, write the
declaration by hand as a single TOML file with multiple `[agents.<name>]`
tables, then render and validate:

```bash
agent-definitions render .claude/skills/<repo>-context/agents.toml -o /tmp/agents
agent-definitions validate /tmp/agents \
  --skills-dir .claude/skills --user-skills-dir ~/.claude/skills
```

`validate` also looks for each skill in the user directory, which is
`~/.claude/skills` by default. Pass `--user-skills-dir` to name a different
user directory. A skill found in either the project directory or the user
directory passes. A skill absent from both is `MISSING_SKILL`.

The brief names the per-stack agent, not the global fallback: "Agent:
`<repo>-api-specialist` / `<repo>-api-verifier`" for a backend ticket. The
global agents stay as fallbacks for repos that have no project agent, or for
generic cross-repo work.

A single-stack repo keeps one pair. Add the stack skills to its existing
declaration. The per-stack split adds value only when the repo holds more than
one stack.

## Roles
- **Coordinator** (interactive session): decomposes work, writes briefs,
  runs the gates itself, merges sequentially. Never implements in parallel
  with a specialist it supervises. Owns any irreversible or shared-resource
  action (deploys, prod writes). Before it presents a task as user-only,
  the coordinator verifies that it lacks the CLI/API access to do it. If
  the tool is available (fly CLI, REST API, MCP server), the coordinator
  does the work or delegates it to a specialist.
- **Specialist** (spawned agent): one task, isolated git worktree, declared
  file boundary. Does not push. Single responsibility — expanding into adjacent
  work is a defect, not initiative. If a tool, file, or source named in the
  brief is unavailable, this is a stop-and-report condition. Do not substitute
  generated content for canonical sources. Report the blocker with what you
  need and wait for the coordinator to provide it. This is not a judgment call.
- **Verifier** (separate agent or /code-review): no work reaches the run
  branch or main without an independent verifier ACCEPT. In `assure` mode
  every specialist branch gets a verifier. In `economy` mode each stack gets
  one at the end of the chain (see "The workflow engine and its modes"). The coordinator
  MUST NOT review specialist diffs itself; the coordinator reads the verifier's
  report. Coordinator-authored review is a protocol violation. In `assure`
  mode, spawn the verifier immediately when a specialist reports — do not batch
  verifier spawns or wait for other specialists to finish. In `economy` mode,
  verification waits for the end of the chain on purpose. The coordinator rebases the
  specialist's branch onto current main BEFORE it spawns the verifier. A
  verifier that reviews a pre-rebase diff sees unrelated changes as removals,
  which produces false positives. For tasks with visual specifications, the
  verifier compares rendered output against the source files on disk, not
  against the brief's prose description. Verify BLIND: give the verifier the
  task + diff, never the specialist's report; anchoring on the implementer's
  framing kills adversarial value.
  For domain work the verifier is the specialist's pair twin —
  `<domain>-verifier` against `<domain>-specialist` — never a generic agent.
  The twin holds the same skills, the same domain references, and a read-only
  tool set. A verifier without the specialist's skills cannot judge the diff.
  It reads the code and misses the discipline. A generic verifier is correct
  only for docs and configuration work, where no domain pair applies.

### With agent teams on, spawn pair agents as subagents
When agent teams are on (`CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1`), an Agent
call with a `name` starts a teammate, not a subagent. A teammate ignores the
agent file's `isolation` and `skills`. It runs in the main checkout, without
its worktree and without its preloaded skills.

- **Specialist.** Pass `isolation: "worktree"` on the Agent call itself. The
  frontmatter value is not sufficient. With `isolation` on the call, the agent
  starts as a subagent, and its `name` stays usable for SendMessage.
- **Verifier.** Do not pass a `name`. A verifier needs no worktree, and an
  unnamed call always starts a subagent. Resume it by its agentId.
- **Recognise a teammate.** The spawn result says "Spawned successfully … will
  receive instructions via mailbox", not "Async agent launched". The agent has
  the TaskCreate and TaskList tools. Stop it and spawn it again correctly.

A subagent returns its final text in its completion notification, so a brief
does not need a "report via SendMessage" instruction. Only a brief for a
deliberate teammate spawn needs that instruction. If an agent goes idle with no
report, send it a message that asks for the report. Do not spawn it again.

Evidence: code.claude.com/docs/en/sub-agents § Subagent names, read
2026-09-24. Measured the same day with agent teams on: a named project
specialist with `isolation` on the call ran in its own worktree, with its
context skill preloaded, the push hook active, and no Task tools. An unnamed
project verifier also had its skill preloaded, its guard active, and no Task
tools. An earlier specialist, spawned with a name and no call `isolation`, ran
in the primary checkout on `main` (measured 2026-09-19).

### Confirm the permission mode before you spawn a pair agent

This section applies to a subagent of the Agent tool, not to a `--agent`
session of `delegate run`. Measured on Claude Code 2.1.287 (#215): the `skills`
list of an agent does not preload its skills under `--agent`. So the
`claude-code` adapter puts the text of each listed skill in the prompt of a new
session, before the brief. It runs each load-time block that is one plain
command in the working directory of the session, with no shell, and it leaves
each other block for the agent to run. On OpenCode, the agent loads its skills
with the skill tool.

A pair agent preloads its context skill, and a context skill can run shell
blocks at load time. A subagent cannot ask for permission. In a permission
mode that does not allow those blocks, the agent fails at once with "Shell
command permission check failed".

- Before the first pair spawn, the coordinator confirms the session's
  permission mode.
- If the mode does not allow the load-time blocks, the coordinator tells the
  user and asks for a mode change.
- Do not spawn the agent again in a loop. Each new spawn in the same mode fails
  the same way.
- A coordinator that called `EnterWorktree` calls `ExitWorktree` before it
  spawns a pair specialist with worktree isolation, on the Agent call or in
  the frontmatter. Without that step, the context skill of that agent does not
  load, and the agent does not start (measured on Claude Code 2.1.283,
  2026-10-20). An agent with no isolation loads the skill.
- A host where a load-time block cannot run bootstraps the pair with
  `--context-load read`. The context skill then has no load-time block: the
  agent reads each reference with the Read tool.

### A capped specialist resumes — it never re-spawns
A specialist that reaches its turn cap stops mid-task. The harness reports the
run as a success, so the cap is easy to miss.

- **Recognise it.** The Agent tool result holds only a harness NOTE ("stopped
  at its N-turn limit … Send the agent a message (SendMessage) to let it
  continue") plus the agentId. The agent's own text is absent, `status` is
  `completed`, and no `SubagentStop` fires for that agent_id. Those two signals
  together mean a cap, not an error.
- **Resume it.** Send a message to that agentId. The same transcript, context,
  and worktree state continue, and the cap applies again to the resumed run.
  Repeat until real report text returns.
- **Never re-spawn.** A fresh Agent call for the same task starts the work over
  in a new context. It abandons the worktree the first run built.
- **In print mode, read every result event.** A background resume emits a
  second one. A parser that stops at the first result loses the report.
- **OpenCode differs.** At `steps` it forces the agent to write a summary with
  its remaining tasks, and it documents no resume. Treat that summary as a
  hand-off. Brief the next agent from it.

Evidence: a turn-cap experiment on Claude Code 2.1.267, 2026-09-19, with
the observations above.

## Output language: ASD-STE100 Simplified Technical English

This section applies only when a repo selects ASD-STE100 for agent output. A
repo selects it in its `docs/agents/delegation.md`, or with
`outputLanguage = "ste"` in its agent declarations (the `agent-definitions`
skill). The declaration default is `"none"`. A repo that selects no output
language skips this section.

In a repo that selects it, agent-written text follows a binding subset of
ASD-STE100 Simplified Technical English. The full standard defines ~900
approved words with one meaning each; this skill does not require the approved
dictionary. The rules below are the
binding subset.

Ambiguity in one agent's output causes a misparse in the next agent's input.
These rules prevent that failure.

### Scope

This section governs all text an agent produces during delegated work:
reports, commit messages, code comments, doc updates, and briefs.

Two exemptions apply:
- **Verbatim material.** Quoted gate output, error messages, tool output, and
  cited text are exempt. Do not rewrite verbatim material into STE.
- **Prose in a personal voice.** A repo's `docs/agents/delegation.md` can
  name a voice skill for prose that a person signs (blog posts, decision docs,
  review comments). Load that skill before you draft such a deliverable. When
  the voice skill governs the deliverable, STE does not apply. The two can
  share ground (no elegant variation, directness), but a personal voice can
  use rhythm variation, figurative language, and register blending that STE
  forbids. Do not blend them.

### Rules that bind

1. **One word, one meaning.** Use the same word for the same thing every time.
   Do not use synonyms for variety. ("Worktree" stays "worktree" — never
   "working copy", "checkout", or "clone".)
2. **Active voice, simple tenses.** Use present, past, or future only. Do not
   use progressive ("is running"), perfect ("has completed"), or subjunctive
   ("were it to fail"). Permitted modals: "can", "must", and "will" (simple
   future) only — not "may", "might", "could", "should", or "would". Use
   passive voice only when the actor is unknown or irrelevant.
3. **Short sentences.** Procedures: one instruction per sentence, 20 words
   maximum. Descriptions: 25 words maximum. A sentence that needs a semicolon
   is two sentences. Do not join two instructions with "and" or "then".
4. **No figurative language.** No metaphors, no idioms, no humor, no slang, no
   rhetorical questions in technical output. "The build failed" is literal.
   "The build is on fire" is not.
5. **No -ing verb forms.** Use the infinitive, imperative, or simple tense
   instead. The -ing form is permitted only as part of a technical name (e.g.
   "logging", "binding").
6. **Approved vocabulary + technical names.** Use common, unambiguous words.
   Domain-specific technical names (e.g. "worktree", "rebase", "aggregate",
   "flake") are always permitted. Prefer short common words over formal
   alternatives. Use verbs, not nominalisations ("verify", not "perform
   verification"). Do not use phrasal verbs ("start", not "spin up").
7. **Noun clusters: three words maximum.** "Git worktree path" is acceptable.
   "Isolated feature branch worktree merge protocol" is not. Restructure long
   clusters with prepositions.
8. **Paragraphs: six sentences maximum, one topic each.** Use numbered lists
   for sequential steps. Use bulleted lists for parallel items.
9. **Articles always.** Write "the file", not "file". Write "a branch", not
   "branch". Do not omit sentence parts to shorten a sentence.
10. **Explicit structure.** State the subject and main verb before any
    qualifier. Keep all sentence components explicit. Omitted words create
    ambiguity.

## Material handoff — coordinator prepares inputs before delegation

Worktree agents have a reduced tool set. MCP tools, DesignSync, and any
coordinator-scoped data source are unavailable to specialists. The
coordinator must verify tool availability before it references any tool in
a brief.

If a brief requires data from an external source (design project, API,
MCP server, external file), the coordinator materializes that data to
disk before it spawns the specialist. The brief references the on-disk
path, not the external tool.

The rule: **never name an external tool in a brief as a specialist
instruction.** Name the file path the coordinator wrote the data to.

Anti-pattern: "Use DesignSync to read the design tokens."
Correct: "Read the canonical design tokens from `.claude/handoff/tokens.css`."

## Brief template
Every section, every time — omitting one is how scope creep and invented values
happen.
1. **Task** — one unit; its issue (with comments) is the spec.
2. **Read first** — CLAUDE.md (name it even though it auto-loads), governing
   docs, the issue, the specs/comps the values derive from.
3. **File boundary** — paths the agent may touch; everything else read-only.
   Concurrent specialists need pairwise-disjoint boundaries. Hotspot files are
   single-writer (coordinator only).
4. **Constraints** — repo rules binding this task + task-specific ones.
4b. **Agent** — name the specialist that runs the task and the verifier twin
   that checks it. In a monorepo, name the per-stack agent that matches the
   task's stack: `<repo>-api-specialist` for a backend ticket,
   `<repo>-app-specialist` for a frontend ticket, `<repo>-sales-specialist`
   for a sales site ticket. In a single-stack repo, name the project pair:
   `<repo>-specialist` and `<repo>-verifier`. A global stack pair
   (`java-spring-specialist`, `react-specialist`) is the fallback for repos
   with no project agent, or for generic cross-repo work. The agent file
   carries the skills, the tool rules, and the turn cap, and its declaration
   carries the model tier. On Claude Code the file omits the model, so the
   spawn call names it: pass `model` on every Agent call, or the subagent
   inherits the coordinator's model. Effort follows that model through
   `modelSettings` unless the file declares its own. The brief names the
   agent and the model, and it states none of the rest, so it cannot omit
   one. Spawn the verifier half by
   name for the review; never a generic agent — see Roles. Docs and
   configuration work has no domain pair. The generic `docs-config` verifier
   covers it. An explicit "none — <reason>" stays valid for a task that no
   domain pair fits (a verbatim refactor, for one); silent omission is not.
5. **Acceptance criteria** — testable; "matches X" names X, "tests pass" names
   the suites.
5b. **Source artifacts** — for tasks with a visual specification, the
   coordinator provides the canonical source files on disk (design HTML,
   screenshots, token files). The brief references exact file paths. The
   acceptance criteria say "matches file X", not "matches the design."
   Do not describe a visual layout in prose and expect the specialist to
   reconstruct it. Prose descriptions of visual layouts lose fidelity at
   every transfer. Provide the actual source files.
6. **Verification gates** — the exact commands (from the repo's delegation doc).
7. **Report format** — branch/worktree, applied vs skipped (with reasons),
   VERBATIM gate output, every judgement call, anything unverifiable. "Done"
   without evidence is not a report.

Specialist git mechanics: isolated worktree, feature branch, never push. No
commit trailer is required. Serialize git ops across worktrees.

### Git commands run in the agent's own worktree
A subagent's shell can return to the primary checkout between two calls. A
`git checkout` or `git switch` there moves the coordinator's HEAD. A later
merge then lands on the wrong ref.

- An agent runs every git command from its own worktree. It starts each git
  command with `cd <worktree> &&`, or it checks `pwd` first.
- An agent never runs `git checkout`, `git switch`, or `git commit` in the
  primary checkout.
- Put both rules in each brief, under Constraints.

### A copy of a worktree is not a worktree
`cp -R` of a worktree also copies its `.git` file. That file points at the
gitdir of the real worktree. A `git add` or `git commit` in the copy then
writes the index and the branch of the real worktree.

1. Remove `<copy>/.git` in the same command as the copy, before any git
   command in the copy: `cp -R <tree> <copy> && rm -r <copy>/.git`. Use
   `rm -r`, not `rm -rf`: it removes the `.git` file of a worktree and the
   `.git` directory of a checkout, and a host can deny `rm -rf`.
2. If the copy needs its own repository, run `git init` in the copy after the
   removal.
3. A verifier that cannot make the copy, because the harness refuses a step
   or a step fails, must obey this rule: do not break a check, a test or a
   file in the worktree under review, and do not make the red proof there.
   Put the red proof in `unverified`, with the refused command and its
   message. The gates can still run in the worktree. A gate can write build
   output there, for example `dist/` or `build/`, and the verifier changes no
   source file there. The worktree is the work under review. In a
   `delegate run`, the engine checks that the verifier left it as it was (the
   worktree invariant) (#152). Outside a run, the rule is the same, and
   nothing checks it.
4. In a `delegate run`, the engine makes the proof copy for the verifier
   before the verifier starts: a copy of the tree with no `.git` entry, beside
   the temporary copy. The brief names it, and the verifier goes to it with
   `cd`, so the verifier needs no `cp` and no `rm` (#153). A host in `dontAsk`
   mode refuses a recursive `cp`, so a verifier that a person spawns there
   cannot make its own copy. When the proof copy is missing, rule 3 applies.
5. Nix reads a copy with no `.git` entry as a path flake, and copies it whole
   into the Nix store on each command, build output included (#381). To run a
   gate of the form `nix develop -c <command>` in the copy, run
   `nix develop <git tree> -c <command>` there. `<git tree>` is the temporary
   copy of the engine in a `delegate run`, or else the tree that you copied.
   Nix then reads the flake of the git tree, and the command runs on the files
   of the copy. Run no other `nix` command in the copy: no `nix build` and no
   `nix flake ...`. The verifier guard denies a `nix` command whose flake
   folder has no `.git` entry.

## Merge protocol (sequential, coordinator-owned)
Before each merge and each push, run `git branch --show-current` in the
primary checkout. The output must be the base branch. Any other output is a
stop: find the cause before the merge. Read each push output too. "Everything
up-to-date" after a new merge is a stop. A hash in the pushed range that you
do not know is a stop.

1. Verifier pass on the branch. Generate the brief, never compose it by hand:
   `verifier-brief full --repo <worktree> --branch <name> --base main --task <text or @file>`.
   It emits the task, the three-dot diff `main...<branch>`, and the repo's
   gates. It carries no findings section, so the verifier runs a full pass.
   In a monorepo doc with one gate block for each stack, the brief carries the
   blocks whose path holds a changed file. Add `--stack <heading>` to select a
   block by name instead.
2. Rebase onto current main; rerun the gates after rebase — a clean textual
   merge proves nothing about semantics.
3. Merge, watch for breakage. A broken main/deploy halts all further delegation
   until fixed.
4. One branch at a time — never merge two agent branches without re-verifying
   between them.

## Fix-up protocol
A fix-up pass is scoped. Blind means the verifier does not see the specialist's
report. It does not mean the verifier reads everything again. A full re-read of
an already-accepted diff spends tokens and finds nothing.

When a verifier REJECTs:
1. Disregard the current verifier's ACCEPT/REJECT state.
2. Send the fix-up to the specialist with the verifier's specific findings. The
   specialist commits the fix-up as a NEW commit on top of the rejected commit.
   It never amends. An amend destroys the delta the scoped verifier reads.
3. Wait for the specialist to report the correction.
4. Write the first verifier's findings to a file, verbatim. Then generate the
   brief:
   ```bash
   verifier-brief fixup --repo <worktree> --branch <name> \
     --rejected <sha> --findings <file>
   ```
   Add `--authorised <text>` for the additions that you authorised beyond the
   findings, and `--stack <heading>` to select a gate block.
   It exits non-zero when the rejected commit is not an ancestor of the branch
   tip, and when the delta is empty. Both states mean the specialist rewrote
   history. Send it back; do not hand-build a brief around the loss.
5. Spawn a fresh verifier and give it that output, unchanged. Never a
   hand-composed brief. Never the specialist's report. The original verifier
   does not re-verify — fresh eyes catch what anchoring hides.
6. The scoped verifier checks three things and stops: each finding is fixed,
   with evidence; the delta touches nothing beyond the findings and anything
   `--authorised` marks; the gates and the first pass's automated checks are
   green again. It does not re-read the full diff.
7. A delta that reaches beyond the findings is a scope finding for you, not a
   verdict the verifier escalates on its own. You read it and decide whether a
   full pass follows.

`verifier-brief` ships with the `agent-definitions` package. An install of the
package puts both commands on PATH.

## The workflow engine and its modes

### When to use the engine
`delegate run <workflow>` runs a chain of tickets for the
coordinator. The mode, `assure` or `economy`, is the field `mode` of the
workflow file, not an option of the command. The engine makes the worktrees, spawns the specialists, runs the
gates itself, generates every verifier brief, spawns the blind verifiers,
scopes each fix-up, and records each step in a journal.

- Use the engine when the work is a set of tickets with blocking edges, and the
  repository has gates.
- Delegate by hand, with the rest of this skill, when the work is one task or
  when you need your own judgement between steps.
- The engine never merges to the base branch, never pushes, and never closes a
  ticket. Those actions stay with the coordinator.
- Before each launch and each resume, run `delegate run <workflow> --dry-run`
  and read its section `quality check`. An `ok` line names a feature that the
  workflow uses. A `warn` line names a setting to add or change, for example
  a missing `agent-timeout`, and its effect on the quality or the time of the
  run. Set the setting, or tell the owner why the run goes on without it. A
  workflow that you copy from an older run does not have the fields that a
  later version added. A run without `--dry-run` prints each `warn` line on
  stderr at its start, and a detached run writes them only to its log.
  `delegate run --resume <run-id> --dry-run` prints no quality check, so
  before a resume run `delegate run <workflow> --dry-run`. The help of
  `delegate run` (`--help`) says the same, and names the docs site. The guide
  `docs/how-to/write-a-workflow-for-a-run.md` gives each setting.
- After you merge a run branch into the base branch, run
  `delegate clean --ended --merged`. It deletes each run branch that the base
  branch holds, and removes the ticket worktrees and the merged ticket
  branches that ended runs left. It never touches a run that is active,
  failed, paused or stopped. Run it with `--dry-run` first to see what goes.
- A stack that needs installed dependencies (for example `node_modules`) names
  the install commands in the `prepare` field of its stack, not in its gates.
  A tree that git makes holds no ignored file, and the verifier guard permits
  only the gate commands. The engine runs `prepare` itself in the worktree
  before the specialist starts, and in the copy of each verifier before it
  makes the proof copy. A `prepare` command that fails ends the step.
- Give each stack a `gate-timeout` and an `agent-timeout`, in minutes.
  Without `gate-timeout`, a gate has a limit of 120 minutes. Without
  `agent-timeout`, an agent that hangs stops the run with no limit. A
  gate past its limit is a red gate. An agent past its limit has no valid
  report, and the continuation rules apply.

### The two modes
The modes trade cost against feedback time. The table holds every setting that
differs between them.

| Setting | `assure` | `economy` |
| --- | --- | --- |
| Verifier runs | each branch, at once | each stack, at the end of the chain |
| Branch starts from | tip of the run branch | previous ticket |
| Specialist tier | `strong` | `standard` |
| Verifier tier | `verifier` | `verifier` |
| Fix-up rounds | 2 | 2 |
| Continuations | 2 | 1 |

- `assure` gives up tokens and wall-clock time. It verifies each branch after
  the rebase and before the next ticket builds on it, so a defect is found
  early. Choose it when a defect in one ticket would spoil the tickets that
  follow.
- In `assure` mode each ticket branch starts from the tip of the run branch,
  because `ticket-start` is `run-branch` by default. The rebase then keeps the
  commit, the engine writes `gate-skip`, and each ticket runs its gates once.
  Set `ticket-start = "base-branch"` only when each specialist must start from
  the base of the run. Then a ticket with no `blocked-by` after an accepted
  ticket runs its gates two times, and the quality check warns.
- `economy` gives up early discovery. The engine runs the gates once for each
  stack, on the chain tip, and not after each ticket. A defect in the first
  ticket shows only at the end of the chain, after the later tickets built on
  it. Red gates and a REJECT share the two fix-up rounds, and a third problem
  fails the run. Choose it for a long chain of small tickets, when the fewest
  tokens matter more than the feedback time.
- The verifier tier is the same in both modes. A cheaper mode never means a
  weaker verifier.

### Give a ticket a stronger tier
The mode gives the specialist tier of the whole run. A ticket can set its own
specialist tier with `tier = "<tier name>"` in the workflow. The tier applies
to the specialist of the ticket, its continuations, and its fix-ups. It never
changes the verifier. Give a ticket a stronger tier than the role when:

- other tickets build on its work, for example the ticket that lays the base
  of a feature. A defect there spoils each ticket after it.
- it has a measurement or a security rule. A weak specialist can give an
  approximate number, or miss a case of the rule.

Give the tickets that depend on it the tier of the role. In `economy` mode, a
fix-up of the chain uses the strongest specialist tier of the tickets of the
stack. A plan change can set the `tier` of a ticket that has not started. See
`docs/reference/workflow.md`, the section "The tier of a ticket".

### The invariants of every mode
These seven rules hold in every mode. No setting in the table changes them.

1. **Blind verifier.** The verifier gets the task and the diff, never the
   specialist's report.
2. **Gates outside the specialist.** The engine runs the gates. Gate evidence
   never comes from the agent that wrote the code.
3. **No run-branch change without an ACCEPT.** The run branch moves only after a
   verifier ACCEPT.
4. **No specialist push.** A pre-push hook in each worktree refuses every push.
5. **Single-writer hotspots.** Only the coordinator changes a hotspot path. A
   specialist diff that touches one stops the step.
6. **A fix-up is a new commit.** A fix-up never amends or rewrites history.
7. **No lower verifier tier.** A workflow that puts the verifier below the
   `verifier` tier is refused when it loads.

### Verification at the end of the chain
Verification at the end of the chain is legal practice in `economy` mode. It is
not an exception to the protocol. In `economy` mode, one verifier runs for each
stack, over the commits of that stack, after the last ticket. All seven
invariants hold: the verifier is blind, the engine runs the gates, and the run
branch moves only on ACCEPT.

- A finding carries the label of a ticket id in square brackets. A finding with
  an unknown label is recorded as unmapped, and the engine does not drop it.
- The engine runs the gates of each stack once, on the chain tip, before the
  verifier. The verifier brief holds the output of the green gates, and the
  verifier does not run them again.
- Red gates and a REJECT each start a fix-up round: a new commit on the chain
  tip, then the gates, then a fresh verifier. The two causes share two rounds.
  The fix-up brief after red chain gates names a copy of the full log of each
  red gate, in the scratch directory of the fix-up session.
- The rule to verify each branch immediately, after the rebase and before the
  next ticket builds on it, is the `assure` rule. It does not apply to
  `economy`, and `economy` does not break it.

### Continuation under the engine
A specialist that ends capped or failed, or leaves red gates in `assure` mode,
continues in the same worktree. A change that it did not commit, and a report
that is missing or not valid on a branch with commits, also start a
continuation. The commits that it already made stay. In
`economy` mode the gates run only on the chain tip, and red gates there start a
fix-up round.

- If the harness supports resume, the adapter resumes the harness session.
  Otherwise the engine starts a new agent in the same worktree, with a
  continuation brief.
- Each mode has a continuation limit (see the table). At the limit, the step
  fails.
- After red gates, the engine copies the full log of each red gate into the
  scratch directory of the next session, as `gate-<name of the log>`. The
  continuation brief gives the end of the output, and the path and the number
  of lines of each copy. A specialist that does not see each failure in the
  end of the output reads the copy.
- The engine never starts the task again in a new worktree. This is the same
  rule as for a capped specialist that you run by hand.

### Report a run to the person
The person who asks for a run cannot see the agents. You report the run with
the commands of the kit. These rules apply from the start of the run to its
end.

1. **Start the run detached.** Before you start it, run
   `delegate run <workflow> --dry-run`, and read its quality check. Start the
   run with `delegate run --detach`.
   First the command makes the checks that need no agent: the workflow, the
   tiers, the lock, and the branches of a new run. For a resume, it also
   applies the rules of a plan change, with `--reviewed`, and checks a run
   that ended, the run branch, `--retry` and `--coordinator-commit`. A check that fails
   prints its error on stderr, exits 1, and starts no process. Then the
   command starts the run process with the `setsid` system call, so that the
   harness cannot stop it with your shell. It prints `run <run id>` and
   `log <path>`, and exits 0.
   A harness can stop a background task at a time limit. A run that only has
   `nohup` and `&` can stay in the process group of your shell.
   Name the run by its id. The run id is on the line `run <run id>`. The
   short run id is the part of the run id after the last `-`, for example
   `e9dc`. `delegate status <run-id>`, `delegate watch <run-id>`,
   `delegate pause <run-id>` and `delegate run --resume <run-id>` take the run
   id or the short run id. A short id that more than
   one run has is an error: the command names each match and changes nothing.
2. **Follow the run with `delegate watch`.** Start `delegate watch` as a
   background task, with `--stall-minutes` and `--max-minutes`. The harness
   then tells you when it exits. A background task has no terminal, so
   `watch` prints one raw line for each event, as with `--raw`. On a terminal,
   `watch` shows a live view for a person. When it exits at a limit, start it
   again with `--from <position>`, the position that its last line gives.
   A new problem in the journal ends that watch with the code 3: use the exit
   as the signal to run `delegate status` and look at the run. A watch that
   starts again with no `--from` follows the active run past an old problem
   that a later event follows. A problem that is the newest event of the
   journal still ends the watch with 3. `--follow` makes the watch go on at a
   problem, as the live view does.
   With no run id, `watch` follows the one active run, also with `--from`. An
   active run has no `run-end` after its newest `resume`, and a live process
   holds the lock of its run branch. With more than one active run and no
   terminal, `watch` names each active run on stderr, follows none, and exits
   with the code 2. Then give the run id.
3. **Show `delegate status` as it is.** At each report to the person, show the
   output of `delegate status`, as it is. The coordinator does not write its
   own script to read the journal or an event stream. If the output does not
   show a fact that the person needs, tell the person. With no run id,
   `status` shows the one active run, or the newest run when no run is
   active. With more than one active run, it prints a table of the active
   runs: give the run id.
4. **Report a stall at once.** A stalled agent is an agent with no activity
   for the stall limit, the time that `--stall-minutes` sets. `delegate watch`
   then exits 5, with the reason `stall`. Tell the person at once, and give
   the output of `delegate status`.
5. **Pause, resume or retry a run.** To pause a run at a step boundary, run
   `delegate pause <run-id>`. The pause cuts off no agent and no gate. The run
   stops at its next step boundary. `delegate status` shows `pausing` while
   the run is active, and `paused` after the stop. `delegate watch` exits 7.
   The run process prints
   `paused <where>; go on with delegate run --resume <run-id>`, and exits 3.
   A run with no live process cannot be paused: `delegate pause <run-id>` exits 1.
   To stop a run now, run `delegate stop <run-id>`. Unlike `pause`, it does
   not wait for a step boundary, and it can cut off an agent.
   Ctrl-C stops a run in the foreground with no wait. The run then writes
   `interrupted` in its journal, prints one line that tells how to resume,
   and exits 130.
   When the run process stops or pauses before the run ends, go on with
   `delegate run --detach --resume <run-id>`. The resume takes over a lock
   that no process holds, with no flag. `--break-lock` is not necessary.
   A failed step goes on with
   `delegate run --detach --resume <run-id> --retry <ticket>`, also in a run
   that ended. When the retry builds the step, the engine also builds each
   ticket that the step made it skip, in plan order, when its blockers are
   built. Each later resume applies the skip rule again, so such a ticket
   stays ready, also when the retry stopped before its step. A ticket with a
   blocker that is still not built stays skipped. A run that ends with a
   failed step or a skipped ticket exits 1.
   A resume reads the workflow file again, and refuses a change of the
   configuration of a stack: its gates, its hotspots, its `prepare`, its MCP
   servers, its notes or its timeouts. A wrong gate, a timeout that is too
   short, or an MCP server that moved can need such a change. Edit the stack
   in the workflow file, run
   `delegate run --resume <run-id> --stack-changed --dry-run`, and show the
   difference to the owner. Then add `--stack-changed` to the resume or to the
   retry, for example
   `delegate run --detach --resume <run-id> --retry <ticket> --stack-changed`.
   The engine writes `stack-change` with the old and the new value of each
   changed field, before `resume`. A later resume compares with it, so it
   needs no flag. The flag with no change of a stack is refused. A change of
   `ticket-start` or `keep-worktrees` is never accepted: start a new run.
   An invariant violation ends a run for good: a resume, a plan change and a
   retry of that run are refused. Start a new run.

### See the runs of each host
To see the runs of each host, run `delegate runs`. It lists the runs of
this machine, and the runs of each other host that the run index or the key
`hosts` of the configuration file names. Its first line names the
configuration file, the run index and the hosts that it read.

The run index and the hosts are settings of the machine and of the person.
An agent never writes the configuration file
(`~/.config/delegate/config.toml`), never edits, copies or deletes a file of
the run index or of the store of last answers, and never sets
`DELEGATE_INDEX`. When `delegate runs` shows a host as `unreachable`, tell
the person the reason from the row under the host. Do not change a setting.

### Change the plan of a run
A run can take a new ticket without a new run. Do these steps in this order:

1. Pause the run with `delegate pause <run-id>`. You can also change a run
   that stopped or ended.
2. Edit the workflow file that the run started from. Add a ticket at the end,
   or insert it before a ticket that has not started.
3. Run `delegate run --resume <run-id> --dry-run`. It changes nothing.
4. Review each later ticket that the dry run names (rule 6 below).
5. Resume with `delegate run --detach --resume <run-id> --reviewed <ids>`,
   or with `--reviewed all`.

The engine compares the workflow with the newest plan of the run, and applies
these rules:

1. **The built part is fixed.** Each ticket up to the last ticket that started
   keeps its id, its text, its stack, its `blocked-by` and its place. The
   engine refuses a change to one of them, and names the ticket and the field.
2. **A new ticket goes after the built part.** Put it at the end, or before a
   ticket that has not started. To make a ticket wait on the new work, add the
   new ticket to its `blocked-by`.
3. **A ticket that has not started can change or go.** A ticket that has
   started cannot be removed.
4. **No built work changes.** The engine refuses a new ticket before a ticket
   that started. Retry the step, or start a new run.
5. **A new ticket gets its own gates and verifier,** also in `economy` mode
   after the verification of the chain. In `economy` mode a new ticket starts
   from the last built ticket before it. After a chain whose verification
   failed, the engine refuses a new ticket, unless the resume also has
   `--retry <tip>` for the ticket at the tip of that chain. With the retry,
   the chain goes on: the first new ticket starts from the tip, and the
   verification of the chain runs again over the whole chain. The other way
   is a new run.
6. **Review each later ticket before the resume.** A later ticket has not
   started and comes after an added or changed ticket. It was written before
   the change, so a precondition can be wrong now. Run
   `delegate run --resume <run-id> --dry-run` first. It prints the old order,
   the new order, the verdict of each rule, and each later ticket, with the
   text of each added or changed ticket. Read each later ticket against the new
   work. Change its text or its `blocked-by` where a precondition changed.
   Then resume with `--reviewed <ids>` or `--reviewed all`. Without a
   `--reviewed` that covers each later ticket, the engine refuses the resume.
7. **The later tickets check again when they build.** The specialist brief and
   the verifier brief of each later ticket get the section "Plan change". A
   specialist whose ticket no longer fits reports `blocked` with the reason,
   and builds nothing. Read that reason, and change the plan again.

The journal records each change as `plan-change`. `delegate status` counts the
new tickets. A refused resume writes no journal line, starts no agent, and
exits 1 with the ticket and the field at fault. With `--detach`, the command
applies these rules before it starts the run process. A plan change is refused
for a run that an invariant violation ended: start a new run.

## Tell the owner before you change the course of a run

The owner of the work must see each change to a run before it happens. A
change of the course is a pause, a stop, an abandon, a retry, or a new run that
replaces a run. Use a command of the engine for each one. A run that you change
by hand leaves a journal that does not tell what happened.

1. **Tell the owner first.** Before you change the course of a run, tell the
   owner three things: the run id, the reason, and the exact command that you
   will run. Then run that command, and no other.
2. **An earlier approval does not cover a later step.** The owner who agreed to
   a pause did not agree to an abandon. Tell the owner again before each step.
3. **Use the commands of the engine.** Never use `kill` on a process id of the
   engine: use `delegate stop <run-id>`. Never remove a state directory, a
   worktree, a ticket branch or a run directory by hand: use
   `delegate clean --abandon <run-id> --reason "<text>"`.
4. **Check the engine before you start a run.** Before you start a run, check
   that the engine on the host is the version that the docs of the repository
   name. A different version can read a workflow or a journal in a different
   way. `delegate --version` prints the version of the engine.

The table gives the command for each case. Run `delegate status <run-id>` first,
and show its output to the owner with the command.

| Case | What to do |
| --- | --- |
| An invalid verdict: the verifier wrote a verdict that the engine refuses, and the step failed | Tell the owner. Then run `delegate run --detach --resume <run-id> --retry <ticket>`. The retry uses the worktree and the commits again. |
| A failed economy chain: the gates or the verifier of the chain failed after the fix-up rounds, also for a gate that failed one time and then passes | Tell the owner. Then run `delegate run --detach --resume <run-id> --retry <tip>`, where `<tip>` is the ticket at the tip of the chain: the retry line at the end of the run names it. The retry needs no commit. It builds the other tickets of the chain again, runs the gates on the tip again, and starts a fresh verifier. The fix-up rounds before the retry do not count. Do not run the verifier outside the engine. |
| A stack of the run must change in the middle of the run: a gate that is wrong (it fails for a cause that is not the work), a timeout that is too short, or an MCP server that moved | Tell the owner what changes and why. Edit the stack in the workflow file. Run `delegate run --resume <run-id> --stack-changed --dry-run` and show the difference to the owner: it exits 0 and says that the resume records it. Then run `delegate run --detach --resume <run-id> --stack-changed`, with `--retry <ticket>` when a step failed because of the stack. The journal records `stack-change`. Without the flag, the engine refuses the resume and names it. Do not give the flag when no stack changes: the engine refuses that too. |
| A specialist reported `partial` or `blocked` for a cause that is not a hotspot, in `assure` mode: for example, the permission mode of the host refused the edit of a file | Tell the owner. Remove the cause, for example give the permission that the host refused. Then run `delegate run --detach --resume <run-id> --retry <ticket>`. The specialist continues in the worktree of the step, with its commits, and the continuation brief gives the `blocked_reason` of its report. The retry line at the end of the run names this retry. Do not start the ticket again with a new text: that loses the commits of the specialist. When the reason names a hotspot path, use the next row. |
| Red gates that need a change of a hotspot path, for example a committed agent pair that is not the render of the code: the specialist or the fix-up specialist reported `partial` or `blocked`, and named the coordinator | Make the change yourself, as one commit on the branch of the ticket, in its worktree. In `economy` mode, use the ticket at the tip of the chain. The commit changes only hotspot paths. Then run `delegate run --detach --resume <run-id> --retry <ticket> --coordinator-commit <sha>`. The hotspot check does not count that commit, and the gates and the verifier check it. Do not finish the chain outside the engine. |
| A new ruling of the owner in the middle of a run, for a ticket that failed | Edit the text of that ticket in the workflow. Run `delegate run --resume <run-id> --retry <ticket> --dry-run` and show the verdict to the owner. Then run `delegate run --detach --resume <run-id> --retry <ticket> --reviewed all`. In `economy` mode, the text of a ticket that the verification of the chain failed cannot change: add new tickets after the chain, as the next row tells. |
| New tickets with rulings of the owner after a failed economy chain | Add the tickets to the workflow. Run `delegate run --resume <run-id> --retry <tip> --dry-run`, where `<tip>` is the ticket at the tip of the chain, and show the verdict to the owner. Then run `delegate run --detach --resume <run-id> --retry <tip>`. The first new ticket starts from the tip, and the verification of the chain runs again over the whole chain. Without `--retry <tip>`, the engine refuses the new tickets. |
| A new ruling of the owner for a ticket that has not started | Pause with `delegate pause <run-id>`, change the workflow, and follow the steps of "Change the plan of a run". |
| A stop now: the owner wants the run to stop with no wait | Tell the owner that the run can lose the work of a running agent. Then run `delegate stop <run-id>`. Go on later with `delegate run --detach --resume <run-id>`. |
| Give up on a run: the owner does not want the run to go on | Tell the owner that the command removes the worktrees and the branches of the tickets, also with work that is not committed. Then run `delegate clean --abandon <run-id> --reason "<text>"`. To do the work again, start a new run. |
| A dev server that refuses a path with `.git` | Use the default state root. It is `$XDG_STATE_HOME/delegate`, or `~/.local/state/delegate`, and has no `.git` component. Do not set `DELEGATE_STATE_ROOT` to a path in the git directory. Run `delegate run --dry-run <workflow>` to see the state directory. A run that started in the git directory stays there: abandon it, and start a new run. |
| A run of an engine version before #221 has a worktree in a repository, and Claude Code refuses a worktree-isolated agent spawn there | The engine of those versions writes an `includeIf` section to the configuration of the repository for each worktree. While a run has a worktree in a repository, Claude Code refuses each worktree-isolated agent spawn in that repository. A frontmatter `isolation: worktree` fails also when the Agent call has no `isolation`. Spawn an agent with no worktree isolation until the run ends and its worktrees go. Do not remove the sections by hand while the run is active, because that removes the push guard of its worktrees. |

## Shared mutable resources are single-writer
Even with disjoint file boundaries, actions against a shared live resource (a
deploy target, a prod DB, an external service) must be serialized to the
coordinator — no file boundary prevents two concurrent deploys from racing.
