import time
from unittest.mock import MagicMock

import requests

from queryshark.client import QuerySharkClient
from queryshark.storage import SQLiteTelemetryQueue


def _sample_record(sql="SELECT 1"):
    return {
        "sql_text": sql,
        "current_schema": "test_db",
        "duration_ms": 5.0,
        "total_elapsed_ms": 6.0,
        "status": "FAST",
        "timestamp": "2026-11-28T10:00:00+00:00",
    }


def _wait_until(predicate, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


def test_sqlite_queue_lifecycle(tmp_path):
    db_file = tmp_path / "queue.db"
    q = SQLiteTelemetryQueue(db_path=db_file, max_records=3)

    assert q.enqueue(_sample_record("SELECT 1")) is True
    assert q.enqueue_many([_sample_record("SELECT 2"), _sample_record("SELECT 3"), _sample_record("SELECT 4")]) == 2
    assert q.pending_count() == 3
    assert q.enqueue(_sample_record("SELECT 5")) is False

    batch = q.get_batch(batch_size=2)
    assert len(batch) == 2

    ids = [b["id"] for b in batch]
    q.mark_failed(ids, "Backend down")
    assert q.pending_count() == 3

    q.acknowledge(ids)
    assert q.pending_count() == 1


def test_client_delivery_and_event_id_acknowledgement(tmp_path):
    client = QuerySharkClient(
        agent_url="http://localhost:9999",
        db_path=tmp_path / "client.db",
        batch_size=10,
        flush_interval=0.01,
        retry_backoff=0.01,
    )

    delivered_payloads = []

    def fake_post(url, json, timeout):
        delivered_payloads.append(json)
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        resp.json.return_value = {
            "event_ids": [r["event_id"] for r in json["records"]]
        }
        return resp

    client._session.post = fake_post

    try:
        assert client.send_telemetry(_sample_record("SELECT 1")) is True
        assert client.send_telemetry_batch([_sample_record("SELECT 2"), _sample_record("SELECT 3")]) == 2

        assert _wait_until(lambda: client.pending_count() == 0 and client.buffered_count() == 0 and len(delivered_payloads) >= 1)
    finally:
        client.close(timeout=2)

    total_sent = sum(len(p["records"]) for p in delivered_payloads)
    assert total_sent == 3
    assert client.pending_count() == 0


def test_client_retries_and_recovers_after_backend_outage(tmp_path):
    db_path = tmp_path / "recovery.db"

    # Phase 1: Backend is offline
    client1 = QuerySharkClient(
        agent_url="http://localhost:9999",
        db_path=db_path,
        batch_size=10,
        max_retries=1,
        retry_backoff=0.01,
        flush_interval=0.01,
    )
    client1._session.post = MagicMock(
        side_effect=requests.ConnectionError("Connection refused")
    )

    client1.send_telemetry(_sample_record("SELECT 1"))
    client1.send_telemetry(_sample_record("SELECT 2"))

    # Wait until records are persisted to SQLite
    assert _wait_until(lambda: client1.pending_count() == 2)
    client1.close(timeout=0.3)

    # Records remain safely stored in SQLite
    assert client1.pending_count() == 2

    # Phase 2: New client starts up with backend online
    client2 = QuerySharkClient(
        agent_url="http://localhost:9999",
        db_path=db_path,
        batch_size=10,
        retry_backoff=0.01,
        flush_interval=0.01,
    )

    def healthy_post(url, json, timeout):
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        resp.json.return_value = {
            "event_ids": [r["event_id"] for r in json["records"]]
        }
        return resp

    client2._session.post = healthy_post

    try:
        assert _wait_until(lambda: client2.pending_count() == 0)
    finally:
        client2.close(timeout=2)

    assert client2.pending_count() == 0
