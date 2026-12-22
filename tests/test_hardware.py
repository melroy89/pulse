"""Regression tests for hardware selection and background sampling."""

from concurrent.futures import Future
from contextlib import ExitStack
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pulse@melroy"))
import collect


class HardwareTests(unittest.TestCase):
    def test_disabled_hardware_is_not_probed(self):
        with ExitStack() as stack:
            for name in ("cpu_sample", "amd_gpus", "nvidia_executable", "disk_samples",
                         "network_samples", "memory_sample", "diagnostics_sample"):
                stack.enter_context(patch.object(collect, name, side_effect=AssertionError(name)))
            sample = collect.snapshot(-1, None, None, None, enabled=set())
            self.assertEqual(sample["gpus"], [])
            self.assertIsNone(sample["memory"])

    def test_disk_panel_skips_temperature(self):
        with patch.object(collect, "disk_samples", return_value=[{"id": "sda", "read": 512}]), \
             patch.object(collect, "disk_temperature") as sensor:
            sample = collect.snapshot(-1, None, None, None, enabled={"disks"})
            self.assertEqual(sample["disks"][0]["read"], 512)
            sensor.assert_not_called()

    def test_slow_read_does_not_block_or_queue_duplicate_work(self):
        details = collect.BackgroundDetails()
        pool = Mock()
        first, second = Future(), Future()
        pool.submit.side_effect = [first, second]
        disks = ("sda",)
        empty = ({}, {})
        latest = ({}, {"sda": 43})
        self.assertEqual(details.sample(pool, 0, set(), disks), empty)
        self.assertEqual(details.sample(pool, 1, set(), disks), empty)
        pool.submit.assert_called_once()
        first.set_result(latest)
        self.assertEqual(details.sample(pool, 4, set(), disks), latest)
        pool.submit.assert_called_once()
        self.assertEqual(details.sample(pool, 5, set(), disks), latest)
        self.assertEqual(pool.submit.call_count, 2)
        self.assertEqual(details.sample(pool, 6, set(), ()), empty)
        second.set_result(latest)
        self.assertEqual(details.sample(pool, 7, set(), ()), empty)
        self.assertEqual(pool.submit.call_count, 2)

    def test_changed_selection_keeps_only_shared_readings(self):
        details = collect.BackgroundDetails()
        pool = Mock()
        first, second, third = Future(), Future(), Future()
        pool.submit.side_effect = [first, second, third]
        cooling = {"cooling": [{"value": 42}]}
        disks = ("sda", "sdb")
        details.sample(pool, 0, {"cooling"}, disks)
        first.set_result((cooling, {"sda": 43, "sdb": 45}))
        details.sample(pool, 5, {"cooling"}, disks)
        enabled = {"cooling", "pcie"}
        self.assertEqual(details.sample(pool, 6, enabled, ("sda",)), (cooling, {"sda": 43}))
        self.assertEqual(pool.submit.call_count, 2)
        second.set_result((cooling, {"sda": 44, "sdb": 46}))
        self.assertEqual(details.sample(pool, 7, enabled, ("sda",)), (cooling, {"sda": 44}))
        pool.submit.assert_called_with(collect.read_details, enabled, ("sda",))
        updated = (cooling | {"pcie": [{"width": 16}]}, {"sda": 47})
        third.set_result(updated)
        self.assertEqual(details.sample(pool, 8, enabled, ("sda",)), updated)

    def test_stalled_read_expires_and_late_result_is_discarded(self):
        details = collect.BackgroundDetails()
        pool = Mock()
        first, stalled, recovery = Future(), Future(), Future()
        pool.submit.side_effect = [first, stalled, recovery]
        categories = {"cooling"}

        def sample(now):
            return details.sample(pool, now, categories, ("sda",))

        old = ({"cooling": [{"value": 42}]}, {"sda": 43})
        sample(0)
        first.set_result(old)
        self.assertEqual(sample(5), old)
        self.assertEqual(sample(24), old)
        self.assertEqual(sample(25), ({}, {}))
        self.assertFalse(details.pending(25, categories))
        self.assertEqual(pool.submit.call_count, 2)
        stalled.set_result(old)
        self.assertEqual(sample(60), ({}, {}))
        fresh = ({"cooling": [{"value": 45}]}, {"sda": 47})
        recovery.set_result(fresh)
        self.assertEqual(sample(61), fresh)

    def test_initial_scan_differs_from_empty_and_stalled_scans(self):
        pool = Mock()
        first = Future()
        pool.submit.return_value = first
        categories = {"cooling"}
        details = collect.BackgroundDetails()
        with patch("collect.time.monotonic", return_value=100):
            result = collect.snapshot(-1, pool, None, None, categories, details)
        self.assertTrue(result["diagnostics"]["pending"])
        first.set_result(({"cooling": []}, {}))
        with patch("collect.time.monotonic", return_value=101):
            result = collect.snapshot(-1, pool, None, None, categories, details)
        self.assertEqual(result["diagnostics"], {"cooling": []})

        pool.submit.return_value = Future()
        stalled = collect.BackgroundDetails()
        stalled.sample(pool, 100, categories, ())
        self.assertFalse(stalled.pending(125, categories))
