"""Regression tests for local inference polling and Studio ownership checks."""

from concurrent.futures import ThreadPoolExecutor
from http.client import BadStatusLine, IncompleteRead
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pulse@melroy"))
import collect
import inference


CANDIDATE = ("127.0.0.1", 8080, "llama.cpp", False, None)
METRICS = "llamacpp:tokens_predicted_total 42"


class ProbeTests(unittest.TestCase):
    def test_protocol_errors_do_not_interrupt_hardware_stream(self):
        with patch("urllib.request.OpenerDirector.open", side_effect=[
                BadStatusLine("Not HTTP"), IncompleteRead(b"partial"),
                BadStatusLine("Not HTTP"), IncompleteRead(b"partial")]), \
             patch.object(collect, "cpu_sample", return_value={"total": 42}), \
             patch("builtins.print") as output, ThreadPoolExecutor() as pool:
            collect.stream_snapshots(["sample cpu"] * 2, 8080, pool, False)
        samples = [json.loads(call.args[0]) for call in output.call_args_list]
        self.assertEqual([sample["cpu"]["total"] for sample in samples], [42, 42])
        self.assertTrue(all(sample["inference"][0]["status"] == "no-metrics" for sample in samples))

    def test_public_metrics_preserve_separate_authentication_failure(self):
        with tempfile.TemporaryDirectory() as runtime, patch.dict(os.environ, XDG_RUNTIME_DIR=runtime), \
             patch.object(collect, "_published_servers", None), patch.object(collect, "_next_heartbeat", 0), \
             patch.object(inference, "lookup_token", return_value=("test", None)), \
             patch.object(inference, "request", side_effect=[(200, METRICS), (401, ""), (403, "")]):
            server = inference.probe(CANDIDATE)
            self.assertEqual(server["status"], "online")
            self.assertEqual(server["generated"], 42)
            collect.publish_inference([server])
            payload = json.loads((Path(runtime) / "pulse-inference.json").read_text())
            self.assertEqual(payload["servers"][0]["status"], "token-rejected")

    def test_out_of_range_numbers_do_not_break_snapshot_json(self):
        slots = [{"is_processing": True, "timings": {"predicted_per_second": 10**500}}]
        counters = "vllm:generation_tokens_total 1e308\n" * 2
        with patch.object(inference, "request", side_effect=[
                (200, METRICS), (200, json.dumps(slots)), (200, counters), (404, "")]):
            llama = inference.probe(CANDIDATE)
            vllm = inference.probe(CANDIDATE)
        self.assertEqual(llama["generated"], 42)
        self.assertIsNone(llama["throughput"])
        self.assertIsNone(vllm["generated"])
        json.dumps([llama, vllm], allow_nan=False)

    def test_unrecognised_listener_retries_then_resumes_live_polling(self):
        discovery = inference.InferenceDiscovery()
        discovery.state = ([CANDIDATE], {}), {}, set()
        with patch("time.monotonic") as clock, patch.object(inference, "request") as request:
            request.return_value = (404, "")
            for second in range(60):
                clock.return_value = second
                self.assertEqual(discovery.poll(None), [])
            self.assertEqual(request.call_count, 2)
            request.side_effect = [(200, METRICS), (404, "")] * 2
            for second in (60, 61):
                clock.return_value = second
                self.assertEqual(discovery.poll(None)[0]["generated"], 42)

    def test_same_port_replacement_clears_cooldown(self):
        discovery = inference.InferenceDiscovery()
        initial = {(b"0100007F:1F90", b"100")}
        other = {(b"0100007F:1F91", b"101")}
        rebound = {(b"0100007F:1F90", b"102")}
        with patch.object(inference, "request", return_value=(404, "")) as request:
            for signature, calls in [(initial, 2), (initial | other, 2), (rebound | other, 4)]:
                discovery.state = ([CANDIDATE], {}), {}, signature
                self.assertEqual(discovery.poll(None), [])
                self.assertEqual(request.call_count, calls)

    def test_cooldown_leaves_recognised_and_protected_servers_active(self):
        confirmed = ("127.0.0.1", 9000, "vLLM", True, "123")
        protected = ("127.0.0.1", 8001, None, False, None)
        discovery = inference.InferenceDiscovery()
        discovery.state = ([CANDIDATE, confirmed, protected], {}), {}, set()

        def respond(_opener, base, _path, _token):
            return (401, "") if base.endswith(":8001") else (404, "")

        with patch.object(inference, "lookup_token", return_value=(None, None)), \
             patch.object(inference, "request", side_effect=respond) as request, \
             ThreadPoolExecutor() as pool:
            for _ in range(3):
                self.assertEqual([s["status"] for s in discovery.poll(pool)], ["no-metrics", "auth"])
            self.assertEqual(request.call_count, 8)


class StudioTests(unittest.TestCase):
    def test_live_socket_ownership_without_scanning_processes(self):
        with socket.socket() as listener, patch.object(inference, "scan_owners") as scan:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            target = ("127.0.0.1", listener.getsockname()[1], "llama.cpp", True, str(os.getpid()))
            self.assertTrue(inference.owns_listener(target))
            self.assertFalse(inference.owns_listener((*target[:4], "0")))
            listener.close()
            self.assertFalse(inference.owns_listener(target))
            scan.assert_not_called()

    def test_unverified_owner_cannot_use_managed_key(self):
        target = ("127.0.0.1", 8080, "llama.cpp", True, "123")
        with patch.object(inference, "studio_parent", return_value="456"), \
             patch.object(inference, "listener_signature", return_value=set()), \
             patch.object(inference, "lookup_token", return_value=(None, None)), \
             patch.object(inference, "request", return_value=(401, "")) as request, \
             patch.object(inference.os, "open") as open_key:
            self.assertEqual(inference.probe(target)["status"], "auth")
            open_key.assert_not_called()
            self.assertTrue(all(call.args[-1] is None for call in request.call_args_list))

    def test_missing_socket_tables_require_fresh_owner_scan(self):
        target = ("127.0.0.1", 8080, "llama.cpp", True, "123")
        with patch.object(inference, "listener_signature", return_value=None), \
             patch.object(inference, "scan_owners", side_effect=[[target], None]) as scan:
            self.assertTrue(inference.owns_listener(target))
            self.assertFalse(inference.owns_listener(target))
            scan.assert_called_with(8080)
