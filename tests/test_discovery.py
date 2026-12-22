"""Run with python3 -m unittest discover -s tests."""

import json
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pulse@melroy"))
import collect
import inference


class DiscoveryTests(unittest.TestCase):
    def test_pending_until_first_successful_scan(self):
        discovery = inference.InferenceDiscovery()
        with patch.object(discovery.first_scan, "wait", return_value=False):
            self.assertIsNone(discovery.poll(None))
        with patch.object(inference, "listener_signature", return_value=None), \
             patch.object(inference, "scan_owners", side_effect=[None, []]) as scan:
            results = []

            def next_cycle(_interval):
                results.append(discovery.poll(pool))
                if len(results) == 3:
                    discovery.stop.set()

            with ThreadPoolExecutor() as pool, patch.object(discovery.stop, "wait", next_cycle):
                discovery.scan()
            self.assertEqual(results, [None, [], []])
            self.assertEqual(scan.call_count, 2)

    def test_studio_auth_refresh_preserves_backend_metrics(self):
        studio = ("127.0.0.1", 8000, "Unsloth Studio", True, "123")
        backend = ("127.0.0.1", 8080, "llama.cpp", True, "456")
        listeners = ([studio], {"123": [backend]})
        routes = {}
        auth = dict(id="http://127.0.0.1:8000", engine=studio[2], authentication=True,
                    status="auth", has_token=False)
        metrics = dict(status="online", generated=42, managed_authentication=True)
        rejected = dict(auth, status="token-rejected", has_token=True)
        with tempfile.TemporaryDirectory() as runtime, patch.dict(os.environ, XDG_RUNTIME_DIR=runtime), \
             patch.object(collect, "_published_servers", None), patch.object(collect, "_next_heartbeat", 0), \
             patch("time.monotonic") as clock, \
             patch.object(inference, "probe", side_effect=[auth, metrics, metrics, rejected, metrics]) as probe:
            for now, expected in [(0, "auth"), (14, "auth"), (15, "token-rejected")]:
                clock.return_value = now
                servers = inference.poll_listeners(listeners, None, routes=routes)
                self.assertEqual(servers[0]["status"], "online")
                self.assertEqual(servers[0]["generated"], 42)
                collect.publish_inference(servers)
                payload = json.loads((Path(runtime) / "pulse-inference.json").read_text())
                self.assertEqual(payload["servers"][0]["status"], expected)
            self.assertEqual([call.args[0] for call in probe.call_args_list],
                             [studio, backend, backend, studio, backend])

    def test_hardware_only_requests_stop_and_resume_discovery(self):
        requests = ["hardware cpu", "hardware cpu", "sample cpu", "hardware cpu",
                    "hardware cpu", "sample cpu"]
        with patch.object(collect, "InferenceDiscovery") as discovery, \
             patch.object(collect, "cpu_sample", return_value={"total": 42}), \
             patch.object(collect, "publish_inference") as publish, \
             patch("builtins.print") as output, ThreadPoolExecutor() as pool:
            worker = discovery.return_value.__enter__.return_value
            worker.poll.return_value = [{"id": "test"}]
            collect.stream_snapshots(requests, 0, pool, True)
            self.assertEqual(discovery.call_count, 2)
            self.assertEqual(discovery.return_value.__exit__.call_count, 2)
            self.assertEqual(worker.poll.call_count, 2)
            self.assertEqual(publish.call_count, 4)
            samples = [json.loads(call.args[0]) for call in output.call_args_list]
            self.assertEqual([bool(s["inference"]) for s in samples],
                             [False, False, True, False, False, True])
            self.assertTrue(all(s["cpu"]["total"] == 42 for s in samples))

    def test_suspension_preserves_manual_port_and_respects_off(self):
        requests = ["hardware ", "sample ", "hardware ", "sample "]
        with patch.object(collect, "InferenceDiscovery") as discovery, \
             patch.object(collect, "poll_listeners", return_value=[]) as poll, \
             patch("builtins.print"), ThreadPoolExecutor() as pool:
            collect.stream_snapshots(requests, 8888, pool, False)
            collect.stream_snapshots(requests, -1, pool, False)
            discovery.assert_not_called()
            self.assertEqual([call.args[0][0][0][1] for call in poll.call_args_list], [8888, 8888])
