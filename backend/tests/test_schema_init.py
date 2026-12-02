import sys
import uuid
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import mysql.connector
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import settings  # noqa: E402
from app.db.schema_init import init_db  # noqa: E402


@contextmanager
def _isolated_mysql_db():
    db_name = f"queryshark_schema_test_{uuid.uuid4().hex[:8]}"
    admin_conn = mysql.connector.connect(
        host=settings.MYSQL_HOST,
        port=settings.MYSQL_PORT,
        user=settings.MYSQL_USER,
        password=settings.MYSQL_PASSWORD,
    )
    admin_cur = admin_conn.cursor()
    admin_cur.execute(f"CREATE DATABASE `{db_name}`")
    admin_conn.commit()
    admin_cur.close()
    admin_conn.close()

    @contextmanager
    def _get_test_conn():
        conn = mysql.connector.connect(
            host=settings.MYSQL_HOST,
            port=settings.MYSQL_PORT,
            user=settings.MYSQL_USER,
            password=settings.MYSQL_PASSWORD,
            database=db_name,
        )
        try:
            yield conn
        finally:
            conn.close()

    try:
        with patch("app.db.schema_init.DatabasePool.initialize"), \
             patch("app.db.schema_init.DatabasePool.get_connection", side_effect=_get_test_conn):
            yield _get_test_conn
    finally:
        cleanup_conn = mysql.connector.connect(
            host=settings.MYSQL_HOST,
            port=settings.MYSQL_PORT,
            user=settings.MYSQL_USER,
            password=settings.MYSQL_PASSWORD,
        )
        cleanup_cur = cleanup_conn.cursor()
        cleanup_cur.execute(f"DROP DATABASE IF EXISTS `{db_name}`")
        cleanup_conn.commit()
        cleanup_cur.close()
        cleanup_conn.close()


def test_fresh_database_init_and_idempotency():
    with _isolated_mysql_db() as get_conn:
        init_db()
        # Repeated initialization must be idempotent without duplicate indexes.
        init_db()

        with get_conn() as conn:
            cur = conn.cursor()
            cur.execute("SHOW COLUMNS FROM QueryRuns LIKE 'telemetry_event_id'")
            col = cur.fetchone()
            assert col is not None
            assert "varchar(64)" in col[1].lower()
            assert col[2] == "YES"  # NULL permitted

            cur.execute(
                """
                SHOW INDEX FROM QueryRuns
                WHERE Column_name = 'telemetry_event_id' AND Non_unique = 0
                """
            )
            indexes = cur.fetchall()
            assert len(indexes) == 1

            # Multiple NULL telemetry_event_id records must be permitted.
            cur.execute(
                """
                INSERT INTO QueryRuns (sql_text, current_schema, duration_ms, total_elapsed_ms, status, timestamp, telemetry_event_id, is_utc)
                VALUES
                    ('SELECT 1', 'default', 1.0, 2.0, 'FAST', '2026-11-28 12:00:00', NULL, 1),
                    ('SELECT 2', 'default', 1.5, 2.5, 'FAST', '2026-11-28 12:00:01', NULL, 1)
                """
            )

            # Duplicate non-NULL telemetry_event_id: INSERT raises IntegrityError,
            # while INSERT IGNORE keeps a single row.
            cur.execute(
                """
                INSERT IGNORE INTO QueryRuns (sql_text, current_schema, duration_ms, total_elapsed_ms, status, timestamp, telemetry_event_id, is_utc)
                VALUES ('SELECT 3', 'default', 1.0, 2.0, 'FAST', '2026-11-28 12:00:02', 'evt-dup-1', 1)
                """
            )
            cur.execute(
                """
                INSERT IGNORE INTO QueryRuns (sql_text, current_schema, duration_ms, total_elapsed_ms, status, timestamp, telemetry_event_id, is_utc)
                VALUES ('SELECT 3', 'default', 1.0, 2.0, 'FAST', '2026-11-28 12:00:02', 'evt-dup-1', 1)
                """
            )
            with pytest.raises(mysql.connector.IntegrityError):
                cur.execute(
                    """
                    INSERT INTO QueryRuns (sql_text, current_schema, duration_ms, total_elapsed_ms, status, timestamp, telemetry_event_id, is_utc)
                    VALUES ('SELECT 3', 'default', 1.0, 2.0, 'FAST', '2026-11-28 12:00:02', 'evt-dup-1', 1)
                    """
                )
            conn.commit()

            cur.execute("SELECT COUNT(*) FROM QueryRuns WHERE telemetry_event_id IS NULL")
            assert cur.fetchone()[0] == 2

            cur.execute("SELECT COUNT(*) FROM QueryRuns WHERE telemetry_event_id = 'evt-dup-1'")
            assert cur.fetchone()[0] == 1
            cur.close()


def test_existing_database_migration_preserves_records():
    with _isolated_mysql_db() as get_conn:
        # Simulate legacy QueryRuns table missing telemetry_event_id and is_utc.
        with get_conn() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                CREATE TABLE QueryRuns (
                    queryID INT AUTO_INCREMENT PRIMARY KEY,
                    sql_text TEXT NOT NULL,
                    current_schema VARCHAR(100) DEFAULT 'default',
                    duration_ms FLOAT NULL,
                    total_elapsed_ms FLOAT NULL,
                    status ENUM('FAST', 'SLOW') NOT NULL,
                    timestamp DATETIME NOT NULL
                ) ENGINE=InnoDB
                """
            )
            cur.execute(
                """
                INSERT INTO QueryRuns (sql_text, current_schema, duration_ms, total_elapsed_ms, status, timestamp)
                VALUES
                    ('SELECT 100', 'legacy_db', 5.0, 6.0, 'FAST', '2026-11-28 17:00:00'),
                    ('SELECT SLEEP(0.2)', 'legacy_db', 200.0, 205.0, 'SLOW', '2026-11-28 17:01:00')
                """
            )
            conn.commit()
            cur.close()

        # Run init_db() twice to confirm migration and idempotency.
        init_db()
        init_db()

        with get_conn() as conn:
            cur = conn.cursor(dictionary=True)
            cur.execute("SELECT queryID, sql_text, current_schema, duration_ms, status, telemetry_event_id, is_utc FROM QueryRuns ORDER BY queryID ASC")
            rows = cur.fetchall()
            assert len(rows) == 2
            assert rows[0]["sql_text"] == "SELECT 100"
            assert rows[0]["telemetry_event_id"] is None
            assert rows[0]["is_utc"] == 0
            assert rows[1]["sql_text"] == "SELECT SLEEP(0.2)"
            assert rows[1]["telemetry_event_id"] is None
            assert rows[1]["is_utc"] == 0

            cur.execute(
                """
                SHOW INDEX FROM QueryRuns
                WHERE Column_name = 'telemetry_event_id' AND Non_unique = 0
                """
            )
            assert len(cur.fetchall()) == 1
            cur.close()
