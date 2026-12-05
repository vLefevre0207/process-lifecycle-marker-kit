"""Process lifecycle marker kit.

Emits startup and shutdown log records carrying a boot identifier and an
uptime in milliseconds, so downstream log queries can bound a session by
process boundary markers.

See :mod:`process_lifecycle_marker_kit.core` for the implementation.
"""

from .core import (
    DEFAULT_LOGGER_NAME,
    LifecycleMarker,
    MarkerRecord,
    format_record,
    new_boot_id,
)

__all__ = [
    "DEFAULT_LOGGER_NAME",
    "LifecycleMarker",
    "MarkerRecord",
    "format_record",
    "new_boot_id",
]
