import os
import shutil
import sqlite3
import sys
import tempfile
import time
import unittest
from datetime import datetime
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import usage_db


FIXTURE_SCHEMA = """
CREATE TABLE sessions (
    id TEXT PRIMARY KEY,
    source TEXT,
    display_name TEXT,
    model TEXT,
    started_at REAL,
    ended_at REAL,
    input_tokens REAL,
    output_tokens REAL,
    cache_read_tokens REAL,
    cache_write_tokens REAL,
    reasoning_tokens REAL,
    estimated_cost_usd REAL
);
CREATE TABLE session_model_usage (
    session_id TEXT REFERENCES sessions(id),
    model TEXT,
    api_call_count REAL,
    input_tokens REAL,
    output_tokens REAL,
    cache_read_tokens REAL,
    cache_write_tokens REAL,
    reasoning_tokens REAL,
    estimated_cost_usd REAL,
    first_seen REAL,
    last_seen REAL
);
"""


def build_fixture_db(path):
    now = time.time()
    t_old = now - 3600.0       # s1: 1h ago, ended
    t_open = now - 1800.0      # s3: open

    conn = sqlite3.connect(path)
    conn.executescript(FIXTURE_SCHEMA)
    # s1: 25101 in / 2219 out, cost 0.05, ended
    conn.execute(
        "INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        ("s1", "cli", "Session One", "model-a", t_old, t_old + 600,
         25101, 2219, 100, 50, 10, 0.05),
    )
    # s2: NULL cost, zero tokens, ended
    conn.execute(
        "INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        ("s2", "cli", "Session Two", "model-b", t_old + 1000, t_old + 1600,
         0, 0, 0, 0, 0, None),
    )
    # s3: still open (ended_at NULL)
    conn.execute(
        "INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        ("s3", "api", "Session Three", "model-a", t_open, None,
         1000, 500, 10, 5, 2, 0.02),
    )
    # session_model_usage rows: model-a used by 2 sessions, model-b by 1
    conn.execute(
        "INSERT INTO session_model_usage VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        ("s1", "model-a", 3, 25101, 2219, 100, 50, 10, 0.03, t_old, t_old + 600),
    )
    conn.execute(
        "INSERT INTO session_model_usage VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        ("s3", "model-a", 2, 1000, 500, 10, 5, 2, 0.02, t_open, None),
    )
    conn.execute(
        "INSERT INTO session_model_usage VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        ("s2", "model-b", 1, 0, 0, 0, 0, 0, None, t_old + 1000, t_old + 1600),
    )
    conn.commit()
    conn.close()


class TempDBTestCase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="usage_db_test_")
        self.db_path = os.path.join(self.tmpdir, "state.db")
        build_fixture_db(self.db_path)
        self.db = usage_db.UsageDB(self.db_path)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)


class TestFmtTokens(unittest.TestCase):
    def test_zero(self):
        self.assertEqual(usage_db.fmt_tokens(0), "0")

    def test_thousands(self):
        self.assertEqual(usage_db.fmt_tokens(1234), "1.2K")

    def test_millions(self):
        self.assertEqual(usage_db.fmt_tokens(22649423), "22.6M")

    def test_small_and_exact_boundaries(self):
        self.assertEqual(usage_db.fmt_tokens(999), "999")
        self.assertEqual(usage_db.fmt_tokens(1000), "1.0K")
        self.assertEqual(usage_db.fmt_tokens(1000000), "1.0M")

    def test_negative_and_float(self):
        self.assertEqual(usage_db.fmt_tokens(-5), "-5")
        self.assertEqual(usage_db.fmt_tokens(1500.4), "1.5K")


class TestSummary(TempDBTestCase):
    def test_totals(self):
        s = self.db.summary()
        self.assertEqual(set(s.keys()), {
            "total_tokens", "input_tokens", "output_tokens",
            "cache_read_tokens", "cache_write_tokens",
            "sessions", "active_sessions", "estimated_cost_usd",
        })
        self.assertEqual(s["input_tokens"], 25101 + 0 + 1000)
        self.assertEqual(s["output_tokens"], 2219 + 0 + 500)
        self.assertEqual(s["cache_read_tokens"], 100 + 0 + 10)
        self.assertEqual(s["cache_write_tokens"], 50 + 0 + 5)
        self.assertEqual(s["total_tokens"], 25101 + 2219 + 1000 + 500)
        self.assertEqual(s["sessions"], 3)
        self.assertEqual(s["active_sessions"], 1)
        # costs: 0.05 + None(0) + 0.02
        self.assertAlmostEqual(s["estimated_cost_usd"], 0.07)


