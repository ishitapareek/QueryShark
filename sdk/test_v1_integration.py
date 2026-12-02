
import mysql.connector
from queryshark import QueryShark

DB_CONFIG = {
    "host": "localhost",
    "user": "root",
    "password": "YOUR_PASSWORD",
    "database": "YOUR_DATABASE",
}

app = mysql.connector.connect(**DB_CONFIG)
monitor = mysql.connector.connect(**DB_CONFIG)

try:
    with QueryShark(
        agent_url="http://127.0.0.1:8000",
        slow_threshold_ms=100,
    ) as shark:

        conn = shark.instrument(
            connection=app,
            monitoring_connection=monitor,
        )

        cursor = conn.cursor()

        # Normal query
        cursor.execute("SELECT 1")
        print("Normal:", cursor.fetchone())

        # Parameterized query
        cursor.execute("SELECT %s", (42,))
        print("Parameterized:", cursor.fetchone())

        # Repeated identical queries
        for _ in range(5):
            cursor.execute("SELECT 2")
            cursor.fetchone()

        # Slow query
        cursor.execute("SELECT SLEEP(0.15)")
        print("Slow:", cursor.fetchone())

        # Error query
        try:
            cursor.execute("SELECT * FROM nonexistent_table")
        except mysql.connector.Error as exc:
            print("Expected SQL error:", exc)

        cursor.close()

finally:
    app.close()
    monitor.close()

print("Integration test finished.")
