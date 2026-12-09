"""Behavior tests for the metrics endpoint.

Run from the repository root:

    python3 -m unittest discover -s tests -v
"""

import json
import logging
import os
import socket
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import metrics  # noqa: E402


class EnvCase(unittest.TestCase):
    def setUp(self):
        self._old_env = os.environ.copy()
        metrics.reset_state()

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._old_env)
        metrics.reset_state()


class ParseTests(unittest.TestCase):
    def test_cpu_temp_millidegrees(self):
        self.assertEqual(metrics.parse_cpu_temp_c("45321\n"), 45.3)
        self.assertEqual(metrics.parse_cpu_temp_c("45000"), 45.0)
        self.assertEqual(metrics.parse_cpu_temp_c("\x0048000\x00\n"), 48.0)
        self.assertEqual(metrics.parse_cpu_temp_c("0"), 0.0)

    def test_cpu_temp_rejects_garbage(self):
        for sample in (None, "", "   ", "hot", "45.3", "-1", "200000", "125001"):
            self.assertIsNone(metrics.parse_cpu_temp_c(sample), sample)

    def test_uptime_and_load(self):
        self.assertEqual(metrics.parse_uptime_seconds("12345.67 890.1\n"), 12345)
        self.assertIsNone(metrics.parse_uptime_seconds("nope"))
        self.assertEqual(metrics.parse_loadavg("0.10 0.20 0.30 1/100 12\n"), [0.1, 0.2, 0.3])
        self.assertIsNone(metrics.parse_loadavg("1 2"))

    def test_meminfo_used_is_total_minus_available(self):
        text = "MemTotal:        1024000 kB\nMemFree:          100000 kB\nMemAvailable:     512000 kB\n"
        parsed = metrics.parse_meminfo(text)
        self.assertEqual(parsed["total_bytes"], 1024000 * 1024)
        self.assertEqual(parsed["used_bytes"], (1024000 - 512000) * 1024)
        self.assertEqual(parsed["used_percent"], 50.0)

    def test_cpu_count_ignores_capital_processor_line(self):
        text = "Processor\t: ARMv7 Processor rev 5 (v7l)\nprocessor\t: 0\nprocessor\t: 1\n"
        self.assertEqual(metrics.parse_cpu_count(text), 2)

    def test_proc_stat_ignores_guest_time(self):
        text = "cpu  100 0 100 700 100 0 0 0 50 50\ncpu0 1 0 0 1 0 0 0 0\n"
        self.assertEqual(metrics.parse_proc_stat(text), (1000, 800))

    def test_cpu_percent_needs_two_samples(self):
        self.assertIsNone(metrics.cpu_percent_from_samples(None, (1000, 800)))
        # total +1000, idle +800 -> 20% busy
        self.assertEqual(metrics.cpu_percent_from_samples((1000, 800), (2000, 1600)), 20.0)

    def test_pihole_v5_strings_and_real_zero(self):
        parsed = metrics.parse_pihole_v5(
            {
                "dns_queries_today": "1234",
                "ads_blocked_today": "100",
                "ads_percentage_today": "8.1",
            }
        )
        self.assertEqual(parsed["queries_today"], 1234)
        self.assertEqual(parsed["ads_blocked_today"], 100)
        self.assertEqual(parsed["ads_blocked_percent"], 8.1)
        zero = metrics.parse_pihole_v5(
            {"dns_queries_today": "0", "ads_blocked_today": "0", "ads_percentage_today": "0"}
        )
        self.assertEqual(zero["queries_today"], 0)
        self.assertEqual(zero["ads_blocked_percent"], 0.0)

    def test_pihole_v5_rejects_bad_payloads(self):
        self.assertIsNone(metrics.parse_pihole_v5([]))
        self.assertIsNone(metrics.parse_pihole_v5({"dns_queries_today": "10"}))
        self.assertIsNone(metrics.parse_pihole_v5({"FTLnotrunning": True, "dns_queries_today": "0", "ads_blocked_today": "0"}))

    def test_pihole_v6_percent_blocked(self):
        parsed = metrics.parse_pihole_v6(
            {"queries": {"total": 19746, "blocked": 2468, "percent_blocked": 12.4987}}
        )
        self.assertEqual(parsed["queries_today"], 19746)
        self.assertEqual(parsed["ads_blocked_today"], 2468)
        self.assertEqual(parsed["ads_blocked_percent"], 12.5)

    def test_model_null_bytes_and_pi_detection(self):
        model = metrics.parse_model("Raspberry Pi 2 Model B Rev 1.1\x00")
        self.assertEqual(model, "Raspberry Pi 2 Model B Rev 1.1")
        self.assertTrue(metrics.is_raspberry_pi(model))
        self.assertFalse(metrics.is_raspberry_pi("QEMU Virtual CPU"))
        self.assertFalse(metrics.is_raspberry_pi(None))

    def test_cache_seconds_are_clamped(self):
        os.environ["METRICS_CACHE_SECONDS"] = "0"
        self.assertEqual(metrics.cache_seconds(), 2)
        os.environ["METRICS_CACHE_SECONDS"] = "nope"
        self.assertEqual(metrics.cache_seconds(), 5)
        os.environ["METRICS_CACHE_SECONDS"] = "999"
        self.assertEqual(metrics.cache_seconds(), 60)


