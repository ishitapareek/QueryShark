from typing import Optional, List
from fastapi import APIRouter, HTTPException, Query, UploadFile, File, Form
from app.models.query_model import (
    QueryExecuteRequest,
    QueryExecuteResponse,
    QueryRunRecord,
    QuerySummaryStats,
    QueryRankingOption,
    BatchQueryExecuteResponse,
    BatchScriptExecuteRequest,
    TelemetryIngestRequest,
    QueryOptimizeRequest,
    QueryOptimizeResponse,
)
from app.services.interceptor import QueryInterceptorService
from app.services.sql_parser import SQLParserService
from app.services.performance_schema import PerformanceSchemaService
from app.services.query_optimizer import QueryOptimizerService
from app.db.connection import DatabasePool

from datetime import timezone

from app.models.query_model import TelemetryBatchIngestRequest

router = APIRouter()

_EFFECTIVE_UTC_EXPR = (
    "CASE "
    "WHEN is_utc = 1 OR telemetry_event_id IS NOT NULL THEN timestamp "
    "ELSE DATE_SUB(timestamp, INTERVAL 330 MINUTE) "
    "END"
)


def _attach_utc_timezone(records: List[dict]) -> List[dict]:
    """Attach UTC tzinfo to naive DATETIME timestamps returned from MySQL."""
    for record in records:
        ts = record.get("timestamp")
        if ts is not None and ts.tzinfo is None:
            record["timestamp"] = ts.replace(tzinfo=timezone.utc)
    return records

@router.post("/execute", response_model=QueryExecuteResponse)
def execute_query(payload: QueryExecuteRequest):
    """
    Executes a single SQL query, measures latency with high precision,
    records the run in QueryRuns, and returns execution metrics.
    """
    record, rows_affected, results, error = QueryInterceptorService.execute_and_intercept(
        sql_query=payload.sql_query,
        schema_name=payload.schema_name or "default"
    )
    return {
        "query_record": record,
        "rows_affected": rows_affected,
        "results": results,
        "error": error
    }

@router.post("/telemetry")
def ingest_telemetry(payload: TelemetryIngestRequest):
    """
    Receives query telemetry from an external QueryShark SDK.
    Does not execute the SQL statement again.
    """

    timestamp = (
        payload.timestamp
        .astimezone(timezone.utc)
        .replace(tzinfo=None)
    )

    query = """
        INSERT INTO QueryRuns (
            sql_text,
            current_schema,
            duration_ms,
            total_elapsed_ms,
            status,
            timestamp,
            is_utc
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s)
    """

    with DatabasePool.get_connection() as conn:
        cursor = conn.cursor()

        cursor.execute(
            query,
            (
                payload.sql_text,
                payload.current_schema,
                payload.duration_ms,
                payload.total_elapsed_ms,
                payload.status,
                timestamp,
                1
            )
        )

        query_id = cursor.lastrowid
        conn.commit()
        cursor.close()

    return {
        "message": "Telemetry received successfully",
        "queryID": query_id
    }


@router.post("/telemetry/batch")
def ingest_telemetry_batch(payload: TelemetryBatchIngestRequest):
    """
    Receives multiple telemetry records in one request.
    Uses event IDs to prevent duplicate inserts during retries.
    """

    if not payload.records:
        raise HTTPException(
            status_code=400,
            detail="At least one telemetry record is required."
        )

    if len(payload.records) > 500:
        raise HTTPException(
            status_code=400,
            detail="Maximum batch size is 500 records."
        )

    insert_query = """
        INSERT IGNORE INTO QueryRuns (
            telemetry_event_id,
            sql_text,
            current_schema,
            duration_ms,
            total_elapsed_ms,
            status,
            timestamp,
            is_utc
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
    """

    values = []

    for record in payload.records:

        if not record.event_id:
            raise HTTPException(
                status_code=400,
                detail="Every record must have an event_id."
            )

        timestamp = record.timestamp

        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        else:
            timestamp = timestamp.astimezone(timezone.utc)

        timestamp = timestamp.replace(tzinfo=None)

        values.append((
            record.event_id,
            record.sql_text,
            record.current_schema,
            record.duration_ms,
            record.total_elapsed_ms,
            record.status,
            timestamp,
            1
        ))

    with DatabasePool.get_connection() as conn:
        cursor = conn.cursor()

        try:
            cursor.executemany(insert_query, values)
            conn.commit()

        except Exception:
            conn.rollback()
            raise

        finally:
            cursor.close()

    return {
        "message": "Telemetry batch processed successfully",
        "processed_count": len(values),
        "event_ids": [
            record.event_id for record in payload.records
        ]
    }

