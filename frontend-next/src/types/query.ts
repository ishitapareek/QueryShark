export type QueryStatus = "FAST" | "SLOW" | "ERROR" | "UNAVAILABLE";

export type QueryRankingOption =
  | "duration_desc"
  | "duration_asc"
  | "execution_order"
  | "status"
  | "rows_affected_desc"
  | "timestamp_desc"
  | "timestamp_asc";

export type QueryTypeFilter =
  | "ALL"
  | "SELECT"
  | "INSERT"
  | "UPDATE"
  | "DELETE"
  | "DDL"
  | "OTHER";

export interface QueryRunRecord {
  queryID: number;
  sql_text: string;
  current_schema: string;
  duration_ms: number | null;
  total_elapsed_ms: number | null;
  status: QueryStatus | string;
  timestamp: string;
}

export interface QueryExecuteRequest {
  sql_query: string;
  schema_name?: string;
}

export interface QueryExecuteResponse {
  query_record: QueryRunRecord;
  rows_affected: number;
  results?: Record<string, unknown>[] | null;
  error?: string | null;
}

export interface BatchStatementResult {
  rank: number;
  statement_index: number;
  sql_text: string;
  duration_ms: number | null;
  total_elapsed_ms: number | null;
  status: QueryStatus | string;
  rows_affected: number;
  error?: string | null;
  timestamp: string;
  queryID?: number | null;
}

export interface BatchExecutionSummary {
  total_statements: number;
  successful_statements: number;
  failed_statements: number;
  slow_statements: number;
  fast_statements: number;
  total_duration_ms: number;
  avg_duration_ms: number;
  max_duration_ms: number;
  min_duration_ms: number;
  slow_percentage: number;
  unavailable_statements: number;
  total_elapsed_ms: number;
  avg_total_elapsed_ms: number;
}

export interface BatchQueryExecuteResponse {
  filename?: string | null;
  ranking_criterion: string;
  summary: BatchExecutionSummary;
  statements: BatchStatementResult[];
}

export interface BatchScriptExecuteRequest {
  sql_script: string;
  schema_name?: string;
  rank_by: QueryRankingOption;
}

export interface QuerySummaryStats {
  total_queries: number;
  slow_queries: number;
  fast_queries: number;
  avg_duration_ms: number;
  slow_percentage: number;
}

export interface QueryHistoryFilters {
  status: "ALL" | QueryStatus;
  query_type: QueryTypeFilter;
  schema_name: string;
  min_duration_ms: string;
  max_duration_ms: string;
  rank_by: QueryRankingOption;
  start_date: string;
  end_date: string;
  limit: number;
}

export type OptimizationSeverity = "HIGH" | "MEDIUM" | "LOW" | "INFO";

export interface OptimizationSuggestion {
  category: string;
  severity: OptimizationSeverity;
  title: string;
  explanation: string;
  recommendation: string;
  suggested_sql?: string | null;
}

export interface ExplainTableMetrics {
  table_name: string;
  access_type: string;
  key?: string | null;
  possible_keys: string[];
  rows_examined: number;
  filtered: number;
  using_filesort: boolean;
  using_temporary: boolean;
  attached_condition?: string | null;
}

export interface QueryOptimizeResponse {
  query_id?: number | null;
  sql_query: string;
  schema_name: string;
  explain_available: boolean;
  explain_error?: string | null;
  query_cost?: number | null;
  explain_tables: ExplainTableMetrics[];
  recommended_indexes: string[];
  suggestions: OptimizationSuggestion[];
  summary: string;
}
