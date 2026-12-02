import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.main import app  # noqa: E402
from app.services.interceptor import QueryInterceptorService  # noqa: E402


class _SQLiteCompatCursor:
    """Translates the MySQL QueryRuns query syntax to SQLite for unit testing."""

    def __init__(self, conn, dictionary=False):
        self._conn = conn
        self._dictionary = dictionary
        self._rows = []
        self.lastrowid = 0

    def execute(self, query, params=None):
        sql = query.replace("%s", "?")
        sql = sql.replace(
            "DATE_SUB(timestamp, INTERVAL 330 MINUTE)",
            "datetime(timestamp, '-330 minutes')",
        )
        cur = self._conn.cursor()
        cur.execute(sql, params or ())
        self.lastrowid = cur.lastrowid
        if cur.description:
            cols = [d[0] for d in cur.description]
            raw_rows = cur.fetchall()
            if self._dictionary:
                self._rows = []
                for row in raw_rows:
                    item = dict(zip(cols, row))
                    if isinstance(item.get("timestamp"), str):
                        item["timestamp"] = datetime.fromisoformat(item["timestamp"])
                    self._rows.append(item)
            else:
                self._rows = raw_rows
        else:
            self._rows = []

    def fetchall(self):
        return self._rows

    def close(self):
        pass


class _SQLiteCompatConn:
    def __init__(self, sqlite_conn):
        self._conn = sqlite_conn

    def cursor(self, dictionary=False):
        return _SQLiteCompatCursor(self._conn, dictionary=dictionary)

    def commit(self):
        self._conn.commit()

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False


def test_new_backend_record_not_shifted_and_sorts_after_legacy_and_sdk():
    mem = sqlite3.connect(":memory:", check_same_thread=False)
    mem.execute(
        """
        CREATE TABLE QueryRuns (
            queryID INTEGER PRIMARY KEY AUTOINCREMENT,
            sql_text TEXT NOT NULL,
            current_schema TEXT DEFAULT 'default',
            duration_ms REAL NULL,
            total_elapsed_ms REAL NULL,
            status TEXT NOT NULL,
            timestamp TEXT NOT NULL,
            telemetry_event_id TEXT NULL,
            is_utc INTEGER NOT NULL DEFAULT 0
        )
        """
    )

    # 1. Legacy backend record: local IST 17:30:22 (= 12:00:22 UTC), is_utc=0, telemetry_event_id=NULL
    mem.execute(
        """
        INSERT INTO QueryRuns (queryID, sql_text, current_schema, duration_ms, total_elapsed_ms, status, timestamp, telemetry_event_id, is_utc)
        VALUES (100, 'SELECT legacy', 'default', 5.0, 6.0, 'FAST', '2026-11-28 17:30:22', NULL, 0)
        """
    )
    # 2. SDK record: UTC 12:05:08, telemetry_event_id set, is_utc=0 (pre-migration SDK row)
    mem.execute(
        """
        INSERT INTO QueryRuns (queryID, sql_text, current_schema, duration_ms, total_elapsed_ms, status, timestamp, telemetry_event_id, is_utc)
        VALUES (101, 'SELECT sdk', 'default', 5.0, 6.0, 'FAST', '2026-11-28 12:05:08', 'evt-1', 0)
        """
    )
    mem.commit()

    compat = _SQLiteCompatConn(mem)

    # 3. New backend record saved via _save_query_run at 12:10:00 UTC (is_utc=1, telemetry_event_id=NULL)
    fixed_utc = datetime(2026, 11, 28, 12, 10, 0, tzinfo=timezone.utc)
    with patch("app.services.interceptor.DatabasePool.get_connection", return_value=compat), \
         patch("app.services.interceptor.datetime") as mock_dt:
        mock_dt.now.return_value = fixed_utc
        saved = QueryInterceptorService._save_query_run(
            sql_text="SELECT new_backend",
            schema_name="default",
            duration_ms=4.0,
            total_elapsed_ms=5.0,
            status="FAST",
        )
    assert saved["timestamp"] == datetime(2026, 11, 28, 12, 10, 0)

    # Query via FastAPI TestClient
    with patch("app.api.v1.endpoints.queries.DatabasePool.get_connection", return_value=compat):
        client = TestClient(app)
        res = client.get("/api/v1/queries/", params={"limit": 10, "rank_by": "timestamp_desc"})

    assert res.status_code == 200
    rows = res.json()
    assert [r["sql_text"] for r in rows] == [
        "SELECT new_backend",
        "SELECT sdk",
        "SELECT legacy",
    ]
    assert rows[0]["timestamp"] == "2026-11-28T12:10:00Z"
    assert rows[1]["timestamp"] == "2026-11-28T12:05:08Z"
    assert rows[2]["timestamp"] == "2026-11-28T12:00:22Z"
