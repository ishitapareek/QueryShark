import pytest

from queryshark import QueryShark, QuerySharkClient, instrument_connection


class FakeCursor:
    def __init__(self, fail_with=None, statement_override=None):
        self.fail_with = fail_with
        self.statement_override = statement_override
        self.statement = None
        self.executed = []
        self.closed = False

    def execute(self, operation, params=None, *args, **kwargs):
        self.executed.append((operation, params))
        if self.statement_override is not None:
            self.statement = self.statement_override
        elif params is not None and "%s" in operation:
            self.statement = operation % params
        else:
            self.statement = operation

        if self.fail_with is not None:
            raise self.fail_with
        return None

    def executemany(self, operation, seq_params):
        self.executed.append((operation, list(seq_params)))
        self.statement = operation
        if self.fail_with is not None:
            raise self.fail_with
        return None

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
        return False


class FakeConnection:
    def __init__(self, connection_id=10, cursor=None, database="app_db"):
        self.connection_id = connection_id
        self._cursor = cursor or FakeCursor()
        self.database = database

    def cursor(self, *args, **kwargs):
        return self._cursor


class FakeMonitorConnection:
    def __init__(self, connection_id=99, thread_id=42):
        self.connection_id = connection_id
        self.thread_id = thread_id

    def cursor(self, *args, **kwargs):
        return _FakeMonitorCursor(self.thread_id)

    def ping(self, reconnect=True, attempts=1, delay=0):
        pass


class _FakeMonitorCursor:
    def __init__(self, thread_id):
        self.thread_id = thread_id
        self._last_query = ""

    def execute(self, query, params=None):
        self._last_query = query

    def fetchone(self):
        if "performance_schema.threads" in self._last_query:
            return (self.thread_id,)
        return (0,)

    def fetchall(self):
        return []

    def close(self):
        pass


def test_public_api_exports():
    assert QueryShark is not None
    assert QuerySharkClient is not None
    assert instrument_connection is not None


def test_queryshark_init_validation(tmp_path):
    with pytest.raises(ValueError, match="negative"):
        QueryShark(slow_threshold_ms=-1, db_path=tmp_path / "t.db")


def test_queryshark_same_connection_rejected(tmp_path):
    conn = FakeConnection(connection_id=10)
    with QueryShark(db_path=tmp_path / "t.db") as shark:
        with pytest.raises(ValueError, match="separate MySQL connection"):
            shark.instrument(conn, monitoring_connection=conn)

        other_same_id = FakeConnection(connection_id=10)
        with pytest.raises(ValueError, match="different MySQL connection ID"):
            shark.instrument(conn, monitoring_connection=other_same_id)

        wrapped = instrument_connection(conn)
        with pytest.raises(ValueError, match="separate MySQL connection"):
            shark.instrument(wrapped, monitoring_connection=conn)


def test_queryshark_app_id_without_monitor_rejected(tmp_path):
    conn = FakeConnection(connection_id=10)
    with QueryShark(db_path=tmp_path / "t.db") as shark:
        with pytest.raises(ValueError, match="monitoring_connection is required"):
            shark.instrument(conn, application_connection_id=10)


def test_queryshark_closed_raises(tmp_path):
    shark = QueryShark(db_path=tmp_path / "t.db")
    shark.close()
    with pytest.raises(RuntimeError, match="already been closed"):
        shark.instrument(FakeConnection())
    with pytest.raises(RuntimeError, match="already been closed"):
        with shark:
            pass


def test_instrument_connection_without_monitor_captures_success_and_error():
    captured = []
    app_conn = FakeConnection(cursor=FakeCursor())

    monitored = instrument_connection(
        app_conn,
        on_query=captured.append,
        performance_monitor=None,
    )

    with monitored.cursor() as cur:
        cur.execute("SELECT 1")
        cur.execute("SELECT %s", (2,))
        cur.executemany("INSERT INTO t VALUES (%s)", [(1,), (2,)])

    assert len(captured) == 3
    assert captured[0]["sql_text"] == "SELECT 1"
    assert captured[0]["duration_ms"] is None
    assert captured[0]["total_elapsed_ms"] >= 0
    assert captured[0]["status"] == "UNAVAILABLE"

    assert captured[1]["sql_text"] == "SELECT 2"
    assert captured[2]["sql_text"] == "INSERT INTO t VALUES (%s)"


def test_instrument_connection_captures_query_error():
    captured = []
    app_conn = FakeConnection(cursor=FakeCursor(fail_with=RuntimeError("boom")))
    monitored = instrument_connection(app_conn, on_query=captured.append)

    cur = monitored.cursor()
    with pytest.raises(RuntimeError, match="boom"):
        cur.execute("SELECT * FROM missing_table")

    assert len(captured) == 1
    assert captured[0]["status"] == "ERROR"
    assert captured[0]["duration_ms"] is None
    assert captured[0]["total_elapsed_ms"] >= 0


def test_queryshark_multiple_connections(tmp_path):
    conn1 = FakeConnection(connection_id=11)
    conn2 = FakeConnection(connection_id=12)
    mon1 = FakeMonitorConnection(connection_id=101, thread_id=1001)
    mon2 = FakeMonitorConnection(connection_id=102, thread_id=1002)

    with QueryShark(db_path=tmp_path / "multi.db", request_timeout=0.1) as shark:
        w1 = shark.instrument(conn1, monitoring_connection=mon1)
        w2 = shark.instrument(conn2, monitoring_connection=mon2)
        assert len(shark._monitors) == 2

        w1.cursor().execute("SELECT 1")
        w2.cursor().execute("SELECT 2")

    assert shark._monitors == []