@router.post("/upload-sql", response_model=BatchQueryExecuteResponse)
async def upload_sql_file(
    file: UploadFile = File(..., description="SQL script file (.sql)"),
    schema_name: str = Form("default", description="Target database schema"),
    rank_by: QueryRankingOption = Form(
        QueryRankingOption.DURATION_DESC,
        description="Ranking criteria for returned statements"
    )
):
    """
    Uploads a .sql file, parses out individual statements, intercepts and executes
    each statement sequentially, computes statistical aggregates, and returns ranked results.
    """
    if not (file.filename.endswith(".sql") or file.filename.endswith(".txt")):
        raise HTTPException(status_code=400, detail="Only .sql or .txt files are supported.")

    try:
        raw_bytes = await file.read()
        try:
            sql_text = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            sql_text = raw_bytes.decode("latin-1")
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to read file: {e}")

    statements = SQLParserService.split_sql_statements(sql_text)
    if not statements:
        raise HTTPException(status_code=400, detail="No executable SQL statements found in uploaded file.")

    summary, ranked_records = QueryInterceptorService.execute_batch_and_intercept(
        statements=statements,
        schema_name=schema_name,
        rank_by=rank_by.value
    )

    return {
        "filename": file.filename,
        "ranking_criterion": rank_by.value,
        "summary": summary,
        "statements": ranked_records
    }

@router.post("/execute-script", response_model=BatchQueryExecuteResponse)
def execute_sql_script(payload: BatchScriptExecuteRequest):
    """
    Executes a raw multi-statement SQL script string, intercepts performance,
    and returns ranked metrics and summary.
    """
    statements = SQLParserService.split_sql_statements(payload.sql_script)
    if not statements:
        raise HTTPException(status_code=400, detail="No executable SQL statements found in script.")

    summary, ranked_records = QueryInterceptorService.execute_batch_and_intercept(
        statements=statements,
        schema_name=payload.schema_name or "default",
        rank_by=payload.rank_by.value
    )

    return {
        "filename": "raw_script.sql",
        "ranking_criterion": payload.rank_by.value,
        "summary": summary,
        "statements": ranked_records
    }

