# process-lifecycle-marker-kit

Emits a startup log line and a shutdown log line, both tagged with the same
random `boot_id` and with the milliseconds elapsed since the marker was
created, so a log query can bound a session by process boundary markers.

```python
import time
from process_lifecycle_marker_kit import LifecycleMarker

marker = LifecycleMarker()
marker.startup()
# ... application runs ...
marker.shutdown()
```

That prints two lines to stdout:

```
logger=process.lifecycle event=startup boot_id=9f3c... uptime_ms=0
logger=process.lifecycle event=shutdown boot_id=9f3c... uptime_ms=4127
```

Both records carry the same `boot_id`, so a query like
`event=startup boot_id=X OR event=shutdown boot_id=X` returns exactly the
boundaries of one process run, even when several processes share a log file.

## Why this exists

Log files interleave output from processes that restart, crash, and overlap.
Picking out "everything from this run" normally means guessing at timestamps,
and timestamps are exactly the thing that gets skewed by clock adjustments
and by log shippers that buffer. A pair of lines that share a random token is
a boundary a query can rely on.

The trade-off: the marker emits through a callable you supply, and it does
not touch the `logging` module. That keeps it usable from a plain script, a
logging handler, or a test that just wants a list of strings, but it also
means you have to wire it to your sink yourself. The default sink is
`print` to stdout.

## API

The package exports exactly five names.

- `LifecycleMarker(emit=None, clock=time.monotonic, logger="process.lifecycle", boot_id=None)`
  - `emit` is called with one formatted string per record. Defaults to
    printing to stdout with a flush.
  - `clock` returns seconds as a float. Defaults to `time.monotonic`.
    Inject a fake clock in tests; nothing here reads the wall clock.
  - `boot_id` overrides the generated identifier, for a supervisor that
    assigns one.
  - `.startup() -> MarkerRecord` emits the startup line. Raises
    `RuntimeError` if called twice.
  - `.shutdown() -> MarkerRecord` emits the shutdown line. Raises
    `RuntimeError` if called twice, or if startup was never emitted.
  - `.boot_id` and `.logger` expose the values in use.
- `MarkerRecord` is a frozen dataclass with `event`, `boot_id`,
  `uptime_ms`, and `logger`.
- `format_record(record) -> str` renders a record; use it if you want the
  line without emitting it.
- `new_boot_id() -> str` returns a fresh 32-character lowercase hex string.
- `DEFAULT_LOGGER_NAME` is `"process.lifecycle"`.

## The awkward edge

`uptime_ms` is measured from the moment the `LifecycleMarker` is
constructed, not from process start and not from the `startup()` call. If
you construct the marker early and call `startup()` after some setup work,
the startup line will not read `uptime_ms=0`. Construct the marker as close
to the start of `main` as you can, and call `startup()` immediately.

A shutdown without a preceding startup raises rather than emitting an
orphan line, and a clock that runs backwards clamps `uptime_ms` to `0`
rather than producing a negative value. Both choices exist so that a query
pairing markers by `boot_id` never sees a boundary it cannot pair.
