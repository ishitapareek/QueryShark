import { BatchStatementResult, QueryRankingOption, QueryRunRecord } from "@/types/query";

export function formatMs(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return "Unavailable";
  }
  return `${value.toFixed(3).replace(/\.?0+$/, "")} ms`;
}

export function formatTimestampIST(isoTimestamp: string): string {
  if (!isoTimestamp) return "-";
  const date = new Date(isoTimestamp);
  if (Number.isNaN(date.getTime())) return isoTimestamp;

  return new Intl.DateTimeFormat("en-IN", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).format(date) + " IST";
}

export function getStatusBadgeClasses(status: string): string {
  switch (status.toUpperCase()) {
    case "SLOW":
      return "bg-rose-100 text-rose-800 border border-rose-200 dark:bg-rose-950/60 dark:text-rose-300 dark:border-rose-800";
    case "FAST":
      return "bg-emerald-100 text-emerald-800 border border-emerald-200 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-800";
    case "ERROR":
      return "bg-amber-100 text-amber-800 border border-amber-200 dark:bg-amber-950/60 dark:text-amber-300 dark:border-amber-800";
    default:
      return "bg-slate-100 text-slate-700 border border-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700";
  }
}

export function getStatusChartColor(status: string): string {
  switch (status.toUpperCase()) {
    case "SLOW":
      return "#e11d48";
    case "FAST":
      return "#10b981";
    case "ERROR":
      return "#f59e0b";
    default:
      return "#64748b";
  }
}

/**
 * Mirrors backend SQLParserService.rank_statements() for instant client-side re-ranking
 * without re-executing SQL statements against MySQL.
 */
export function rankStatementsClientSide(
  statements: BatchStatementResult[],
  rankBy: QueryRankingOption
): BatchStatementResult[] {
  const rankable = statements.filter((s) => s.duration_ms !== null && s.duration_ms !== undefined);
  const unavailable = statements
    .filter((s) => s.duration_ms === null || s.duration_ms === undefined)
    .map((s) => ({ ...s, rank: 0 }));

  const sorted = [...rankable];

  switch (rankBy) {
    case "duration_desc":
      sorted.sort((a, b) => (b.duration_ms ?? 0) - (a.duration_ms ?? 0));
      break;
    case "duration_asc":
      sorted.sort((a, b) => (a.duration_ms ?? 0) - (b.duration_ms ?? 0));
      break;
    case "status": {
      const priority: Record<string, number> = { SLOW: 0, ERROR: 1, FAST: 2 };
      sorted.sort((a, b) => {
        const pa = priority[a.status.toUpperCase()] ?? 3;
        const pb = priority[b.status.toUpperCase()] ?? 3;
        if (pa !== pb) return pa - pb;
        return (b.duration_ms ?? 0) - (a.duration_ms ?? 0);
      });
      break;
    }
    case "rows_affected_desc":
      sorted.sort((a, b) => (b.rows_affected ?? 0) - (a.rows_affected ?? 0));
      break;
    case "timestamp_desc":
      sorted.sort((a, b) => new Date(b.timestamp).getTime() - new Date(a.timestamp).getTime());
      break;
    case "timestamp_asc":
      sorted.sort((a, b) => new Date(a.timestamp).getTime() - new Date(b.timestamp).getTime());
      break;
    case "execution_order":
    default:
      sorted.sort((a, b) => a.statement_index - b.statement_index);
      break;
  }

  const ranked = sorted.map((item, idx) => ({
    ...item,
    rank: idx + 1,
  }));

  return [...ranked, ...unavailable];
}

export function exportHistoryToCsv(records: QueryRunRecord[]): void {
  const headers = [
    "queryID",
    "sql_text",
    "current_schema",
    "duration_ms",
    "total_elapsed_ms",
    "status",
    "timestamp",
  ];

  const escapeCsv = (val: unknown): string => {
    const str = val === null || val === undefined ? "" : String(val);
    if (str.includes('"') || str.includes(",") || str.includes("\n") || str.includes("\r")) {
      return `"${str.replace(/"/g, '""')}"`;
    }
    return str;
  };

  const rows = records.map((rec) =>
    [
      rec.queryID,
      rec.sql_text,
      rec.current_schema,
      rec.duration_ms ?? "",
      rec.total_elapsed_ms ?? "",
      rec.status,
      rec.timestamp,
    ]
      .map(escapeCsv)
      .join(",")
  );

  const csvContent = [headers.join(","), ...rows].join("\n");
  const blob = new Blob([csvContent], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.setAttribute("download", "queryshark_telemetry_report.csv");
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}