@router.get("/", response_model=List[QueryRunRecord])
def get_queries(
    status: Optional[str] = Query(None, description="Filter by FAST or SLOW"),
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    rank_by: QueryRankingOption = Query(
        QueryRankingOption.DURATION_DESC,
        description="Option to rank/order query records"
    ),
    sort_slowest: Optional[bool] = Query(None, description="Legacy parameter for backward compatibility"),

    start_date: Optional[str] = Query(None, description="Start date/time: YYYY-MM-DD or YYYY-MM-DD HH:MM:SS"),
    end_date: Optional[str] = Query(None, description="End date/time: YYYY-MM-DD or YYYY-MM-DD HH:MM:SS"),
    min_duration_ms: Optional[float] = Query(None, ge=0),
    max_duration_ms: Optional[float] = Query(None, ge=0),
    schema_name: Optional[str] = Query(None),
    query_type: Optional[str] = Query(None, description="SELECT, INSERT, UPDATE, DELETE, DDL, OTHER"),
):
    """
    Retrieves logged query runs with flexible ranking options and status filtering.
    """
    base_query = f"""
        SELECT
            queryID,
            sql_text,
            current_schema,
            duration_ms,
            total_elapsed_ms,
            status,
            {_EFFECTIVE_UTC_EXPR} AS timestamp
        FROM QueryRuns
    """

    conditions = []
    params = []

    if status and status.upper() != "ALL":
        if status.upper() in {"FAST", "SLOW", "ERROR", "UNAVAILABLE"}:
            conditions.append("status = %s")
            params.append(status.upper())

    # Date/time filters (applied against effective UTC timestamp)
    if start_date:
        conditions.append(f"{_EFFECTIVE_UTC_EXPR} >= %s")
        params.append(start_date)

    if end_date:
        conditions.append(f"{_EFFECTIVE_UTC_EXPR} <= %s")
        params.append(end_date)

    # Database execution duration filters (NOT total elapsed time)
    if min_duration_ms:
        conditions.append("duration_ms >= %s")
        params.append(min_duration_ms)

    if max_duration_ms:
        conditions.append("duration_ms <= %s")
        params.append(max_duration_ms)

    # Schema filter
    if schema_name and schema_name.strip():
        conditions.append("current_schema = %s")
        params.append(schema_name.strip())

    # SQL type filter
    if query_type and query_type.upper() != "ALL":
        query_type_value = query_type.upper()

        if query_type_value in {"SELECT", "INSERT", "UPDATE", "DELETE"}:
            conditions.append("UPPER(LTRIM(sql_text)) LIKE %s")
            params.append(query_type_value + "%")

        elif query_type_value == "DDL":
            conditions.append("""
                (
                    UPPER(LTRIM(sql_text)) LIKE 'CREATE%'
                    OR UPPER(LTRIM(sql_text)) LIKE 'ALTER%'
                    OR UPPER(LTRIM(sql_text)) LIKE 'DROP%'
                    OR UPPER(LTRIM(sql_text)) LIKE 'TRUNCATE%'
                    OR UPPER(LTRIM(sql_text)) LIKE 'RENAME%'
                )
            """)

        elif query_type_value == "OTHER":
            conditions.append("""
                NOT (
                    UPPER(LTRIM(sql_text)) LIKE 'SELECT%'
                    OR UPPER(LTRIM(sql_text)) LIKE 'INSERT%'
                    OR UPPER(LTRIM(sql_text)) LIKE 'UPDATE%'
                    OR UPPER(LTRIM(sql_text)) LIKE 'DELETE%'
                    OR UPPER(LTRIM(sql_text)) LIKE 'CREATE%'
                    OR UPPER(LTRIM(sql_text)) LIKE 'ALTER%'
                    OR UPPER(LTRIM(sql_text)) LIKE 'DROP%'
                    OR UPPER(LTRIM(sql_text)) LIKE 'TRUNCATE%'
                    OR UPPER(LTRIM(sql_text)) LIKE 'RENAME%'
                )
            """)

    if conditions:
        base_query += " WHERE " + " AND ".join(conditions)

    # Determine sorting order based on rank_by or backward-compatible sort_slowest
    if sort_slowest:
        base_query += " ORDER BY duration_ms DESC, queryID DESC"
        
    elif rank_by == QueryRankingOption.DURATION_DESC:
        base_query += " ORDER BY duration_ms DESC, queryID DESC"

    elif rank_by == QueryRankingOption.DURATION_ASC:
        base_query += " ORDER BY duration_ms ASC, queryID DESC"

    elif rank_by == QueryRankingOption.TIMESTAMP_DESC:
        base_query += f" ORDER BY {_EFFECTIVE_UTC_EXPR} DESC, queryID DESC"

    elif rank_by == QueryRankingOption.TIMESTAMP_ASC:
        base_query += f" ORDER BY {_EFFECTIVE_UTC_EXPR} ASC, queryID ASC"

    elif rank_by == QueryRankingOption.STATUS:
        base_query += f" ORDER BY status DESC, {_EFFECTIVE_UTC_EXPR} DESC, queryID DESC"

    else:
        base_query += f" ORDER BY {_EFFECTIVE_UTC_EXPR} DESC, queryID DESC"

    base_query += " LIMIT %s OFFSET %s"
    params.extend([limit, offset])

    records = []
    
    with DatabasePool.get_connection() as conn:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(base_query, tuple(params))
        records = cursor.fetchall()
        cursor.close()

    return _attach_utc_timezone(records)

