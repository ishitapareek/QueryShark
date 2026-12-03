"use client";

import { Activity, AlertTriangle, Clock, Gauge, RefreshCw } from "lucide-react";
import { QuerySummaryStats } from "@/types/query";

interface TelemetryCardsProps {
  summary: QuerySummaryStats | null;
  loading: boolean;
  onRefresh: () => void;
}

export function TelemetryCards({
  summary,
  loading,
  onRefresh,
}: TelemetryCardsProps) {
  const cards = [
    {
      label: "Total Queries Tracked",
      value: summary ? summary.total_queries.toLocaleString() : "0",
      icon: Activity,
      accent: "border-l-blue-500 text-blue-600 dark:text-blue-400",
    },
    {
      label: "Slow Queries (> 100ms)",
      value: summary ? summary.slow_queries.toLocaleString() : "0",
      icon: AlertTriangle,
      accent: "border-l-rose-500 text-rose-600 dark:text-rose-400",
    },
    {
      label: "Avg DB Execution",
      value: summary ? `${summary.avg_duration_ms} ms` : "0 ms",
      icon: Clock,
      accent: "border-l-amber-500 text-amber-600 dark:text-amber-400",
    },
    {
      label: "Slow Query Ratio",
      value: summary ? `${summary.slow_percentage}%` : "0%",
      icon: Gauge,
      accent: "border-l-emerald-500 text-emerald-600 dark:text-emerald-400",
    },
  ];

  return (
    <section aria-label="Global telemetry summary" className="space-y-3">
      <div className="flex items-center justify-between">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
          Live Database Telemetry
        </h2>
        <button
          type="button"
          onClick={onRefresh}
          disabled={loading}
          className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 shadow-sm transition hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh KPIs
        </button>
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {cards.map((card) => {
          const Icon = card.icon;
          return (
            <div
              key={card.label}
              className={`rounded-xl border border-slate-200 border-l-4 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900 ${card.accent}`}
            >
              <div className="flex items-center justify-between">
                <p className="text-xs font-medium text-slate-500 dark:text-slate-400">
                  {card.label}
                </p>
                <Icon className="h-4 w-4 opacity-80" />
              </div>
              <p className="mt-2 text-2xl font-bold tracking-tight text-slate-900 dark:text-slate-50">
                {loading && !summary ? "—" : card.value}
              </p>
            </div>
          );
        })}
      </div>
    </section>
  );
}