class TestPerModel(TempDBTestCase):
    def test_grouping_order_and_zero_row(self):
        rows = self.db.per_model()
        models = [r["model"] for r in rows]
        self.assertEqual(models[0], "model-a")  # bigger total first
        self.assertIn("model-b", models)
        self.assertEqual(len(rows), 2)

        a = next(r for r in rows if r["model"] == "model-a")
        for key in ["model", "sessions", "api_calls", "input_tokens",
                    "output_tokens", "cache_read_tokens", "cache_write_tokens",
                    "reasoning_tokens", "total_tokens", "estimated_cost_usd",
                    "last_seen_iso"]:
            self.assertIn(key, a)
        self.assertEqual(a["sessions"], 2)  # distinct session_id
        self.assertEqual(a["api_calls"], 3 + 2)
        self.assertEqual(a["input_tokens"], 25101 + 1000)
        self.assertEqual(a["output_tokens"], 2219 + 500)
        self.assertEqual(a["cache_read_tokens"], 100 + 10)
        self.assertEqual(a["cache_write_tokens"], 50 + 5)
        self.assertEqual(a["reasoning_tokens"], 10 + 2)
        self.assertEqual(a["total_tokens"], a["input_tokens"] + a["output_tokens"])
        self.assertAlmostEqual(a["estimated_cost_usd"], 0.03 + 0.02)
        self.assertIsNotNone(a["last_seen_iso"])

        b = next(r for r in rows if r["model"] == "model-b")
        self.assertEqual(b["sessions"], 1)
        self.assertEqual(b["api_calls"], 1)
        self.assertEqual(b["total_tokens"], 0)
        self.assertEqual(b["estimated_cost_usd"], 0.0)  # NULL cost -> 0
        self.assertIsNotNone(b["last_seen_iso"])

    def test_sorted_by_total_tokens_desc(self):
        rows = self.db.per_model()
        totals = [r["total_tokens"] for r in rows]
        self.assertEqual(totals, sorted(totals, reverse=True))


class TestRecentSessions(TempDBTestCase):
    def test_active_flag_and_fields(self):
        rows = self.db.recent_sessions()
        self.assertEqual(len(rows), 3)
        by_id = {r["id"]: r for r in rows}
        for key in ["id", "source", "model", "display_name", "input_tokens",
                    "output_tokens", "total_tokens", "estimated_cost_usd",
                    "started_at_iso", "ended_at_iso", "active"]:
            self.assertIn(key, by_id["s1"])
        self.assertFalse(by_id["s1"]["active"])
        self.assertFalse(by_id["s2"]["active"])
        self.assertTrue(by_id["s3"]["active"])
        self.assertIsNone(by_id["s3"]["ended_at_iso"])
        self.assertTrue(isinstance(by_id["s1"]["ended_at_iso"], str))
        self.assertEqual(by_id["s1"]["total_tokens"], 25101 + 2219)
        self.assertAlmostEqual(by_id["s2"]["estimated_cost_usd"], 0.0)  # NULL -> 0
        self.assertAlmostEqual(by_id["s1"]["estimated_cost_usd"], 0.05)

    def test_limit(self):
        rows = self.db.recent_sessions(limit=2)
        self.assertEqual(len(rows), 2)


class TestURIEscaping(unittest.TestCase):
    def test_path_with_question_and_hash_connects(self):
        tmpdir = tempfile.mkdtemp(prefix="usage_db_uri_")
        try:
            # legal macOS filename containing ? and #
            db_path = os.path.join(tmpdir, "dash?board#test.db")
            build_fixture_db(db_path)

            db = usage_db.UsageDB(db_path)
            summary = db.summary()
            self.assertEqual(summary["sessions"], 3)
            self.assertEqual(summary["input_tokens"], 25101 + 0 + 1000)

            rows = db.recent_sessions(limit=5)
            self.assertEqual(len(rows), 3)

            models = [r["model"] for r in db.per_model()]
            self.assertIn("model-a", models)
            self.assertIn("model-b", models)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)


