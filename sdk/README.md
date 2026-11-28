# QueryShark Python SDK (V1)

QueryShark is a lightweight Python SDK for monitoring MySQL query performance in real time. It instruments existing `mysql-connector-python` connections, collects accurate **server-side** execution times asynchronously from MySQL Performance Schema, buffers telemetry locally in SQLite, and delivers batches reliably to your QueryShark backend.

---

## Architecture

QueryShark separates query execution from monitoring and telemetry delivery so application queries are not blocked by monitoring round trips or backend outages:

1. **Application Connection (`QuerySharkConnection` / `QuerySharkCursor`)**:
   - Wraps your existing MySQL connection and intercepts `execute()` and `executemany()`.
   - Reserves each query with `begin_query()` before execution and records completion with `complete_query()`.
   - Does not alter your application's transactions (`commit`, `rollback`, `autocommit`).
2. **Monitoring Connection & Background Collector (`PerformanceSchemaMonitor`)**:
   - Uses a **separate** MySQL connection to poll `performance_schema.events_statements_history_long` in a background thread.
   - Uses `EVENT_ID` as an ordered progress watermark (`EVENT_ID > last_event_id`) and correlates events back to reserved queries using `THREAD_ID` and normalized SQL text in execution order.
3. **Telemetry Pipeline (`QuerySharkClient` + `SQLiteTelemetryQueue`)**:
   - Buffers completed telemetry records in a bounded in-memory `queue.Queue`.
   - Persists records in batches to a local SQLite database (WAL mode) before delivery.
   - Delivers batches (`POST /api/v1/queries/telemetry/batch`) with exponential backoff retries and backend `event_id` acknowledgement verification.

---

## Prerequisites

- **Python** 3.9 or higher
- **MySQL** 5.7+ or 8.0+ with **Performance Schema** enabled
- **mysql-connector-python** `>= 8.0.33`
- **Running QueryShark Backend** (default: `http://127.0.0.1:8000`)

---

## MySQL Performance Schema Configuration

Ensure Performance Schema and statement history consumers are enabled on your MySQL server:

```sql
-- Verify Performance Schema is ON
SHOW VARIABLES LIKE 'performance_schema';

-- Enable statement history consumers (if not already enabled)
UPDATE performance_schema.setup_consumers
SET ENABLED = 'YES'
WHERE NAME IN (
    'events_statements_current',
    'events_statements_history',
    'events_statements_history_long'
);

-- Verify history_long size (recommended: 10000)
SHOW VARIABLES LIKE 'performance_schema_events_statements_history_long_size';
```

To persist these settings across MySQL restarts, add the following to your `my.cnf` / `my.ini`:

```ini
[mysqld]
performance_schema = ON
performance_schema_events_statements_history_long_size = 10000
```

The MySQL user used for `monitoring_connection` needs `SELECT` privileges on `performance_schema.threads` and `performance_schema.events_statements_history_long`.

---

## Installation

From the `sdk/` directory, install the package in editable mode:

```bash
cd sdk
pip install -e .
```

To also install test dependencies (`pytest`):

```bash
pip install -e ".[dev]"
```

---

## Basic Usage & Complete Example

```python
import mysql.connector
from queryshark import QueryShark

DB_CONFIG = {
    "host": "localhost",
    "user": "root",
    "password": "your_password",
    "database": "your_database",
}

# 1. Create two separate MySQL connections:
#    - app_conn runs your application queries
#    - monitor_conn reads Performance Schema in the background
app_conn = mysql.connector.connect(**DB_CONFIG)
monitor_conn = mysql.connector.connect(**DB_CONFIG)

try:
    with QueryShark(
        agent_url="http://127.0.0.1:8000",
        slow_threshold_ms=100.0,
    ) as shark:
        # 2. Instrument the application connection
        conn = shark.instrument(
            connection=app_conn,
            monitoring_connection=monitor_conn,
        )

        with conn.cursor() as cursor:
            cursor.execute("SELECT 1")
            print(cursor.fetchone())

            # Parameterized queries are also supported
            cursor.execute("SELECT %s AS val", (42,))
            print(cursor.fetchone())

            # Slow query example
            cursor.execute("SELECT SLEEP(0.15)")
            print(cursor.fetchone())

        # Exiting the `with QueryShark(...)` block automatically
        # drains pending Performance Schema events and flushes
        # buffered telemetry to the backend.
finally:
    app_conn.close()
    monitor_conn.close()
```

### Monitoring Connection Setup

