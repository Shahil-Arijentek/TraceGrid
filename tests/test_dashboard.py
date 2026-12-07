import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import dashboard
import test_usage_db
from unittest.mock import MagicMock


class ServerHarness(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="dashboard_test_")
        self.db_path = os.path.join(self.tmpdir, "state.db")
        test_usage_db.build_fixture_db(self.db_path)
        self.server = dashboard.make_server(self.db_path, "127.0.0.1", 0)
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True)
        self.thread.start()
        port = self.server.server_address[1]
        self.base = f"http://127.0.0.1:{port}"

    def tearDown(self):
        self.server.shutdown()
        self.thread.join(timeout=5)
        self.server.server_close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def get_raw(self, path):
        try:
            with urllib.request.urlopen(self.base + path, timeout=10) as resp:
                return resp.status, resp.read(), resp.headers.get("Content-Type", "")
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers.get("Content-Type", "")

    def get_json(self, path):
        status, body, ctype = self.get_raw(path)
        return status, json.loads(body), ctype


class TestDashboardIndex(ServerHarness):
    def test_index_serves_html(self):
        status, body, ctype = self.get_raw("/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)

    def test_index_contains_api_path_and_no_placeholders(self):
        _, body, _ = self.get_raw("/")
        html = body.decode("utf-8")
        self.assertIn("/api/stats", html)
        self.assertNotIn("{{", html)
        self.assertNotIn("%s", html)

    def test_index_contains_linechart_scaffolding(self):
        _, body, _ = self.get_raw("/")
        html = body.decode("utf-8")
        self.assertIn('id="linechart"', html)
        self.assertIn("legend", html.lower())
        self.assertIn('id="liveDelta"', html)
        self.assertIn("sparkline", html)
        self.assertNotIn("{{", html)
        self.assertNotIn("%s", html)


class TestDashboardAPI(ServerHarness):
    def test_stats_returns_200_with_expected_keys(self):
        status, data, ctype = self.get_json("/api/stats")
        self.assertEqual(status, 200)
        self.assertIn("application/json", ctype)
        for key in ["summary", "models", "trend", "sessions",
                    "generated_at", "degraded"]:
            self.assertIn(key, data)
        self.assertFalse(data["degraded"])

    def test_stats_summary_shape_and_models_sorted(self):
        _, data, _ = self.get_json("/api/stats")
        summary = data["summary"]
        self.assertEqual(set(summary.keys()), {
            "total_tokens", "input_tokens", "output_tokens",
            "cache_read_tokens", "cache_write_tokens",
            "sessions", "active_sessions", "estimated_cost_usd",
        })
        models = data["models"]
        self.assertGreater(len(models), 0)
        totals = [m["total_tokens"] for m in models]
        self.assertEqual(totals, sorted(totals, reverse=True))
        for m in models:
            for key in ["model", "sessions", "api_calls", "input_tokens",
                        "output_tokens", "cache_read_tokens",
                        "cache_write_tokens", "reasoning_tokens",
                        "total_tokens", "estimated_cost_usd", "last_seen_iso"]:
                self.assertIn(key, m)

    def test_stats_trend_and_sessions_shape(self):
        _, data, _ = self.get_json("/api/stats")
        self.assertGreater(len(data["trend"]), 0)
        for row in data["trend"]:
            self.assertEqual(set(row.keys()), {"date", "model", "total_tokens"})
        self.assertGreater(len(data["sessions"]), 0)
        for s in data["sessions"]:
            for key in ["id", "source", "model", "display_name",
                        "input_tokens", "output_tokens", "total_tokens",
                        "estimated_cost_usd", "started_at_iso",
                        "ended_at_iso", "active"]:
                self.assertIn(key, s)

    def test_unknown_path_404(self):
        status, data, _ = self.get_json("/nope")
        self.assertEqual(status, 404)

    def test_missing_db_503_with_error(self):
        with mock.patch.object(
                dashboard, "UsageDB",
                side_effect=FileNotFoundError("missing-db")):
            status, data, _ = self.get_json("/api/stats")
        self.assertEqual(status, 503)
        self.assertIn("error", data)
        self.assertTrue(data["error"])

    def test_missing_db_503_even_after_good_payload(self):
        good, data_good, _ = self.get_json("/api/stats")
        self.assertEqual(good, 200)
        with mock.patch.object(
                dashboard, "UsageDB",
                side_effect=FileNotFoundError("missing-db")):
            status, data, _ = self.get_json("/api/stats")
        self.assertEqual(status, 503)
        self.assertIn("error", data)

    def test_query_error_after_retry_serves_last_good_degraded(self):
        status, data, _ = self.get_json("/api/stats")
        self.assertEqual(status, 200)
        self.assertFalse(data["degraded"])
        good_summary = data["summary"]
        fake = MagicMock()
        for m in ("summary", "per_model", "trend", "recent_sessions"):
            getattr(fake, m).side_effect = sqlite3.OperationalError("locked")
        with mock.patch.object(dashboard, "UsageDB", return_value=fake):
            status2, data2, _ = self.get_json("/api/stats")
        self.assertEqual(status2, 200)
        self.assertTrue(data2["degraded"])
        self.assertEqual(data2["summary"], good_summary)
        # recovers when the real path works again
        status3, data3, _ = self.get_json("/api/stats")
        self.assertEqual(status3, 200)
        self.assertFalse(data3["degraded"])

    def test_query_error_without_last_good_503s(self):
        fake = MagicMock()
        for m in ("summary", "per_model", "trend", "recent_sessions"):
            getattr(fake, m).side_effect = sqlite3.OperationalError("locked")
        with mock.patch.object(dashboard, "UsageDB", return_value=fake):
            status, data, _ = self.get_json("/api/stats")
        self.assertEqual(status, 503)
        self.assertIn("error", data)

    def test_get_only(self):
        req = urllib.request.Request(self.base + "/api/stats", data=b"x", method="POST")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=10)
        self.assertEqual(ctx.exception.code, 405)


