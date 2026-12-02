"use client";

import { useState } from "react";
import { Play } from "lucide-react";
import { executeSingleQuery } from "@/lib/api";
import { formatMs } from "@/lib/formatters";
import { QueryExecuteResponse } from "@/types/query";

interface SingleQueryTabProps {
  onExecutionComplete: () => void;
}

export function SingleQueryTab({ onExecutionComplete }: SingleQueryTabProps) {
  const [sqlQuery, setSqlQuery] = useState("SELECT SLEEP(0.15) as simulated_slow_query;");
  const [schemaName, setSchemaName] = useState("default");
  const [loading, setLoading] = useState(false);
  const [requestError, setRequestError] = useState<string | null>(null);
  const [result, setResult] = useState<QueryExecuteResponse | null>(null);

  async function handleRun() {
    setRequestError(null);
    if (!sqlQuery.trim()) {
      setRequestError("Please provide a SQL query to execute.");
      return;
    }

    setLoading(true);
    try {
      const data = await executeSingleQuery({
        sql_query: sqlQuery,
        schema_name: schemaName || "default",
      });
      setResult(data);
      onExecutionComplete();
    } catch (err) {
      setRequestError(err instanceof Error ? err.message : "Failed to execute query.");
    } finally {
      setLoading(false);
    }
  }

  const record = result?.query_record;
  const rows = result?.results ?? [];
  const columns = rows.length > 0 ? Object.keys(rows[0]) : [];

  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-800 dark:bg-slate-900">
        <h3 className="text-lg font-semibold text-slate-900 dark:text-slate-50">
          Query Runner
        </h3>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
          Execute an individual SQL command to test immediate database execution latency, overhead, status, and output.
        </p>

        <div className="mt-5 grid grid-cols-1 gap-4 lg:grid-cols-4">
          <div className="lg:col-span-3">
            <label className="block text-xs font-semibold uppercase tracking-wide text-slate-600 dark:text-slate-400">
              Enter SQL Command
            </label>
            <textarea
              rows={5}
              value={sqlQuery}
              onChange={(e) => setSqlQuery(e.target.value)}
              className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white p-3 font-mono text-sm text-slate-900 focus:border-blue-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
              placeholder="SELECT * FROM QueryRuns LIMIT 5;"
            />
          </div>

          <div className="flex flex-col justify-between gap-4 rounded-xl border border-slate-200 bg-slate-50/70 p-4 dark:border-slate-800 dark:bg-slate-950/40">
            <div>
              <label className="block text-xs font-semibold uppercase tracking-wide text-slate-600 dark:text-slate-400">
                Target Schema
              </label>
              <input
                type="text"
                value={schemaName}
                onChange={(e) => setSchemaName(e.target.value)}
                className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-blue-500 focus:outline-none dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
              />
            </div>

            <button
              type="button"
              onClick={handleRun}
              disabled={loading}
              className="inline-flex w-full items-center justify-center gap-2 rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Play className="h-4 w-4" />
              {loading ? "Executing..." : "Execute Command"}
            </button>
          </div>
        </div>

        {requestError && (
          <div className="mt-4 rounded-lg border border-rose-300 bg-rose-50 px-4 py-3 text-sm text-rose-800 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-200">
            {requestError}
          </div>
        )}
      </div>

      {result && record && (
        <div className="space-y-4 rounded-xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-800 dark:bg-slate-900">
          {result.error ? (
            <div className="rounded-lg border border-rose-300 bg-rose-50 px-4 py-3 text-sm font-medium text-rose-800 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-200">
              Execution Error: {result.error}
            </div>
          ) : record.status === "SLOW" ? (
            <div className="rounded-lg border border-rose-300 bg-rose-50 px-4 py-3 text-sm font-medium text-rose-800 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-200">
              Query Executed in <strong>{formatMs(record.duration_ms)}</strong> — Marked as <strong>SLOW</strong> (&gt; 100ms threshold breach)
            </div>
          ) : record.status === "UNAVAILABLE" ? (
            <div className="rounded-lg border border-slate-300 bg-slate-100 px-4 py-3 text-sm font-medium text-slate-800 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200">
              Query Executed — DB timing unavailable (Total Elapsed: {formatMs(record.total_elapsed_ms)})
            </div>
          ) : (
            <div className="rounded-lg border border-emerald-300 bg-emerald-50 px-4 py-3 text-sm font-medium text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-200">
              Query Executed in <strong>{formatMs(record.duration_ms)}</strong> — Marked as <strong>FAST</strong>
            </div>
          )}

          <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
            <div className="rounded-lg bg-slate-50 p-3 dark:bg-slate-950">
              <p className="text-xs text-slate-500">Query ID</p>
              <p className="mt-1 text-xl font-bold">{record.queryID}</p>
            </div>
            <div className="rounded-lg bg-slate-50 p-3 dark:bg-slate-950">
              <p className="text-xs text-slate-500">DB Execution Time</p>
              <p className="mt-1 text-xl font-bold">{formatMs(record.duration_ms)}</p>
            </div>
            <div className="rounded-lg bg-slate-50 p-3 dark:bg-slate-950">
              <p className="text-xs text-slate-500">Total Elapsed Time</p>
              <p className="mt-1 text-xl font-bold">{formatMs(record.total_elapsed_ms)}</p>
            </div>
            <div className="rounded-lg bg-slate-50 p-3 dark:bg-slate-950">
              <p className="text-xs text-slate-500">Rows Affected</p>
              <p className="mt-1 text-xl font-bold">{result.rows_affected}</p>
            </div>
          </div>

          {rows.length > 0 ? (
            <div>
              <h4 className="mb-2 text-sm font-semibold text-slate-800 dark:text-slate-200">
                Query Output Result Set
              </h4>
              <div className="overflow-x-auto rounded-lg border border-slate-200 dark:border-slate-800">
                <table className="min-w-full divide-y divide-slate-200 text-xs dark:divide-slate-800">
                  <thead className="bg-slate-50 dark:bg-slate-950">
                    <tr>
                      {columns.map((col) => (
                        <th key={col} className="px-3 py-2 text-left font-semibold text-slate-600 dark:text-slate-300">
                          {col}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                    {rows.map((row, idx) => (
                      <tr key={idx} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                        {columns.map((col) => (
                          <td key={col} className="px-3 py-2 font-mono text-slate-700 dark:text-slate-300">
                            {row[col] === null || row[col] === undefined ? "NULL" : String(row[col])}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ) : (
            <p className="text-sm text-slate-500 dark:text-slate-400">
              Query completed with no tabular result set.
            </p>
          )}
        </div>
      )}
    </div>
  );
}
