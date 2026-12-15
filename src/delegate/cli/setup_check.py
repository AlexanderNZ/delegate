"""The setup check of `delegate run --dry-run` (#182, #216).

A run fails for two reasons of setup that show late: an agent file that is missing, which fails the first agent of its
stack, and a workflow gate that the verifier guard does not permit, which shows when the verifier tries to run it. The
gates of a stack come from two places that nothing else compares: the workflow (`stacks.gates`, which the engine runs)
and the declaration (`gateCommands`, which became the allow list of the verifier guard, ADR 0004).

The check knows no harness. For each stack, it asks the adapter of the workflow to seal the specialist and the verifier
into a temporary directory (`Adapter.seal`): the adapter looks in the directories of its harness, the project directory
first, then the user directory. Then it asks the adapter whether the guard of the sealed verifier permits each gate of
the stack (`Adapter.permits`). The temporary directory goes away when the check ends.

After that, for each stack with no problem, the check runs the guard probe of the sealed verifier (#219, `run/probe.py`)
when the adapter has `probes_guard`: a short session on the tier `cheap` that must show a denial of the command
`touch delegate-guard-probe`. A result other than `denied` is a problem of the stack. One verifier that two stacks name
is probed once. A denied probe of the same seal and harness version in the last 24 hours starts no session (#346,
`run/probe_memory.py`), and its line names the time of the kept result. A denied probe of the dry run is kept, so the run
that follows it starts no probe session either.

An adapter with no check (for example a scripted adapter of a test) gets one line that says the check was skipped.
This module is in `cli/`, because it reads the run context (the workflow).
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from ..ports.harness import Adapter, AdapterError, SealedAgent
from ..ports.vcs import VcsError, VersionControl
from ..run.agents import unpermitted_gates
from ..run.probe import DENIED, PROBE_TIER, Probe, describe_tries, refusal, remembered_or_probed
from ..run.probe_memory import ProbeMemory, memory_of
from ..run.workflow import Stack, Workflow
from ..shared.tiers import Tiers


@dataclass
class SetupCheck:
    """The result: lines for standard output, and one message for each problem."""

    lines: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


def check_setup(workflow: Workflow, adapter: Adapter, repo: Path, tiers: Tiers, vcs: VersionControl) -> SetupCheck:
    """Check the agent files, the verifier gates and the guard of each stack of `workflow`, through `adapter`.

    `repo` is the project directory. `tiers` gives the model of the guard probe, and `vcs` makes its repository. The check
    changes nothing outside temporary directories that it removes, except the kept result of a denied probe (#346).
    """
    result = SetupCheck()
    if not getattr(adapter, "checks_setup", False):
        result.lines.append(f"setup check skipped: the adapter {workflow.adapter!r} has no check of its agent files and its verifier guard")
        return result
    with tempfile.TemporaryDirectory(prefix="delegate-setup-check-") as scratch:
        probed: dict[str, Probe | None] = {}  # the probe of each verifier, so that a verifier of two stacks runs one probe
        memory = memory_of(adapter)
        for stack in workflow.stacks.values():
            problems, sealed = _stack_problems(workflow.adapter, adapter, stack, repo, Path(scratch) / stack.name)
            if problems:
                result.problems.extend(problems)
                continue
            result.lines.append(f"stack {stack.name}: checked")
            if sealed is None or not getattr(adapter, "probes_guard", False):
                continue
            if stack.verifier not in probed:
                stream = Path(scratch) / f"{stack.name}-probe.stream.jsonl"
                probed[stack.verifier] = _probe(adapter, tiers, vcs, sealed, stream, stack, result, memory)
            probe = probed[stack.verifier]
            if probe is None:
                continue
            tries = describe_tries(probe)
            if probe.result == DENIED and probe.kept_time is not None:
                result.lines.append(f"stack {stack.name}: guard probe denied (remembered from {probe.kept_time})")
            elif probe.result == DENIED:
                result.lines.append(f"stack {stack.name}: guard probe denied" + (f" ({tries})" if tries else ""))
            else:
                result.problems.append(f"stack {stack.name}: {refusal(stack.verifier, probe.result, tries)}")
    return result


def _probe(
    adapter: Adapter, tiers: Tiers, vcs: VersionControl, sealed: SealedAgent, stream: Path, stack: Stack, result: SetupCheck, memory: ProbeMemory,
) -> Probe | None:
    """The guard probe of the sealed verifier, or its kept result in `memory`, or `None` after a problem that the function added to `result`."""
    try:
        model = tiers.model_for(PROBE_TIER, adapter.tier_column)
        return remembered_or_probed(adapter, vcs, sealed, model, stream, memory)
    except (KeyError, ValueError):
        result.problems.append(f"stack {stack.name}: the tier table has no model of the tier {PROBE_TIER!r} for the guard probe")
    except (AdapterError, VcsError) as error:
        result.problems.append(f"stack {stack.name}: the guard probe of the verifier {stack.verifier!r} could not run: {error}")
    return None


def _stack_problems(name: str, adapter: Adapter, stack: Stack, repo: Path, scratch: Path) -> tuple[list[str], SealedAgent | None]:
    """The problems of one stack, and its sealed verifier (None when the stack has no sealed verifier)."""
    problems: list[str] = []
    sealed: dict[str, SealedAgent] = {}
    for agent in (stack.specialist, stack.verifier):
        try:
            found = adapter.seal(agent, repo, scratch / agent)
        except AdapterError as error:
            problems.append(f"stack {stack.name}: the agent {agent!r} cannot be sealed for {name}: {error}")
            continue
        if found is None:
            looked = ", ".join(str(path) for path in adapter.agent_paths(agent, repo))
            problems.append(f"stack {stack.name}: the agent {agent!r} has no agent file for {name}; looked in {looked}")
        else:
            sealed[agent] = found
    if stack.verifier in sealed:
        problems.extend(unpermitted_gates(adapter, stack, sealed[stack.verifier], repo))
    return problems, sealed.get(stack.verifier)