class TestMissingDbRealPath(unittest.TestCase):
    def _serve(self, db_path):
        server = dashboard.make_server(db_path, "127.0.0.1", 0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return server, thread, f"http://127.0.0.1:{server.server_address[1]}"

    def _teardown(self, server, thread):
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    def test_missing_db_503_from_start(self):
        tmpdir = tempfile.mkdtemp(prefix="dashboard_missing_test_")
        try:
            db_path = os.path.join(tmpdir, "does-not-exist.db")
            server, thread, base = self._serve(db_path)
            try:
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(base + "/api/stats", timeout=10)
                self.assertEqual(ctx.exception.code, 503)
                data = json.loads(ctx.exception.read())
                self.assertIn("error", data)
                self.assertTrue(data["error"])
            finally:
                self._teardown(server, thread)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_missing_db_503_even_after_good_payload(self):
        tmpdir = tempfile.mkdtemp(prefix="dashboard_missing_test_")
        try:
            db_path = os.path.join(tmpdir, "state.db")
            test_usage_db.build_fixture_db(db_path)
            server, thread, base = self._serve(db_path)
            try:
                with urllib.request.urlopen(base + "/api/stats", timeout=10) as resp:
                    good = json.loads(resp.read())
                self.assertFalse(good["degraded"])
                os.remove(db_path)
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(base + "/api/stats", timeout=10)
                self.assertEqual(ctx.exception.code, 503)
                data = json.loads(ctx.exception.read())
                self.assertIn("error", data)
            finally:
                self._teardown(server, thread)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()


class TestCalendarEndpoint(ServerHarness):
    def test_calendar_returns_200_with_key(self):
        status, data, ctype = self.get_json("/api/calendar")
        self.assertEqual(status, 200)
        self.assertIn("application/json", ctype)
        self.assertIn("calendar", data)
        self.assertIsInstance(data["calendar"], list)
        for row in data["calendar"]:
            self.assertEqual(set(row.keys()), {"date", "model", "total_tokens"})

    def test_calendar_calendar_contains_today(self):
        _, data, _ = self.get_json("/api/calendar")
        dates = {r["date"] for r in data["calendar"]}
        from datetime import datetime
        self.assertIn(datetime.now().date().isoformat(), dates)


class TestDayEndpoint(ServerHarness):
    def test_day_valid_returns_200_with_models_and_sessions(self):
        from datetime import datetime
        today = datetime.now().date().isoformat()
        status, data, ctype = self.get_json(f"/api/day/{today}")
        self.assertEqual(status, 200)
        self.assertIn("application/json", ctype)
        self.assertIn("models", data)
        self.assertIn("sessions", data)
        self.assertGreater(len(data["models"]), 0)
        self.assertGreater(len(data["sessions"]), 0)

    def test_day_malformed_date_404(self):
        status, data, ctype = self.get_json("/api/day/not-a-date")
        self.assertEqual(status, 404)
        self.assertIn("error", data)

    def test_day_out_of_range_date_404(self):
        status, data, _ = self.get_json("/api/day/2026-13-99")
        self.assertEqual(status, 404)


class TestDashboardIndexNewScaffolds(ServerHarness):
    def test_index_contains_live_monitor_scaffolding(self):
        _, body, _ = self.get_raw("/")
        html = body.decode("utf-8")
        self.assertIn('id="livemonitor"', html)

    def test_index_contains_calendar_scaffolding(self):
        _, body, _ = self.get_raw("/")
        html = body.decode("utf-8")
        self.assertIn('id="calendar"', html)

    def test_index_token_usage_and_shadcn_calendar_layout(self):
        _, body, _ = self.get_raw("/")
        html = body.decode("utf-8")
        self.assertIn(">Token usage</h2>", html)
        self.assertNotIn("14-day token trend", html)
        self.assertNotIn("Usage calendar", html)
        self.assertNotIn("last 6 months", html)
        self.assertIn('class="token-usage-row"', html)
        self.assertIn('id="calendar" class="chart-card scn-cal-card"', html)


class TestDegradedMarkers(ServerHarness):
    def test_calendar_degraded_response_carries_marker(self):
        status, data, _ = self.get_json("/api/calendar")
        self.assertEqual(status, 200)
        self.assertIn("calendar", data)
        fake = MagicMock()
        fake.calendar.side_effect = sqlite3.OperationalError("locked")
        with mock.patch.object(dashboard, "UsageDB", return_value=fake):
            status2, data2, _ = self.get_json("/api/calendar")
        self.assertEqual(status2, 200)
        self.assertTrue(data2["degraded"])
        self.assertIsInstance(data2["calendar"], list)

    def test_day_degraded_response_carries_marker_and_keeps_same_date(self):
        from datetime import datetime
        today = datetime.now().date().isoformat()
        status, data, _ = self.get_json(f"/api/day/{today}")
        self.assertEqual(status, 200)
        good_sessions = data["sessions"]
        fake = MagicMock()
        fake.day.side_effect = sqlite3.OperationalError("locked")
        with mock.patch.object(dashboard, "UsageDB", return_value=fake):
            status2, data2, _ = self.get_json(f"/api/day/{today}")
        self.assertEqual(status2, 200)
        self.assertTrue(data2["degraded"])
        self.assertEqual(data2["sessions"], good_sessions)
        self.assertEqual(data2["models"], data["models"])

    def test_day_degraded_preserves_other_dates_503_when_no_last_good(self):
        from datetime import datetime
        today = datetime.now().date().isoformat()
        fake = MagicMock()
        fake.day.side_effect = sqlite3.OperationalError("locked")
        with mock.patch.object(dashboard, "UsageDB", return_value=fake):
            status, data, _ = self.get_json(f"/api/day/{today}")
        self.assertEqual(status, 503)
        self.assertIn("error", data)
