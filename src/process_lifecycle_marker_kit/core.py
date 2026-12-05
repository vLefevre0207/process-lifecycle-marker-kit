"""Core implementation of the process lifecycle marker.

Design decisions worth stating up front:

* Time is injected. ``LifecycleMarker`` takes a ``clock`` callable returning
  seconds as a float. Tests pass a fake clock; production code passes
  ``time.monotonic``. Nothing here reads the wall clock, so a record's
  ``uptime_ms`` is monotonic and immune to NTP steps.

* ``boot_id`` is a 32-character hex string drawn from ``os.urandom``. It is
  not a UUID because we do not need the version/variant bits, and a plain
  hex token is easier to grep for in logs.

* Records are emitted through an injected ``emit`` callable that receives a
  single pre-formatted string. We do not depend on the ``logging`` module so
  that callers can route records to whatever sink they already use, and so
  that tests can capture output without touching global logging state.

* ``uptime_ms`` is computed as an integer number of milliseconds, truncated
  toward zero, from the difference between the current clock reading and the
  reading captured at startup. We never compare floats for equality.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Callable, Optional

DEFAULT_LOGGER_NAME = "process.lifecycle"

# Number of random bytes behind a boot id. 16 bytes -> 32 hex chars, which is
# plenty to distinguish concurrent boots without inviting UUID parsing code.
_BOOT_ID_BYTES = 16


def new_boot_id() -> str:
    """Return a fresh 32-character lowercase hex boot identifier.

    Uses ``os.urandom`` rather than ``uuid4`` because the identifier is only
    ever compared for equality and printed; the UUID layout would add noise
    without adding meaning.
    """
    return os.urandom(_BOOT_ID_BYTES).hex()


@dataclass(frozen=True)
class MarkerRecord:
    """A single lifecycle boundary record.

    Attributes:
        event: Either ``"startup"`` or ``"shutdown"``.
        boot_id: The identifier shared by every record from one process boot.
        uptime_ms: Milliseconds since the marker was created, truncated.
        logger: The logger name embedded in the formatted line.
    """

    event: str
    boot_id: str
    uptime_ms: int
    logger: str = DEFAULT_LOGGER_NAME


def format_record(record: MarkerRecord) -> str:
    """Render a :class:`MarkerRecord` as a single log line.

    The format is deliberately flat ``key=value`` pairs so it survives being
    pasted into grep, awk, or a log query language without a parser:

        logger=process.lifecycle event=startup boot_id=<hex> uptime_ms=0

    Values are never quoted; the boot id is hex and the event names are fixed
    literals, so no escaping is required.
    """
    return (
        f"logger={record.logger} "
        f"event={record.event} "
        f"boot_id={record.boot_id} "
        f"uptime_ms={record.uptime_ms}"
    )


class LifecycleMarker:
    """Emits startup and shutdown records for one process boot.

    The marker captures the clock reading when it is constructed. That
    reading is the zero point for ``uptime_ms`` on every record it emits.

    Args:
        emit: Callable receiving one formatted string per record. Defaults to
            printing to stdout.
        clock: Callable returning seconds as a float. Defaults to
            ``time.monotonic``.
        logger: Logger name placed in each record.
        boot_id: Override the generated boot id. Mainly useful in tests and
            when a supervisor assigns the id externally.

    Calling :meth:`startup` or :meth:`shutdown` more than once raises
    :class:`RuntimeError`. A process has exactly one boot and one shutdown
    boundary; silently emitting duplicates would corrupt any query that counts
    sessions by these markers.
    """

    def __init__(
        self,
        emit: Optional[Callable[[str], None]] = None,
        clock: Callable[[], float] = time.monotonic,
        logger: str = DEFAULT_LOGGER_NAME,
        boot_id: Optional[str] = None,
    ) -> None:
        if not logger:
            raise ValueError("logger name must be a non-empty string")
        self._emit = emit if emit is not None else _print_emit
        self._clock = clock
        self._logger = logger
        self._boot_id = boot_id if boot_id is not None else new_boot_id()
        self._start_reading = clock()
        self._started = False
        self._stopped = False

    @property
    def boot_id(self) -> str:
        """The boot identifier shared by every record from this marker."""
        return self._boot_id

    @property
    def logger(self) -> str:
        """The logger name embedded in emitted records."""
        return self._logger

    def _uptime_ms(self) -> int:
        """Milliseconds since construction, truncated toward zero.

        A clock that goes backwards (a fake clock in a test, or a caller who
        passed the wrong function) would produce a negative uptime. We clamp
        at zero rather than raise: a log line with ``uptime_ms=0`` is still
        useful, an exception during shutdown is not.
        """
        elapsed = self._clock() - self._start_reading
        if elapsed < 0:
            return 0
        return int(elapsed * 1000)

    def startup(self) -> MarkerRecord:
        """Emit the startup record and return it.

        Raises:
            RuntimeError: If startup was already emitted.
        """
        if self._started:
            raise RuntimeError("startup record already emitted")
        self._started = True
        return self._emit_record("startup")

    def shutdown(self) -> MarkerRecord:
        """Emit the shutdown record and return it.

        Raises:
            RuntimeError: If shutdown was already emitted, or if startup was
                never emitted. A shutdown without a startup cannot be paired
                by a log query, so we refuse it instead of emitting an orphan.
        """
        if self._stopped:
            raise RuntimeError("shutdown record already emitted")
        if not self._started:
            raise RuntimeError("shutdown emitted before startup")
        self._stopped = True
        return self._emit_record("shutdown")

    def _emit_record(self, event: str) -> MarkerRecord:
        record = MarkerRecord(
            event=event,
            boot_id=self._boot_id,
            uptime_ms=self._uptime_ms(),
            logger=self._logger,
        )
        self._emit(format_record(record))
        return record


def _print_emit(line: str) -> None:
    """Default sink: one line to stdout, flushed.

    Flushing matters because the shutdown record is often the last thing a
    process writes before exiting, and a buffered line would be lost.
    """
    print(line, flush=True)
