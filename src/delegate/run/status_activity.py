"""The activity of the agents and the gates of a run, for the snapshot of `delegate status` (#335, #379).

The snapshot of a ticket (`delegate.run.status`) and the chain row of a stack (`delegate.run.status_chain`) count the
tokens and the idle time of their agents with the same functions, and the age of the log of the gate that runs. The
reader of the event streams is the `activity` method of the harness adapter of the run, so this module imports no adapter.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from ..ports.harness import Activity
from . import domain
from .events import ROLE_FIXUP, ROLE_SPECIALIST, ROLE_VERIFIER
from .journal import event_time
from .status_model import ReaderOf, StreamReader

# The phase of the agent that an `agent-start` event names, by its `role`.
PHASE_OF_ROLE: dict[str, str] = {
    ROLE_SPECIALIST: domain.PHASE_SPECIALIST, ROLE_VERIFIER: domain.PHASE_VERIFIER, ROLE_FIXUP: domain.PHASE_FIXUP,
}

# The events that end an agent run.
AGENT_RESULTS: frozenset[str] = frozenset({"adapter-result", "fixup-result", "verify-result"})


def seconds_between(start: datetime, end: datetime) -> int:
    return max(0, int((end - start).total_seconds()))


def agent_counts(
    streams: list[str], totals: dict[str, Activity], live: dict[str, object] | None, activity: StreamReader, now: datetime
) -> tuple[int | None, int | None, int | None]:
    """The new tokens, the cache reads and the idle seconds of the agents of `streams`, as a ticket and a chain count them.

    An agent that ended has its totals in `totals`; only an agent that runs (`live` is its `agent-start`), or an earlier
    journal, needs the stream. A stream that cannot be read gives no counts, and no idle time when its agent runs.
    """
    tokens: tuple[int, int] | None = (0, 0)  # the new tokens and the cache reads
    idle = None
    for stream in streams:
        is_live = live is not None and stream == str(live["event_stream"])
        found = totals[stream] if stream in totals and not is_live else read_stream(activity, Path(stream), is_live)
        if found is None:
            tokens = None  # a count without this agent is not the count of the ticket
            continue
        if tokens is not None:
            tokens = (tokens[0] + found.tokens_new, tokens[1] + found.tokens_cache)
        if is_live:
            idle = seconds_between(found.last_event or event_time(live), now)  # type: ignore[arg-type, union-attr]
    return (*tokens, idle) if tokens is not None else (None, None, idle)


def log_idle_seconds(log: Path, now: datetime) -> int | None:
    """The seconds from the last change of a gate log to `now`, or None when the log cannot be read.

    The status only shows data, so a log that is missing, or that the process cannot reach, gives no idle time and
    is not an error.
    """
    try:
        changed = log.stat().st_mtime
    except OSError:
        return None
    return seconds_between(datetime.fromtimestamp(changed, now.tzinfo), now)


def journal_totals(event: dict[str, object]) -> Activity | None:
    """The totals that a result event of an agent holds, or None for a journal of an earlier version that has none (#183).

    The engine reads the stream of an agent once, when the session ends, and writes the new tokens (`tokens_new`), the
    cache reads (`tokens_cache`) and the time of the last activity (`last_event`) into the result event. The stream of
    an agent that ended never changes, so the views take these facts from the journal.
    """
    try:
        new, cache = event["tokens_new"], event["tokens_cache"]
        if not isinstance(new, int) or not isinstance(cache, int) or isinstance(new, bool) or isinstance(cache, bool):
            return None
        last = event.get("last_event")
        return Activity(new, cache, None if last is None else datetime.fromisoformat(str(last)))
    except (KeyError, ValueError):
        return None  # a result event with no totals, or with totals that the view cannot use: the stream is the source


class _CachedReader:
    """A reader of event streams that parses a stream again only when the stream changed (#183).

    It keeps the last `Activity` of each path, with the size and the modification time of the file at that time. The live
    view asks for the same stream many times in a second; the stream of an agent that works changes, the others do not.
    A stream that cannot be read is not kept: the error goes up, and the next call tries again. The file is looked at
    before it is parsed, so a write during the parse makes the key old, and the next call parses the stream again.
    """

    def __init__(self, reader: StreamReader) -> None:
        self._reader = reader
        self._kept: dict[Path, tuple[tuple[int, int], Activity]] = {}

    def __call__(self, stream: Path) -> Activity:
        info = stream.stat()
        key = (info.st_size, info.st_mtime_ns)
        kept = self._kept.get(stream)
        if kept is not None and kept[0] == key:
            return kept[1]
        found = self._reader(stream)
        self._kept[stream] = (key, found)
        return found


def caching(reader_of: ReaderOf) -> ReaderOf:
    """`reader_of` with a `_CachedReader` for each adapter name, so that all calls of a live view share one cache."""
    readers: dict[str, StreamReader | None] = {}

    def cached(adapter: str) -> StreamReader | None:
        if adapter not in readers:
            found = reader_of(adapter)
            readers[adapter] = None if found is None else _CachedReader(found)
        return readers[adapter]

    return cached


def read_stream(activity: StreamReader, stream: Path, is_live: bool) -> Activity | None:
    """The activity in a stream, or None when the stream cannot be read.

    The stream of the agent that runs now (`is_live`) can be missing before the harness opens it: it then has no
    activity yet. Any other failure is a stream that cannot be read: a missing stream of an agent that ended, a parent
    directory that the process cannot search, a file that it cannot read, a directory, not text, not an event stream of
    the harness, or an event that the reader cannot use. The status only shows data, so it then shows no tokens and no
    activity for that agent, and does not fail. `delegate run` keeps the errors of the reader.
    """
    try:
        if is_live:
            try:
                stream.stat()
            except (FileNotFoundError, NotADirectoryError):
                return Activity(0, 0, None)  # the harness has not opened the stream yet
        return activity(stream)
    except Exception:  # noqa: BLE001 - any failure to read one stream is no data for that agent
        return None
