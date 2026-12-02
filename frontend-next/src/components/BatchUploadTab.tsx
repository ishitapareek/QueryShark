"use client";

import { useMemo, useState } from "react";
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
import { ChevronDown, ChevronUp, FileCode2, Play, Upload } from "lucide-react";
import { executeSqlScript, uploadSqlFile } from "@/lib/api";
import {
  formatMs,
  getStatusBadgeClasses,
  getStatusChartColor,
  rankStatementsClientSide,
} from "@/lib/formatters";
import { BatchQueryExecuteResponse, QueryRankingOption } from "@/types/query";

interface BatchUploadTabProps {
  onExecutionComplete: () => void;
}

const RANK_OPTIONS: { label: string; value: QueryRankingOption }[] = [
  { label: "Slowest to Fastest (Bottlenecks)", value: "duration_desc" },
  { label: "Fastest to Slowest", value: "duration_asc" },
  { label: "Execution Order (File Sequence)", value: "execution_order" },
  { label: "Status (Slow & Error First)", value: "status" },
  { label: "Rows Affected (Highest First)", value: "rows_affected_desc" },
];

export function BatchUploadTab({ onExecutionComplete }: BatchUploadTabProps) {
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [pastedScript, setPastedScript] = useState("");
  const [showPasteBox, setShowPasteBox] = useState(false);
  const [targetSchema, setTargetSchema] = useState("default");
  const [rankingChoice, setRankingChoice] = useState<QueryRankingOption>("duration_desc");
  const [viewRanking, setViewRanking] = useState<QueryRankingOption>("duration_desc");

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [batchResult, setBatchResult] = useState<BatchQueryExecuteResponse | null>(null);
  const [showInspector, setShowInspector] = useState(false);

  async function handleExecute() {
    setError(null);

    if (!selectedFile && !pastedScript.trim()) {
      setError("Please upload a .sql file or paste a SQL script to execute.");
      return;
    }

    setLoading(true);
    try {
      const response = selectedFile
        ? await uploadSqlFile(selectedFile, targetSchema, rankingChoice)
        : await executeSqlScript({
            sql_script: pastedScript,
            schema_name: targetSchema,
            rank_by: rankingChoice,
          });

      setBatchResult(response);
      setViewRanking(rankingChoice);
      onExecutionComplete();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to execute batch SQL.");
    } finally {
      setLoading(false);
    }
  }

  const rankedStatements = useMemo(() => {
    if (!batchResult) return [];
    return rankStatementsClientSide(batchResult.statements, viewRanking);
  }, [batchResult, viewRanking]);

  const chartData = useMemo(
    () =>
      rankedStatements.map((stmt) => ({
        rankBadge: stmt.rank > 0 ? `#${stmt.rank}` : "N/A",
        duration_ms: stmt.duration_ms ?? 0,
        total_elapsed_ms: stmt.total_elapsed_ms ?? 0,
        status: stmt.status,
        statement_index: stmt.statement_index,
        sql_text: stmt.sql_text,
        rows_affected: stmt.rows_affected,
      })),
    [rankedStatements]
  );

  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-800 dark:bg-slate-900">
        <h3 className="text-lg font-semibold text-slate-900 dark:text-slate-50">
          Upload SQL File — Batch Execution & Bottleneck Ranking
        </h3>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
          Upload a <code className="rounded bg-slate-100 px-1 py-0.5 text-xs dark:bg-slate-800">.sql</code> file containing multiple SQL statements. The engine parses each statement, executes it via the interceptor, measures database latency, evaluates SLA thresholds, and ranks bottlenecks.
        </p>

        <div className="mt-6 grid grid-cols-1 gap-6 lg:grid-cols-3">
          <div className="space-y-4 lg:col-span-2">
            <label className="flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed border-slate-300 bg-slate-50/70 p-6 text-center transition hover:border-blue-400 hover:bg-blue-50/40 dark:border-slate-700 dark:bg-slate-950/50 dark:hover:border-blue-500">
              <Upload className="h-8 w-8 text-blue-500" />
              <span className="mt-2 text-sm font-medium text-slate-700 dark:text-slate-200">
                {selectedFile ? selectedFile.name : "Select .sql or .txt file to upload"}
              </span>
              <span className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                {selectedFile
                  ? `${(selectedFile.size / 1024).toFixed(2)} KB selected`
                  : "Supports standard MySQL scripts with comments and string literals"}
              </span>
              <input
                type="file"
                accept=".sql,.txt"
                className="hidden"
                onChange={(e) => {
                  const file = e.target.files?.[0] || null;
                  setSelectedFile(file);
                }}
              />
            </label>

            {selectedFile && (
              <div className="flex items-center justify-between rounded-lg bg-blue-50 px-3 py-2 text-xs text-blue-800 dark:bg-blue-950/40 dark:text-blue-200">
                <span>Selected file: {selectedFile.name}</span>
                <button
                  type="button"
                  onClick={() => setSelectedFile(null)}
                  className="font-semibold underline hover:no-underline"
                >
                  Clear file
                </button>
              </div>
            )}

            <div className="rounded-lg border border-slate-200 dark:border-slate-800">
              <button
                type="button"
                onClick={() => setShowPasteBox((v) => !v)}
                className="flex w-full items-center justify-between px-4 py-2.5 text-left text-sm font-medium text-slate-700 hover:bg-slate-50 dark:text-slate-200 dark:hover:bg-slate-800/60"
              >
                <span className="inline-flex items-center gap-2">
                  <FileCode2 className="h-4 w-4 text-slate-500" />
                  Or paste multi-statement SQL script manually
                </span>
                {showPasteBox ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
              </button>

              {showPasteBox && (
                <div className="border-t border-slate-200 p-4 dark:border-slate-800">
                  <textarea
                    rows={6}
                    value={pastedScript}
                    onChange={(e) => setPastedScript(e.target.value)}
                    placeholder={"SELECT 1;\nSELECT SLEEP(0.12);\nSELECT 100;\n-- More statements..."}
                    className="w-full rounded-lg border border-slate-300 bg-white p-3 font-mono text-xs text-slate-900 focus:border-blue-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
                  />
                </div>
              )}
            </div>
          </div>

          <div className="space-y-4 rounded-xl border border-slate-200 bg-slate-50/70 p-4 dark:border-slate-800 dark:bg-slate-950/40">
            <div>
              <label className="block text-xs font-semibold uppercase tracking-wide text-slate-600 dark:text-slate-400">
                Target Schema
              </label>
              <input
                type="text"
                value={targetSchema}
                onChange={(e) => setTargetSchema(e.target.value)}
                placeholder="default"
                className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-blue-500 focus:outline-none dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
              />
            </div>

            <div>
              <span className="block text-xs font-semibold uppercase tracking-wide text-slate-600 dark:text-slate-400">
                Options to Rank Queries
              </span>
              <div className="mt-2 space-y-2">
                {RANK_OPTIONS.map((opt) => (
                  <label
                    key={opt.value}
                    className="flex cursor-pointer items-center gap-2 text-sm text-slate-700 dark:text-slate-300"
                  >
                    <input
                      type="radio"
                      name="initial-ranking"
                      value={opt.value}
                      checked={rankingChoice === opt.value}
                      onChange={() => setRankingChoice(opt.value)}
                      className="h-4 w-4 accent-blue-600"
                    />
                    <span>{opt.label}</span>
                  </label>
                ))}
              </div>
            </div>

            <button
              type="button"
              onClick={handleExecute}
              disabled={loading}
              className="inline-flex w-full items-center justify-center gap-2 rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Play className="h-4 w-4" />
              {loading ? "Executing & Ranking..." : "Execute & Rank Statements"}
            </button>
          </div>
        </div>

        {error && (
          <div className="mt-4 rounded-lg border border-rose-300 bg-rose-50 px-4 py-3 text-sm text-rose-800 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-200">
            {error}
          </div>
        )}
      </div>

      {batchResult && (
        <div className="space-y-6">
          {/* Batch Summary */}
          <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h4 className="text-base font-semibold text-slate-900 dark:text-slate-50">
                Batch Summary & Performance Aggregates —{" "}
                <span className="text-blue-600 dark:text-blue-400">
                  {batchResult.filename || "script"}
                </span>
              </h4>
              <span className="text-xs text-slate-500 dark:text-slate-400">
                Avg Elapsed: {formatMs(batchResult.summary.avg_total_elapsed_ms)} | Min DB: {formatMs(batchResult.summary.min_duration_ms)} | Unavailable: {batchResult.summary.unavailable_statements}
              </span>
            </div>

            <div className="mt-4 grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-5">
              <div className="rounded-lg bg-slate-50 p-3 dark:bg-slate-950">
                <p className="text-xs text-slate-500">Statements Executed</p>
                <p className="mt-1 text-xl font-bold">{batchResult.summary.total_statements}</p>
              </div>
              <div className="rounded-lg bg-rose-50 p-3 dark:bg-rose-950/30">
                <p className="text-xs text-rose-600 dark:text-rose-300">Slow Statements (&gt; 100ms)</p>
                <p className="mt-1 text-xl font-bold text-rose-700 dark:text-rose-300">
                  {batchResult.summary.slow_statements}
                </p>
              </div>
              <div className="rounded-lg bg-amber-50 p-3 dark:bg-amber-950/30">
                <p className="text-xs text-amber-700 dark:text-amber-300">Errors / Failures</p>
                <p className="mt-1 text-xl font-bold text-amber-800 dark:text-amber-300">
                  {batchResult.summary.failed_statements}
                </p>
              </div>
              <div className="rounded-lg bg-slate-50 p-3 dark:bg-slate-950">
                <p className="text-xs text-slate-500">Avg DB Latency</p>
                <p className="mt-1 text-xl font-bold">{formatMs(batchResult.summary.avg_duration_ms)}</p>
              </div>
              <div className="rounded-lg bg-slate-50 p-3 dark:bg-slate-950">
                <p className="text-xs text-slate-500">Max Latency (Peak)</p>
                <p className="mt-1 text-xl font-bold">{formatMs(batchResult.summary.max_duration_ms)}</p>
              </div>
            </div>
          </div>

          {/* Interactive Re-Ranking + Chart */}
          <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <h4 className="text-base font-semibold text-slate-900 dark:text-slate-50">
                Statement Latency Distribution by Rank (ms)
              </h4>
              <div className="flex items-center gap-2">
                <label
                  htmlFor="rerank-select"
                  className="text-xs font-medium text-slate-600 dark:text-slate-400"
                >
                  Change View Ranking:
                </label>
                <select
                  id="rerank-select"
                  value={viewRanking}
                  onChange={(e) => setViewRanking(e.target.value as QueryRankingOption)}
                  className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-900 focus:border-blue-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
                >
                  {RANK_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="mt-4 h-72 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={chartData} margin={{ top: 12, right: 20, left: 4, bottom: 8 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <XAxis dataKey="rankBadge" tick={{ fontSize: 12 }} />
                  <YAxis tick={{ fontSize: 12 }} unit=" ms" />
                  <Tooltip
                    content={({ active, payload }) => {
                      if (!active || !payload?.length) return null;
                      const item = payload[0].payload;
                      return (
                        <div className="max-w-xs rounded-lg border border-slate-200 bg-white p-3 text-xs shadow-lg dark:border-slate-700 dark:bg-slate-900">
                          <p className="font-semibold">
                            Rank {item.rankBadge} (Stmt #{item.statement_index}) — {item.status}
                          </p>
                          <p className="mt-1">DB Duration: {formatMs(item.duration_ms)}</p>
                          <p>Total Elapsed: {formatMs(item.total_elapsed_ms)}</p>
                          <p>Rows Affected: {item.rows_affected}</p>
                          <p className="mt-1 truncate font-mono text-slate-500">{item.sql_text}</p>
                        </div>
                      );
                    }}
                  />
                  <ReferenceLine
                    y={100}
                    stroke="#dc2626"
                    strokeDasharray="5 5"
                    label={{ value: "100ms SLA Limit", position: "insideTopRight", fill: "#dc2626", fontSize: 11 }}
                  />
                  <Bar dataKey="duration_ms" radius={[6, 6, 0, 0]}>
                    {chartData.map((entry, idx) => (
                      <Cell key={`cell-${idx}`} fill={getStatusChartColor(entry.status)} />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>

            {/* Ranked Table */}
            <div className="mt-6 overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-200 text-sm dark:divide-slate-800">
                <thead className="bg-slate-50 dark:bg-slate-950">
                  <tr>
                    <th className="px-3 py-2.5 text-left text-xs font-semibold uppercase text-slate-500">Rank</th>
                    <th className="px-3 py-2.5 text-left text-xs font-semibold uppercase text-slate-500">Stmt #</th>
                    <th className="px-3 py-2.5 text-left text-xs font-semibold uppercase text-slate-500">DB Duration</th>
                    <th className="px-3 py-2.5 text-left text-xs font-semibold uppercase text-slate-500">Total Elapsed</th>
                    <th className="px-3 py-2.5 text-left text-xs font-semibold uppercase text-slate-500">Status</th>
                    <th className="px-3 py-2.5 text-left text-xs font-semibold uppercase text-slate-500">Rows</th>
                    <th className="px-3 py-2.5 text-left text-xs font-semibold uppercase text-slate-500">SQL Statement</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                  {rankedStatements.map((stmt) => (
                    <tr key={`${stmt.statement_index}-${stmt.queryID ?? ""}`} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                      <td className="px-3 py-2.5 font-semibold">{stmt.rank > 0 ? `#${stmt.rank}` : "N/A"}</td>
                      <td className="px-3 py-2.5 text-slate-600 dark:text-slate-300">{stmt.statement_index}</td>
                      <td className="px-3 py-2.5 font-mono">{formatMs(stmt.duration_ms)}</td>
                      <td className="px-3 py-2.5 font-mono text-slate-500">{formatMs(stmt.total_elapsed_ms)}</td>
                      <td className="px-3 py-2.5">
                        <span className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-semibold ${getStatusBadgeClasses(stmt.status)}`}>
                          {stmt.status}
                        </span>
                      </td>
                      <td className="px-3 py-2.5">{stmt.rows_affected}</td>
                      <td className="max-w-md truncate px-3 py-2.5 font-mono text-xs text-slate-700 dark:text-slate-300" title={stmt.sql_text}>
                        {stmt.sql_text}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* Deep-Dive Statement Inspection */}
            <div className="mt-5 rounded-lg border border-slate-200 dark:border-slate-800">
              <button
                type="button"
                onClick={() => setShowInspector((v) => !v)}
                className="flex w-full items-center justify-between px-4 py-3 text-left text-sm font-medium text-slate-800 hover:bg-slate-50 dark:text-slate-200 dark:hover:bg-slate-800/50"
              >
                <span>Deep-Dive: Statement Inspection & Errors ({rankedStatements.length})</span>
                {showInspector ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
              </button>

              {showInspector && (
                <div className="divide-y divide-slate-200 border-t border-slate-200 p-4 dark:divide-slate-800 dark:border-slate-800">
                  {rankedStatements.map((stmt) => (
                    <div key={`inspect-${stmt.statement_index}`} className="py-3 first:pt-0 last:pb-0">
                      <div className="flex flex-wrap items-center gap-2 text-sm">
                        <span className="font-bold">#{stmt.rank || "-"}</span>
                        <span className="text-slate-500">| Statement #{stmt.statement_index}</span>
                        <span className={`inline-flex rounded-full px-2 py-0.5 text-xs font-semibold ${getStatusBadgeClasses(stmt.status)}`}>
                          {stmt.status}
                        </span>
                        <span className="text-xs text-slate-500">
                          (DB: {formatMs(stmt.duration_ms)}, Elapsed: {formatMs(stmt.total_elapsed_ms)}, {stmt.rows_affected} rows)
                        </span>
                      </div>
                      <pre className="mt-2 overflow-x-auto rounded-lg bg-slate-950 p-3 font-mono text-xs text-slate-100">
                        {stmt.sql_text}
                      </pre>
                      {stmt.error && (
                        <p className="mt-2 rounded-md bg-rose-50 px-3 py-2 text-xs text-rose-700 dark:bg-rose-950/40 dark:text-rose-300">
                          Error: {stmt.error}
                        </p>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
