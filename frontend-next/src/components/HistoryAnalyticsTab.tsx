"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  CartesianGrid,
  ReferenceLine,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from "recharts";
import { Download, Filter } from "lucide-react";
import { fetchQueryHistory, getBackendExportCsvUrl } from "@/lib/api";
import {
  exportHistoryToCsv,
  formatMs,
  formatTimestampIST,
  getStatusBadgeClasses,
} from "@/lib/formatters";
import {
  QueryHistoryFilters,
  QueryRankingOption,
  QueryRunRecord,
  QueryStatus,
  QueryTypeFilter,
} from "@/types/query";

const DEFAULT_FILTERS: QueryHistoryFilters = {
  status: "ALL",
  query_type: "ALL",
  schema_name: "",
  min_duration_ms: "",
  max_duration_ms: "",
  rank_by: "timestamp_desc",
  start_date: "",
  end_date: "",
  limit: 100,
};

export function HistoryAnalyticsTab() {
  const [filters, setFilters] = useState<QueryHistoryFilters>(DEFAULT_FILTERS);
  const [records, setRecords] = useState<QueryRunRecord[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [appliedRank, setAppliedRank] = useState<QueryRankingOption>("timestamp_desc");

  const runSearch = useCallback(async (activeFilters: QueryHistoryFilters) => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchQueryHistory(activeFilters);
      setRecords(data);
      setAppliedRank(activeFilters.rank_by);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error fetching query history.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    fetchQueryHistory(DEFAULT_FILTERS)
      .then((data) => {
        if (cancelled) return;
        setRecords(data);
        setAppliedRank(DEFAULT_FILTERS.rank_by);
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Error fetching query history.");
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    runSearch(filters);
  }

  const scatterSeries = useMemo(() => {
    if (!records) return { fast: [], slow: [], error: [] };

    const toPoint = (rec: QueryRunRecord) => ({
      timeMs: new Date(rec.timestamp).getTime(),
      timeLabel: formatTimestampIST(rec.timestamp),
      duration_ms: rec.duration_ms ?? 0,
      total_elapsed_ms: rec.total_elapsed_ms,
      queryID: rec.queryID,
      sql_text: rec.sql_text,
      current_schema: rec.current_schema,
      status: rec.status,
    });

    const valid = records.filter((r) => r.duration_ms !== null);
    return {
      fast: valid.filter((r) => r.status === "FAST").map(toPoint),
      slow: valid.filter((r) => r.status === "SLOW").map(toPoint),
      error: valid.filter((r) => r.status === "ERROR").map(toPoint),
    };
  }, [records]);

  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-800 dark:bg-slate-900">
        <div className="flex items-center justify-between">
          <div>
            <h3 className="text-lg font-semibold text-slate-900 dark:text-slate-50">
              Query Telemetry History
            </h3>
            <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
              Browse historically captured queries with custom ranking and multi-dimensional filtering.
            </p>
          </div>
        </div>

        {/* Form prevents repeated API calls until Apply Filters is submitted */}
        <form onSubmit={handleSubmit} className="mt-5 space-y-4 rounded-xl border border-slate-200 bg-slate-50/70 p-4 dark:border-slate-800 dark:bg-slate-950/40">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <div>
              <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400">
                Status
              </label>
              <select
                value={filters.status}
                onChange={(e) =>
                  setFilters((prev) => ({ ...prev, status: e.target.value as "ALL" | QueryStatus }))
                }
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-900"
              >
                {["ALL", "SLOW", "FAST", "ERROR", "UNAVAILABLE"].map((st) => (
                  <option key={st} value={st}>
                    {st}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400">
                Query Type
              </label>
              <select
                value={filters.query_type}
                onChange={(e) =>
                  setFilters((prev) => ({ ...prev, query_type: e.target.value as QueryTypeFilter }))
                }
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-900"
              >
                {["ALL", "SELECT", "INSERT", "UPDATE", "DELETE", "DDL", "OTHER"].map((qt) => (
                  <option key={qt} value={qt}>
                    {qt}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400">
                Database Schema
              </label>
              <input
                type="text"
                placeholder="e.g. queryshark_db"
                value={filters.schema_name}
                onChange={(e) => setFilters((prev) => ({ ...prev, schema_name: e.target.value }))}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-900"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400">
                Minimum DB Duration (ms)
              </label>
              <input
                type="number"
                min={0}
                step="0.5"
                placeholder="0"
                value={filters.min_duration_ms}
                onChange={(e) => setFilters((prev) => ({ ...prev, min_duration_ms: e.target.value }))}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-900"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400">
                Maximum DB Duration (ms)
              </label>
              <input
                type="number"
                min={0}
                step="10"
                placeholder="0"
                value={filters.max_duration_ms}
                onChange={(e) => setFilters((prev) => ({ ...prev, max_duration_ms: e.target.value }))}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-900"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400">
                Sort By
              </label>
              <select
                value={filters.rank_by}
                onChange={(e) =>
                  setFilters((prev) => ({ ...prev, rank_by: e.target.value as QueryRankingOption }))
                }
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-900"
              >
                <option value="timestamp_desc">Newest First</option>
                <option value="timestamp_asc">Oldest First</option>
                <option value="duration_desc">Slowest First</option>
                <option value="duration_asc">Fastest First</option>
              </select>
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400">
                Start Date
              </label>
              <input
                type="date"
                value={filters.start_date}
                onChange={(e) => setFilters((prev) => ({ ...prev, start_date: e.target.value }))}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-900"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400">
                End Date
              </label>
              <input
                type="date"
                value={filters.end_date}
                onChange={(e) => setFilters((prev) => ({ ...prev, end_date: e.target.value }))}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-900"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400">
                Maximum Records to Display ({filters.limit})
              </label>
              <input
                type="range"
                min={10}
                max={500}
                step={10}
                value={filters.limit}
                onChange={(e) => setFilters((prev) => ({ ...prev, limit: Number(e.target.value) }))}
                className="mt-3 w-full accent-blue-600"
              />
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 pt-2">
            <button
              type="submit"
              disabled={loading}
              className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-blue-700 disabled:opacity-50"
            >
              <Filter className="h-4 w-4" />
              {loading ? "Loading..." : "Apply Filters"}
            </button>

            <div className="flex flex-wrap gap-2">
              {records && records.length > 0 && (
                <button
                  type="button"
                  onClick={() => exportHistoryToCsv(records)}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
                >
                  <Download className="h-3.5 w-3.5" />
                  Download Filtered Report (CSV)
                </button>
              )}

              <a
                href={getBackendExportCsvUrl()}
                download="queryshark_report.csv"
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
              >
                <Download className="h-3.5 w-3.5" />
                Export All History (Server Stream)
              </a>
            </div>
          </div>
        </form>

        {error && (
          <div className="mt-4 rounded-lg border border-rose-300 bg-rose-50 px-4 py-3 text-sm text-rose-800 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-200">
            {error}
          </div>
        )}
      </div>

      {records && records.length > 0 ? (
        <div className="space-y-6">
          <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <h4 className="text-base font-semibold text-slate-900 dark:text-slate-50">
              Query Execution Timeline (Ranked by {appliedRank})
            </h4>
            <div className="mt-4 h-72 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <ScatterChart margin={{ top: 12, right: 20, left: 4, bottom: 8 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <XAxis
                    type="number"
                    dataKey="timeMs"
                    domain={["auto", "auto"]}
                    name="Timestamp"
                    tickFormatter={(val) =>
                      new Date(val).toLocaleTimeString("en-IN", {
                        timeZone: "Asia/Kolkata",
                        hour: "2-digit",
                        minute: "2-digit",
                      })
                    }
                    tick={{ fontSize: 11 }}
                  />
                  <YAxis type="number" dataKey="duration_ms" name="DB Latency" unit=" ms" tick={{ fontSize: 11 }} />
                  <ZAxis range={[60, 60]} />
                  <Tooltip
                    content={({ active, payload }) => {
                      if (!active || !payload?.length) return null;
                      const pt = payload[0].payload;
                      return (
                        <div className="max-w-xs rounded-lg border border-slate-200 bg-white p-3 text-xs shadow-lg dark:border-slate-700 dark:bg-slate-900">
                          <p className="font-semibold">
                            Query #{pt.queryID} — {pt.status}
                          </p>
                          <p className="mt-1">DB Execution: {formatMs(pt.duration_ms)}</p>
                          <p>Total Elapsed: {formatMs(pt.total_elapsed_ms)}</p>
                          <p>Schema: {pt.current_schema}</p>
                          <p>Time: {pt.timeLabel}</p>
                          <p className="mt-1 truncate font-mono text-slate-500">{pt.sql_text}</p>
                        </div>
                      );
                    }}
                  />
                  <ReferenceLine
                    y={100}
                    stroke="#dc2626"
                    strokeDasharray="5 5"
                    label={{ value: "100ms Threshold", position: "insideTopRight", fill: "#dc2626", fontSize: 11 }}
                  />
                  <Scatter name="FAST" data={scatterSeries.fast} fill="#10b981" />
                  <Scatter name="SLOW" data={scatterSeries.slow} fill="#e11d48" />
                  <Scatter name="ERROR" data={scatterSeries.error} fill="#f59e0b" />
                </ScatterChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <table className="min-w-full divide-y divide-slate-200 text-sm dark:divide-slate-800">
              <thead className="bg-slate-50 dark:bg-slate-950">
                <tr>
                  <th className="px-3 py-2.5 text-left text-xs font-semibold uppercase text-slate-500">ID</th>
                  <th className="px-3 py-2.5 text-left text-xs font-semibold uppercase text-slate-500">SQL Query</th>
                  <th className="px-3 py-2.5 text-left text-xs font-semibold uppercase text-slate-500">Schema</th>
                  <th className="px-3 py-2.5 text-left text-xs font-semibold uppercase text-slate-500">DB Duration</th>
                  <th className="px-3 py-2.5 text-left text-xs font-semibold uppercase text-slate-500">Total Elapsed</th>
                  <th className="px-3 py-2.5 text-left text-xs font-semibold uppercase text-slate-500">Status</th>
                  <th className="px-3 py-2.5 text-left text-xs font-semibold uppercase text-slate-500">Timestamp</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                {records.map((rec) => (
                  <tr key={rec.queryID} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                    <td className="px-3 py-2.5 font-semibold">{rec.queryID}</td>
                    <td className="max-w-md truncate px-3 py-2.5 font-mono text-xs" title={rec.sql_text}>
                      {rec.sql_text}
                    </td>
                    <td className="px-3 py-2.5 text-slate-600 dark:text-slate-300">{rec.current_schema}</td>
                    <td className="px-3 py-2.5 font-mono">{formatMs(rec.duration_ms)}</td>
                    <td className="px-3 py-2.5 font-mono text-slate-500">{formatMs(rec.total_elapsed_ms)}</td>
                    <td className="px-3 py-2.5">
                      <span className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-semibold ${getStatusBadgeClasses(rec.status)}`}>
                        {rec.status}
                      </span>
                    </td>
                    <td className="whitespace-nowrap px-3 py-2.5 text-xs text-slate-500">
                      {formatTimestampIST(rec.timestamp)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : (
        !loading &&
        records !== null && (
          <div className="rounded-xl border border-slate-200 bg-white p-6 text-sm text-slate-500 dark:border-slate-800 dark:bg-slate-900">
            No query logs matching the applied filters.
          </div>
        )
      )}
    </div>
  );
}