class TestTrend(TempDBTestCase):
    def test_trend_buckets_and_join(self):
        rows = self.db.trend(days=30)
        models = [r["model"] for r in rows]
        self.assertIn("model-a", models)
        self.assertIn("model-b", models)
        for r in rows:
            self.assertEqual(set(r.keys()), {"date", "model", "total_tokens"})
            self.assertGreaterEqual(r["total_tokens"], 0)

    def test_trend_excludes_old_days(self):
        # insert a backdated session + its session_model_usage row,
        # older than a short trend window but younger than the fixture's
        backdated = time.time() - (31 * 86400.0)
        old_tokens = 42_000
        conn = sqlite3.connect(self.db_path)
        conn.execute(
            "INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            ("s_old", "cli", "Old Session", "model-a", backdated, backdated + 600,
             int(old_tokens * 0.7), int(old_tokens * 0.3), 0, 0, 0, 0.01),
        )
        conn.execute(
            "INSERT INTO session_model_usage VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            ("s_old", "model-a", 1, int(old_tokens * 0.7), int(old_tokens * 0.3),
             0, 0, 0, 0.01, backdated, backdated + 600),
        )
        conn.commit()
        conn.close()

        short = self.db.trend(days=30)
        short_dates = {r["date"] for r in short}
        old_date = datetime.fromtimestamp(backdated).date().isoformat()
        self.assertNotIn(old_date, short_dates)
        short_tokens_for_old = sum(r["total_tokens"] for r in short
                                   if r["model"] == "model-a" and r["date"] == old_date)
        self.assertEqual(short_tokens_for_old, 0)

        long_rows = self.db.trend(days=60)
        old_totals = [r["total_tokens"] for r in long_rows
                      if r["model"] == "model-a" and r["date"] == old_date]
        self.assertEqual(len(old_totals), 1)
        self.assertEqual(old_totals[0], int(old_tokens * 0.7) + int(old_tokens * 0.3))


class TestReadOnly(TempDBTestCase):
    def test_write_attempt_raises(self):
        conn = self.db._connect()
        try:
            with self.assertRaises(sqlite3.OperationalError):
                conn.execute("INSERT INTO sessions VALUES ('x','s','d','m',1,1,1,1,1,1,1,1)")
        finally:
            conn.close()


class TestRetry(TempDBTestCase):
    def test_three_operational_errors_propagate(self):
        calls = {"n": 0}

        def fake_connect():
            calls["n"] += 1
            raise sqlite3.OperationalError("database is locked")

        with mock.patch.object(usage_db.UsageDB, "_connect", side_effect=fake_connect):
            with self.assertRaises(sqlite3.OperationalError):
                self.db.summary()
        self.assertEqual(calls["n"], 3)


if __name__ == "__main__":
    unittest.main()


class TestCalendar(TempDBTestCase):
    def test_returns_dates_and_models_within_cutoff(self):
        rows = self.db.calendar(months=6)
        dates = {r["date"] for r in rows}
        today = datetime.now().date().isoformat()
        self.assertIn(today, dates)
        for r in rows:
            self.assertEqual(set(r.keys()), {"date", "model", "total_tokens"})
            self.assertGreaterEqual(r["total_tokens"], 0)
        total = sum(r["total_tokens"] for r in rows)
        self.assertEqual(total, 25101 + 2219 + 1000 + 500)

    def test_calendar_excludes_old_days_and_includes_in_long_window(self):
        backdated = time.time() - (200 * 86400.0)
        old_date = datetime.fromtimestamp(backdated).date().isoformat()
        conn = sqlite3.connect(self.db_path)
        conn.execute(
            "INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            ("s_old_cal", "cli", "Old Cal Session", "model-a", backdated,
             backdated + 600, 700, 300, 0, 0, 0, 0.01),
        )
        conn.execute(
            "INSERT INTO session_model_usage VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            ("s_old_cal", "model-a", 1, 700, 300, 0, 0, 0, 0.01,
             backdated, backdated + 600),
        )
        conn.commit()
        conn.close()

        short_rows = self.db.calendar(months=6)
        self.assertNotIn(old_date, {r["date"] for r in short_rows})
        long_rows = self.db.calendar(months=12)
        self.assertIn(old_date, {r["date"] for r in long_rows})

    def test_calendar_groups_per_model_per_date(self):
        rows = self.db.calendar(months=6)
        for r in rows:
            self.assertEqual(r["date"], datetime.now().date().isoformat())
        by_model = {}
        for r in rows:
            by_model[r["model"]] = by_model.get(r["model"], 0) + r["total_tokens"]
        self.assertEqual(by_model.get("model-a"), 25101 + 2219 + 1000 + 500)
        self.assertEqual(by_model.get("model-b"), 0)