@router.get("/slow", response_model=List[QueryRunRecord])
def get_top_slow_queries(limit: int = Query(10, ge=1, le=500)):
    """
    Retrieves the top slowest queries that breached the SLA threshold (>100ms).
    """
    query = f"""
    SELECT
        queryID,
        sql_text,
        current_schema,
        duration_ms,
        total_elapsed_ms,
        status,
        {_EFFECTIVE_UTC_EXPR} AS timestamp
    FROM QueryRuns
    WHERE status = 'SLOW'
    ORDER BY duration_ms DESC, queryID DESC
    LIMIT %s
    """
    with DatabasePool.get_connection() as conn:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(query, (limit,))
        records = cursor.fetchall()
        cursor.close()

    return _attach_utc_timezone(records)

@router.get("/summary", response_model=QuerySummaryStats)
def get_summary_stats():
    """
    Calculates aggregated telemetry metrics across all captured queries.
    """
    query = """
    SELECT 
        COUNT(*) as total,
        SUM(CASE WHEN status = 'SLOW' THEN 1 ELSE 0 END) as slow_count,
        SUM(CASE WHEN status = 'FAST' THEN 1 ELSE 0 END) as fast_count,
        COALESCE(AVG(duration_ms), 0) as avg_duration
    FROM QueryRuns;
    """
    with DatabasePool.get_connection() as conn:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(query)
        row = cursor.fetchone()
        cursor.close()

    total = row["total"] or 0
    slow = int(row["slow_count"] or 0)
    fast = int(row["fast_count"] or 0)
    avg_dur = round(float(row["avg_duration"] or 0.0), 2)
    pct = round((slow / total * 100), 2) if total > 0 else 0.0

    return {
        "total_queries": total,
        "slow_queries": slow,
        "fast_queries": fast,
        "avg_duration_ms": avg_dur,
        "slow_percentage": pct
    }


# NOTE: This endpoint is fully implemented but NOT yet wired to the dashboard.
# It queries the internal performance_schema database directly — separate from the QueryRuns table that QueryShark manages
#
# Unlike QueryRuns (which logs individual runs intercepted by QueryShark),
# performance_schema aggregates ALL queries ever executed on the MySQL server,
# grouped by normalized query digest (e.g. "SELECT * FROM users WHERE id = ?").
#
# This makes it useful for identifying:
#   - Query patterns that are slow in aggregate (high total latency)
#   - Queries that run frequently with high row examination counts
#   - Server-wide bottlenecks beyond what QueryShark intercepts
#
# TODO: Add a "Deep Engine Analytics" tab in dashboard.py that calls:
#   GET /api/v1/queries/performance-schema?limit=10
# and displays top_digests in a ranked table/chart alongside QueryRuns data.
@router.get("/performance-schema")
def get_performance_schema_metrics(limit: int = Query(10, ge=1, le=50)):
    """
    Extracts deep database engine statistics directly from MySQL performance_schema.
    """
    is_active = PerformanceSchemaService.is_enabled()
    records = PerformanceSchemaService.get_top_digest_queries(limit=limit) if is_active else []
    return {
        "performance_schema_enabled": is_active,
        "top_digests": records
    }


@router.post("/optimize", response_model=QueryOptimizeResponse)
def optimize_sql_query(payload: QueryOptimizeRequest):
    """
    Analyzes an arbitrary SQL query using live MySQL EXPLAIN FORMAT=JSON
    and deterministic anti-pattern rules to suggest actionable optimizations.
    """
    return QueryOptimizerService.analyze_query(
        sql_query=payload.sql_query,
        schema_name=payload.schema_name or "default",
        query_id=payload.query_id,
    )


@router.get("/{query_id}/optimize", response_model=QueryOptimizeResponse)
def optimize_logged_query(query_id: int):
    """
    Looks up a logged QueryRuns record by queryID and runs hybrid
    EXPLAIN + static anti-pattern optimization analysis on it.
    """
    with DatabasePool.get_connection() as conn:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            "SELECT queryID, sql_text, current_schema FROM QueryRuns WHERE queryID = %s",
            (query_id,),
        )
        row = cursor.fetchone()
        cursor.close()

    if not row:
        raise HTTPException(status_code=404, detail=f"QueryRun {query_id} not found.")

    return QueryOptimizerService.analyze_query(
        sql_query=row["sql_text"],
        schema_name=row.get("current_schema") or "default",
        query_id=row["queryID"],
    )