"""Tests for process_lifecycle_marker_kit.

Run with ``PYTHONPATH=src python -m unittest discover -s tests``.

Every test that cares about time passes a fake clock. Nothing here reads the
real clock, sleeps, or compares floats for equality.
"""

import unittest

from process_lifecycle_marker_kit import (
    DEFAULT_LOGGER_NAME,
    LifecycleMarker,
    MarkerRecord,
    format_record,
    new_boot_id,
)


class FakeClock:
    """A clock whose reading is advanced explicitly by the test."""

    def __init__(self, start: float = 0.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class Collector:
    """Captures emitted lines in order."""

    def __init__(self) -> None:
        self.lines = []

    def __call__(self, line: str) -> None:
        self.lines.append(line)


class BootIdTests(unittest.TestCase):
    def test_boot_id_is_32_lowercase_hex_chars(self) -> None:
        boot_id = new_boot_id()
        self.assertEqual(len(boot_id), 32)
        self.assertTrue(all(c in "0123456789abcdef" for c in boot_id))

    def test_boot_ids_differ(self) -> None:
        # 16 random bytes colliding is not something we can rule out in
        # principle, but across two draws it is not a realistic flake.
        self.assertNotEqual(new_boot_id(), new_boot_id())


class FormatRecordTests(unittest.TestCase):
    def test_format_is_flat_key_value(self) -> None:
        record = MarkerRecord(
            event="startup", boot_id="a" * 32, uptime_ms=0
        )
        self.assertEqual(
            format_record(record),
            "logger=process.lifecycle event=startup "
            "boot_id=" + "a" * 32 + " uptime_ms=0",
        )

    def test_format_uses_record_logger(self) -> None:
        record = MarkerRecord(
            event="shutdown",
            boot_id="b" * 32,
            uptime_ms=1234,
            logger="custom.logger",
        )
        self.assertEqual(
            format_record(record),
            "logger=custom.logger event=shutdown "
            "boot_id=" + "b" * 32 + " uptime_ms=1234",
        )


class LifecycleMarkerTests(unittest.TestCase):
    def test_defaults_are_used(self) -> None:
        clock = FakeClock()
        collector = Collector()
        marker = LifecycleMarker(emit=collector, clock=clock)
        self.assertEqual(marker.logger, DEFAULT_LOGGER_NAME)
        self.assertEqual(len(marker.boot_id), 32)

    def test_startup_record_shape_and_uptime_zero(self) -> None:
        clock = FakeClock(start=100.0)
        collector = Collector()
        marker = LifecycleMarker(emit=collector, clock=clock, boot_id="c" * 32)
        record = marker.startup()
        self.assertIsInstance(record, MarkerRecord)
        self.assertEqual(record.event, "startup")
        self.assertEqual(record.boot_id, "c" * 32)
        self.assertEqual(record.uptime_ms, 0)
        self.assertEqual(record.logger, DEFAULT_LOGGER_NAME)
        self.assertEqual(
            collector.lines,
            [
                "logger=process.lifecycle event=startup "
                "boot_id=" + "c" * 32 + " uptime_ms=0"
            ],
        )

    def test_uptime_is_measured_from_construction(self) -> None:
        clock = FakeClock(start=5.0)
        collector = Collector()
        marker = LifecycleMarker(emit=collector, clock=clock, boot_id="d" * 32)
        # Construction captured 5.0; advance before startup so startup is
        # not necessarily zero. Here it happens to be a whole second.
        clock.advance(1.0)
        startup = marker.startup()
        self.assertEqual(startup.uptime_ms, 1000)
        clock.advance(0.25)
        shutdown = marker.shutdown()
        self.assertEqual(shutdown.uptime_ms, 1250)
        self.assertEqual(len(collector.lines), 2)

    def test_uptime_truncates_toward_zero(self) -> None:
        clock = FakeClock()
        collector = Collector()
        marker = LifecycleMarker(emit=collector, clock=clock, boot_id="e" * 32)
        marker.startup()
        clock.advance(0.0019)
        shutdown = marker.shutdown()
        self.assertEqual(shutdown.uptime_ms, 1)

    def test_boot_id_is_stable_across_records(self) -> None:
        clock = FakeClock()
        collector = Collector()
        marker = LifecycleMarker(emit=collector, clock=clock)
        startup = marker.startup()
        shutdown = marker.shutdown()
        self.assertEqual(startup.boot_id, shutdown.boot_id)
        self.assertEqual(startup.boot_id, marker.boot_id)

    def test_custom_logger_name_appears_in_line(self) -> None:
        clock = FakeClock()
        collector = Collector()
        marker = LifecycleMarker(
            emit=collector, clock=clock, logger="myapp.boot", boot_id="f" * 32
        )
        marker.startup()
        self.assertTrue(collector.lines[0].startswith("logger=myapp.boot "))

    def test_duplicate_startup_raises(self) -> None:
        clock = FakeClock()
        collector = Collector()
        marker = LifecycleMarker(emit=collector, clock=clock)
        marker.startup()
        with self.assertRaises(RuntimeError):
            marker.startup()
        # The failed second call must not have emitted anything.
        self.assertEqual(len(collector.lines), 1)

    def test_duplicate_shutdown_raises(self) -> None:
        clock = FakeClock()
        collector = Collector()
        marker = LifecycleMarker(emit=collector, clock=clock)
        marker.startup()
        marker.shutdown()
        with self.assertRaises(RuntimeError):
            marker.shutdown()
        self.assertEqual(len(collector.lines), 2)

    def test_shutdown_before_startup_raises(self) -> None:
        clock = FakeClock()
        collector = Collector()
        marker = LifecycleMarker(emit=collector, clock=clock)
        with self.assertRaises(RuntimeError):
            marker.shutdown()
        self.assertEqual(collector.lines, [])

    def test_backwards_clock_clamps_uptime_to_zero(self) -> None:
        clock = FakeClock(start=10.0)
        collector = Collector()
        marker = LifecycleMarker(emit=collector, clock=clock, boot_id="0" * 32)
        marker.startup()
        clock.advance(-5.0)
        shutdown = marker.shutdown()
        self.assertEqual(shutdown.uptime_ms, 0)

    def test_empty_logger_name_rejected(self) -> None:
        clock = FakeClock()
        with self.assertRaises(ValueError):
            LifecycleMarker(emit=Collector(), clock=clock, logger="")

    def test_explicit_boot_id_is_used_verbatim(self) -> None:
        clock = FakeClock()
        collector = Collector()
        marker = LifecycleMarker(
            emit=collector, clock=clock, boot_id="external-id"
        )
        self.assertEqual(marker.boot_id, "external-id")
        record = marker.startup()
        self.assertEqual(record.boot_id, "external-id")


if __name__ == "__main__":
    unittest.main()
