"use client";

import { useCallback, useEffect, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Check, Copy, Database, RefreshCw, Sparkles, X } from "lucide-react";
import { fetchSlowQueries, optimizeLoggedQuery } from "@/lib/api";
import { formatMs, formatTimestampIST, getStatusBadgeClasses } from "@/lib/formatters";
import {
  OptimizationSeverity,
  QueryOptimizeResponse,
  QueryRunRecord,
} from "@/types/query";

const LIMIT_OPTIONS = [10, 25, 50, 100, 200];

function getSeverityBadge(severity: OptimizationSeverity): string {
  switch (severity) {
    case "HIGH":
      return "bg-rose-100 text-rose-800 border border-rose-200 dark:bg-rose-950/60 dark:text-rose-300 dark:border-rose-800";
    case "MEDIUM":
      return "bg-amber-100 text-amber-800 border border-amber-200 dark:bg-amber-950/60 dark:text-amber-300 dark:border-amber-800";
    case "LOW":
      return "bg-blue-100 text-blue-800 border border-blue-200 dark:bg-blue-950/60 dark:text-blue-300 dark:border-blue-800";
    default:
      return "bg-emerald-100 text-emerald-800 border border-emerald-200 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-800";
  }
}

export function SlowMonitorTab() {
  const [limit, setLimit] = useState(10);
  const [records, setRecords] = useState<QueryRunRecord[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [selectedQueryId, setSelectedQueryId] = useState<number | null>(null);
  const [optimizing, setOptimizing] = useState(false);
  const [optimizeError, setOptimizeError] = useState<string | null>(null);
  const [optimizeReport, setOptimizeReport] = useState<QueryOptimizeResponse | null>(null);
  const [copiedText, setCopiedText] = useState<string | null>(null);

  const loadSlowQueries = useCallback(async (selectedLimit: number) => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchSlowQueries(selectedLimit);
      setRecords(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error loading slow queries.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    fetchSlowQueries(limit)
      .then((data) => {
        if (!cancelled) {
          setRecords(data);
          setError(null);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Error loading slow queries.");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [limit]);

  async function handleOptimize(queryId: number) {
    setSelectedQueryId(queryId);
    setOptimizing(true);
    setOptimizeError(null);
    setOptimizeReport(null);
    try {
      const report = await optimizeLoggedQuery(queryId);
      setOptimizeReport(report);
    } catch (err) {
      setOptimizeError(err instanceof Error ? err.message : "Failed to analyze query.");
    } finally {
      setOptimizing(false);
    }
  }

  async function handleCopy(text: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedText(text);
      setTimeout(() => setCopiedText((curr) => (curr === text ? null : curr)), 1800);
    } catch {
      // Clipboard unavailable in insecure contexts
    }
  }

  const chartData = records.map((rec) => ({
    queryID: `#${rec.queryID}`,
    duration_ms: rec.duration_ms ?? 0,
    total_elapsed_ms: rec.total_elapsed_ms,
    sql_text: rec.sql_text,
    timestamp: formatTimestampIST(rec.timestamp),
  }));

  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-800 dark:bg-slate-900">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h3 className="text-lg font-semibold text-slate-900 dark:text-slate-50">
              Slow Query Bottlenecks (Latency Outliers)
            </h3>
            <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
              Identifies top queries violating the 100ms SLA threshold. Click{" "}
              <span className="font-semibold text-blue-600 dark:text-blue-400">Optimize</span> on any row to run MySQL EXPLAIN + rewrite analysis.
            </p>
          </div>

          <div className="flex items-center gap-2">
            <label htmlFor="slow-limit" className="text-xs font-medium text-slate-600 dark:text-slate-400">
              Show Top:
            </label>
            <select
              id="slow-limit"
              value={limit}
              onChange={(e) => setLimit(Number(e.target.value))}
              className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-950"
            >
              {LIMIT_OPTIONS.map((opt) => (
                <option key={opt} value={opt}>
                  {opt}
                </option>
              ))}
            </select>
            <button
              type="button"
              onClick={() => loadSlowQueries(limit)}
              disabled={loading}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-950"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              Refresh
            </button>
          </div>
        </div>

        {error && (
          <div className="mt-4 rounded-lg border border-rose-300 bg-rose-50 px-4 py-3 text-sm text-rose-800 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-200">
            {error}
          </div>
        )}
      </div>

      {/* Optimization Advisor Panel */}
      {selectedQueryId !== null && (
        <section
          aria-label="Query Optimization Advisor"
          className="rounded-xl border-2 border-blue-200 bg-white p-6 shadow-md dark:border-blue-900/70 dark:bg-slate-900"
        >
          <div className="flex items-start justify-between gap-4">
            <div className="flex items-center gap-2.5">
              <span className="inline-flex h-8 w-8 items-center justify-center rounded-lg bg-blue-100 text-blue-700 dark:bg-blue-950 dark:text-blue-300">
                <Sparkles className="h-4 w-4" />
              </span>
              <div>
                <h4 className="text-base font-semibold text-slate-900 dark:text-slate-50">
                  Query Optimization Advisor — Query #{selectedQueryId}
                </h4>
                {optimizeReport && (
                  <p className="text-xs text-slate-600 dark:text-slate-400">
                    {optimizeReport.summary}
                    {optimizeReport.query_cost !== null && optimizeReport.query_cost !== undefined
                      ? ` | Estimated Cost: ${optimizeReport.query_cost}`
                      : ""}
                  </p>
                )}
              </div>
            </div>

            <button
              type="button"
              onClick={() => {
                setSelectedQueryId(null);
                setOptimizeReport(null);
                setOptimizeError(null);
              }}
              className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-800 dark:hover:text-slate-200"
              aria-label="Close optimization panel"
            >
              <X className="h-4 w-4" />
            </button>
          </div>

          {optimizing && (
            <div className="mt-4 rounded-lg bg-slate-50 p-4 text-sm text-slate-600 dark:bg-slate-950 dark:text-slate-300">
              Running MySQL <code className="font-mono">EXPLAIN FORMAT=JSON</code> and anti-pattern analyzer...
            </div>
          )}

          {optimizeError && (
            <div className="mt-4 rounded-lg border border-rose-300 bg-rose-50 px-4 py-3 text-sm text-rose-800 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-200">
              {optimizeError}
            </div>
          )}

          {optimizeReport && (
            <div className="mt-5 space-y-5">
              {/* Target SQL */}
              <div>
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  Analyzed SQL ({optimizeReport.schema_name})
                </p>
                <pre className="mt-1.5 overflow-x-auto rounded-lg bg-slate-950 p-3 font-mono text-xs text-slate-100">
                  {optimizeReport.sql_query}
                </pre>
              </div>

              {/* Recommended CREATE INDEX Statements */}
              {optimizeReport.recommended_indexes.length > 0 && (
                <div className="rounded-lg border border-emerald-200 bg-emerald-50/70 p-4 dark:border-emerald-900 dark:bg-emerald-950/30">
                  <div className="flex items-center gap-2 text-sm font-semibold text-emerald-900 dark:text-emerald-200">
                    <Database className="h-4 w-4" />
                    Recommended Indexes
                  </div>
                  <div className="mt-2 space-y-2">
                    {optimizeReport.recommended_indexes.map((ddl) => (
                      <div
                        key={ddl}
                        className="flex items-center justify-between gap-2 rounded-md bg-slate-950 px-3 py-2 font-mono text-xs text-emerald-300"
                      >
                        <span className="overflow-x-auto">{ddl}</span>
                        <button
                          type="button"
                          onClick={() => handleCopy(ddl)}
                          className="inline-flex shrink-0 items-center gap-1 rounded bg-slate-800 px-2 py-1 text-[11px] font-medium text-slate-200 hover:bg-slate-700"
                        >
                          {copiedText === ddl ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
                          {copiedText === ddl ? "Copied" : "Copy"}
                        </button>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* MySQL EXPLAIN Execution Plan */}
              <div>
                <h5 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  MySQL Execution Plan (EXPLAIN FORMAT=JSON)
                </h5>
                {optimizeReport.explain_available && optimizeReport.explain_tables.length > 0 ? (
                  <div className="mt-2 overflow-x-auto rounded-lg border border-slate-200 dark:border-slate-800">
                    <table className="min-w-full divide-y divide-slate-200 text-xs dark:divide-slate-800">
                      <thead className="bg-slate-50 dark:bg-slate-950">
                        <tr>
                          <th className="px-3 py-2 text-left font-semibold text-slate-500">Table</th>
                          <th className="px-3 py-2 text-left font-semibold text-slate-500">Access Type</th>
                          <th className="px-3 py-2 text-left font-semibold text-slate-500">Index Used</th>
                          <th className="px-3 py-2 text-left font-semibold text-slate-500">Possible Keys</th>
                          <th className="px-3 py-2 text-left font-semibold text-slate-500">Rows Examined</th>
                          <th className="px-3 py-2 text-left font-semibold text-slate-500">Filtered</th>
                          <th className="px-3 py-2 text-left font-semibold text-slate-500">Flags</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                        {optimizeReport.explain_tables.map((tbl, i) => (
                          <tr key={`${tbl.table_name}-${i}`}>
                            <td className="px-3 py-2 font-mono font-semibold">{tbl.table_name}</td>
                            <td className="px-3 py-2">
                              <span
                                className={`rounded px-2 py-0.5 font-mono font-semibold ${
                                  tbl.access_type === "ALL"
                                    ? "bg-rose-100 text-rose-800 dark:bg-rose-950/60 dark:text-rose-300"
                                    : "bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300"
                                }`}
                              >
                                {tbl.access_type}
                              </span>
                            </td>
                            <td className="px-3 py-2 font-mono">{tbl.key || "NONE"}</td>
                            <td className="px-3 py-2 font-mono text-slate-500">
                              {tbl.possible_keys.length > 0 ? tbl.possible_keys.join(", ") : "-"}
                            </td>
                            <td className="px-3 py-2 font-mono">{tbl.rows_examined.toLocaleString()}</td>
                            <td className="px-3 py-2 font-mono">{tbl.filtered}%</td>
                            <td className="px-3 py-2">
                              <div className="flex flex-wrap gap-1">
                                {tbl.using_filesort && (
                                  <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[11px] font-medium text-amber-800 dark:bg-amber-950/60 dark:text-amber-300">
                                    Filesort
                                  </span>
                                )}
                                {tbl.using_temporary && (
                                  <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[11px] font-medium text-amber-800 dark:bg-amber-950/60 dark:text-amber-300">
                                    Temp Table
                                  </span>
                                )}
                                {!tbl.using_filesort && !tbl.using_temporary && (
                                  <span className="text-slate-400">Clean</span>
                                )}
                              </div>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <p className="mt-1.5 rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-600 dark:bg-slate-950 dark:text-slate-400">
                    {optimizeReport.explain_error || "Live EXPLAIN plan unavailable; showing static SQL analysis."}
                  </p>
                )}
              </div>

              {/* Prioritized Optimization Suggestions */}
              <div className="space-y-3">
                <h5 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  Optimization Suggestions ({optimizeReport.suggestions.length})
                </h5>
                {optimizeReport.suggestions.map((sug, idx) => (
                  <div
                    key={`${sug.title}-${idx}`}
                    className="rounded-lg border border-slate-200 bg-slate-50/70 p-4 dark:border-slate-800 dark:bg-slate-950/50"
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <span className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold ${getSeverityBadge(sug.severity)}`}>
                        {sug.severity}
                      </span>
                      <span className="rounded bg-slate-200 px-2 py-0.5 text-[11px] font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                        {sug.category}
                      </span>
                      <h6 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
                        {sug.title}
                      </h6>
                    </div>

                    <p className="mt-2 text-xs text-slate-600 dark:text-slate-400">
                      <strong className="text-slate-700 dark:text-slate-300">Why it is slow:</strong> {sug.explanation}
                    </p>
                    <p className="mt-1 text-xs text-slate-700 dark:text-slate-300">
                      <strong>How to fix:</strong> {sug.recommendation}
                    </p>

                    {sug.suggested_sql && (
                      <div className="relative mt-2">
                        <pre className="overflow-x-auto rounded-md bg-slate-950 p-3 pr-20 font-mono text-xs text-blue-200">
                          {sug.suggested_sql}
                        </pre>
                        <button
                          type="button"
                          onClick={() => handleCopy(sug.suggested_sql!)}
                          className="absolute right-2 top-2 inline-flex items-center gap-1 rounded bg-slate-800 px-2 py-1 text-[11px] font-medium text-slate-200 hover:bg-slate-700"
                        >
                          {copiedText === sug.suggested_sql ? (
                            <Check className="h-3 w-3 text-emerald-400" />
                          ) : (
                            <Copy className="h-3 w-3" />
                          )}
                          {copiedText === sug.suggested_sql ? "Copied" : "Copy"}
                        </button>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}
        </section>
      )}

      {records.length > 0 ? (
        <div className="space-y-6">
          <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <h4 className="text-base font-semibold text-slate-900 dark:text-slate-50">
              Top Slow Queries by Execution Duration (ms)
            </h4>
            <div className="mt-4 h-72 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={chartData} margin={{ top: 12, right: 20, left: 4, bottom: 8 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <XAxis dataKey="queryID" tick={{ fontSize: 12 }} />
                  <YAxis tick={{ fontSize: 12 }} unit=" ms" />
                  <Tooltip
                    content={({ active, payload }) => {
                      if (!active || !payload?.length) return null;
                      const item = payload[0].payload;
                      return (
                        <div className="max-w-xs rounded-lg border border-slate-200 bg-white p-3 text-xs shadow-lg dark:border-slate-700 dark:bg-slate-900">
                          <p className="font-semibold">Query {item.queryID}</p>
                          <p className="mt-1">DB Duration: {formatMs(item.duration_ms)}</p>
                          <p>Total Elapsed: {formatMs(item.total_elapsed_ms)}</p>
                          <p>Time: {item.timestamp}</p>
                          <p className="mt-1 truncate font-mono text-slate-500">{item.sql_text}</p>
                        </div>
                      );
                    }}
                  />
                  <ReferenceLine y={100} stroke="#dc2626" strokeDasharray="5 5" />
                  <Bar dataKey="duration_ms" radius={[6, 6, 0, 0]}>
                    {chartData.map((_, idx) => (
                      <Cell key={`slow-bar-${idx}`} fill={idx === 0 ? "#be123c" : "#e11d48"} />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <table className="min-w-full divide-y divide-slate-200 text-sm dark:divide-slate-800">
              <thead className="bg-slate-50 dark:bg-slate-950">
                <tr>
                  <th className="px-3 py-2.5 text-left text-xs font-semibold uppercase text-slate-500">Query ID</th>
                  <th className="px-3 py-2.5 text-left text-xs font-semibold uppercase text-slate-500">DB Duration</th>
                  <th className="px-3 py-2.5 text-left text-xs font-semibold uppercase text-slate-500">Total Elapsed</th>
                  <th className="px-3 py-2.5 text-left text-xs font-semibold uppercase text-slate-500">Status</th>
                  <th className="px-3 py-2.5 text-left text-xs font-semibold uppercase text-slate-500">SQL Text</th>
                  <th className="px-3 py-2.5 text-left text-xs font-semibold uppercase text-slate-500">Timestamp</th>
                  <th className="px-3 py-2.5 text-right text-xs font-semibold uppercase text-slate-500">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                {records.map((rec) => {
                  const isSelected = selectedQueryId === rec.queryID;
                  return (
                    <tr
                      key={rec.queryID}
                      className={`hover:bg-slate-50/70 dark:hover:bg-slate-800/40 ${
                        isSelected ? "bg-blue-50/60 dark:bg-blue-950/20" : ""
                      }`}
                    >
                      <td className="px-3 py-2.5 font-semibold">{rec.queryID}</td>
                      <td className="px-3 py-2.5 font-mono text-rose-600 dark:text-rose-400">
                        {formatMs(rec.duration_ms)}
                      </td>
                      <td className="px-3 py-2.5 font-mono text-slate-500">{formatMs(rec.total_elapsed_ms)}</td>
                      <td className="px-3 py-2.5">
                        <span className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-semibold ${getStatusBadgeClasses(rec.status)}`}>
                          {rec.status}
                        </span>
                      </td>
                      <td className="max-w-md truncate px-3 py-2.5 font-mono text-xs" title={rec.sql_text}>
                        {rec.sql_text}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5 text-xs text-slate-500">
                        {formatTimestampIST(rec.timestamp)}
                      </td>
                      <td className="px-3 py-2.5 text-right">
                        <button
                          type="button"
                          onClick={() => handleOptimize(rec.queryID)}
                          disabled={optimizing && isSelected}
                          className="inline-flex items-center gap-1 rounded-md bg-blue-600 px-2.5 py-1 text-xs font-semibold text-white shadow-sm transition hover:bg-blue-700 disabled:opacity-50"
                        >
                          <Sparkles className="h-3 w-3" />
                          {optimizing && isSelected ? "Analyzing..." : "Optimize"}
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      ) : (
        !loading && (
          <div className="rounded-xl border border-slate-200 bg-white p-6 text-sm text-emerald-700 dark:border-slate-800 dark:bg-slate-900 dark:text-emerald-300">
            No slow queries (&gt; 100ms) recorded yet. System running smoothly!
          </div>
        )
      )}
    </div>
  );
}
