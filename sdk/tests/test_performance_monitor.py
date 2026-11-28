import threading
import time

from queryshark.performance import PerformanceSchemaMonitor


class ScriptedMonitorCursor:
    def __init__(self, state):
        self.state = state
        self._last_query = ""
        self._last_params = None

    def execute(self, query, params=None):
        self._last_query = query
        self._last_params = params
        if self.state.get("raise_on_fetch") and "events_statements_history_long" in query and "EVENT_ID >" in query:
            if not self.state.get("raised_once"):
                self.state["raised_once"] = True
                raise RuntimeError("transient connection drop")

    def fetchone(self):
        if "performance_schema.threads" in self._last_query:
            return (self.state.get("thread_id", 77),)
        if "COALESCE(MAX(EVENT_ID), 0)" in self._last_query:
            return (self.state.get("initial_event_id", 10),)
        return None

    def fetchall(self):
        with self.state["lock"]:
            last_id = self._last_params[1] if self._last_params else 0
            rows = [
                row for row in self.state["events"]
                if row[0] > last_id
            ]
            return rows

    def close(self):
        pass


class ScriptedMonitorConnection:
    def __init__(self, events=None, raise_on_fetch=False):
        self.state = {
            "thread_id": 77,
            "initial_event_id": 10,
            "events": list(events or []),
            "lock": threading.Lock(),
            "raise_on_fetch": raise_on_fetch,
            "raised_once": False,
            "ping_count": 0,
        }

    def add_event(self, event_id, sql_text, timer_wait_ps, schema="test_db"):
        with self.state["lock"]:
            self.state["events"].append((event_id, sql_text, timer_wait_ps, schema))

    def cursor(self):
        return ScriptedMonitorCursor(self.state)

    def ping(self, reconnect=True, attempts=1, delay=0):
        self.state["ping_count"] += 1