def write_host(root: Path, proc_files: dict, sys_files: dict | None = None) -> None:
    for name, text in proc_files.items():
        path = root / "proc" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    for name, text in (sys_files or {}).items():
        path = root / "sys" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def point_at(root: Path) -> None:
    os.environ["HOST_PROC"] = str(root / "proc")
    os.environ["HOST_SYS"] = str(root / "sys")


HOST_FILES = {
    "uptime": "1000.5 10\n",
    "loadavg": "0.40 0.20 0.10 1/20 3\n",
    "meminfo": "MemTotal:        1024000 kB\nMemAvailable:     512000 kB\n",
    "cpuinfo": "processor\t: 0\nprocessor\t: 1\nprocessor\t: 2\nprocessor\t: 3\n",
    "stat": "cpu  100 0 100 700 100 0 0 0 0 0\n",
}


class HostModeTests(EnvCase):
    def test_demo_mode_uses_real_files_and_not_a_fake_temperature(self):
        import tempfile

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        write_host(root, HOST_FILES, {"firmware/devicetree/base/model": "QEMU\x00"})
        point_at(root)
        os.environ["PIHOLE_BASE_URL"] = ""
        payload = metrics.collect_metrics()
        self.assertEqual(payload["mode"], "demo")
        self.assertIn("not the Raspberry Pi", payload["message"])
        self.assertIn("not guesses", payload["message"])
        self.assertFalse(payload["is_raspberry_pi"])
        self.assertEqual(payload["uptime_seconds"], 1000)
        self.assertEqual(payload["load_avg"], [0.4, 0.2, 0.1])
        self.assertEqual(payload["cpu_count"], 4)
        self.assertIsNone(payload["cpu_temp_c"])
        self.assertIsNone(payload["cpu_percent"])
        self.assertEqual(payload["pihole"]["status"], "not_configured")
        self.assertIsNone(payload["pihole"]["queries_today"])

    def test_live_mode_on_a_pi_model_string(self):
        import tempfile

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        write_host(
            root,
            HOST_FILES,
            {
                "firmware/devicetree/base/model": "Raspberry Pi 2 Model B Rev 1.1\x00",
                "class/thermal/thermal_zone0/temp": "47123\n",
            },
        )
        point_at(root)
        payload = metrics.collect_metrics()
        self.assertEqual(payload["mode"], "live")
        self.assertTrue(payload["is_raspberry_pi"])
        self.assertEqual(payload["cpu_temp_c"], 47.1)
        self.assertIn("Live readings", payload["message"])

    def test_unavailable_when_proc_cannot_be_read(self):
        import tempfile

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        point_at(Path(tmp.name))
        payload = metrics.collect_metrics()
        self.assertEqual(payload["mode"], "unavailable")
        self.assertIsNone(payload["uptime_seconds"])
        self.assertIsNone(payload["memory"])
        self.assertIsNone(payload["load_avg"])
        self.assertNotEqual(payload["uptime_seconds"], 0)

    def test_cpu_percent_appears_on_the_second_reading(self):
        import tempfile

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        write_host(root, HOST_FILES)
        point_at(root)
        first = metrics.collect_metrics()
        self.assertIsNone(first["cpu_percent"])
        (root / "proc" / "stat").write_text("cpu  200 0 200 1400 200 0 0 0 0 0\n")
        second = metrics.collect_metrics()
        self.assertEqual(second["cpu_percent"], 20.0)


def hold_closed_port():
    """Bind a port and do not listen, so connects fail and nothing else can take it."""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    return sock, "http://127.0.0.1:%d" % sock.getsockname()[1]


