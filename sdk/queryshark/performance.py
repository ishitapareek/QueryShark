
import logging
import threading
import time
from collections import deque
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


class PerformanceSchemaMonitor:
    """
    Collects server-side timings asynchronously for one application
    MySQL connection.

    Queries are registered before execution. The collector can therefore
    observe a Performance Schema event before or after execution completes.
    """

    def __init__(
        self,
        monitoring_connection,
        application_connection_id,
        slow_threshold_ms=100.0,
        poll_interval=0.05,
        match_timeout=5.0,
        max_pending=10000,
    ):
        if poll_interval <= 0:
            raise ValueError("poll_interval must be greater than 0.")

        if match_timeout <= 0:
            raise ValueError("match_timeout must be greater than 0.")

        if max_pending <= 0:
            raise ValueError("max_pending must be greater than 0.")

        self.monitoring_connection = monitoring_connection
        self.application_connection_id = application_connection_id
        self.slow_threshold_ms = slow_threshold_ms
        self.poll_interval = poll_interval
        self.match_timeout = match_timeout
        self.max_pending = max_pending

        self.thread_id = None
        self.last_event_id = 0

        self._pending = deque()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._closed = False

        self._initialize_thread()

        self._collector = threading.Thread(
            target=self._collect_loop,
            daemon=True,
            name=f"QuerySharkCollector-{self.thread_id}",
        )
        self._collector.start()

    @staticmethod
    def _normalize_sql(sql):
        if isinstance(sql, bytes):
            sql = sql.decode("utf-8", errors="replace")

        return " ".join(str(sql).strip().split())

    def _initialize_thread(self):
        cursor = self.monitoring_connection.cursor()

        try:
            cursor.execute(
                """
                SELECT THREAD_ID
                FROM performance_schema.threads
                WHERE PROCESSLIST_ID = %s
                """,
                (self.application_connection_id,),
            )

            result = cursor.fetchone()

            if not result:
                raise RuntimeError(
                    "Could not resolve application MySQL THREAD_ID."
                )

            self.thread_id = result[0]

            # Ignore events recorded before instrumentation started.
            cursor.execute(
                """
                SELECT COALESCE(MAX(EVENT_ID), 0)
                FROM performance_schema.events_statements_history_long
                WHERE THREAD_ID = %s
                """,
                (self.thread_id,),
            )

            result = cursor.fetchone()
            self.last_event_id = int(result[0] or 0)

        finally:
            cursor.close()

    def begin_query(self, sql, callback, current_schema=None):
        """
        Reserve a query before the application's cursor.execute() call.

        Returns a token that must be passed to complete_query().
        """

        item = {
            "sql": self._normalize_sql(sql),
            "executed_sql": None,
            "current_schema": current_schema or "default",
            "callback": callback,
            "submitted_at": time.monotonic(),
            "completed": False,
            "elapsed_ms": None,
            "status": "UNAVAILABLE",
            "event_matched": False,
            "duration_ms": None,
            "delivered": False,
        }

        with self._lock:
            if self._closed or len(self._pending) >= self.max_pending:
                return None

            self._pending.append(item)

        return item

    def complete_query(self, token, elapsed_ms, status, executed_sql=None):
        """Record execution completion for a previously reserved query."""

        if token is None:
            return

        record = None

        with self._lock:
            if token["delivered"]:
                return

            token["completed"] = True
            token["elapsed_ms"] = elapsed_ms
            token["status"] = status
            if executed_sql is not None:
                token["executed_sql"] = self._normalize_sql(executed_sql)

            if token["event_matched"]:
                record = self._build_record(token)
                token["delivered"] = True
                self._remove_pending(token)

        if record is not None:
            self._deliver(token, record)

    def _remove_pending(self, item):
        try:
            self._pending.remove(item)
        except ValueError:
            pass

    def _build_record(self, item):
        status = item["status"]
        duration_ms = item["duration_ms"]

        if status != "ERROR":
            if duration_ms is None:
                status = "UNAVAILABLE"
            elif duration_ms > self.slow_threshold_ms:
                status = "SLOW"
            else:
                status = "FAST"

        return {
            "sql_text": item.get("executed_sql") or item["sql"],
            "current_schema": item.get("current_schema") or "default",
            "duration_ms": duration_ms,
            "total_elapsed_ms": item["elapsed_ms"],
            "status": status,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    def _deliver(self, item, record):
        try:
            item["callback"](record)
        except Exception:
            logger.exception("Could not deliver completed query telemetry.")

    def _fetch_events(self, cursor):
        cursor.execute(
            """
            SELECT EVENT_ID, SQL_TEXT, TIMER_WAIT, CURRENT_SCHEMA
            FROM performance_schema.events_statements_history_long
            WHERE THREAD_ID = %s
              AND EVENT_ID > %s
            ORDER BY EVENT_ID ASC
            """,
            (self.thread_id, self.last_event_id),
        )

        return cursor.fetchall()

    @staticmethod
    def _sql_matches(item, event_sql):
        candidates = [item["sql"]]
        if item.get("executed_sql"):
            candidates.append(item["executed_sql"])

        for candidate in candidates:
            if candidate == event_sql:
                return True

        # Handle Performance Schema SQL_TEXT truncation (default 1024 bytes).
        if len(event_sql) >= 1000:
            prefix = event_sql[:-3] if event_sql.endswith("...") else event_sql
            for candidate in candidates:
                if len(candidate) > len(prefix) and candidate.startswith(prefix):
                    return True

        return False

    def _match_event(self, event_sql, duration_ms, current_schema=None):
        """
        Match an event to the earliest outstanding reservation with
        matching normalized SQL text.

        Repeated identical statements are matched in execution order.
        """

        event_sql = self._normalize_sql(event_sql)
        record = None
        matched_item = None
        skipped_records = []

        with self._lock:
            matched_idx = None
            for idx, item in enumerate(self._pending):
                if item["event_matched"]:
                    continue

                if self._sql_matches(item, event_sql):
                    # Server-side duration cannot exceed client-side elapsed
                    # time (beyond a small timer/jitter margin). If it does,
                    # this event belongs to a later query, not this one.
                    if (
                        item["completed"]
                        and item["elapsed_ms"] is not None
                        and duration_ms is not None
                        and duration_ms > item["elapsed_ms"] + 5.0
                    ):
                        continue

                    item["event_matched"] = True
                    item["duration_ms"] = duration_ms
                    if current_schema:
                        item["current_schema"] = current_schema
                    matched_item = item
                    matched_idx = idx
                    break

            if matched_idx is not None and matched_idx > 0:
                # A single MySQL connection executes queries sequentially.
                # Any earlier already-completed, unmatched reservation was
                # skipped/evicted and must not be matched to a future event.
                for earlier in list(self._pending)[:matched_idx]:
                    if (
                        earlier["completed"]
                        and not earlier["event_matched"]
                        and not earlier["delivered"]
                    ):
                        earlier["delivered"] = True
                        self._remove_pending(earlier)
                        skipped_records.append((earlier, self._build_record(earlier)))

            if matched_item and matched_item["completed"]:
                record = self._build_record(matched_item)
                matched_item["delivered"] = True
                self._remove_pending(matched_item)

        for skipped_item, skipped_record in skipped_records:
            self._deliver(skipped_item, skipped_record)

        if record is not None:
            self._deliver(matched_item, record)

    def _expire_unmatched(self):
        now = time.monotonic()
        expired = []

        with self._lock:
            for item in list(self._pending):
                if item["delivered"]:
                    self._remove_pending(item)
                    continue

                if (
                    not item["event_matched"]
                    and now - item["submitted_at"] >= self.match_timeout
                ):
                    # Do not wait forever if Performance Schema did not
                    # retain or expose the corresponding statement event.
                    if not item["completed"]:
                        continue

                    record = self._build_record(item)
                    item["delivered"] = True
                    self._remove_pending(item)
                    expired.append((item, record))

        for item, record in expired:
            self._deliver(item, record)

    def _process_events(self, events):
        for row in events:
            event_id = row[0]
            sql_text = row[1]
            timer_wait = row[2]
            current_schema = row[3] if len(row) > 3 else None

            self.last_event_id = max(
                self.last_event_id,
                int(event_id),
            )

            if sql_text is None:
                continue

            duration_ms = (
                float(timer_wait) / 1_000_000_000
                if timer_wait is not None
                else None
            )

            self._match_event(sql_text, duration_ms, current_schema=current_schema)

    def _collect_loop(self):
        cursor = None

        try:
            cursor = self.monitoring_connection.cursor()

            while not self._stop.is_set():
                try:
                    if cursor is None:
                        ping = getattr(self.monitoring_connection, "ping", None)
                        if callable(ping):
                            ping(reconnect=True, attempts=1, delay=0)
                        cursor = self.monitoring_connection.cursor()

                    events = self._fetch_events(cursor)
                    self._process_events(events)
                    self._expire_unmatched()

                except Exception:
                    logger.exception(
                        "Performance Schema background collection failed."
                    )
                    if cursor is not None:
                        try:
                            cursor.close()
                        except Exception:
                            pass
                        cursor = None

                self._stop.wait(self.poll_interval)

            # Final drain before shutdown so recently completed queries
            # have a chance to match their Performance Schema events.
            with self._lock:
                has_unmatched = any(
                    not item["event_matched"] for item in self._pending
                )
            if has_unmatched and cursor is not None:
                try:
                    events = self._fetch_events(cursor)
                    self._process_events(events)
                except Exception:
                    logger.debug(
                        "Final Performance Schema drain failed during shutdown.",
                        exc_info=True,
                    )

        finally:
            if cursor is not None:
                try:
                    cursor.close()
                except Exception:
                    pass

            # Flush any remaining reservations without inventing timings.
            remaining = []

            with self._lock:
                for item in list(self._pending):
                    if item["completed"] and not item["delivered"]:
                        item["delivered"] = True
                        remaining.append((item, self._build_record(item)))

                self._pending.clear()

            for item, record in remaining:
                self._deliver(item, record)

            logger.info("QueryShark collector stopped.")

    def close(self, timeout=5):
        if self._closed:
            return

        self._closed = True
        self._stop.set()
        self._collector.join(timeout=timeout)

        if self._collector.is_alive():
            logger.warning(
                "Performance Schema collector did not stop in time."
            )