- Always pass a **dedicated** `monitoring_connection` separate from the application `connection`.
- Passing the same connection for both raises a `ValueError` because monitoring queries would interfere with application transactions and pollute the monitored `THREAD_ID`.
- If you instrument multiple application connections with one `QueryShark` instance, provide a separate `monitoring_connection` for each `shark.instrument(...)` call.
- If `monitoring_connection` is omitted, `QueryShark` still captures Python-side `total_elapsed_ms` and errors, while `duration_ms` is reported as `None` (`UNAVAILABLE`).

---

## Configuration Options

### `QueryShark(agent_url="http://127.0.0.1:8000", slow_threshold_ms=100.0, **client_options)`

| Option | Default | Description |
| --- | --- | --- |
| `agent_url` | `"http://127.0.0.1:8000"` | Base URL of the QueryShark FastAPI backend. |
| `slow_threshold_ms` | `100.0` | Server-side `duration_ms` threshold above which a query is classified as `SLOW`. |
| `queue_size` | `100000` | Maximum records retained in the local SQLite queue. |
| `buffer_size` | `5000` | Maximum records held in the in-memory buffer before SQLite persistence. |
| `batch_size` | `100` | Number of records sent per HTTP batch (`1` to `500`). |
| `max_retries` | `3` | Retry attempts per batch on delivery failure (exponential backoff). |
| `retry_backoff` | `1` | Base delay in seconds for exponential backoff (`retry_backoff * 2**attempt`). |
| `request_timeout` | `10` | HTTP request timeout in seconds. |
| `db_path` | `~/.queryshark/telemetry.db` | Path to the local SQLite persistence database. |
| `flush_interval` | `0.05` | Maximum wait in seconds before flushing a partial in-memory batch to SQLite. |

---

## How Timing Is Measured

QueryShark strictly preserves the distinction between server-side and client-side timing:

- **`duration_ms`**: Server-side execution time from MySQL Performance Schema `TIMER_WAIT` (picoseconds converted to milliseconds: `TIMER_WAIT / 1_000_000_000`). Never substituted with Python timing.
- **`total_elapsed_ms`**: Python-side wall-clock elapsed time around `cursor.execute()` / `cursor.executemany()` using `time.perf_counter()`.

### Classifications (`status`)

| Status | Meaning |
| --- | --- |
| `FAST` | Query succeeded and `duration_ms <= slow_threshold_ms`. |
| `SLOW` | Query succeeded and `duration_ms > slow_threshold_ms`. |
| `ERROR` | Query raised an exception during execution. |
| `UNAVAILABLE` | Exact Performance Schema match could not be established (`duration_ms` is `None`). |

---

## Telemetry Delivery & SQLite Buffering

1. Completed records enter a bounded in-memory `queue.Queue`.
2. A background writer thread persists batches to SQLite (`~/.queryshark/telemetry.db` by default) in WAL mode.
3. A background delivery thread reads batches from SQLite and posts them to `/api/v1/queries/telemetry/batch`.
4. Records are deleted from SQLite only after the backend confirms all `event_id` values in the response.
5. If the backend is temporarily offline, records remain safely stored in SQLite and are automatically retried—including across process restarts when reusing the same `db_path`.
6. **Capacity limits**: If the in-memory buffer (`buffer_size`) or the local SQLite queue (`queue_size`) reaches its configured capacity, new incoming records (or remaining buffered records during shutdown) are dropped with a warning rather than blocking application execution.

---

## Troubleshooting

- **`Could not resolve application MySQL THREAD_ID`**: Ensure `performance_schema` is enabled and `monitoring_connection` has `SELECT` access to `performance_schema.threads`.
- **Queries always marked `UNAVAILABLE`**:
  - Verify `events_statements_history_long` is enabled in `performance_schema.setup_consumers`.
  - Ensure `monitoring_connection` is connected to the same MySQL server instance as `connection`.
- **Records stay in SQLite**: Verify `agent_url` is reachable and the QueryShark backend is running. Check `shark.pending_count()` and `shark.buffered_count()`.

---

## Known Limitations (V1)

- Supports `mysql-connector-python` connections (`connection_id` auto-detection; other drivers require passing `application_connection_id` explicitly).
- Requires a separate `monitoring_connection` per instrumented application connection for server-side timing.
- If `events_statements_history_long` overflows its ring buffer before the collector polls:
  - Earlier completed queries skipped by a later distinct statement (or whose client-side elapsed time is physically smaller than the collected server-side duration) are safely retired as `UNAVAILABLE`.
  - However, if consecutive **identical** SQL statements run with compatible durations and an earlier event is evicted before polling, Performance Schema does not provide a per-query correlation token to distinguish them, so the remaining event may still match the earliest pending reservation.
- `executemany()` records one reservation per call; if the driver executes multiple separate statements, one matching event is correlated per call (which may represent the last executed statement).