class PiholeFailureTests(EnvCase):
    def test_down_pihole_does_not_crash_or_invent_numbers(self):
        import tempfile

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        write_host(root, HOST_FILES)
        point_at(root)
        sock, url = hold_closed_port()
        self.addCleanup(sock.close)
        os.environ["PIHOLE_BASE_URL"] = url
        os.environ["PIHOLE_API_SECRET"] = "super-secret-token-9f3a"
        payload = metrics.collect_metrics()
        self.assertEqual(payload["pihole"]["status"], "unavailable")
        self.assertIsNone(payload["pihole"]["queries_today"])
        self.assertIsNone(payload["pihole"]["ads_blocked_today"])
        self.assertIsNone(payload["pihole"]["ads_blocked_percent"])
        self.assertIn("unavailable", payload["pihole"]["message"].lower())
        # Host numbers are still real. The secret must not be in the JSON.
        self.assertEqual(payload["uptime_seconds"], 1000)
        blob = json.dumps(payload)
        self.assertNotIn("super-secret-token-9f3a", blob)

    def test_password_in_the_url_is_refused(self):
        os.environ["PIHOLE_BASE_URL"] = "http://user:super-secret-token-9f3a@127.0.0.1"
        payload = metrics.query_pihole(
            os.environ["PIHOLE_BASE_URL"], "auto", ""
        )
        self.assertEqual(payload["status"], "unavailable")
        self.assertIsNone(payload["queries_today"])
        self.assertNotIn("super-secret-token-9f3a", json.dumps(payload))

    def test_cache_calls_pihole_once(self):
        calls = {"n": 0}
        original = metrics.query_pihole

        def wrapped(*args, **kwargs):
            calls["n"] += 1
            return original(*args, **kwargs)

        metrics.query_pihole = wrapped
        self.addCleanup(setattr, metrics, "query_pihole", original)
        os.environ["PIHOLE_BASE_URL"] = ""
        os.environ["METRICS_CACHE_SECONDS"] = "30"
        metrics.get_payload()
        metrics.get_payload()
        self.assertEqual(calls["n"], 1)
        metrics._cache["at"] = time.monotonic() - 999
        metrics.get_payload()
        self.assertEqual(calls["n"], 2)


def start_fake(responder):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self._reply("GET", None)

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0") or "0")
            self._reply("POST", self.rfile.read(length))

        def _reply(self, method, body):
            status, payload = responder(method, self.path, self.headers, body)
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, fmt, *args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = "http://127.0.0.1:%d" % server.server_address[1]
    return server, url


class PiholeApiTests(EnvCase):
    def test_v6_login_is_reused_and_secret_stays_off_the_result(self):
        secret = "app-password-9f3a-not-for-the-browser"
        seen = {"posts": 0, "gets": 0}

        def responder(method, path, headers, body):
            if method == "POST" and path == "/api/auth":
                seen["posts"] += 1
                posted = json.loads(body.decode("utf-8"))
                if posted.get("password") != secret:
                    return 401, {"error": {"key": "unauthorized"}}
                return 200, {"session": {"valid": True, "sid": "sid-123", "validity": 300}}
            if method == "GET" and path.startswith("/api/stats/summary"):
                seen["gets"] += 1
                if headers.get("X-FTL-SID") != "sid-123":
                    return 401, {"error": {"key": "unauthorized"}}
                return 200, {"queries": {"total": 10, "blocked": 4, "percent_blocked": 40}}
            return 404, {"error": "nope"}

        server, url = start_fake(responder)
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        first = metrics.query_pihole(url, "v6", secret)
        second = metrics.query_pihole(url, "v6", secret)
        self.assertEqual(first["status"], "ok")
        self.assertEqual(first["queries_today"], 10)
        self.assertEqual(first["ads_blocked_today"], 4)
        self.assertEqual(first["ads_blocked_percent"], 40.0)
        self.assertEqual(second["queries_today"], 10)
        # First call: one probe without a session, one fetch after login.
        # Second call: reuse the session. Login happens once.
        self.assertEqual(seen["posts"], 1)
        self.assertEqual(seen["gets"], 3)
        self.assertNotIn(secret, json.dumps(first))
        self.assertNotIn("sid-123", json.dumps(first))

    def test_wrong_v6_password_is_unavailable(self):
        def responder(method, path, headers, body):
            return 401, {"error": {"key": "unauthorized"}}

        server, url = start_fake(responder)
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        payload = metrics.query_pihole(url, "v6", "nope")
        self.assertEqual(payload["status"], "unavailable")
        self.assertIsNone(payload["queries_today"])
        self.assertIn("rejected", payload["message"])

    def test_auto_falls_back_to_v5_and_does_not_leak_the_token(self):
        secret = "v5-token-9f3a"
        seen = []

        def responder(method, path, headers, body):
            seen.append(path)
            if path.startswith("/api/"):
                return 404, {"error": "not found"}
            if path.startswith("/admin/api.php"):
                if "auth=" + secret not in path and "auth=" not in path:
                    return 200, []
                return 200, {
                    "dns_queries_today": "8",
                    "ads_blocked_today": "2",
                    "ads_percentage_today": "25",
                }
            return 404, {}

        server, url = start_fake(responder)
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        payload = metrics.query_pihole(url + "/admin", "auto", secret)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["queries_today"], 8)
        self.assertEqual(payload["ads_blocked_percent"], 25.0)
        self.assertTrue(any(path.startswith("/admin/api.php") for path in seen))
        self.assertNotIn(secret, json.dumps(payload))

    def test_bad_json_is_unavailable(self):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                raw = b"<html>not json</html>"
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, fmt, *args):
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        url = "http://127.0.0.1:%d" % server.server_address[1]
        payload = metrics.query_pihole(url, "v5", "")
        self.assertEqual(payload["status"], "unavailable")
        self.assertIsNone(payload["ads_blocked_today"])


