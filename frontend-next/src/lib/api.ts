import {
  BatchQueryExecuteResponse,
  BatchScriptExecuteRequest,
  QueryExecuteRequest,
  QueryExecuteResponse,
  QueryHistoryFilters,
  QueryOptimizeResponse,
  QueryRankingOption,
  QueryRunRecord,
  QuerySummaryStats,
} from "@/types/query";

const API_BASE_URL = (
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api/v1"
).replace(/\/+$/, "");

const BACKEND_ROOT_URL = API_BASE_URL.replace(/\/api\/v1$/, "");

async function handleResponse<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const data = await res.json();
      detail = data.detail || JSON.stringify(data);
    } catch {
      const text = await res.text();
      if (text) detail = text;
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export async function checkBackendHealth(): Promise<boolean> {
  try {
    const res = await fetch(`${BACKEND_ROOT_URL}/health`, {
      cache: "no-store",
      signal: AbortSignal.timeout(3000),
    });
    return res.ok;
  } catch {
    return false;
  }
}

export async function fetchSummaryStats(): Promise<QuerySummaryStats> {
  const res = await fetch(`${API_BASE_URL}/queries/summary`, {
    cache: "no-store",
    signal: AbortSignal.timeout(5000),
  });
  return handleResponse<QuerySummaryStats>(res);
}

export async function uploadSqlFile(
  file: File,
  schemaName: string,
  rankBy: QueryRankingOption
): Promise<BatchQueryExecuteResponse> {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("schema_name", schemaName || "default");
  formData.append("rank_by", rankBy);

  const res = await fetch(`${API_BASE_URL}/queries/upload-sql`, {
    method: "POST",
    body: formData,
    signal: AbortSignal.timeout(60000),
  });
  return handleResponse<BatchQueryExecuteResponse>(res);
}

export async function executeSqlScript(
  payload: BatchScriptExecuteRequest
): Promise<BatchQueryExecuteResponse> {
  const res = await fetch(`${API_BASE_URL}/queries/execute-script`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal: AbortSignal.timeout(60000),
  });
  return handleResponse<BatchQueryExecuteResponse>(res);
}

export async function executeSingleQuery(
  payload: QueryExecuteRequest
): Promise<QueryExecuteResponse> {
  const res = await fetch(`${API_BASE_URL}/queries/execute`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal: AbortSignal.timeout(30000),
  });
  return handleResponse<QueryExecuteResponse>(res);
}

export async function fetchQueryHistory(
  filters: QueryHistoryFilters
): Promise<QueryRunRecord[]> {
  const params = new URLSearchParams();
  params.set("limit", String(filters.limit));
  params.set("rank_by", filters.rank_by);

  if (filters.status !== "ALL") {
    params.set("status", filters.status);
  }
  if (filters.query_type !== "ALL") {
    params.set("query_type", filters.query_type);
  }
  if (filters.schema_name.trim()) {
    params.set("schema_name", filters.schema_name.trim());
  }
  if (filters.min_duration_ms && Number(filters.min_duration_ms) > 0) {
    params.set("min_duration_ms", filters.min_duration_ms);
  }
  if (filters.max_duration_ms && Number(filters.max_duration_ms) > 0) {
    params.set("max_duration_ms", filters.max_duration_ms);
  }
  if (filters.start_date) {
    params.set("start_date", `${filters.start_date} 00:00:00`);
  }
  if (filters.end_date) {
    params.set("end_date", `${filters.end_date} 23:59:59`);
  }

  const res = await fetch(`${API_BASE_URL}/queries/?${params.toString()}`, {
    cache: "no-store",
    signal: AbortSignal.timeout(8000),
  });
  return handleResponse<QueryRunRecord[]>(res);
}

export async function fetchSlowQueries(limit: number): Promise<QueryRunRecord[]> {
  const res = await fetch(`${API_BASE_URL}/queries/slow?limit=${limit}`, {
    cache: "no-store",
    signal: AbortSignal.timeout(8000),
  });
  return handleResponse<QueryRunRecord[]>(res);
}

export function getBackendExportCsvUrl(): string {
  return `${API_BASE_URL}/export/csv`;
}

export async function optimizeLoggedQuery(
  queryId: number
): Promise<QueryOptimizeResponse> {
  const res = await fetch(`${API_BASE_URL}/queries/${queryId}/optimize`, {
    cache: "no-store",
    signal: AbortSignal.timeout(15000),
  });
  return handleResponse<QueryOptimizeResponse>(res);
}
