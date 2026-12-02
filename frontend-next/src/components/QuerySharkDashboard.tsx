"use client";

import { useCallback, useEffect, useState } from "react";
import {
  FileUp,
  Flame,
  History,
  Terminal,
} from "lucide-react";
import { checkBackendHealth, fetchSummaryStats } from "@/lib/api";
import { QuerySummaryStats } from "@/types/query";
import { TelemetryCards } from "@/components/TelemetryCards";
import { BatchUploadTab } from "@/components/BatchUploadTab";
import { SingleQueryTab } from "@/components/SingleQueryTab";
import { HistoryAnalyticsTab } from "@/components/HistoryAnalyticsTab";
import { SlowMonitorTab } from "@/components/SlowMonitorTab";

type ActiveTab = "upload" | "runner" | "history" | "slow";

const TABS: { id: ActiveTab; label: string; icon: typeof FileUp }[] = [
  { id: "upload", label: "Upload .SQL File & Rank", icon: FileUp },
  { id: "runner", label: "Query Runner", icon: Terminal },
  { id: "history", label: "Query History & Analytics", icon: History },
  { id: "slow", label: "Slow Query Monitor", icon: Flame },
];

export function QuerySharkDashboard() {
  const [activeTab, setActiveTab] = useState<ActiveTab>("upload");
  const [summary, setSummary] = useState<QuerySummaryStats | null>(null);
  const [loadingSummary, setLoadingSummary] = useState(true);
  const [backendOnline, setBackendOnline] = useState<boolean | null>(null);

  const loadSummary = useCallback(async () => {
    setLoadingSummary(true);
    try {
      const [isHealthy, stats] = await Promise.all([
        checkBackendHealth(),
        fetchSummaryStats(),
      ]);
      setBackendOnline(isHealthy);
      setSummary(stats);
    } catch {
      setBackendOnline(false);
    } finally {
      setLoadingSummary(false);
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    Promise.all([checkBackendHealth(), fetchSummaryStats()])
      .then(([isHealthy, stats]) => {
        if (cancelled) return;
        setBackendOnline(isHealthy);
        setSummary(stats);
      })
      .catch(() => {
        if (!cancelled) setBackendOnline(false);
      })
      .finally(() => {
        if (!cancelled) setLoadingSummary(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <header className="border-b border-slate-200 bg-white/90 backdrop-blur dark:border-slate-800 dark:bg-slate-900/90">
        <div className="mx-auto flex max-w-7xl flex-col gap-3 px-4 py-5 sm:flex-row sm:items-center sm:justify-between sm:px-6 lg:px-8">
          <div>
            <div className="flex items-center gap-2.5">
              <span className="inline-flex h-9 w-9 items-center justify-center rounded-lg bg-blue-600 text-lg font-bold text-white shadow-sm">
                QS
              </span>
              <h1 className="text-xl font-bold tracking-tight sm:text-2xl">
                QueryShark — Query Performance & Profiling Engine
              </h1>
            </div>
            <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
              Real-time database query telemetry, SLA threshold monitoring, and multi-query batch ranking
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-full border border-blue-200 bg-blue-50 px-3 py-1 text-xs font-medium text-blue-800 dark:border-blue-900 dark:bg-blue-950/50 dark:text-blue-200">
              Slow Threshold: &gt; 100ms
            </span>
            <span
              className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-semibold ${
                backendOnline === true
                  ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300"
                  : backendOnline === false
                  ? "bg-rose-100 text-rose-800 dark:bg-rose-950/60 dark:text-rose-300"
                  : "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300"
              }`}
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  backendOnline === true
                    ? "bg-emerald-500"
                    : backendOnline === false
                    ? "bg-rose-500"
                    : "bg-slate-400"
                }`}
              />
              {backendOnline === true
                ? "FastAPI Backend Online"
                : backendOnline === false
                ? "Backend API Offline"
                : "Checking Backend..."}
            </span>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl space-y-6 px-4 py-6 sm:px-6 lg:px-8">
        {backendOnline === false && (
          <div className="rounded-xl border border-rose-300 bg-rose-50 px-4 py-3 text-sm text-rose-800 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-200">
            Backend API Offline. Ensure FastAPI is running on{" "}
            <code className="font-mono font-semibold">http://localhost:8000</code>.
          </div>
        )}

        <TelemetryCards
          summary={summary}
          loading={loadingSummary}
          onRefresh={loadSummary}
        />

        {/* Tab Bar */}
        <nav aria-label="Dashboard tabs" className="border-b border-slate-200 dark:border-slate-800">
          <div className="flex flex-wrap gap-2">
            {TABS.map((tab) => {
              const Icon = tab.icon;
              const isActive = activeTab === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setActiveTab(tab.id)}
                  className={`inline-flex items-center gap-2 border-b-2 px-4 py-2.5 text-sm font-medium transition ${
                    isActive
                      ? "border-blue-600 text-blue-600 dark:border-blue-400 dark:text-blue-400"
                      : "border-transparent text-slate-600 hover:border-slate-300 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-200"
                  }`}
                >
                  <Icon className="h-4 w-4" />
                  {tab.label}
                </button>
              );
            })}
          </div>
        </nav>

        {/* Keep tabs mounted to preserve uploaded batch & filter state across tab switches */}
        <div>
          <div className={activeTab === "upload" ? "block" : "hidden"}>
            <BatchUploadTab onExecutionComplete={loadSummary} />
          </div>
          <div className={activeTab === "runner" ? "block" : "hidden"}>
            <SingleQueryTab onExecutionComplete={loadSummary} />
          </div>
          <div className={activeTab === "history" ? "block" : "hidden"}>
            <HistoryAnalyticsTab />
          </div>
          <div className={activeTab === "slow" ? "block" : "hidden"}>
            <SlowMonitorTab />
          </div>
        </div>
      </main>
    </div>
  );
}