class EndpointTests(EnvCase):
    def setUp(self):
        super().setUp()
        import tempfile

        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        write_host(root, HOST_FILES, {"firmware/devicetree/base/model": "test-board"})
        point_at(root)
        self._held, held_url = hold_closed_port()
        self.addCleanup(self._held.close)
        os.environ["PIHOLE_BASE_URL"] = held_url
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), metrics.Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.server.server_close)
        self.base = "http://127.0.0.1:%d" % self.server.server_address[1]

    def _get(self, path):
        import urllib.request

        with urllib.request.urlopen(self.base + path, timeout=3) as response:
            return response.status, response.headers.get("Content-Type"), response.read()

    def test_metrics_json_when_pihole_is_down(self):
        status, content_type, raw = self._get("/api/metrics")
        self.assertEqual(status, 200)
        self.assertTrue(content_type.startswith("application/json"))
        payload = json.loads(raw.decode("utf-8"))
        for key in (
            "mode",
            "message",
            "is_raspberry_pi",
            "host_model",
            "collected_at",
            "cache_seconds",
            "cpu_temp_c",
            "uptime_seconds",
            "load_avg",
            "cpu_count",
            "cpu_percent",
            "memory",
            "pihole",
        ):
            self.assertIn(key, payload)
        self.assertEqual(payload["mode"], "demo")
        self.assertIn(payload["pihole"]["status"], ("unavailable", "not_configured"))
        self.assertIsNone(payload["pihole"]["queries_today"])
        self.assertIsNone(payload["cpu_temp_c"])
        self.assertEqual(payload["uptime_seconds"], 1000)
        self.assertIsInstance(payload["memory"]["used_bytes"], int)

    def test_healthz_and_unknown_path(self):
        status, content_type, raw = self._get("/healthz")
        self.assertEqual(status, 200)
        self.assertEqual(raw, b"ok\n")
        self.assertTrue(content_type.startswith("text/plain"))
        import urllib.error
        import urllib.request

        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(self.base + "/nope", timeout=3)
        self.assertEqual(caught.exception.code, 404)


class EndpointCrashTests(EnvCase):
    def test_handler_returns_json_when_collection_crashes(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        import tempfile
        import urllib.request

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        point_at(Path(tmp.name))
        original = metrics.collect_metrics

        def boom():
            raise RuntimeError("sensor blew up")

        metrics.collect_metrics = boom
        self.addCleanup(setattr, metrics, "collect_metrics", original)
        server = ThreadingHTTPServer(("127.0.0.1", 0), metrics.Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        url = "http://127.0.0.1:%d/api/metrics" % server.server_address[1]
        with urllib.request.urlopen(url, timeout=3) as response:
            raw = response.read()
            status = response.status
        self.assertEqual(status, 200)
        payload = json.loads(raw.decode("utf-8"))
        self.assertEqual(payload["mode"], "unavailable")
        self.assertIsNone(payload["pihole"]["queries_today"])
        self.assertNotIn("sensor blew up", raw.decode("utf-8"))
