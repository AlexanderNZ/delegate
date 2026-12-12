"""The chain rows of an `economy` run, for the snapshot of `delegate status` and the live view of `delegate watch` (#196, #379).

The rows read the events of the current pass of the chain verification, and the events of the pass that gave each
ACCEPT that the current pass keeps (`run_state.ChainPass.kept`). The verdict column of the report reads the verdicts of
the chain from `chain_verdicts`, by the same rule.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from ..ports.harness import Activity
from . import domain, run_state
from .journal import event_time
from .status_activity import AGENT_RESULTS, PHASE_OF_ROLE, agent_counts, journal_totals, log_idle_seconds, seconds_between
from .status_model import ACCEPTED, FAILED, REJECTED, RUNNING, ChainSnapshot, StreamReader

# The phase of the verification of an `economy` chain that an event starts. In `economy` mode only the chain verifies.
# A `gate-start` or a `gate-skip` starts the phase `gates` only when its phase is the phase of the chain gates.
_PHASE_OF_CHAIN_EVENT: dict[str, str] = {
    "verify-start": domain.PHASE_VERIFIER, "fixup-start": domain.PHASE_FIXUP,
    "gate-start": domain.PHASE_GATES, "gate-skip": domain.PHASE_GATES,
}


def _chain_phase_of(event: dict[str, object]) -> str | None:
    """The phase of the verification of an `economy` chain that an event starts, or None for an event that starts none.

    The gates of one ticket are not the gates of the chain, so a `gate-start` or a `gate-skip` counts only in its phase
    `chain`. The agent of the verifier or of a fix-up specialist starts its phase too: in `economy` mode only the chain
    runs them. A `retry` at the chain fix-up starts the phase `fix-up`: the stopped fix-up runs again.
    """
    kind = str(event["event"])
    if kind in ("gate-start", "gate-skip") and event.get("phase") != domain.GATES_OF_CHAIN:
        return None
    if kind == "retry":
        # A retry at the chain fix-up goes on with the verification: the engine runs the stopped fix-up again (#297).
        return domain.PHASE_FIXUP if event.get("phase") == domain.RETRY_CHAIN_FIXUP else None
    if kind == "agent-start":
        role = str(event["role"])
        return PHASE_OF_ROLE[role] if role != "specialist" else None
    return _PHASE_OF_CHAIN_EVENT.get(kind)


def chain_progress(events: list[dict[str, object]], now: datetime) -> tuple[str | None, int]:
    """The phase of the verification of an `economy` chain, and the seconds since it started. (None, 0) before it starts.

    `events` are the events of the current pass of the chain (`run_state.fold(...).chain.start`). The verification starts with the first
    gate of the chain in the pass, and its
    phase follows the newest `gate-start` or `gate-skip` of the chain gates (`gates`), `verify-start` (`verifier`), or
    `fixup-start` (`fix-up`). After a fix-up round, the gates of the chain run again, so the phase is `gates` again.
    """
    phase, started = None, None
    for event in events:
        found = _chain_phase_of(event)
        if found is not None:
            phase, started = found, started or event_time(event)
    return phase, seconds_between(started, now) if started else 0


# The events of the chain of one stack that the chain row reads, beside the events that start a phase.
_CHAIN_RESULT_EVENTS: frozenset[str] = frozenset({"gate-result", "verdict", "step-end", *AGENT_RESULTS})


def _chains(
    events: list[dict[str, object]], plan: list[str], stacks: dict[str, object], activity: StreamReader | None, now: datetime,
    stopped: bool, run_ended: bool,
) -> list[ChainSnapshot]:
    """The chain row of each stack that started its verification in an `economy` run (#196).

    The engine names the chain of a stack by the last ticket of the stack: the gates, the verifier and the fix-up rounds
    of the chain carry that ticket. A group is the events of one such ticket from its first event of the chain. A new
    `step-start` ends its group. `events` are the events of the current pass of the chain (`run_state.fold(...).chain.start`, the
    rule of the engine): the chain after the start of the pass is a new one, and the first pass of each stack is gone, also when
    the `retry` names the tip of the chain and not the last ticket of the stack (#304). A `retry` at the chain fix-up starts no
    new pass, so its group keeps the fix-up rounds and the time before it (#297).

    The chain is `accepted` when its newest verdict is ACCEPT. It is `rejected` when its last ticket failed after the
    chain started (red gates, a crash), when its newest verdict is not ACCEPT and no fix-up follows it and a ticket
    failed after it, or when the run ended with no ACCEPT. Else it is `running`. While a run is stopped, paused or
    halted, no gate and no agent works, so the row has neither (as a ticket row has not).
    """
    chain = domain.GATES_OF_CHAIN
    groups: dict[str, list[tuple[int, dict[str, object]]]] = {}
    failures: list[int] = []  # the position of each `step-end` that failed a ticket
    for index, event in enumerate(events):
        kind, ticket = str(event["event"]), event.get("ticket")
        if kind == "step-end" and event.get("state") == FAILED:
            failures.append(index)
        if not isinstance(ticket, str):
            continue
        if kind == "step-start":
            groups.pop(ticket, None)
        elif _chain_phase_of(event) is not None or (ticket in groups and kind in _CHAIN_RESULT_EVENTS and event.get("phase", chain) == chain):
            groups.setdefault(ticket, []).append((index, event))
    found: dict[str, ChainSnapshot] = {}
    newest: dict[str, int] = {}
    for ticket, group in groups.items():
        row = _chain_of(ticket, group, failures, plan, stacks, activity, now, stopped, run_ended)
        if row.stack not in newest or group[-1][0] > newest[row.stack]:
            found[row.stack], newest[row.stack] = row, group[-1][0]
    return list(found.values())


def chain_rows(
    events: list[dict[str, object]], chain_pass: run_state.ChainPass, plan: list[str], stacks: dict[str, object],
    activity: StreamReader | None, now: datetime, stopped: bool, run_ended: bool,
) -> list[ChainSnapshot]:
    """The chain row of each stack of the current pass of the chain (see `_chains`), after the row of each kept ACCEPT.

    A stack that keeps the ACCEPT of an earlier pass (`run_state.ChainPass.kept`, #379) has the row of that pass: it is
    accepted, with the verdict, the time and the tokens of that pass. A row of the current pass of the same stack wins.
    """
    rows = {
        row.stack: row
        for kept in chain_pass.kept
        for row in _chains(events[kept.start : kept.end], plan, stacks, activity, now, True, False) if row.stack == kept.stack
    }
    rows.update((row.stack, row) for row in _chains(events[chain_pass.start :], plan, stacks, activity, now, stopped, run_ended))
    return list(rows.values())


def chain_verdicts(events: list[dict[str, object]], chain_pass: run_state.ChainPass) -> list[dict[str, object]]:
    """The `verdict` events of the chain that a view shows: the ACCEPT of each kept stack, then the verdicts of the current pass.

    The verdicts of a pass before the current pass do not count (#304), except the verdicts of a stack that keeps its
    ACCEPT from that pass (`run_state.ChainPass.kept`, #379).
    """
    kept = [
        event for found in chain_pass.kept for event in events[found.start : found.end]
        if event["event"] == "verdict" and event.get("stack") == found.stack
    ]
    return kept + [event for event in events[chain_pass.start :] if event["event"] == "verdict"]


def _chain_of(
    ticket: str, group: list[tuple[int, dict[str, object]]], failures: list[int], plan: list[str], stacks: dict[str, object],
    activity: StreamReader | None, now: datetime, stopped: bool, run_ended: bool,
) -> ChainSnapshot:
    """The chain row of the stack of `ticket` from the `group` of its chain events (see `_chains`)."""
    phase, started = None, None
    streams: list[str] = []
    totals: dict[str, Activity] = {}
    live: dict[str, object] | None = None  # the `agent-start` of the agent that runs now
    gate: dict[str, object] | None = None  # the `gate-start` of the gate that runs now
    verdict: tuple[int, dict[str, object]] | None = None
    fixup_round, failed = 0, None
    for index, event in group:
        kind = str(event["event"])
        found = _chain_phase_of(event)
        if found is not None:
            phase, started, verdict = found, started or event_time(event), None  # a phase after a verdict: the chain goes on
        if kind == "agent-start":
            live = event
        elif kind in AGENT_RESULTS:
            live = None
            ended_totals = journal_totals(event)
            if ended_totals is not None:
                totals[str(event["event_stream"])] = ended_totals
        elif kind == "gate-start":
            gate = event
        elif kind == "gate-result":
            gate = None
        elif kind == "fixup-start":
            fixup_round = int(event["round"])  # type: ignore[call-overload]
        elif kind == "retry":
            failed = None  # the retry at the chain fix-up revives the tickets that the stop failed
        elif kind == "verdict":
            verdict = (index, event)
        elif kind == "step-end" and event.get("state") == FAILED:
            failed = failed or event
        if "event_stream" in event and str(event["event_stream"]) not in streams:
            streams.append(str(event["event_stream"]))
    assert started is not None  # a group starts with an event of a phase
    last_event = group[-1][1]
    accepted = verdict is not None and domain.is_accepted(str(verdict[1]["verdict"]))
    refused = verdict is not None and not accepted and any(position > verdict[0] for position in failures)
    if accepted:
        state, ended = ACCEPTED, event_time(verdict[1])  # type: ignore[index]
    elif failed is not None or refused or run_ended:
        state = REJECTED
        ended = event_time(failed if failed is not None else verdict[1] if verdict is not None else last_event)
    else:
        state, ended = RUNNING, None
    running = state == RUNNING
    if stopped:
        live = gate = None
    new, cache, idle = (None, None, None) if activity is None else agent_counts(streams, totals, live, activity, now)
    stack = stacks.get(ticket)
    after = next((t for t in reversed(plan) if stack is not None and stacks.get(t) == stack), ticket)
    return ChainSnapshot(
        stack=str(stack) if stack is not None else "chain", phase=phase if running else None, state=state,
        elapsed_seconds=seconds_between(started, ended or now), gate_command=None if gate is None else str(gate["command"]),
        gate_idle_seconds=None if gate is None else log_idle_seconds(Path(str(gate["gate_log"])), now), tokens_new=new, tokens_cache=cache,
        verdict=None if running or verdict is None else str(verdict[1]["verdict"]), idle_seconds=idle,
        fixup_round=fixup_round, after=after, gate_name=None if gate is None or not gate.get("name") else str(gate["name"]),
    )
