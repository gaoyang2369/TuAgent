"""Execute the MySQL predicate against a local SQL oracle without a live server."""
import re
import sqlite3
import unittest
from contextlib import contextmanager
from types import SimpleNamespace

from tuagent.telemetry.mysql import _MySQLReader, _window_filter


class Connection:
    def __init__(self):
        self.db = sqlite3.connect(":memory:")
        self.db.create_function("regexp", 2, lambda pattern, value: bool(re.fullmatch(pattern, value)))
        self.db.execute("CREATE TABLE sim_normal (id INTEGER, timestamp TEXT)")
        self.db.execute("CREATE INDEX uq_sim_timestamp ON sim_normal(timestamp, id)")
        self.queries = []

    @contextmanager
    def cursor(self, kind=None):
        cursor = self.db.cursor()
        if kind:
            cursor.row_factory = lambda c, row: dict(zip((col[0] for col in c.description), row))
        connection = self

        class Cursor:
            def execute(self, sql, params):
                connection.queries.append((sql, params))
                sql = sql.replace("FORCE INDEX (`uq_sim_timestamp`)", "INDEXED BY uq_sim_timestamp")
                try:
                    cursor.execute(sql.replace("%s", "?"), params)
                except sqlite3.OperationalError as exc:
                    if "no such index" in str(exc):
                        raise sqlite3.OperationalError(1176, "missing index") from exc
                    raise

            def fetchone(self):
                return cursor.fetchone()

            def __iter__(self):
                return iter(cursor)

        try:
            yield Cursor()
        finally:
            cursor.close()


class IndexedRangeTests(unittest.TestCase):
    def setUp(self):
        self.connection = Connection()
        self.addCleanup(self.connection.db.close)
        self.reader = _MySQLReader(self.connection, SimpleNamespace(SSDictCursor=True), None)

    def test_index_range_retains_numeric_and_padded_boundary_semantics(self):
        values = ['0', '99', '100', '0100', '000150', '199', '200', '2000', '150x', '-150',
                  '1796130000000', '01796130000000', '001796130000000', '1796130003000']
        self.connection.db.executemany("INSERT INTO sim_normal VALUES (?, ?)", enumerate(values, 1))
        for start, end in [(100, 200), (99, 200), (0, 200), (-200, 200), (200, 200),
                           (1796130000000, 1796130003000)]:
            expected = sorted((int(ts), i) for i, ts in enumerate(values, 1)
                              if re.fullmatch(r"[0-9]{1,15}", ts) and start <= int(ts) < end)
            for reverse in [False, True]:
                rows = list(self.reader.samples('sim_normal', (), start, end, newest_first=reverse))
                self.assertEqual([(int(r['timestamp']), r['id']) for r in rows],
                                 sorted(expected, reverse=reverse))
            fingerprint, rows = self.reader.history_page('sim_normal', (), start, end,
                                                         after=(start, 2), limit=2)
            self.assertEqual(fingerprint, (len(expected), max((i for _, i in expected), default=0)))
            self.assertEqual([(int(r['timestamp']), r['id']) for r in rows],
                             [pair for pair in expected if pair > (start, 2)][:2])
        predicate, params = _window_filter(1796130000000, 1796130003000)
        self.assertIn('`timestamp` >= %s AND `timestamp` < %s', predicate)
        self.assertIn('CAST(`timestamp` AS UNSIGNED)', predicate)
        self.assertIn('1796130000000', params)
        for start, end in [(0, 100), (99, 100), (-1, 2)]:
            self.assertNotIn('(`timestamp` >=', _window_filter(start, end)[0])

    def test_history_count_and_samples_share_the_query_budget(self):
        self.reader.history_page("sim_normal", (), 100, 200, after=(100, 0), limit=2)
        count_query, sample_query = (sql for sql, _ in self.connection.queries)
        self.assertIn("COUNT(*)", count_query)
        for query in (count_query, sample_query):
            self.assertIn("MAX_EXECUTION_TIME(25000)", query)

    def test_week_scan_uses_index_order_only_for_single_width(self):
        start = 1796130000000
        end = start + 7 * 86400_000
        db = self.connection.db
        db.executemany("INSERT INTO sim_normal VALUES (?, ?)",
                       [(2, str(start)), (1, str(start)), (4, str(start + 1))])
        for padded in (False, True):
            if padded:
                db.execute("INSERT INTO sim_normal VALUES (3, ?)", ("0" + str(start),))
            rows = list(self.reader.samples("sim_normal", (), start, end, after=(start, 1)))
            self.assertEqual([row["id"] for row in rows], [2, 3, 4] if padded else [2, 4])
            sql = self.connection.queries[-1][0]
            self.assertIn("MAX_EXECUTION_TIME(25000)", sql)
            order = "CAST(`timestamp` AS UNSIGNED)" if padded else "`timestamp`"
            self.assertIn(f"ORDER BY {order} ASC, `id` ASC", sql)
            self.assertEqual("FORCE INDEX" in sql, not padded)

    def test_missing_index_falls_back_before_streaming(self):
        self.connection.db.execute("DROP INDEX uq_sim_timestamp")
        start = 1796130000000
        self.connection.db.execute("INSERT INTO sim_normal VALUES (1, ?)", (str(start),))
        rows = list(self.reader.samples("sim_normal", (), start, start + 7 * 86400_000))
        self.assertEqual([row["id"] for row in rows], [1])
        self.assertIn("FORCE INDEX", self.connection.queries[-2][0])
        self.assertNotIn("FORCE INDEX", self.connection.queries[-1][0])

    def test_latest_lookup_widens_without_losing_duplicates_or_cursor_order(self):
        start = 1796130000000
        self.connection.db.executemany("INSERT INTO sim_normal VALUES (?, ?)",
                                      [(1, str(start)), (2, str(start)), (3, '0' + str(start)),
                                       (4, str(start + 3000))])
        for end in [start + 60_000, start + 960_000, start + 7 * 86400_000]:
            rows = list(self.reader.samples('sim_normal', (), start, end, limit=1, newest_first=True))
            self.assertEqual(rows[0]['id'], 4)
        rows = list(self.reader.samples('sim_normal', (), start, start + 3000, limit=1, newest_first=True))
        self.assertEqual(rows[0]['id'], 3)
        self.assertEqual(list(self.reader.samples('sim_normal', (), start, start + 86400_000,
                                                 limit=1, newest_first=True, after=(start + 3000, 4))), [])
