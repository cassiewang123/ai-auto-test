export interface EnvironmentOption {
  id: string;
  name: string;
  base_url: string;
  db_config?: { db_type?: string } | null;
  is_active?: boolean;
}

export interface ProjectOption {
  id: string;
  name: string;
}

export interface GroupOption {
  id: string;
  path: string;
  name: string;
  case_count: number;
}

export interface FieldConstraint {
  name: string;
  java_name: string;
  type_name: string;
  raw_type: string;
  required: boolean;
  default_value?: unknown;
  max_length?: number | null;
  min_length?: number | null;
  minimum?: number | null;
  maximum?: number | null;
  description?: string | null;
  item_type?: string | null;
  nested_fields?: FieldConstraint[];
}

export interface EndpointParamContract {
  http_method: string;
  path: string;
  controller: string;
  method_name: string;
  file: string;
  line?: number | null;
  path_params: FieldConstraint[];
  query_params: FieldConstraint[];
  header_params: FieldConstraint[];
  body_type_name?: string | null;
  body_is_array: boolean;
  body_is_open: boolean;
  body_required: boolean;
  body_fields: FieldConstraint[];
  has_multipart_file: boolean;
}

export type ParamAuditStatus = 'valid' | 'mismatch' | 'unmatched';

export interface ParamAuditIssue {
  code: string;
  severity: 'error' | 'warning';
  location: string;
  field: string;
  expected_field?: string;
  message: string;
  expected?: unknown;
  actual?: unknown;
}

export interface ParamFieldDiff {
  location: string;
  field: string;
  change: 'add' | 'replace' | 'remove' | 'rename' | 'move';
  before: unknown;
  after: unknown;
  source: string;
}

export interface ParamAuditRequestSnapshot {
  method: string;
  params: Record<string, unknown>;
  body: unknown;
}

export interface ParamAudit {
  status: ParamAuditStatus;
  error_count: number;
  warning_count: number;
  data_enriched: boolean;
  matched_source?: string | null;
  issues: ParamAuditIssue[];
  field_diffs: ParamFieldDiff[];
  original_request: ParamAuditRequestSnapshot;
  corrected_request: ParamAuditRequestSnapshot;
  expected_contract?: EndpointParamContract | null;
}

export interface PlanItem {
  case_id: string;
  title: string;
  group_path?: string | null;
  method: string;
  corrected_method?: string;
  url: string;
  related_table?: string | null;
  generated_variables: Record<string, unknown>;
  request_data?: { params?: Record<string, unknown>; body?: unknown };
  path_values: Record<string, string>;
  unresolved_variables: string[];
  write_like: boolean;
  runnable: boolean;
  skip_reason?: string | null;
  param_audit?: ParamAudit | null;
}

export interface AnalysisResult {
  source: {
    source_path: string;
    scanned_files: number;
    endpoint_count: number;
    entity_count: number;
    dto_count?: number;
    warnings: string[];
  };
  database: {
    db_type: string;
    table_count: number;
    tables: Array<{ name: string; columns: unknown[]; primary_key: string[] }>;
    warnings: string[];
  };
  case_count: number;
  runnable_count: number;
  write_like_count: number;
  param_valid_count?: number;
  param_mismatch_count?: number;
  param_unmatched_count?: number;
  plans: PlanItem[];
}

export interface CaseResult {
  case_id: string;
  title: string;
  method: string;
  original_method?: string;
  url: string;
  status: string;
  param_audit_status?: ParamAuditStatus;
  param_fixed?: boolean;
  related_table?: string | null;
  generated_variables?: Record<string, unknown>;
  request?: Record<string, unknown>;
  response?: { status_code?: number; elapsed?: number; body_preview?: unknown } | null;
  assertions?: Array<{ passed?: boolean; message?: string }>;
  db_assertions?: Array<{ name?: string; passed?: boolean; error?: string }>;
  error?: string | null;
  skip_reason?: string | null;
  duration?: number;
}

export interface RunSummary {
  total?: number;
  passed?: number;
  failed?: number;
  error?: number;
  skipped?: number;
  param_mismatch_count?: number;
  param_fixed_count?: number;
  duration?: number;
}

export interface AutoTestRun {
  id: string;
  name: string;
  group_path: string;
  status: string;
  progress?: string | null;
  summary?: RunSummary | null;
  error_message?: string | null;
  created_at?: string;
  finished_at?: string | null;
  report?: {
    analysis?: AnalysisResult;
    execution?: {
      summary: RunSummary;
      results: CaseResult[];
    };
  } | null;
}

export const DATA_SOURCE_LABELS: Record<string, string> = {
  code_table_document: '码表文档',
  database_sample: '数据库样例',
  source_code: '源码约束',
  template_variable: '模板变量',
  original: '原用例',
  generated: '约束生成',
};

export const ISSUE_CODE_LABELS: Record<string, string> = {
  method_mismatch: '方法不符',
  location_mismatch: '位置错配',
  missing_required: '缺少必填',
  field_name_mismatch: '字段名偏移',
  unknown_field: '未知字段',
  type_mismatch: '类型不符',
  length_exceeded: '长度超限',
  placeholder_or_stale_value: '占位值替换',
};

export function formatTimestamp(value?: string | null): string {
  if (!value) return '-';
  const normalized = value.replace('T', ' ').replace(/\.\d+Z?$/, '').replace(/Z$/, '');
  return normalized.slice(0, 19);
}

export function compactJson(value: unknown, maxLen = 140): string {
  if (value === undefined || value === null) return '-';
  const text = JSON.stringify(value);
  return text.length > maxLen ? `${text.slice(0, maxLen)}...` : text;
}