def _wait_until(predicate, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def test_fast_and_slow_classification():
    conn = ScriptedMonitorConnection()
    monitor = PerformanceSchemaMonitor(
        conn,
        application_connection_id=1,
        slow_threshold_ms=100.0,
        poll_interval=0.01,
    )
    records = []

    try:
        t1 = monitor.begin_query("SELECT 1", records.append)
        t2 = monitor.begin_query("SELECT SLEEP(0.2)", records.append)

        conn.add_event(11, "SELECT 1", 5_000_000_000)         # 5 ms
        conn.add_event(12, "SELECT SLEEP(0.2)", 200_000_000_000)  # 200 ms

        monitor.complete_query(t1, 6.0, "UNAVAILABLE")
        monitor.complete_query(t2, 205.0, "UNAVAILABLE")

        assert _wait_until(lambda: len(records) == 2)
    finally:
        monitor.close()

    assert records[0]["status"] == "FAST"
    assert records[0]["duration_ms"] == 5.0
    assert records[0]["current_schema"] == "test_db"
    assert records[1]["status"] == "SLOW"
    assert records[1]["duration_ms"] == 200.0


def test_repeated_identical_sql_matched_in_order():
    conn = ScriptedMonitorConnection()
    monitor = PerformanceSchemaMonitor(
        conn,
        application_connection_id=1,
        poll_interval=0.01,
    )
    records = []

    try:
        t1 = monitor.begin_query("SELECT 1", records.append)
        monitor.complete_query(t1, 12.0, "UNAVAILABLE")

        t2 = monitor.begin_query("SELECT 1", records.append)
        monitor.complete_query(t2, 42.0, "UNAVAILABLE")

        conn.add_event(11, "SELECT 1", 10_000_000_000)  # 10 ms for first
        conn.add_event(12, "SELECT 1", 40_000_000_000)  # 40 ms for second

        assert _wait_until(lambda: len(records) == 2)
    finally:
        monitor.close()

    assert records[0]["duration_ms"] == 10.0
    assert records[0]["total_elapsed_ms"] == 12.0
    assert records[1]["duration_ms"] == 40.0
    assert records[1]["total_elapsed_ms"] == 42.0


def test_parameterized_and_truncated_sql_matching():
    conn = ScriptedMonitorConnection()
    monitor = PerformanceSchemaMonitor(
        conn,
        application_connection_id=1,
        poll_interval=0.01,
    )
    records = []

    long_sql = "SELECT " + ("x" * 1100)
    truncated_sql = long_sql[:1021] + "..."

    try:
        t1 = monitor.begin_query("SELECT * FROM users WHERE id = %s", records.append)
        monitor.complete_query(t1, 5.0, "UNAVAILABLE", executed_sql="SELECT * FROM users WHERE id = 42")
        conn.add_event(11, "SELECT * FROM users WHERE id = 42", 3_000_000_000)

        t2 = monitor.begin_query(long_sql, records.append)
        monitor.complete_query(t2, 8.0, "UNAVAILABLE")
        conn.add_event(12, truncated_sql, 6_000_000_000)

        assert _wait_until(lambda: len(records) == 2)
    finally:
        monitor.close()

    assert records[0]["duration_ms"] == 3.0
    assert records[0]["sql_text"] == "SELECT * FROM users WHERE id = 42"
    assert records[1]["duration_ms"] == 6.0


def test_event_matching_timeout_marks_unavailable():
    conn = ScriptedMonitorConnection()
    monitor = PerformanceSchemaMonitor(
        conn,
        application_connection_id=1,
        poll_interval=0.01,
        match_timeout=0.05,
    )
    records = []

    try:
        t1 = monitor.begin_query("SELECT 999", records.append)
        monitor.complete_query(t1, 15.0, "UNAVAILABLE")

        assert _wait_until(lambda: len(records) == 1)
    finally:
        monitor.close()

    assert records[0]["status"] == "UNAVAILABLE"
    assert records[0]["duration_ms"] is None
    assert records[0]["total_elapsed_ms"] == 15.0


def test_skipped_earlier_query_not_misattributed_to_later_identical_query():
    conn = ScriptedMonitorConnection()
    monitor = PerformanceSchemaMonitor(
        conn,
        application_connection_id=1,
        poll_interval=0.01,
        match_timeout=5.0,
    )
    records = []

    try:
        # Query 1 runs and completes, but its event is dropped by MySQL P_S
        t1 = monitor.begin_query("SELECT 1", records.append)
        monitor.complete_query(t1, 10.0, "UNAVAILABLE")

        # Query 2 runs a different statement and its event arrives
        t2 = monitor.begin_query("SELECT 2", records.append)
        monitor.complete_query(t2, 11.0, "UNAVAILABLE")
        conn.add_event(11, "SELECT 2", 8_000_000_000)

        assert _wait_until(lambda: len(records) == 2)

        # Query 3 runs SELECT 1; it must NOT be blocked/misattributed by Query 1
        t3 = monitor.begin_query("SELECT 1", records.append)
        monitor.complete_query(t3, 25.0, "UNAVAILABLE")
        conn.add_event(12, "SELECT 1", 22_000_000_000)

        assert _wait_until(lambda: len(records) == 3)
    finally:
        monitor.close()

    by_sql = [(r["sql_text"], r["status"], r["duration_ms"]) for r in records]
    assert ("SELECT 1", "UNAVAILABLE", None) in by_sql
    assert ("SELECT 2", "FAST", 8.0) in by_sql
    assert ("SELECT 1", "FAST", 22.0) in by_sql


def test_collector_shutdown_drains_final_events():
    conn = ScriptedMonitorConnection()
    monitor = PerformanceSchemaMonitor(
        conn,
        application_connection_id=1,
        poll_interval=0.5,  # slow poll interval; close() should still drain
    )
    records = []

    t1 = monitor.begin_query("SELECT 42", records.append)
    monitor.complete_query(t1, 9.0, "UNAVAILABLE")
    conn.add_event(11, "SELECT 42", 7_000_000_000)

    monitor.close(timeout=2)

    assert len(records) == 1
    assert records[0]["status"] == "FAST"
    assert records[0]["duration_ms"] == 7.0


def test_monitoring_connection_recovers_after_transient_error():
    conn = ScriptedMonitorConnection(raise_on_fetch=True)
    monitor = PerformanceSchemaMonitor(
        conn,
        application_connection_id=1,
        poll_interval=0.01,
    )
    records = []

    try:
        t1 = monitor.begin_query("SELECT 1", records.append)
        monitor.complete_query(t1, 4.0, "UNAVAILABLE")
        conn.add_event(11, "SELECT 1", 2_000_000_000)

        assert _wait_until(lambda: len(records) == 1)
    finally:
        monitor.close()

    assert conn.state["ping_count"] >= 1
    assert records[0]["duration_ms"] == 2.0


def test_identical_sql_evicted_earlier_not_misattributed_when_duration_exceeds_elapsed():
    conn = ScriptedMonitorConnection()
    monitor = PerformanceSchemaMonitor(
        conn,
        application_connection_id=1,
        poll_interval=0.01,
    )
    records = []

    try:
        # Query 1 runs fast (10ms) and its P_S event is evicted.
        t1 = monitor.begin_query("SELECT 1", records.append)
        monitor.complete_query(t1, 10.0, "UNAVAILABLE")

        # Query 2 runs identical SQL slower (60ms) and its 50ms P_S event arrives.
        t2 = monitor.begin_query("SELECT 1", records.append)
        monitor.complete_query(t2, 60.0, "UNAVAILABLE")
        conn.add_event(12, "SELECT 1", 50_000_000_000)

        assert _wait_until(lambda: len(records) == 2)
    finally:
        monitor.close()

    assert records[0]["status"] == "UNAVAILABLE"
    assert records[0]["duration_ms"] is None
    assert records[0]["total_elapsed_ms"] == 10.0

    assert records[1]["status"] == "FAST"
    assert records[1]["duration_ms"] == 50.0
    assert records[1]["total_elapsed_ms"] == 60.0


def test_consecutive_identical_sql_fifo_preserved():
    conn = ScriptedMonitorConnection()
    monitor = PerformanceSchemaMonitor(
        conn,
        application_connection_id=1,
        poll_interval=0.01,
    )
    records = []

    try:
        for elapsed in (15.0, 25.0, 35.0):
            tok = monitor.begin_query("SELECT 1", records.append)
            monitor.complete_query(tok, elapsed, "UNAVAILABLE")

        conn.add_event(11, "SELECT 1", 10_000_000_000)
        conn.add_event(12, "SELECT 1", 20_000_000_000)
        conn.add_event(13, "SELECT 1", 30_000_000_000)

        assert _wait_until(lambda: len(records) == 3)
    finally:
        monitor.close()

    assert [(r["duration_ms"], r["total_elapsed_ms"]) for r in records] == [
        (10.0, 15.0),
        (20.0, 25.0),
        (30.0, 35.0),
    ]