class TestDay(TempDBTestCase):
    def test_day_filters_models_and_sessions(self):
        today = datetime.now().date().isoformat()
        d = self.db.day(today)
        self.assertEqual(set(d.keys()), {"models", "sessions"})
        models = {m["model"]: m for m in d["models"]}
        self.assertIn("model-a", models)
        a = models["model-a"]
        for key in ["model", "sessions", "api_calls", "input_tokens",
                    "output_tokens", "cache_read_tokens", "cache_write_tokens",
                    "reasoning_tokens", "total_tokens", "estimated_cost_usd",
                    "last_seen_iso"]:
            self.assertIn(key, a)
        self.assertEqual(a["sessions"], 2)
        self.assertEqual(a["api_calls"], 3 + 2)
        self.assertEqual(a["input_tokens"], 25101 + 1000)
        self.assertEqual(a["output_tokens"], 2219 + 500)
        self.assertEqual(a["total_tokens"], 25101 + 2219 + 1000 + 500)
        b = models["model-b"]
        self.assertEqual(b["total_tokens"], 0)
        self.assertAlmostEqual(a["estimated_cost_usd"], 0.03 + 0.02)

        by_id = {s["id"]: s for s in d["sessions"]}
        self.assertEqual(set(by_id), {"s1", "s2", "s3"})
        for key in ["id", "source", "model", "display_name", "input_tokens",
                    "output_tokens", "total_tokens", "estimated_cost_usd",
                    "started_at_iso", "ended_at_iso", "active"]:
            self.assertIn(key, by_id["s1"])
        self.assertFalse(by_id["s1"]["active"])
        self.assertTrue(by_id["s3"]["active"])
        self.assertIsNone(by_id["s3"]["ended_at_iso"])

    def test_day_excludes_other_dates(self):
        backdated = time.time() - (200 * 86400.0)
        old_date = datetime.fromtimestamp(backdated).date().isoformat()
        conn = sqlite3.connect(self.db_path)
        conn.execute(
            "INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            ("s_old_2", "cli", "Old Day Session", "model-a", backdated,
             backdated + 600, 700, 300, 0, 0, 0, 0.01),
        )
        conn.execute(
            "INSERT INTO session_model_usage VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            ("s_old_2", "model-a", 1, 700, 300, 0, 0, 0, 0.01,
             backdated, backdated + 600),
        )
        conn.commit()
        conn.close()

        today = datetime.now().date().isoformat()
        d_today = self.db.day(today)
        self.assertEqual({s["id"] for s in d_today["sessions"]},
                         {"s1", "s2", "s3"})
        d_old = self.db.day(old_date)
        self.assertEqual({s["id"] for s in d_old["sessions"]}, {"s_old_2"})
        self.assertEqual(d_old["models"][0]["model"], "model-a")
        self.assertEqual(d_old["models"][0]["total_tokens"], 1000)

    def test_day_malformed_date_raises(self):
        for bad in ["not-a-date", "2026-13-45", "2026-02-30", "2026-1-5",
                    "2026/12/04", ""]:
            with self.assertRaises(ValueError, msg=f"expected ValueError for {bad!r}"):
                self.db.day(bad)
