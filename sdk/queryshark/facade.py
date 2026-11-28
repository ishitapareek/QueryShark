
import logging

from .client import QuerySharkClient
from .interceptor import instrument_connection
from .performance import PerformanceSchemaMonitor

logger = logging.getLogger(__name__)


class QueryShark:
    """
    Main public interface for QueryShark.

    One QueryShark instance can instrument multiple MySQL connections.
    Each application connection should have its own monitoring connection.
    """

    def __init__(
        self,
        agent_url="http://127.0.0.1:8000",
        slow_threshold_ms=100.0,
        **client_options
    ):
        if slow_threshold_ms < 0:
            raise ValueError("slow_threshold_ms cannot be negative.")

        self.slow_threshold_ms = slow_threshold_ms

        self.client = QuerySharkClient(
            agent_url=agent_url,
            **client_options
        )

        self._monitors = []
        self._closed = False

    def instrument(
        self,
        connection,
        monitoring_connection=None,
        application_connection_id=None
    ):
        """
        Instrument an existing MySQL connection.

        monitoring_connection:
            A separate MySQL connection with permission to read
            the relevant Performance Schema tables.

        application_connection_id:
            Optional MySQL connection ID. Automatically detected
            for mysql.connector connections.
        """

        if self._closed:
            raise RuntimeError("QueryShark has already been closed.")

        monitor = None

        if monitoring_connection is not None:
            raw_connection = getattr(connection, "_connection", connection)
            if (
                monitoring_connection is connection
                or monitoring_connection is raw_connection
            ):
                raise ValueError(
                    "monitoring_connection must be a separate MySQL "
                    "connection from the application connection."
                )

            if application_connection_id is None:
                application_connection_id = getattr(
                    connection,
                    "connection_id",
                    None
                )

            if application_connection_id is None:
                raise ValueError(
                    "Could not determine the application MySQL "
                    "connection ID. Pass application_connection_id "
                    "explicitly."
                )

            monitor_conn_id = getattr(
                monitoring_connection,
                "connection_id",
                None
            )
            if (
                monitor_conn_id is not None
                and monitor_conn_id == application_connection_id
            ):
                raise ValueError(
                    "monitoring_connection must have a different MySQL "
                    "connection ID than the application connection."
                )

            monitor = PerformanceSchemaMonitor(
                monitoring_connection=monitoring_connection,
                application_connection_id=application_connection_id,
                slow_threshold_ms=self.slow_threshold_ms,
            )

            self._monitors.append(monitor)

        elif application_connection_id is not None:
            raise ValueError(
                "A monitoring_connection is required when "
                "application_connection_id is provided."
            )

        return instrument_connection(
            connection=connection,
            on_query=self.client.send_telemetry,
            performance_monitor=monitor,
            slow_threshold_ms=self.slow_threshold_ms
        )

    def pending_count(self):
        return self.client.pending_count()

    def buffered_count(self):
        return self.client.buffered_count()

    def close(self, timeout=30):
        """Close monitoring resources and flush telemetry."""

        if self._closed:
            return

        self._closed = True

        for monitor in self._monitors:
            try:
                monitor.close()
            except Exception:
                logger.exception(
                    "Could not close a Performance Schema monitor."
                )

        self._monitors.clear()

        self.client.close(timeout=timeout)

    def __enter__(self):
        if self._closed:
            raise RuntimeError("QueryShark has already been closed.")
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()
