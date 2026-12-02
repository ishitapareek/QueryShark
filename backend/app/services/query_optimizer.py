import json
import logging
import re
from typing import Any, Dict, List, Optional, Tuple
from mysql.connector import Error
from app.db.connection import DatabasePool

logger = logging.getLogger(__name__)

_SEVERITY_ORDER = {"HIGH": 0, "MEDIUM": 1, "LOW": 2, "INFO": 3}

_SQL_KEYWORDS = {
    "AND", "OR", "NOT", "IN", "IS", "NULL", "TRUE", "FALSE", "LIKE",
    "BETWEEN", "ASC", "DESC", "WHERE", "FROM", "SELECT", "JOIN", "ON",
    "ORDER", "GROUP", "BY", "HAVING", "LIMIT", "OFFSET", "AS", "CASE",
    "WHEN", "THEN", "ELSE", "END", "EXISTS", "DISTINCT", "ALL", "ANY",
}


class QueryOptimizerService:
    """
    Hybrid SQL Query Optimization Advisor.
    Combines:
    1. Live MySQL EXPLAIN FORMAT=JSON execution-plan analysis + index inspection.
    2. Deterministic SQL anti-pattern & rewrite rules.
    """

    @staticmethod
    def analyze_query(
        sql_query: str,
        schema_name: str = "default",
        query_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        cleaned_sql = (sql_query or "").strip()
        target_schema = (schema_name or "default").strip() or "default"

        suggestions: List[Dict[str, Any]] = []
        recommended_indexes: List[str] = []

        # 1. Static SQL anti-pattern & rewrite analysis (always runs)
        static_suggestions = QueryOptimizerService._analyze_static_patterns(cleaned_sql)
        suggestions.extend(static_suggestions)

        # 2. Live MySQL EXPLAIN FORMAT=JSON analysis (safe read-only plan inspection)
        explain_available, explain_error, query_cost, explain_tables = (
            QueryOptimizerService._run_explain(cleaned_sql, target_schema)
        )

        if explain_available and explain_tables:
            explain_suggestions, explain_indexes = QueryOptimizerService._analyze_explain_plan(
                sql_query=cleaned_sql,
                schema_name=target_schema,
                tables=explain_tables,
            )
            suggestions.extend(explain_suggestions)
            recommended_indexes.extend(explain_indexes)

        # Deduplicate recommended indexes preserving order
        unique_indexes = list(dict.fromkeys(recommended_indexes))

        # Deduplicate suggestions by title and sort by severity
        seen_titles = set()
        unique_suggestions = []
        for s in suggestions:
            if s["title"] not in seen_titles:
                seen_titles.add(s["title"])
                unique_suggestions.append(s)

        unique_suggestions.sort(key=lambda item: _SEVERITY_ORDER.get(item["severity"], 99))

        if not unique_suggestions:
            unique_suggestions.append({
                "category": "Health",
                "severity": "INFO",
                "title": "No obvious anti-patterns detected",
                "explanation": (
                    "The query does not trigger common SQL anti-patterns"
                    + (" and uses an indexed access path." if explain_available else ".")
                ),
                "recommendation": "Monitor rows examined and P95 latency as table size grows.",
                "suggested_sql": None,
            })

        high_count = sum(1 for s in unique_suggestions if s["severity"] == "HIGH")
        med_count = sum(1 for s in unique_suggestions if s["severity"] == "MEDIUM")
        summary = (
            f"Found {high_count} high-impact and {med_count} medium-impact optimization "
            f"opportunities across {len(explain_tables)} scanned table(s)."
            if explain_available
            else f"Static analysis completed ({high_count} high-impact, {med_count} medium-impact findings)."
        )

        return {
            "query_id": query_id,
            "sql_query": cleaned_sql,
            "schema_name": target_schema,
            "explain_available": explain_available,
            "explain_error": explain_error,
            "query_cost": query_cost,
            "explain_tables": explain_tables,
            "recommended_indexes": unique_indexes,
            "suggestions": unique_suggestions,
            "summary": summary,
        }

    @staticmethod
    def _strip_comments_and_strings(sql: str) -> str:
        """Mask string literals and comments to avoid false-positive pattern matches."""
        masked = re.sub(r"/\*[\s\S]*?\*/", " ", sql)
        masked = re.sub(r"(--|#)[^\r\n]*", " ", masked)
        masked = re.sub(r"'(?:\\.|[^'])*'", "''", masked)
        return masked

    @staticmethod
    def _analyze_static_patterns(sql_query: str) -> List[Dict[str, Any]]:
        findings: List[Dict[str, Any]] = []
        masked = QueryOptimizerService._strip_comments_and_strings(sql_query)
        upper = masked.upper()

        # 1. Synthetic delay functions (SLEEP / BENCHMARK)
        if re.search(r"\b(SLEEP|BENCHMARK)\s*\(", upper):
            findings.append({
                "category": "Workload",
                "severity": "INFO",
                "title": "Synthetic delay function detected",
                "explanation": "The query explicitly calls SLEEP() or BENCHMARK(), causing artificial latency.",
                "recommendation": "Remove synthetic sleep/benchmark calls in production workloads.",
                "suggested_sql": None,
            })

        # 2. SELECT * anti-pattern
        if re.search(r"\bSELECT\s+\*\s+FROM\b", upper) and not re.search(r"\bCOUNT\s*\(\s*\*\s*\)", upper):
            findings.append({
                "category": "Projection",
                "severity": "MEDIUM",
                "title": "Avoid SELECT * in application queries",
                "explanation": (
                    "SELECT * fetches every column—including large TEXT/BLOB fields—preventing "
                    "MySQL covering-index optimizations and increasing network/memory overhead."
                ),
                "recommendation": "List only the required columns explicitly in the SELECT clause.",
                "suggested_sql": re.sub(
                    r"(?i)\bSELECT\s+\*\s+FROM\b",
                    "SELECT col1, col2 FROM",
                    sql_query,
                    count=1,
                ),
            })

        # 3. Leading wildcard LIKE '%...'
        if re.search(r"\bLIKE\s+['\"]%", sql_query, flags=re.IGNORECASE):
            findings.append({
                "category": "Indexing",
                "severity": "HIGH",
                "title": "Leading wildcard in LIKE prevents B-Tree index usage",
                "explanation": (
                    "Patterns starting with '%' (e.g., LIKE '%term') force MySQL to scan every row "
                    "because B-Tree indexes are ordered from left to right."
                ),
                "recommendation": (
                    "Use a trailing-only prefix search (LIKE 'term%') when possible, or add a "
                    "FULLTEXT index and query with MATCH(...) AGAINST(...)."
                ),
                "suggested_sql": "-- Option A (prefix): WHERE column_name LIKE 'term%'\n-- Option B (fulltext): WHERE MATCH(column_name) AGAINST('term' IN BOOLEAN MODE)",
            })

        # 4. Non-sargable function calls on columns in WHERE
        func_match = re.search(
            r"\bWHERE\b[\s\S]*?\b(YEAR|MONTH|DAY|DATE|LOWER|UPPER|LCASE|UCASE|TRIM|SUBSTRING|SUBSTR|COALESCE)\s*\(\s*([a-zA-Z_][a-zA-Z0-9_\.]*)",
            masked,
            flags=re.IGNORECASE,
        )
        if func_match:
            fn_name = func_match.group(1).upper()
            col_name = func_match.group(2)
            if fn_name in {"YEAR", "MONTH", "DAY", "DATE"}:
                rewrite_hint = f"-- Replace {fn_name}({col_name}) with an indexed range filter:\nWHERE {col_name} >= '2026-01-01 00:00:00' AND {col_name} < '2027-01-01 00:00:00'"
            else:
                rewrite_hint = f"-- Avoid wrapping {col_name} in {fn_name}(); use case-insensitive collation or a generated indexed column."

            findings.append({
                "category": "Sargability",
                "severity": "HIGH",
                "title": f"Function {fn_name}({col_name}) in WHERE disables index lookup",
                "explanation": (
                    f"Wrapping column '{col_name}' inside {fn_name}() forces MySQL to evaluate the "
                    "function for every row instead of seeking an index."
                ),
                "recommendation": (
                    "Rewrite the predicate using raw column comparisons or add a functional/generated "
                    "column index."
                ),
                "suggested_sql": rewrite_hint,
            })

        # 5. ORDER BY RAND()
        if re.search(r"\bORDER\s+BY\s+RAND\s*\(", upper):
            findings.append({
                "category": "Sorting",
                "severity": "HIGH",
                "title": "ORDER BY RAND() causes full scan and expensive filesort",
                "explanation": (
                    "MySQL assigns a random float to every matching row and sorts the entire result set "
                    "in a temporary table/filesort before returning LIMIT rows."
                ),
                "recommendation": "Sample a random primary key ID range or join against random IDs instead.",
                "suggested_sql": (
                    "-- Fast indexed random sampling:\n"
                    "SELECT t.* FROM target_table t\n"
                    "JOIN (SELECT FLOOR(RAND() * (SELECT MAX(id) FROM target_table)) AS rand_id) r\n"
                    "WHERE t.id >= r.rand_id ORDER BY t.id LIMIT 1;"
                ),
            })

        # 6. Deep OFFSET pagination
        offset_match = re.search(r"\bOFFSET\s+(\d+)\b", upper)
        comma_limit_match = re.search(r"\bLIMIT\s+(\d+)\s*,\s*\d+\b", upper)
        offset_val = 0
        if offset_match:
            offset_val = int(offset_match.group(1))
        elif comma_limit_match:
            offset_val = int(comma_limit_match.group(1))

        if offset_val >= 100:
            findings.append({
                "category": "Pagination",
                "severity": "MEDIUM",
                "title": f"Deep OFFSET ({offset_val}) scans and discards rows",
                "explanation": (
                    f"MySQL must read and sort {offset_val} rows before discarding them and returning the page, "
                    "making deeper pages progressively slower."
                ),
                "recommendation": "Switch from OFFSET pagination to keyset (cursor) pagination using an indexed ID or timestamp.",
                "suggested_sql": "-- Keyset pagination:\nSELECT ... FROM table_name WHERE id > :last_seen_id ORDER BY id ASC LIMIT 20;",
            })

        # 7. NOT IN (SELECT ...)
        if re.search(r"\bNOT\s+IN\s*\(\s*SELECT\b", upper):
            findings.append({
                "category": "Subquery",
                "severity": "MEDIUM",
                "title": "NOT IN (SELECT ...) can cause slow scans and NULL traps",
                "explanation": (
                    "NOT IN with a subquery often prevents anti-join index optimizations and returns zero "
                    "rows if the subquery contains any NULL value."
                ),
                "recommendation": "Rewrite using NOT EXISTS or a LEFT JOIN ... WHERE right.col IS NULL.",
                "suggested_sql": (
                    "-- Prefer NOT EXISTS:\n"
                    "SELECT a.* FROM table_a a\n"
                    "WHERE NOT EXISTS (SELECT 1 FROM table_b b WHERE b.a_id = a.id);"
                ),
            })

        # 8. Multiple OR clauses in WHERE across potentially different columns
        where_part = upper.split("WHERE", 1)[1] if "WHERE" in upper else ""
        if where_part and len(re.findall(r"\bOR\b", where_part)) >= 1:
            findings.append({
                "category": "Predicate",
                "severity": "MEDIUM",
                "title": "OR condition in WHERE may prevent single-index range scan",
                "explanation": (
                    "Combining conditions across different columns with OR often prevents MySQL from "
                    "using a single B-Tree index efficiently."
                ),
                "recommendation": "Consider rewriting separate indexed branches with UNION ALL (or IN for same column).",
                "suggested_sql": "-- If filtering different columns:\nSELECT ... WHERE col_a = 'x'\nUNION ALL\nSELECT ... WHERE col_b = 'y';",
            })

        # 9. Missing LIMIT on SELECT without aggregation
        is_select = re.match(r"^\s*(SELECT|WITH)\b", upper) is not None
        has_limit = re.search(r"\bLIMIT\b", upper) is not None
        has_aggregate = re.search(r"\b(COUNT|SUM|AVG|MIN|MAX)\s*\(", upper) is not None
        has_sleep = re.search(r"\b(SLEEP|BENCHMARK)\s*\(", upper) is not None
        has_from = re.search(r"\bFROM\b", upper) is not None

        if is_select and has_from and not has_limit and not has_aggregate and not has_sleep:
            findings.append({
                "category": "Result Bound",
                "severity": "LOW",
                "title": "SELECT query has no LIMIT clause",
                "explanation": (
                    "Unbounded SELECT statements can return huge result sets as tables grow, saturating "
                    "database buffers and application memory."
                ),
                "recommendation": "Add an explicit LIMIT clause if only a bounded subset of rows is needed.",
                "suggested_sql": f"{sql_query.rstrip(';')} LIMIT 100;",
            })

        return findings

    @staticmethod
    def _run_explain(
        sql_query: str,
        schema_name: str,
    ) -> Tuple[bool, Optional[str], Optional[float], List[Dict[str, Any]]]:
        """
        Safely executes EXPLAIN FORMAT=JSON on explainable statements without modifying data.
        """
        stripped = sql_query.lstrip()
        first_word = stripped.split(None, 1)[0].upper() if stripped else ""
        if first_word not in {"SELECT", "WITH", "UPDATE", "DELETE"}:
            return False, f"EXPLAIN is only supported for SELECT/WITH/UPDATE/DELETE statements (got {first_word or 'EMPTY'}).", None, []

        try:
            with DatabasePool.get_connection() as conn:
                cursor = conn.cursor()
                if schema_name and schema_name != "default":
                    if not schema_name.replace("_", "").isalnum():
                        return False, "Invalid schema name.", None, []
                    cursor.execute(f"USE `{schema_name}`")

                cursor.execute(f"EXPLAIN FORMAT=JSON {sql_query}")
                row = cursor.fetchone()
                cursor.close()

                if not row or not row[0]:
                    return False, "Empty EXPLAIN output returned by MySQL.", None, []

                explain_json = json.loads(row[0])
                query_block = explain_json.get("query_block", {})
                cost_str = query_block.get("cost_info", {}).get("query_cost")
                query_cost = float(cost_str) if cost_str is not None else None

                tables: List[Dict[str, Any]] = []
                QueryOptimizerService._extract_tables_from_explain(
                    node=explain_json,
                    tables=tables,
                    in_filesort=False,
                    in_temp=False,
                )
                return True, None, query_cost, tables
        except Error as err:
            return False, f"EXPLAIN unavailable: {err.msg}", None, []
        except Exception as exc:
            logger.warning("Unexpected error running EXPLAIN: %s", exc)
            return False, f"EXPLAIN unavailable: {exc}", None, []

    @staticmethod
    def _extract_tables_from_explain(
        node: Any,
        tables: List[Dict[str, Any]],
        in_filesort: bool,
        in_temp: bool,
    ) -> None:
        """Recursively traverses MySQL EXPLAIN FORMAT=JSON tree to collect per-table scan info."""
        if isinstance(node, list):
            for item in node:
                QueryOptimizerService._extract_tables_from_explain(item, tables, in_filesort, in_temp)
            return

        if not isinstance(node, dict):
            return

        curr_filesort = in_filesort or bool(node.get("using_filesort"))
        curr_temp = in_temp or bool(node.get("using_temporary_table"))

        if "table_name" in node and "access_type" in node:
            possible = node.get("possible_keys") or []
            if isinstance(possible, str):
                possible = [possible]
            filtered_raw = node.get("filtered", 100.0)
            try:
                filtered_val = float(filtered_raw)
            except (TypeError, ValueError):
                filtered_val = 100.0

            tables.append({
                "table_name": str(node["table_name"]),
                "access_type": str(node.get("access_type", "UNKNOWN")),
                "key": node.get("key"),
                "possible_keys": list(possible),
                "rows_examined": int(node.get("rows_examined_per_scan") or 0),
                "filtered": filtered_val,
                "using_filesort": curr_filesort,
                "using_temporary": curr_temp,
                "attached_condition": node.get("attached_condition"),
            })

        for key, value in node.items():
            if key in {"cost_info", "used_columns", "possible_keys"}:
                continue
            if isinstance(value, (dict, list)):
                QueryOptimizerService._extract_tables_from_explain(value, tables, curr_filesort, curr_temp)

    @staticmethod
    def _fetch_existing_indexes(schema_name: str, table_name: str) -> List[Tuple[str, ...]]:
        """Fetches existing index column tuples for a table to avoid redundant CREATE INDEX DDL."""
        if not table_name.replace("_", "").isalnum():
            return []
        try:
            with DatabasePool.get_connection() as conn:
                cursor = conn.cursor(dictionary=True)
                if schema_name and schema_name != "default":
                    if not schema_name.replace("_", "").isalnum():
                        cursor.close()
                        return []
                    cursor.execute(f"USE `{schema_name}`")
                cursor.execute(f"SHOW INDEX FROM `{table_name}`")
                rows = cursor.fetchall()
                cursor.close()

            by_name: Dict[str, List[Tuple[int, str]]] = {}
            for r in rows:
                idx_name = str(r.get("Key_name", ""))
                seq = int(r.get("Seq_in_index") or 1)
                col = str(r.get("Column_name", ""))
                by_name.setdefault(idx_name, []).append((seq, col))

            return [
                tuple(col for _, col in sorted(cols))
                for cols in by_name.values()
            ]
        except Exception:
            return []

    @staticmethod
    def _extract_candidate_columns(sql_query: str, attached_condition: Optional[str]) -> List[str]:
        """Extracts candidate filter/sort columns from attached_condition, WHERE, and ORDER BY."""
        candidates: List[str] = []

        if attached_condition:
            # MySQL attached_condition formats columns like `db`.`table`.`col`
            backtick_cols = re.findall(r"`([a-zA-Z_][a-zA-Z0-9_]*)`\s*(?:=|>|<|>=|<=|<>|!=|IN|LIKE|BETWEEN)", attached_condition, flags=re.IGNORECASE)
            for col in backtick_cols:
                if col.upper() not in _SQL_KEYWORDS and col not in candidates:
                    candidates.append(col)

        masked = QueryOptimizerService._strip_comments_and_strings(sql_query)
        where_match = re.search(r"\bWHERE\b([\s\S]*?)(?:\bGROUP\s+BY\b|\bORDER\s+BY\b|\bLIMIT\b|$)", masked, flags=re.IGNORECASE)
        if where_match:
            where_clause = where_match.group(1)
            cols = re.findall(r"(?:[a-zA-Z_][a-zA-Z0-9_]*\.)?([a-zA-Z_][a-zA-Z0-9_]*)\s*(?:=|>|<|>=|<=|<>|!=|\bIN\b|\bLIKE\b|\bBETWEEN\b)", where_clause, flags=re.IGNORECASE)
            for col in cols:
                if col.upper() not in _SQL_KEYWORDS and col not in candidates:
                    candidates.append(col)

        order_match = re.search(r"\bORDER\s+BY\b([\s\S]*?)(?:\bLIMIT\b|$)", masked, flags=re.IGNORECASE)
        if order_match:
            order_clause = order_match.group(1)
            cols = re.findall(r"(?:[a-zA-Z_][a-zA-Z0-9_]*\.)?([a-zA-Z_][a-zA-Z0-9_]*)", order_clause)
            for col in cols:
                if col.upper() not in _SQL_KEYWORDS and col not in candidates:
                    candidates.append(col)

        return candidates[:3]

    @staticmethod
    def _analyze_explain_plan(
        sql_query: str,
        schema_name: str,
        tables: List[Dict[str, Any]],
    ) -> Tuple[List[Dict[str, Any]], List[str]]:
        suggestions: List[Dict[str, Any]] = []
        recommended_indexes: List[str] = []

        for tbl in tables:
            tname = tbl["table_name"]
            access = tbl["access_type"].upper()
            key = tbl["key"]
            possible_keys = tbl["possible_keys"]
            rows_examined = tbl["rows_examined"]
            filtered = tbl["filtered"]
            existing_indexes = QueryOptimizerService._fetch_existing_indexes(schema_name, tname)

            # Full Table Scan
            if access == "ALL":
                candidate_cols = QueryOptimizerService._extract_candidate_columns(
                    sql_query, tbl.get("attached_condition")
                )
                ddl = None
                if candidate_cols:
                    already_indexed = any(
                        idx[:len(candidate_cols)] == tuple(candidate_cols)
                        for idx in existing_indexes
                    )
                    if not already_indexed:
                        idx_name = f"idx_{tname}_{'_'.join(candidate_cols)}"[:64]
                        cols_str = ", ".join(candidate_cols)
                        ddl = f"CREATE INDEX {idx_name} ON {tname} ({cols_str});"
                        recommended_indexes.append(ddl)

                suggestions.append({
                    "category": "Execution Plan",
                    "severity": "HIGH",
                    "title": f"Full table scan (access_type=ALL) on '{tname}'",
                    "explanation": (
                        f"MySQL is performing a full sequential scan of '{tname}' "
                        f"(~{rows_examined} rows examined, {filtered}% filtered)."
                    ),
                    "recommendation": (
                        f"Create a targeted index on the filter/sort columns for '{tname}'."
                        if ddl
                        else f"Add a selective WHERE filter backed by an index on '{tname}'."
                    ),
                    "suggested_sql": ddl,
                })

            elif access == "INDEX":
                suggestions.append({
                    "category": "Execution Plan",
                    "severity": "MEDIUM",
                    "title": f"Full index scan (access_type=index) on '{tname}'",
                    "explanation": (
                        f"MySQL is scanning the entire '{key or 'primary'}' index tree on '{tname}' "
                        f"(~{rows_examined} rows)."
                    ),
                    "recommendation": "Ensure leading columns of the composite index match your WHERE equality predicates.",
                    "suggested_sql": None,
                })

            # Candidate keys existed, but MySQL picked none
            if not key and possible_keys:
                suggestions.append({
                    "category": "Execution Plan",
                    "severity": "HIGH",
                    "title": f"Candidate indexes unused on '{tname}'",
                    "explanation": (
                        f"MySQL considered index(es) {possible_keys} on '{tname}' but chose none "
                        "(often due to type mismatch, low selectivity, or functions on indexed columns)."
                    ),
                    "recommendation": "Verify column data types match parameter types and avoid wrapping indexed columns in functions.",
                    "suggested_sql": None,
                })

            if tbl["using_filesort"]:
                suggestions.append({
                    "category": "Execution Plan",
                    "severity": "MEDIUM",
                    "title": f"Extra sorting pass (Using filesort) on '{tname}'",
                    "explanation": "MySQL could not satisfy ORDER BY using an index and had to sort rows in memory or on disk.",
                    "recommendation": "Include the ORDER BY column(s) at the end of your composite index: (where_eq_col, order_col).",
                    "suggested_sql": None,
                })

            if tbl["using_temporary"]:
                suggestions.append({
                    "category": "Execution Plan",
                    "severity": "MEDIUM",
                    "title": f"Temporary table created (Using temporary) on '{tname}'",
                    "explanation": "GROUP BY, DISTINCT, or complex ORDER BY required creating an internal temporary table.",
                    "recommendation": "Align GROUP BY / DISTINCT columns with the leftmost prefix of an index.",
                    "suggested_sql": None,
                })

            if rows_examined >= 1000 and filtered < 25.0:
                suggestions.append({
                    "category": "Selectivity",
                    "severity": "MEDIUM",
                    "title": f"Low filter selectivity on '{tname}' ({filtered}% kept)",
                    "explanation": f"MySQL examines ~{rows_examined} rows on '{tname}' but keeps only {filtered}% after filtering.",
                    "recommendation": "Add a composite index that puts the highest-selectivity equality column first.",
                    "suggested_sql": None,
                })

        return suggestions, recommended_indexes
