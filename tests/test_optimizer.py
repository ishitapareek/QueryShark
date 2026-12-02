import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.services.query_optimizer import QueryOptimizerService

client = TestClient(app)


def test_static_anti_patterns_detected():
    sql = (
        "SELECT * FROM QueryRuns "
        "WHERE YEAR(timestamp) = 2026 AND sql_text LIKE '%SELECT%' "
        "ORDER BY RAND() LIMIT 10 OFFSET 250;"
    )
    report = QueryOptimizerService.analyze_query(sql_query=sql, schema_name="default")
    titles = [s["title"] for s in report["suggestions"]]

    assert any("SELECT *" in t for t in titles)
    assert any("Leading wildcard" in t for t in titles)
    assert any("YEAR(" in t for t in titles)
    assert any("ORDER BY RAND()" in t for t in titles)
    assert any("Deep OFFSET (250)" in t for t in titles)


def test_static_not_in_and_missing_limit():
    sql = "SELECT id, name FROM users WHERE id NOT IN (SELECT user_id FROM bans) OR status = 'active';"
    report = QueryOptimizerService.analyze_query(sql_query=sql, schema_name="default")
    titles = [s["title"] for s in report["suggestions"]]

    assert any("NOT IN (SELECT" in t for t in titles)
    assert any("OR condition" in t for t in titles)
    assert any("no LIMIT clause" in t for t in titles)


def test_explain_full_table_scan_and_index_suggestion():
    # Uses real QueryRuns table in local MySQL
    sql = "SELECT queryID, sql_text FROM QueryRuns WHERE sql_text = 'SELECT 1' ORDER BY sql_text;"
    report = QueryOptimizerService.analyze_query(sql_query=sql, schema_name="queryshark_db")

    assert report["explain_available"] is True
    assert len(report["explain_tables"]) >= 1
    assert report["explain_tables"][0]["table_name"] == "QueryRuns"
    assert report["explain_tables"][0]["access_type"] == "ALL"
    assert any("CREATE INDEX" in idx for idx in report["recommended_indexes"])


def test_explain_recursive_json_extraction():
    sample_explain = {
        "query_block": {
            "select_id": 1,
            "ordering_operation": {
                "using_filesort": True,
                "using_temporary_table": True,
                "table": {
                    "table_name": "orders",
                    "access_type": "ALL",
                    "possible_keys": ["idx_orders_status"],
                    "key": None,
                    "rows_examined_per_scan": 2500,
                    "filtered": "10.00",
                    "attached_condition": "(`app`.`orders`.`customer_id` = 42)",
                },
            },
        }
    }
    tables = []
    QueryOptimizerService._extract_tables_from_explain(sample_explain, tables, False, False)

    assert len(tables) == 1
    assert tables[0]["table_name"] == "orders"
    assert tables[0]["access_type"] == "ALL"
    assert tables[0]["using_filesort"] is True
    assert tables[0]["using_temporary"] is True
    assert tables[0]["rows_examined"] == 2500
    assert tables[0]["filtered"] == 10.0
    assert tables[0]["possible_keys"] == ["idx_orders_status"]


def test_optimize_post_endpoint():
    res = client.post(
        "/api/v1/queries/optimize",
        json={
            "sql_query": "SELECT * FROM QueryRuns WHERE YEAR(timestamp) = 2026;",
            "schema_name": "queryshark_db",
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["explain_available"] is True
    assert len(data["suggestions"]) >= 2


def test_optimize_logged_query_endpoint_and_404():
    exec_res = client.post(
        "/api/v1/queries/execute",
        json={
            "sql_query": "SELECT * FROM QueryRuns WHERE sql_text LIKE '%test%';",
            "schema_name": "default",
        },
    )
    assert exec_res.status_code == 200
    query_id = exec_res.json()["query_record"]["queryID"]

    opt_res = client.get(f"/api/v1/queries/{query_id}/optimize")
    assert opt_res.status_code == 200
    opt_data = opt_res.json()
    assert opt_data["query_id"] == query_id
    assert any("Leading wildcard" in s["title"] for s in opt_data["suggestions"])

    not_found = client.get("/api/v1/queries/99999999/optimize")
    assert not_found.status_code == 404
