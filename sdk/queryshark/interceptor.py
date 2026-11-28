
import logging
import time
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


class QuerySharkCursor:

    def __init__(
        self,
        cursor,
        on_query=None,
        performance_monitor=None,
        slow_threshold_ms=100.0,
    ):
        self._cursor = cursor
        self._on_query = on_query
        self._monitor = performance_monitor
        self._threshold = slow_threshold_ms

    def execute(self, operation, params=None, *args, **kwargs):
        return self._execute_with_monitoring(
            operation,
            lambda: (
                self._cursor.execute(operation, *args, **kwargs)
                if params is None
                else self._cursor.execute(
                    operation, params, *args, **kwargs
                )
            ),
        )

    def executemany(self, operation, seq_params):
        return self._execute_with_monitoring(
            operation,
            lambda: self._cursor.executemany(operation, seq_params),
        )

    def _execute_with_monitoring(self, operation, execute_callable):
        start_time = time.perf_counter()
        token = None

        def deliver(record):
            if self._on_query is None:
                return

            try:
                self._on_query(record)
            except Exception:
                logger.exception("QueryShark telemetry capture failed.")

        # Reserve before execution so the collector cannot consume
        # the event before the query has been registered.
        if self._monitor is not None and self._on_query is not None:
            token = self._monitor.begin_query(operation, deliver)

        status = "UNAVAILABLE"

        try:
            result = execute_callable()
            return result

        except Exception:
            status = "ERROR"
            raise

        finally:
            elapsed_ms = (time.perf_counter() - start_time) * 1000
            executed_sql = getattr(self._cursor, "statement", None)

            if token is not None:
                try:
                    self._monitor.complete_query(
                        token,
                        elapsed_ms,
                        status,
                        executed_sql=executed_sql,
                    )
                except TypeError:
                    self._monitor.complete_query(
                        token,
                        elapsed_ms,
                        status,
                    )

            elif self._on_query is not None:
                record = {
                    "sql_text": str(executed_sql or operation),
                    "duration_ms": None,
                    "total_elapsed_ms": elapsed_ms,
                    "status": status,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }
                deliver(record)

    def __getattr__(self, name):
        return getattr(self._cursor, name)

    def __enter__(self):
        self._cursor.__enter__()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return self._cursor.__exit__(
            exc_type, exc_value, traceback
        )


class QuerySharkConnection:

    def __init__(
        self,
        connection,
        on_query=None,
        performance_monitor=None,
        slow_threshold_ms=100.0,
    ):
        self._connection = connection
        self._on_query = on_query
        self._monitor = performance_monitor
        self._threshold = slow_threshold_ms

    def cursor(self, *args, **kwargs):
        original_cursor = self._connection.cursor(*args, **kwargs)

        return QuerySharkCursor(
            original_cursor,
            self._on_query,
            self._monitor,
            self._threshold,
        )

    def __getattr__(self, name):
        return getattr(self._connection, name)

    def __enter__(self):
        self._connection.__enter__()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return self._connection.__exit__(
            exc_type, exc_value, traceback
        )


def instrument_connection(
    connection,
    on_query=None,
    performance_monitor=None,
    slow_threshold_ms=100.0,
):
    return QuerySharkConnection(
        connection,
        on_query,
        performance_monitor,
        slow_threshold_ms,
    )
