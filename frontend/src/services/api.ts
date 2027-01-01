import { apiClient } from './http';
import type {
  ApiResponse,
  PageResponse,
  Environment,
  EnvironmentCreate,
  Project,
  ProjectCreate,
  TestCase,
  TestCaseCreate,
  TestCaseUpdate,
  TestPlan,
  TestPlanCreate,
  TestPlanRunResult,
  TestResult,
  TestRunSummary,
  TrendPoint,
  UiTestCase,
  UiElement,
  PerformanceTest,
  PerformanceResult,
  UiTestRecord,
  GlobalVariable,
  GlobalVariableCreate,
  Job,
  JobArtifact,
  JobCreateInput,
  JobEvent,
  JobListParams,
  ServerConnectionInput,
  ServerConnectionTestResult,
  ServerCurlResult,
  ServerHttpRequestInput,
  ServerSavedRequest,
  ServerSavedRequestInput,
} from '../types';

// 批量操作结果类型
interface BatchExecuteResult {
  total: number;
  passed: number;
  failed: number;
  error: number;
  results: any[];
}

interface BatchDeleteResult {
  total: number;
  deleted: number;
  not_found: number;
}

interface BatchMoveResult {
  total: number;
  moved: number;
  not_found: number;
  project_id?: string | null;
  group_path?: string | null;
}

// 统一的 API Client（推荐使用的主实例）
export { apiClient } from './http';

// 兼容别名：内部历史代码使用 `api` 命名
const api = apiClient;

/**
 * AI 生成/分析类接口的超时（毫秒）。
 *
 * 这类接口背后是真实的大模型调用，耗时取决于输出量与是否读图：
 * 生成 7 个测试点约 90 秒，带 2 张页面原型的需求分析实测 93 秒。
 * 全局 axios 超时只有 30 秒，直接套用会让前端先报
 * 「timeout of 30000ms exceeded」，而服务端其实仍在正常处理。
 *
 * 定义在文件顶部是因为多个 api 对象（需求分析、用例生成）都要用，
 * 放在后面会因 const 的暂时性死区在调用时抛错。
 */
const AI_GENERATION_TIMEOUT_MS = 300000;

/**
 * 接口执行（单条）的前端等待上限（毫秒）。
 *
 * 用例可以配置最长 1800 秒的请求超时；如果前端仍按全局 30 秒等待，
 * 后端还在正常等待被调接口时前端就先报「timeout of 30000ms exceeded」，
 * 用户看到的依然是一次「执行超时」。这里比后端上限再宽 60 秒。
 */
const EXECUTION_TIMEOUT_MS = 1860000;

// ========== 环境 ==========
export interface DatabaseProbeResult {
  ok: boolean;
  db_type: string;
  host: string;
  database: string;
  elapsed_ms: number;
  version?: string | null;
  object_count?: number | null;
  error_code?: string | null;
  error_message?: string | null;
  hints: string[];
}

export const environmentApi = {
  testDatabase: (data: Record<string, unknown>) =>
    api.post<unknown, ApiResponse<DatabaseProbeResult>>(
      '/environments/db-test',
      data,
      { timeout: 30000 }
    ),
  list: (params?: { page?: number; page_size?: number; name?: string }) =>
    api.get<unknown, PageResponse<Environment>>('/environments', { params }),
  get: (id: string) =>
    api.get<unknown, ApiResponse<Environment>>(`/environments/${id}`),
  create: (data: EnvironmentCreate) =>
    api.post<unknown, ApiResponse<Environment>>('/environments', data),
  update: (id: string, data: Partial<EnvironmentCreate>) =>
    api.put<unknown, ApiResponse<Environment>>(`/environments/${id}`, data),
  delete: (id: string) =>
    api.delete<unknown, ApiResponse<Environment>>(`/environments/${id}`),
};

// ========== 测试用例 ==========
export const testCaseApi = {
  list: (params?: {
    page?: number;
    page_size?: number;
    group_path?: string;
    project_id?: string;
    url_search?: string;
    title_search?: string;
  }) => api.get<unknown, PageResponse<TestCase>>('/test-cases', { params }),
  get: (id: string) =>
    api.get<unknown, ApiResponse<TestCase>>(`/test-cases/${id}`),
  create: (data: TestCaseCreate) =>
    api.post<unknown, ApiResponse<TestCase>>('/test-cases', data),
  update: (id: string, data: TestCaseUpdate) =>
    api.put<unknown, ApiResponse<TestCase>>(`/test-cases/${id}`, data),
  delete: (id: string) =>
    api.delete<unknown, ApiResponse<TestCase>>(`/test-cases/${id}`),
  copy: (id: string) =>
    api.post<unknown, ApiResponse<TestCase>>(`/test-cases/${id}/copy`),
  batchExecute: (caseIds: string[], environmentId?: string) =>
    api.post<unknown, ApiResponse<BatchExecuteResult>>('/test-cases/batch-execute', { case_ids: caseIds, environment_id: environmentId }, { timeout: 900000 }),
  batchDelete: (caseIds: string[]) =>
    api.post<unknown, ApiResponse<BatchDeleteResult>>('/test-cases/batch-delete', { case_ids: caseIds }),
  batchMove: (
    caseIds: string[],
    projectId: string | null,
    groupPath?: string | null
  ) =>
    api.post<unknown, ApiResponse<BatchMoveResult>>('/test-cases/batch-move', {
      case_ids: caseIds,
      project_id: projectId,
      // 兼容旧调用：未传分组时不改变用例现有分组
      ...(groupPath !== undefined ? { group_path: groupPath } : {}),
    }),
  reorder: (caseIds: string[]) =>
    api.post<unknown, ApiResponse<{ total: number; updated: number }>>('/test-cases/reorder', { case_ids: caseIds }),
  downloadDoc: async (id: string) => {
    const blob = await api.get<unknown, Blob>(`/test-cases/${id}/doc`, {
      responseType: 'blob',
    });
    const objectUrl = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = objectUrl;
    link.download = `接口文档_${id.slice(0, 8)}.md`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(objectUrl);
  },
};

// ========== 测试计划 ==========
export const testPlanApi = {
  list: (params?: { page?: number; page_size?: number; project_id?: string }) =>
    api.get<unknown, PageResponse<TestPlan>>('/test-plans', { params }),
  get: (id: string) =>
    api.get<unknown, ApiResponse<TestPlan>>(`/test-plans/${id}`),
  create: (data: TestPlanCreate) =>
    api.post<unknown, ApiResponse<TestPlan>>('/test-plans', data),
  update: (id: string, data: Partial<TestPlanCreate>) =>
    api.put<unknown, ApiResponse<TestPlan>>(`/test-plans/${id}`, data),
  delete: (id: string) =>
    api.delete<unknown, ApiResponse<TestPlan>>(`/test-plans/${id}`),
  addItem: (planId: string, data: { test_case_id: string; order: number }) =>
    api.post<unknown, ApiResponse<any>>(`/test-plans/${planId}/items`, data),
  removeItem: (planId: string, caseId: string) =>
    api.delete<unknown, ApiResponse<any>>(`/test-plans/${planId}/items/${caseId}`),
  // 按计划配置执行（honoring execution_mode 与 marker_filter）
  execute: (planId: string) =>
    api.post<unknown, ApiResponse<TestPlanRunResult>>(`/test-plans/${planId}/execute`),
};

// ========== 自动造数测试 ==========
export interface AutoTestAnalyzePayload {
  group_path: string;
  source_path: string;
  db_environment_id: string;
  api_environment_id: string;
  project_id?: string | null;
  max_cases?: number;
  case_ids?: string[];
  /** 已上传的码表文档 ID（可选） */
  code_table_document_id?: string | null;
  /** 直接指定码值，形如 {"dclEtpsNo": "3122260001"}（可选） */
  code_table_values?: Record<string, unknown>;
  /** 是否在执行时应用基于源码契约修正后的传参（默认 true） */
  use_corrected_params?: boolean;
}

export interface AutoTestCaseFixItem {
  case_id: string;
  method?: string | null;
  params?: Record<string, unknown> | null;
  body?: unknown;
  update_body?: boolean;
  preserved_param_keys?: string[];
  preserved_body_paths?: string[];
}

export interface AutoTestApplyFixesPayload {
  fixes: AutoTestCaseFixItem[];
}

export interface AutoTestApplyFixesResult {
  updated_count: number;
  updated_case_ids: string[];
}

export interface AutoTestRunPayload extends AutoTestAnalyzePayload {
  name?: string;
}

export interface CodeTableDocument {
  id: string;
  filename: string;
  sheet_count: number;
  total_rows: number;
  sheets: Array<{ name: string; columns: string[]; row_count: number }>;
  warnings: string[];
  variable_count: number;
  created_at?: string;
}

export const autoTestApi = {
  analyze: (data: AutoTestAnalyzePayload) =>
    api.post<unknown, ApiResponse<any>>('/auto-test/analyze', data, {
      timeout: 120000,
    }),
  applyFixes: (data: AutoTestApplyFixesPayload) =>
    api.post<unknown, ApiResponse<AutoTestApplyFixesResult>>(
      '/auto-test/apply-fixes',
      data,
      { timeout: 60000 }
    ),
  createRun: (data: AutoTestRunPayload) =>
    api.post<unknown, ApiResponse<any>>('/auto-test/runs', data),
  listRuns: (params?: {
    page?: number;
    page_size?: number;
    project_id?: string;
    status?: string;
  }) => api.get<unknown, PageResponse<any>>('/auto-test/runs', { params }),
  getRun: (id: string) =>
    api.get<unknown, ApiResponse<any>>(`/auto-test/runs/${id}`, {
      timeout: 60000,
    }),
  getReport: (id: string) =>
    api.get<unknown, ApiResponse<any>>(`/auto-test/runs/${id}/report`),
  deleteRun: (id: string) =>
    api.delete<unknown, ApiResponse<any>>(`/auto-test/runs/${id}`),
  exportReport: (id: string) =>
    api.get<unknown, Blob>(`/auto-test/runs/${id}/export`, {
      responseType: 'blob',
      timeout: 60000,
    }),
  uploadCodeTable: (file: File) => {
    const form = new FormData();
    form.append('file', file);
    return api.post<unknown, ApiResponse<CodeTableDocument>>(
      '/auto-test/code-table/documents',
      form,
      {
        headers: { 'Content-Type': 'multipart/form-data' },
        timeout: 180000,
      }
    );
  },
  listCodeTables: () =>
    api.get<unknown, ApiResponse<CodeTableDocument[]>>(
      '/auto-test/code-table/documents'
    ),
  deleteCodeTable: (id: string) =>
    api.delete<unknown, ApiResponse<any>>(`/auto-test/code-table/documents/${id}`),
};

// ========== 报告 ==========
export const reportApi = {
  listRunResults: (runId: string, params?: { page?: number; page_size?: number }) =>
    api.get<unknown, PageResponse<TestResult>>(`/reports/runs/${runId}/results`, {
      params,
    }),
  getRunSummary: (runId: string) =>
    api.get<unknown, ApiResponse<TestRunSummary>>(`/reports/runs/${runId}/summary`),
  getTrends: (start: string, end: string) =>
    api.get<unknown, ApiResponse<TrendPoint[]>>('/reports/trends', {
      params: { start, end },
    }),
  // 最近 N 次执行批次列表
  listRuns: (limit?: number, projectId?: string) =>
    api.get<unknown, ApiResponse<any[]>>('/reports/runs', {
      params: { limit, project_id: projectId },
    }),
  // 单次执行详情
  getRunDetail: (runId: string) =>
    api.get<unknown, ApiResponse<any>>(`/reports/runs/${runId}`),
  // 趋势数据
  getTrend: (limit?: number) =>
    api.get<unknown, ApiResponse<any>>('/reports/trend', { params: { limit } }),
};

// ========== 报告导出 ==========
async function downloadReport(runId: string, format: 'html' | 'pdf') {
  const blob = await api.get<unknown, Blob>(
    `/report-export/${runId}/${format}`,
    { responseType: 'blob' }
  );
  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = objectUrl;
  const actualExt =
    format === 'pdf' && blob.type.toLowerCase().includes('html')
      ? 'html'
      : format;
  link.download = `测试报告_${runId.slice(0, 8)}.${actualExt}`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(objectUrl);
}

export const reportExportApi = {
  exportHtml: (runId: string) => downloadReport(runId, 'html'),
  exportPdf: (runId: string) => downloadReport(runId, 'pdf'),
};

// ========== 接口覆盖率 ==========
export const coverageApi = {
  get: (projectId?: string) =>
    api.get<unknown, ApiResponse<any>>('/coverage', { params: { project_id: projectId } }),
};

// ========== AI ==========
export const aiApi = {
  generateTestCase: (data: { description: string; api_schema?: any }) =>
    api.post<unknown, ApiResponse<{ code: string }>>(
      '/ai/generate-test-case',
      data
    ),
  recommendAssertions: (data: { response_sample: any }) =>
    api.post<unknown, ApiResponse<{ assertions: any[] }>>(
      '/ai/recommend-assertions',
      data
    ),
  analyzeFailure: (data: any) =>
    api.post<unknown, ApiResponse<any>>('/ai/analyze-failure', data),
  // 结构化用例生成（批量，预览不入库）
  generateTestCases: (data: {
    source_type: 'interface' | 'har' | 'description';
    source_data: Record<string, any>;
    options?: Record<string, any>;
  }) =>
    api.post<unknown, ApiResponse<{ cases: any[]; total: number }>>(
      '/ai/generate-test-cases',
      data
    ),
  // 将选中的结构化用例导入用例库
  importCases: (data: { cases: any[]; project_id?: string | null }) =>
    api.post<unknown, ApiResponse<{ created_count: number; case_ids: string[] }>>(
      '/ai/import-cases',
      data
    ),
  // 把人工录制的 UI 步骤加工为可读用例计划（步骤 + 预期）
  generateUiPlan: (data: { steps: any[] }) =>
    api.post<unknown, ApiResponse<{ plan: any[]; source?: string }>>(
      '/ai/ui-plan',
      data
    ),
  // 优化 UI 录制步骤：补断言/补等待/去重，输出可稳定回归步骤
  optimizeUiSteps: (data: { steps: any[] }) =>
    api.post<
      unknown,
      ApiResponse<{
        optimized_steps: any[];
        summary: { added_asserts: number; added_waits: number; removed_duplicates: number };
        source?: string;
      }>
    >('/ai/optimize-ui-steps', data),
  // 分析 UI 用例失败，返回根因、定位器修复建议与修复后步骤
  suggestUiFix: (data: { url: string; steps: any[]; failed_step: any; error: string }) =>
    api.post<
      unknown,
      ApiResponse<{
        root_cause: string;
        category: string;
        suggestions: string[];
        repaired_steps: any[];
        source?: string;
      }>
    >('/ai/suggest-ui-fix', data),
};

// ========== 执行测试 ==========
export interface PreRequest {
  name: string;
  method: string;
  url: string;
  headers?: Record<string, string>;
  params?: Record<string, any>;
  body?: any;
  extract_rules?: any[];
}

export interface ExecuteRequest {
  method: string;
  url: string;
  headers?: Record<string, string>;
  params?: Record<string, any>;
  body?: any;
  graphql_query?: string;
  extract_rules?: any[];
  assertions?: any[];
  variables?: Record<string, any>;
  timeout?: number;
  pre_requests?: PreRequest[];
  files?: any[];
  cookies?: Array<{ name: string; value: string; path?: string; domain?: string }>;
  pre_script?: string;
  post_script?: string;
  retry_count?: number;
  retry_interval?: number;
  project_id?: string;
  environment_id?: string;
}

export interface ExecutionResultData {
  test_case_id: string;
  status: string;
  duration: number;
  request: any;
  response: {
    status_code: number;
    headers: Record<string, string>;
    body: any;
    elapsed: number;
    text: string;
  } | null;
  assertion_results: any[];
  extracted_variables: any[];
  error_message: string | null;
  executed_at: string;
  // 新增字段
  pre_script_result?: { success: boolean; output: string; error: string | null };
  post_script_result?: { success: boolean; output: string; error: string | null };
  retry_attempts?: Array<{ attempt: number; status: string; duration: number; status_code: number | null; error: string | null }>;
  session_cookies?: Array<{ name: string; value: string; path?: string; domain?: string }>;
}

export const executionApi = {
  /**
   * 直接执行请求。
   *
   * @param data 执行入参
   * @param options.signal 可选的中断信号（用于「取消请求」）；不传则行为与之前完全一致
   */
  run: (data: ExecuteRequest, options?: { signal?: AbortSignal; timeout?: number }) =>
    api.post<unknown, ApiResponse<ExecutionResultData>>(
      '/execution/run',
      data,
      {
        timeout: options?.timeout ?? EXECUTION_TIMEOUT_MS,
        ...(options?.signal ? { signal: options.signal } : {}),
      }
    ),
  runMultipart: (
    fields: Omit<ExecuteRequest, 'files'> & { fileList: File[]; fileFields: string[] },
    options?: { signal?: AbortSignal; timeout?: number }
  ) => {
    const formData = new FormData();
    formData.append('method', fields.method);
    formData.append('url', fields.url);
    formData.append('headers', JSON.stringify(fields.headers || {}));
    formData.append('params', JSON.stringify(fields.params || {}));
    formData.append(
      'body',
      fields.body === undefined ? '' : JSON.stringify(fields.body)
    );
    formData.append('extract_rules', JSON.stringify(fields.extract_rules || []));
    formData.append('assertions', JSON.stringify(fields.assertions || []));
    formData.append('variables', JSON.stringify(fields.variables || {}));
    formData.append('timeout', String(fields.timeout || 300));
    formData.append('pre_requests', JSON.stringify(fields.pre_requests || []));
    formData.append('cookies', JSON.stringify(fields.cookies || []));
    formData.append('pre_script', fields.pre_script || '');
    formData.append('post_script', fields.post_script || '');
    formData.append('retry_count', String(fields.retry_count || 0));
    formData.append('retry_interval', String(fields.retry_interval ?? 1.0));
    if (fields.project_id) {
      formData.append('project_id', fields.project_id);
    }
    if (fields.environment_id) {
      formData.append('environment_id', fields.environment_id);
    }
    fields.fileList.forEach((file, idx) => {
      const fieldName = fields.fileFields[idx] || 'file';
      // 用 field::filename 格式传递字段名
      const renamed = new File([file], `${fieldName}::${file.name}`, {
        type: file.type,
      });
      formData.append('files', renamed);
    });
    return api.post<unknown, ApiResponse<ExecutionResultData>>(
      '/execution/run-multipart',
      formData,
      {
        headers: { 'Content-Type': 'multipart/form-data' },
        timeout: options?.timeout ?? EXECUTION_TIMEOUT_MS,
        ...(options?.signal ? { signal: options.signal } : {}),
      }
    );
  },
  runSavedCase: (caseId: string, environmentId?: string) =>
    api.post<unknown, ApiResponse<ExecutionResultData>>(
      `/execution/run/${caseId}`,
      undefined,
      {
        params: environmentId ? { environment_id: environmentId } : undefined,
        // 用例可配置最长 1800 秒的请求超时；前端必须比后端等得更久，
        // 否则会先于后端报「timeout of 30000ms exceeded」，看到的还是超时。
        timeout: EXECUTION_TIMEOUT_MS,
      }
    ),
};

// ========== 历史调用记录 ==========
export interface CallHistoryRecord {
  id: string;
  record_kind: 'call_history' | 'execution_job';
  deletable: boolean;
  method: string;
  url: string;
  status_code: number | null;
  status: string;
  duration: number;
  has_files: boolean;
  source: string;
  test_case_id: string | null;
  project_id?: string | null;
  error_message: string | null;
  executed_at: string;
  title?: string | null;
  // 详情字段
  headers?: Record<string, string>;
  params?: Record<string, any>;
  body?: any;
  response_headers?: Record<string, string>;
  response_body?: any;
  response_text?: string;
  assertion_results?: any[];
  pre_request_results?: any[];
}

export interface HistoryStats {
  total: number;
  passed: number;
  failed: number;
  error: number;
  skipped: number;
  pass_rate: number;
  avg_duration: number;
}

export const historyApi = {
  list: (params?: {
    page?: number;
    page_size?: number;
    status?: string;
    method?: string;
    url?: string;
    project_id?: string;
    source?: string;
    /** 只看某个接口用例的执行历史 */
    test_case_id?: string;
  }) => api.get<unknown, PageResponse<CallHistoryRecord>>('/history', { params }),
  /**
   * 每条用例最近一次执行的精简摘要（只含状态/耗时/时间）。
   *
   * 用于接口列表这类「只看最近执行结果」的场景：完整 /history 会带上请求体、
   * 响应体与响应文本，100 条可达 16MB，多开标签页会撞前端超时。
   */
  recentSummary: (params?: {
    limit?: number;
    offset?: number;
    project_id?: string;
  }) =>
    api.get<unknown, ApiResponse<CallHistoryRecord[]>>('/history/recent-summary', {
      params,
    }),
  get: (id: string) =>
    api.get<unknown, ApiResponse<CallHistoryRecord>>(`/history/${id}`),
  delete: (id: string) =>
    api.delete<unknown, ApiResponse<any>>(`/history/${id}`),
  clear: (projectId?: string) =>
    api.delete<unknown, ApiResponse<any>>('/history', {
      params: projectId ? { project_id: projectId } : undefined,
    }),
  stats: (projectId?: string) =>
    api.get<unknown, ApiResponse<HistoryStats>>('/history/stats', {
      params: projectId ? { project_id: projectId } : undefined,
    }),
};

// ========== 接口导入 ==========
export interface ImportedEndpoint {
  title: string;
  description: string;
  group_path: string;
  markers: string[];
  method: string;
  url: string;
  headers: Record<string, string>;
  params: Record<string, any>;
  body: any;
  assertions: any[];
}

export interface ImportResult {
  total: number;
  created: number;
  case_ids: string[];
  endpoints: ImportedEndpoint[];
  error?: string;
}

export const importApi = {
  preview: (data: {
    url?: string;
    spec?: any;
    base_url?: string;
    path_prefix?: string;
    root_group_path?: string | null;
  }) =>
    api.post<unknown, ApiResponse<{ total: number; endpoints: ImportedEndpoint[]; error?: string }>>(
      '/import/preview',
      data
    ),
  importOpenapi: (data: {
    url?: string;
    spec?: any;
    base_url?: string;
    path_prefix?: string;
    preview_only?: boolean;
    project_id?: string;
    selected_endpoints?: any[];
    root_group_path?: string | null;
  }) => api.post<unknown, ApiResponse<ImportResult>>('/import/openapi', data),
  // HAR 抓包导入：预览解析结果
  previewHar: (data: {
    har_content: any;
    domain_filter?: string;
    method_filter?: string;
    exclude_static?: boolean;
  }) =>
    api.post<
      unknown,
      ApiResponse<{
        total: number;
        interfaces: any[];
        filtered_out_count?: number;
        error?: string;
      }>
    >('/import/har/preview', data),
  // HAR 抓包导入：将选中的接口批量创建为 TestCase
  importHar: (data: {
    selected_interfaces: any[];
    project_id?: string;
    root_group_path?: string | null;
    use_full_url?: boolean;
  }) =>
    api.post<unknown, ApiResponse<{ created_count: number; case_ids: string[] }>>(
      '/import/har/import',
      data
    ),
  // Postman Collection 导入：预览解析结果
  previewPostman: (data: {
    collection: any;
    variables?: Record<string, string>;
    default_headers?: Record<string, string>;
    root_group_path?: string | null;
  }) =>
    api.post<
      unknown,
      ApiResponse<{
        total: number;
        interfaces: any[];
        groups: string[];
        methods: Record<string, number>;
        warnings: string[];
        variables: Record<string, string>;
        unresolved_variables: string[];
        upload_count: number;
      }>
    >('/import/postman/preview', data),
  // Postman Collection 导入：批量创建用例并按需写入工作区变量
  importPostman: (data: {
    selected_interfaces: any[];
    project_id?: string;
    import_variables?: boolean;
    root_group_path?: string | null;
  }) =>
    api.post<
      unknown,
      ApiResponse<{
        created_count: number;
        case_ids: string[];
        replaced_count: number;
        imported_variables: number;
      }>
    >('/import/postman/import', data),
  // Word/Excel 文档导入：上传文档并预览解析结果
  previewDocument: (data: {
    file: File;
    base_url?: string;
    path_prefix?: string;
  }) => {
    const formData = new FormData();
    formData.append('file', data.file);
    formData.append('base_url', data.base_url || '');
    formData.append('path_prefix', data.path_prefix || '');
    return api.post<
      unknown,
      ApiResponse<{
        total: number;
        interfaces: any[];
        file_type: string;
        groups: string[];
        methods: Record<string, number>;
        warnings: string[];
      }>
    >('/import/document/preview', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
  },
  // Word/Excel 文档导入：将选中的接口批量创建为 TestCase
  importDocument: (data: {
    selected_interfaces: any[];
    project_id?: string;
    root_group_path?: string | null;
  }) =>
    api.post<
      unknown,
      ApiResponse<{ created_count: number; case_ids: string[] }>
    >('/import/document/import', data),
};

// ========== 项目管理 ==========
export const projectApi = {
  list: (params?: { page?: number; page_size?: number }) =>
    api.get<unknown, PageResponse<Project>>('/projects', { params }),
  listAll: () =>
    api.get<unknown, ApiResponse<Project[]>>('/projects/all'),
  get: (id: string) =>
    api.get<unknown, ApiResponse<Project>>(`/projects/${id}`),
  create: (data: ProjectCreate) =>
    api.post<unknown, ApiResponse<Project>>('/projects', data),
  update: (id: string, data: Partial<ProjectCreate>) =>
    api.put<unknown, ApiResponse<Project>>(`/projects/${id}`, data),
  delete: (id: string) =>
    api.delete<unknown, ApiResponse<Project>>(`/projects/${id}`),
  stats: (id: string) =>
    api.get<unknown, ApiResponse<any>>(`/projects/${id}/stats`),
};

// ========== 页面抓取 ==========
export interface CapturedEndpoint {
  method: string;
  url: string;
  title: string;
  group_path: string;
  headers: Record<string, string>;
  params: Record<string, any>;
  body: any;
  source_file: string;
}

export const captureApi = {
  scan: (data: { url: string; base_url?: string }) =>
    api.post<unknown, ApiResponse<{ total: number; endpoints: CapturedEndpoint[]; error?: string }>>('/capture/scan', data),
  import: (data: {
    project_id: string;
    base_url?: string;
    endpoints: any[];
    root_group_path?: string | null;
  }) =>
    api.post<unknown, ApiResponse<{ total: number; created: number; case_ids: string[] }>>('/capture/import', data),
};

// ========== 定时任务 ==========
export const scheduledTaskApi = {
  list: (params?: { page?: number; page_size?: number }) =>
    api.get<unknown, PageResponse<any>>('/scheduled-tasks', { params }),
  create: (data: any) =>
    api.post<unknown, ApiResponse<any>>('/scheduled-tasks', data),
  update: (id: string, data: any) =>
    api.put<unknown, ApiResponse<any>>(`/scheduled-tasks/${id}`, data),
  delete: (id: string) =>
    api.delete<unknown, ApiResponse<any>>(`/scheduled-tasks/${id}`),
  toggle: (id: string) =>
    api.post<unknown, ApiResponse<any>>(`/scheduled-tasks/${id}/toggle`),
  run: (id: string, params?: { async_mode?: boolean }) =>
    api.post<unknown, ApiResponse<any>>(`/scheduled-tasks/${id}/run`, undefined, { params }),
};

// ========== Mock 服务 ==========
export const mockApi = {
  list: (params?: { page?: number; page_size?: number }) =>
    api.get<unknown, PageResponse<any>>('/mock-service', { params }),
  create: (data: any) =>
    api.post<unknown, ApiResponse<any>>('/mock-service', data),
  update: (id: string, data: any) =>
    api.put<unknown, ApiResponse<any>>(`/mock-service/${id}`, data),
  delete: (id: string) =>
    api.delete<unknown, ApiResponse<any>>(`/mock-service/${id}`),
  toggle: (id: string) =>
    api.post<unknown, ApiResponse<any>>(`/mock-service/${id}/toggle`),
};

// ========== 契约测试 ==========
export const contractApi = {
  list: (params?: { page?: number; page_size?: number; project_id?: string }) =>
    api.get<unknown, PageResponse<any>>('/contracts', { params }),
  create: (data: { name: string; openapi_spec: Record<string, unknown>; project_id?: string | null }) =>
    api.post<unknown, ApiResponse<any>>('/contracts', data),
  versions: (contractId: string) =>
    api.get<unknown, ApiResponse<any[]>>(`/contracts/${contractId}/versions`),
  addVersion: (
    contractId: string,
    data: { name?: string | null; openapi_spec: Record<string, unknown> }
  ) => api.post<unknown, ApiResponse<any>>(`/contracts/${contractId}/versions`, data),
  diff: (contractId: string, params?: { from_version?: number; to_version?: number }) =>
    api.get<unknown, ApiResponse<any[]>>(`/contracts/${contractId}/diff`, { params }),
  validate: (
    contractId: string,
    data: {
      method: string;
      path: string;
      status_code?: number | null;
      request_body?: unknown;
      response_body?: unknown;
      response_headers?: Record<string, unknown> | null;
    },
    params?: { version?: number }
  ) =>
    api.post<unknown, ApiResponse<any>>(`/contracts/${contractId}/validate`, data, {
      params,
    }),
};

// ========== DAG 工作流 ==========
export const workflowApi = {
  list: (params?: { page?: number; page_size?: number; project_id?: string; status?: string }) =>
    api.get<unknown, PageResponse<any>>('/workflows', { params }),
  get: (id: string) => api.get<unknown, ApiResponse<any>>(`/workflows/${id}`),
  create: (data: {
    name: string;
    description?: string | null;
    project_id?: string | null;
    nodes: Record<string, unknown>[];
    edges: Record<string, unknown>[];
  }) => api.post<unknown, ApiResponse<any>>('/workflows', data),
  update: (id: string, data: Record<string, unknown>) =>
    api.put<unknown, ApiResponse<any>>(`/workflows/${id}`, data),
  remove: (id: string) => api.delete<unknown, ApiResponse<any>>(`/workflows/${id}`),
  publish: (id: string) => api.post<unknown, ApiResponse<any>>(`/workflows/${id}/publish`),
  run: (id: string, context?: Record<string, unknown>) =>
    api.post<unknown, ApiResponse<any>>(`/workflows/${id}/run`, { context: context || {} }),
};

// ========== 变更历史 ==========
export const changeLogApi = {
  getByCaseId: (caseId: string) =>
    api.get<unknown, ApiResponse<any[]>>(`/change-logs/${caseId}`),
};

// ========== 数据库断言 ==========
export const dbAssertionApi = {
  list: (testCaseId: string) =>
    api.get<unknown, ApiResponse<any[]>>('/db-assertions', {
      params: { test_case_id: testCaseId },
    }),
  create: (data: any) => api.post<unknown, ApiResponse<any>>('/db-assertions', data),
  update: (id: string, data: any) =>
    api.put<unknown, ApiResponse<any>>(`/db-assertions/${id}`, data),
  delete: (id: string) =>
    api.delete<unknown, ApiResponse<any>>(`/db-assertions/${id}`),
  test: (id: string, envId: string, variables?: any) =>
    api.post<unknown, ApiResponse<any>>(
      `/db-assertions/${id}/test`,
      variables || {},
      { params: { env_id: envId } }
    ),
};

// ---------- UI 测试用例 ----------
export const uiTestCaseApi = {
  list: (params?: {
    page?: number;
    page_size?: number;
    project_id?: string;
    title_search?: string;
  }) => api.get<unknown, PageResponse<UiTestCase>>('/ui-test-cases', { params }),
  get: (id: string) => api.get<unknown, ApiResponse<UiTestCase>>(`/ui-test-cases/${id}`),
  create: (data: any) => api.post<unknown, ApiResponse<UiTestCase>>('/ui-test-cases', data),
  update: (id: string, data: any) =>
    api.put<unknown, ApiResponse<UiTestCase>>(`/ui-test-cases/${id}`, data),
  delete: (id: string) => api.delete<unknown, ApiResponse<any>>(`/ui-test-cases/${id}`),
  run: (id: string) => api.post<unknown, ApiResponse<any>>(`/ui-test-cases/${id}/run`, null, { timeout: 300000 }),
  startRecording: (data: { url: string; browser_type?: string }) =>
    api.post<unknown, ApiResponse<any>>('/ui-test-cases/start-recording', data),
  getRecordingEvents: (sessionId: string) =>
    api.get<unknown, ApiResponse<any>>(`/ui-test-cases/recording/${sessionId}/events`),
  stopRecording: (sessionId: string) =>
    api.post<unknown, ApiResponse<any>>(`/ui-test-cases/stop-recording/${sessionId}`, null, { timeout: 60000 }),
  saveRecording: (sessionId: string, params: { title: string; project_id?: string; url?: string; browser_type?: string }) =>
    api.post<unknown, ApiResponse<any>>(`/ui-test-cases/recording/${sessionId}/save`, null, { params, timeout: 60000 }),
  // 从现有用例提取步骤组（Page Object Model）
  extractSteps: (caseId: string, data: { name: string; description?: string; start_index?: number; end_index?: number | null; project_id?: string }) =>
    api.post<unknown, ApiResponse<any>>(`/ui-test-cases/${caseId}/extract-steps`, data),
};

// ---------- 可复用步骤组（Page Object Model） ----------
export const stepLibraryApi = {
  list: (params?: { page?: number; page_size?: number; project_id?: string; search?: string }) =>
    api.get<unknown, PageResponse<any>>('/step-library', { params }),
  get: (id: string) => api.get<unknown, ApiResponse<any>>(`/step-library/${id}`),
  create: (data: any) => api.post<unknown, ApiResponse<any>>('/step-library', data),
  update: (id: string, data: any) => api.put<unknown, ApiResponse<any>>(`/step-library/${id}`, data),
  delete: (id: string) => api.delete<unknown, ApiResponse<any>>(`/step-library/${id}`),
  duplicate: (id: string) => api.post<unknown, ApiResponse<any>>(`/step-library/${id}/duplicate`),
  // 展开步骤组，返回完整步骤列表（用于预览）
  expand: (id: string) => api.get<unknown, ApiResponse<any>>(`/step-library/${id}/expand`),
};

// ---------- UI 测试执行记录 ----------
export const uiTestRecordApi = {
  list: (params?: {
    page?: number;
    page_size?: number;
    project_id?: string;
    case_id?: string;
    status?: string;
    start_date?: string;
    end_date?: string;
  }) => api.get<unknown, PageResponse<UiTestRecord>>('/ui-test-records', { params }),
  get: (id: string) => api.get<unknown, ApiResponse<UiTestRecord>>(`/ui-test-records/${id}`),
  statsByProject: () => api.get<unknown, ApiResponse<any[]>>('/ui-test-records/stats/by-project'),
  statsTrend: (days?: number) => api.get<unknown, ApiResponse<any>>('/ui-test-records/stats/trend', { params: { days } }),
  searchLogs: (params?: {
    page?: number;
    page_size?: number;
    keyword?: string;
    level?: string;
    project_id?: string;
    start_date?: string;
    end_date?: string;
  }) => api.get<unknown, PageResponse<any>>('/ui-test-records/logs/search', { params }),
};

// ---------- UI 元素对象库 ----------
export const uiElementApi = {
  list: (params?: {
    page?: number;
    page_size?: number;
    project_id?: string;
    name_search?: string;
  }) => api.get<unknown, PageResponse<UiElement>>('/ui-elements', { params }),
  get: (id: string) => api.get<unknown, ApiResponse<UiElement>>(`/ui-elements/${id}`),
  create: (data: any) => api.post<unknown, ApiResponse<UiElement>>('/ui-elements', data),
  update: (id: string, data: any) =>
    api.put<unknown, ApiResponse<UiElement>>(`/ui-elements/${id}`, data),
  delete: (id: string) => api.delete<unknown, ApiResponse<any>>(`/ui-elements/${id}`),
};

// ---------- UI 测试套件 ----------
export const uiTestSuiteApi = {
  list: (params?: { page?: number; page_size?: number; project_id?: string }) =>
    api.get<unknown, PageResponse<any>>('/ui-test-suites', { params }),
  get: (id: string) => api.get<unknown, ApiResponse<any>>(`/ui-test-suites/${id}`),
  create: (data: any) => api.post<unknown, ApiResponse<any>>('/ui-test-suites', data),
  update: (id: string, data: any) =>
    api.put<unknown, ApiResponse<any>>(`/ui-test-suites/${id}`, data),
  delete: (id: string) => api.delete<unknown, ApiResponse<any>>(`/ui-test-suites/${id}`),
  run: (id: string) =>
    api.post<unknown, ApiResponse<any>>(`/ui-test-suites/${id}/run`, null, { timeout: 600000 }),
  listRuns: (suiteId: string) =>
    api.get<unknown, ApiResponse<any[]>>(`/ui-test-suites/${suiteId}/runs`),
  getRun: (runId: string) => api.get<unknown, ApiResponse<any>>(`/ui-test-suites/runs/${runId}`),
};

// ---------- 视觉回归 ----------
export const visualRegressionApi = {
  listBaselines: (params?: { page?: number; page_size?: number; case_id?: string }) =>
    api.get<unknown, PageResponse<any>>('/visual-regression/baselines', { params }),
  createBaseline: (data: {
    ui_test_case_id: string;
    name: string;
    baseline_image: string;
    threshold?: number;
    screenshot_path?: string;
  }) => api.post<unknown, ApiResponse<any>>('/visual-regression/baselines', data),
  updateBaseline: (id: string, data: any) =>
    api.put<unknown, ApiResponse<any>>(`/visual-regression/baselines/${id}`, data),
  deleteBaseline: (id: string) =>
    api.delete<unknown, ApiResponse<any>>(`/visual-regression/baselines/${id}`),
  listDiffs: (params: { record_id?: string; baseline_id?: string }) =>
    api.get<unknown, ApiResponse<any[]>>('/visual-regression/diffs', { params }),
};

// ---------- UI JUnit XML 导出 ----------
export const uiJunitApi = {
  // 单条执行记录的 JUnit XML
  getRecordJunit: (recordId: string) =>
    api.get<unknown, string>(`/ui-test-records/${recordId}/junit`, {
      responseType: 'text',
      transformResponse: [(data) => data],
    }),
  // 套件执行的 JUnit XML
  getSuiteRunJunit: (runId: string) =>
    api.get<unknown, string>(`/ui-test-suites/runs/${runId}/junit`, {
      responseType: 'text',
      transformResponse: [(data) => data],
    }),
};

// ---------- 性能测试 ----------
export const performanceTestApi = {
  list: (params?: { page?: number; page_size?: number; project_id?: string }) =>
    api.get<unknown, PageResponse<PerformanceTest>>('/perf-tests', { params }),
  get: (id: string) => api.get<unknown, ApiResponse<PerformanceTest>>(`/perf-tests/${id}`),
  create: (data: any) => api.post<unknown, ApiResponse<PerformanceTest>>('/perf-tests', data),
  update: (id: string, data: any) =>
    api.put<unknown, ApiResponse<PerformanceTest>>(`/perf-tests/${id}`, data),
  delete: (id: string) => api.delete<unknown, ApiResponse<any>>(`/perf-tests/${id}`),
  // 异步启动压测，返回 { test_id, run_id, status: 'running' }
  run: (id: string) => api.post<unknown, ApiResponse<any>>(`/perf-tests/${id}/run`),
  getResults: (testId: string, params?: { page?: number; page_size?: number }) =>
    api.get<unknown, PageResponse<PerformanceResult>>(`/perf-tests/${testId}/results`, {
      params,
    }),
  listAllResults: (params?: { page?: number; page_size?: number }) =>
    api.get<unknown, PageResponse<PerformanceResult>>('/perf-tests/results', {
      params,
    }),
  // 功能17：实时指标轮询
  getRealtime: (testId: string) =>
    api.get<unknown, ApiResponse<any>>(`/perf-tests/${testId}/realtime`),
  clearRealtime: (testId: string) =>
    api.delete<unknown, ApiResponse<any>>(`/perf-tests/${testId}/realtime`),
  // 功能15：服务器监控指标时间序列
  getMetrics: (testId: string, resultId?: string) =>
    api.get<unknown, ApiResponse<any>>(`/perf-tests/${testId}/metrics`, {
      params: resultId ? { result_id: resultId } : undefined,
    }),
  // 功能16：SLA 评估详情
  getSla: (testId: string, resultId: string) =>
    api.get<unknown, ApiResponse<any>>(`/perf-tests/${testId}/results/${resultId}/sla`),
  // 功能18：趋势对比
  getTrends: (testIds: string[], metric: string) =>
    api.get<unknown, ApiResponse<any>>('/perf-tests/trends', {
      params: { test_ids: testIds.join(','), metric },
    }),
  // 功能18：同场景历史结果
  getHistory: (testId: string, params?: { page?: number; page_size?: number }) =>
    api.get<unknown, PageResponse<PerformanceResult>>(`/perf-tests/${testId}/history`, {
      params,
    }),
};

// ---------- 知识工程 ----------
export const knowledgeApi = {
  // 缺陷模式
  listDefects: (params?: {
    page?: number;
    page_size?: number;
    project_id?: string;
    pattern_type?: string;
  }) => api.get<unknown, PageResponse<any>>('/knowledge/defects', { params }),
  createDefect: (data: any) =>
    api.post<unknown, ApiResponse<any>>('/knowledge/defects', data),
  extractDefect: (testResultId: string) =>
    api.post<unknown, ApiResponse<any>>(
      '/knowledge/defects/extract',
      null,
      { params: { test_result_id: testResultId } }
    ),
  updateDefect: (id: string, data: any) =>
    api.put<unknown, ApiResponse<any>>(`/knowledge/defects/${id}`, data),
  deleteDefect: (id: string) =>
    api.delete<unknown, ApiResponse<any>>(`/knowledge/defects/${id}`),

  // 业务规则
  listRules: (params?: {
    page?: number;
    page_size?: number;
    project_id?: string;
    rule_type?: string;
  }) => api.get<unknown, PageResponse<any>>('/knowledge/rules', { params }),
  createRule: (data: any) =>
    api.post<unknown, ApiResponse<any>>('/knowledge/rules', data),
  promoteRules: (threshold?: number) =>
    api.post<unknown, ApiResponse<any>>(
      '/knowledge/rules/promote',
      null,
      { params: { threshold } }
    ),
  updateRule: (id: string, data: any) =>
    api.put<unknown, ApiResponse<any>>(`/knowledge/rules/${id}`, data),
  deleteRule: (id: string) =>
    api.delete<unknown, ApiResponse<any>>(`/knowledge/rules/${id}`),

  // 接口知识
  listInterfaces: (params?: {
    page?: number;
    page_size?: number;
    project_id?: string;
  }) => api.get<unknown, PageResponse<any>>('/knowledge/interfaces', { params }),
  createInterface: (data: any) =>
    api.post<unknown, ApiResponse<any>>('/knowledge/interfaces', data),
  updateInterface: (id: string, data: any) =>
    api.put<unknown, ApiResponse<any>>(`/knowledge/interfaces/${id}`, data),
  deleteInterface: (id: string) =>
    api.delete<unknown, ApiResponse<any>>(`/knowledge/interfaces/${id}`),

  // RAG 检索
  search: (query: string, projectId?: string) =>
    api.post<unknown, ApiResponse<any>>(
      '/knowledge/search',
      null,
      { params: { query, project_id: projectId } }
    ),
};

// ========== 全局变量/工作空间变量 ==========
export const globalVariableApi = {
  list: (params?: {
    page?: number;
    page_size?: number;
    scope?: string;
    project_id?: string;
    name?: string;
  }) => api.get<unknown, PageResponse<GlobalVariable>>('/variables', { params }),
  get: (id: string) =>
    api.get<unknown, ApiResponse<GlobalVariable>>(`/variables/${id}`),
  create: (data: GlobalVariableCreate) =>
    api.post<unknown, ApiResponse<GlobalVariable>>('/variables', data),
  update: (id: string, data: Partial<GlobalVariableCreate>) =>
    api.put<unknown, ApiResponse<GlobalVariable>>(`/variables/${id}`, data),
  delete: (id: string) =>
    api.delete<unknown, ApiResponse<GlobalVariable>>(`/variables/${id}`),
};

// ========== 工具集：服务器连接（SSH） ==========
export const serverConsoleApi = {
  test: (data: ServerConnectionInput) =>
    api.post<unknown, ApiResponse<ServerConnectionTestResult>>(
      '/tools/ssh/test',
      data
    ),
  request: (data: ServerHttpRequestInput) =>
    api.post<unknown, ApiResponse<ServerCurlResult>>('/tools/ssh/request', data, {
      // 请求在远程服务器上执行，允许比普通请求更长的超时
      timeout: 130000,
    }),
  listSaved: () =>
    api.get<unknown, ApiResponse<ServerSavedRequest[]>>('/tools/saved-requests'),
  createSaved: (data: ServerSavedRequestInput) =>
    api.post<unknown, ApiResponse<ServerSavedRequest>>(
      '/tools/saved-requests',
      data
    ),
  updateSaved: (id: string, data: ServerSavedRequestInput) =>
    api.put<unknown, ApiResponse<ServerSavedRequest>>(
      `/tools/saved-requests/${id}`,
      data
    ),
  deleteSaved: (id: string) =>
    api.delete<unknown, ApiResponse<{ id: string }>>(
      `/tools/saved-requests/${id}`
    ),
};

// ========== 认证快捷配置工具函数 ==========
// 认证类型
export type AuthType = 'none' | 'bearer' | 'oauth2' | 'api_key' | 'basic';

// 认证配置（纯前端组装，发送请求时合并到 headers/params）
export interface AuthConfig {
  type: AuthType;
  // Bearer / OAuth2
  token?: string;
  // API Key
  apiKeyName?: string;
  apiKeyValue?: string;
  apiKeyIn?: 'header' | 'query';
  // Basic Auth
  username?: string;
  password?: string;
}

/**
 * 将认证配置应用到请求 headers / params。
 * 返回合并后的 headers 和 params（不修改原始对象）。
 */
export function applyAuth(
  auth: AuthConfig | null | undefined,
  headers: Record<string, string>,
  params: Record<string, any>
): { headers: Record<string, string>; params: Record<string, any> } {
  if (!auth || auth.type === 'none') {
    return { headers: { ...headers }, params: { ...params } };
  }
  const mergedHeaders: Record<string, string> = { ...headers };
  const mergedParams: Record<string, any> = { ...params };

  switch (auth.type) {
    case 'bearer':
      if (auth.token) {
        mergedHeaders['Authorization'] = `Bearer ${auth.token}`;
      }
      break;
    case 'oauth2':
      if (auth.token) {
        mergedHeaders['Authorization'] = `Bearer ${auth.token}`;
      }
      break;
    case 'api_key':
      if (auth.apiKeyName && auth.apiKeyValue) {
        if (auth.apiKeyIn === 'query') {
          mergedParams[auth.apiKeyName] = auth.apiKeyValue;
        } else {
          mergedHeaders[auth.apiKeyName] = auth.apiKeyValue;
        }
      }
      break;
    case 'basic':
      if (auth.username !== undefined && auth.password !== undefined) {
        const bytes = new TextEncoder().encode(`${auth.username}:${auth.password}`);
        let binary = '';
        bytes.forEach((b) => {
          binary += String.fromCharCode(b);
        });
        const credential = btoa(binary);
        mergedHeaders['Authorization'] = `Basic ${credential}`;
      }
      break;
  }
  return { headers: mergedHeaders, params: mergedParams };
}

// ========== 任务中心（Jobs） ==========
export const jobsApi = {
  list: (params?: JobListParams) =>
    apiClient.get<unknown, PageResponse<Job>>('/jobs', { params }),
  get: (id: string) => apiClient.get<unknown, ApiResponse<Job>>(`/jobs/${id}`),
  create: (data: JobCreateInput) =>
    apiClient.post<unknown, ApiResponse<Job>>('/jobs', data),
  cancel: (id: string) =>
    apiClient.post<unknown, ApiResponse<Job>>(`/jobs/${id}/cancel`),
  retry: (id: string) =>
    apiClient.post<unknown, ApiResponse<Job>>(`/jobs/${id}/retry`),
  getEvents: (id: string, afterSequence?: number) =>
    apiClient.get<unknown, ApiResponse<JobEvent[]>>(`/jobs/${id}/events`, {
      params: { after_sequence: afterSequence || 0 },
    }),
  getArtifacts: (id: string) =>
    apiClient.get<unknown, ApiResponse<JobArtifact[]>>(`/jobs/${id}/artifacts`),
  getArtifactContent: (id: string, artifactId: string) =>
    apiClient.get<unknown, string>(`/jobs/${id}/artifacts/${artifactId}`, {
      responseType: 'text',
    }),
  getStreamUrl: (id: string, token: string) => {
    const configuredBase = apiClient.defaults.baseURL || '/api/v1';
    const baseUrl = new URL(configuredBase, window.location.origin);
    baseUrl.protocol = baseUrl.protocol === 'https:' ? 'wss:' : 'ws:';
    baseUrl.pathname = `${baseUrl.pathname.replace(/\/$/, '')}/jobs/${encodeURIComponent(id)}/stream`;
    baseUrl.search = new URLSearchParams({ token }).toString();
    return baseUrl.toString();
  },
};

// ========== Phase 5: 审计日志 / AI 运营 / 质量门禁 / 缺陷集成 ==========
export const auditLogApi = {
  list: (params?: {
    page?: number;
    page_size?: number;
    action?: string;
    resource_type?: string;
    actor_name?: string;
    start_time?: string;
    end_time?: string;
  }) => apiClient.get<unknown, PageResponse<any>>('/audit-logs', { params }),
};

export const aiOpsApi = {
  list: (params?: {
    page?: number;
    page_size?: number;
    model?: string;
    provider?: string;
    start_time?: string;
    end_time?: string;
  }) =>
    apiClient.get<unknown, PageResponse<any>>('/ai-ops/invocations', { params }),
  getStats: (days?: number) =>
    apiClient.get<unknown, ApiResponse<any>>('/ai-ops/stats', {
      params: days ? { days } : undefined,
    }),
  submitFeedback: (id: string, data: any) =>
    apiClient.post<unknown, ApiResponse<any>>(
      `/ai-ops/invocations/${id}/feedback`,
      data
    ),
};

export const qualityGateApi = {
  list: (params?: {
    page?: number;
    page_size?: number;
    project_id?: string;
    is_active?: boolean;
  }) => apiClient.get<unknown, PageResponse<any>>('/quality-gates', { params }),
  create: (data: any) =>
    apiClient.post<unknown, ApiResponse<any>>('/quality-gates', data),
  update: (id: string, data: any) =>
    apiClient.put<unknown, ApiResponse<any>>(`/quality-gates/${id}`, data),
  delete: (id: string) =>
    apiClient.delete<unknown, ApiResponse<any>>(`/quality-gates/${id}`),
};

export const defectApi = {
  list: (params?: {
    page?: number;
    page_size?: number;
    status?: string;
    severity?: string;
    project_id?: string;
    external_system?: string;
  }) => apiClient.get<unknown, PageResponse<any>>('/defects', { params }),
  create: (data: any) =>
    apiClient.post<unknown, ApiResponse<any>>('/defects', data),
  get: (id: string) =>
    apiClient.get<unknown, ApiResponse<any>>(`/defects/${id}`),
  update: (id: string, data: any) =>
    apiClient.put<unknown, ApiResponse<any>>(`/defects/${id}`, data),
  sync: (id: string) =>
    apiClient.post<unknown, ApiResponse<any>>(`/defects/${id}/sync`),
};

// ========== 需求管理（含文档导入与 AI 分析） ==========
export const requirementApi = {
  list: (params?: {
    page?: number;
    page_size?: number;
    project_id?: string;
    status?: string;
    priority?: string;
    keyword?: string;
  }) => api.get<unknown, PageResponse<any>>('/requirements', { params }),
  stats: () =>
    api.get<unknown, ApiResponse<any>>('/requirements/stats'),
  get: (id: string) =>
    api.get<unknown, ApiResponse<any>>(`/requirements/${id}`),
  create: (data: any) =>
    api.post<unknown, ApiResponse<any>>('/requirements', data),
  update: (id: string, data: any) =>
    api.put<unknown, ApiResponse<any>>(`/requirements/${id}`, data),
  remove: (id: string) =>
    api.delete<unknown, ApiResponse<any>>(`/requirements/${id}`),

  // 需求文档：支持 PDF / DOCX / MD / TXT / 图片
  listDocuments: (id: string) =>
    api.get<unknown, ApiResponse<any[]>>(`/requirements/${id}/documents`),
  uploadDocument: (id: string, file: File) => {
    const formData = new FormData();
    formData.append('file', file);
    return api.post<unknown, ApiResponse<any>>(
      `/requirements/${id}/documents`,
      formData,
      { headers: { 'Content-Type': 'multipart/form-data' } }
    );
  },
  deleteDocument: (id: string, documentId: string) =>
    api.delete<unknown, ApiResponse<any>>(
      `/requirements/${id}/documents/${documentId}`
    ),

  // 需求分析：功能清单 / 界面描述 / 待澄清项
  // 会真实调用多模态模型读页面原型图：实测两张原型图约 93 秒，
  // 远超全局 30 秒超时，因此单独放宽到与用例生成一致的时长。
  analyze: (
    id: string,
    data?: { knowledge_base_id?: string | null; question?: string | null; use_documents?: boolean }
  ) =>
    api.post<unknown, ApiResponse<any>>(
      `/requirements/${id}/analyze`,
      data || {},
      { timeout: AI_GENERATION_TIMEOUT_MS }
    ),
  listAnalyses: (id: string) =>
    api.get<unknown, ApiResponse<any[]>>(`/requirements/${id}/analyses`),
  getAnalysis: (analysisId: string) =>
    api.get<unknown, ApiResponse<any>>(`/requirements/analyses/${analysisId}`),
  /** 查询异步分析进度（轮询用，只返回状态不返回结果） */
  getAnalysisStatus: (analysisId: string) =>
    api.get<
      unknown,
      ApiResponse<{
        id: string;
        status: 'queued' | 'running' | 'succeeded' | 'failed';
        progress: string | null;
        error_message: string | null;
        engine: string;
        running: boolean;
      }>
    >(`/requirements/analyses/${analysisId}/status`),
  continueAnalysis: (analysisId: string, message: string) =>
    api.post<unknown, ApiResponse<any>>(
      `/requirements/analyses/${analysisId}/messages`,
      { message },
      { timeout: AI_GENERATION_TIMEOUT_MS }
    ),
  // 导出 Markdown 文档（由页面触发浏览器下载）
  exportAnalysisUrl: (analysisId: string) =>
    `/api/v1/requirements/analyses/${analysisId}/export`,
};

// ========== 知识库（RAG） ==========
export const knowledgeBaseApi = {
  list: (params?: {
    page?: number;
    page_size?: number;
    project_id?: string;
    keyword?: string;
  }) => api.get<unknown, PageResponse<any>>('/knowledge-bases', { params }),
  get: (id: string) =>
    api.get<unknown, ApiResponse<any>>(`/knowledge-bases/${id}`),
  create: (data: any) =>
    api.post<unknown, ApiResponse<any>>('/knowledge-bases', data),
  update: (id: string, data: any) =>
    api.put<unknown, ApiResponse<any>>(`/knowledge-bases/${id}`, data),
  remove: (id: string) =>
    api.delete<unknown, ApiResponse<any>>(`/knowledge-bases/${id}`),

  listDocuments: (
    id: string,
    params?: { page?: number; page_size?: number }
  ) =>
    api.get<unknown, PageResponse<any>>(`/knowledge-bases/${id}/documents`, {
      params,
    }),
  uploadDocument: (id: string, file: File, category?: string) => {
    const formData = new FormData();
    formData.append('file', file);
    formData.append('category', category || '');
    return api.post<unknown, ApiResponse<any>>(
      `/knowledge-bases/${id}/documents`,
      formData,
      { headers: { 'Content-Type': 'multipart/form-data' } }
    );
  },
  deleteDocument: (id: string, documentId: string) =>
    api.delete<unknown, ApiResponse<any>>(
      `/knowledge-bases/${id}/documents/${documentId}`
    ),
  reindexDocument: (id: string, documentId: string) =>
    api.post<unknown, ApiResponse<any>>(
      `/knowledge-bases/${id}/documents/${documentId}/reindex`
    ),
  listChunks: (
    id: string,
    documentId: string,
    params?: { page?: number; page_size?: number }
  ) =>
    api.get<unknown, PageResponse<any>>(
      `/knowledge-bases/${id}/documents/${documentId}/chunks`,
      { params }
    ),
  rebuildIndex: (id: string) =>
    api.post<unknown, ApiResponse<any>>(`/knowledge-bases/${id}/rebuild-index`),
  retrieve: (
    id: string,
    params: { query: string; top_k?: number; min_score?: number }
  ) =>
    api.post<unknown, ApiResponse<any>>(`/knowledge-bases/${id}/retrieve`, null, {
      params,
    }),
  previewChunks: (data: {
    text: string;
    chunk_strategy: string;
    chunk_size: number;
    chunk_overlap: number;
  }) =>
    api.post<unknown, ApiResponse<any>>('/knowledge-bases/chunk-preview', data),
};

// ========== 接口用例库（用例管理） ==========
/** 接口用例库的一条用例（用例管理页/生成页共用） */
export interface ApiCaseRecord {
  id: string;
  title: string;
  method: string;
  url: string;
  headers?: Record<string, any>;
  params?: Record<string, any>;
  body?: any;
  assertions?: any[];
  case_type: string;
  priority: string;
  status: string;
  source?: string;
  description?: string | null;
  interface_name?: string | null;
  group_path?: string | null;
  project_id?: string | null;
  created_at?: string;
  updated_at?: string;
}

/** 用例管理页的模块（分组）条目 */
export interface ApiCaseGroupItem {
  path: string;
  name: string;
  parent_path: string | null;
  direct_count: number;
  total_count: number;
}

export const apiCaseRecordApi = {
  list: (params?: {
    page?: number;
    page_size?: number;
    project_id?: string;
    /** 模块（分组）路径；传空串表示只看未分组 */
    group_path?: string;
    method?: string;
    case_type?: string;
    priority?: string;
    status?: string;
    keyword?: string;
    interface_name?: string;
    interface_url?: string;
  }) => api.get<unknown, PageResponse<ApiCaseRecord>>('/api-cases', { params }),
  stats: (params?: { project_id?: string }) =>
    api.get<unknown, ApiResponse<any>>('/api-cases/stats', { params }),
  /** 模块（分组）列表，含直属与累计用例数 */
  groups: (params?: { project_id?: string }) =>
    api.get<unknown, ApiResponse<ApiCaseGroupItem[]>>('/api-cases/groups', {
      params,
    }),
  get: (id: string) =>
    api.get<unknown, ApiResponse<ApiCaseRecord>>(`/api-cases/${id}`),
  create: (data: any) => api.post<unknown, ApiResponse<any>>('/api-cases', data),
  update: (id: string, data: Partial<ApiCaseRecord>) =>
    api.put<unknown, ApiResponse<ApiCaseRecord>>(`/api-cases/${id}`, data),
  remove: (id: string) =>
    api.delete<unknown, ApiResponse<any>>(`/api-cases/${id}`),
  /** 批量移动到指定模块；group_path 传 null 表示移出模块 */
  batchMove: (caseIds: string[], groupPath: string | null) =>
    api.post<unknown, ApiResponse<{ moved: number; group_path: string | null }>>(
      '/api-cases/batch-move',
      { case_ids: caseIds, group_path: groupPath }
    ),
  batchDelete: (caseIds: string[]) =>
    api.post<unknown, ApiResponse<{ deleted: number }>>('/api-cases/batch-delete', {
      case_ids: caseIds,
    }),
  bulkImport: (data: {
    cases: any[];
    project_id?: string | null;
    interface_name?: string | null;
    group_path?: string | null;
  }) =>
    api.post<unknown, ApiResponse<{ created_count: number; case_ids: string[] }>>(
      '/api-cases/bulk-import',
      data
    ),
  exportUrl: (params?: {
    project_id?: string;
    group_path?: string;
    method?: string;
    case_type?: string;
    priority?: string;
    status?: string;
    keyword?: string;
    interface_name?: string;
    interface_url?: string;
  }) => {
    const query = new URLSearchParams();
    Object.entries(params || {}).forEach(([key, value]) => {
      if (value !== undefined && value !== null) {
        query.append(key, String(value));
      }
    });
    const qs = query.toString();
    return `/api/v1/api-cases/export${qs ? `?${qs}` : ''}`;
  },
};

// ========== 接口分组 ==========
export const apiGroupApi = {
  list: (params?: { project_id?: string }) =>
    api.get<unknown, { groups: any[]; total: number }>('/api-groups', { params }),
  create: (data: {
    name: string;
    parent_path?: string | null;
    description?: string | null;
    sort_order?: number;
    project_id?: string | null;
  }) => api.post<unknown, ApiResponse<any>>('/api-groups', data),
  update: (
    id: string,
    data: {
      name?: string;
      parent_path?: string | null;
      description?: string | null;
      sort_order?: number;
    }
  ) => api.put<unknown, ApiResponse<any>>(`/api-groups/${id}`, data),
  remove: (id: string) =>
    api.delete<unknown, ApiResponse<any>>(`/api-groups/${id}`),
};

// ========== 功能测试用例库（区别于 API 自动化用例） ==========
export const functionalTestCaseApi = {
  list: (params?: {
    page?: number;
    page_size?: number;
    project_id?: string;
    requirement_id?: string;
    module?: string;
    category?: string;
    priority?: string;
    status?: string;
    keyword?: string;
    /** 生成时间下限（含），ISO8601 */
    created_from?: string;
    /** 生成时间上限（不含），ISO8601 */
    created_to?: string;
  }) =>
    api.get<unknown, PageResponse<any>>('/functional-test-cases', { params }),
  stats: (params?: { project_id?: string }) =>
    api.get<unknown, ApiResponse<any>>('/functional-test-cases/stats', { params }),
  /** 模块列表（含用例数），供「按模块查找」下拉使用 */
  modules: (params?: { project_id?: string }) =>
    api.get<
      unknown,
      ApiResponse<
        Array<{
          path: string;
          name: string;
          parent_path: string | null;
          direct_count: number;
          total_count: number;
        }>
      >
    >('/functional-test-cases/modules', { params }),
  get: (id: string) =>
    api.get<unknown, ApiResponse<any>>(`/functional-test-cases/${id}`),
  create: (data: any) =>
    api.post<unknown, ApiResponse<any>>('/functional-test-cases', data),
  update: (id: string, data: any) =>
    api.put<unknown, ApiResponse<any>>(`/functional-test-cases/${id}`, data),
  remove: (id: string) =>
    api.delete<unknown, ApiResponse<any>>(`/functional-test-cases/${id}`),
  /** 批量删除选中的用例（同时删除其执行记录） */
  batchRemove: (caseIds: string[]) =>
    api.post<unknown, ApiResponse<{ deleted: number; requested: number; missing: number }>>(
      '/functional-test-cases/batch-delete',
      { case_ids: caseIds }
    ),
  // 导出 Excel：返回后端相对路径，由页面带 token 拉取后下载
  exportUrl: (params?: {
    project_id?: string;
    requirement_id?: string;
    module?: string;
    category?: string;
    priority?: string;
    status?: string;
    keyword?: string;
    created_from?: string;
    created_to?: string;
  }) => {
    const query = new URLSearchParams();
    Object.entries(params || {}).forEach(([key, value]) => {
      if (value !== undefined && value !== null && (value !== '' || key === 'module')) {
        query.append(key, String(value));
      }
    });
    const qs = query.toString();
    return `/api/v1/functional-test-cases/export${qs ? `?${qs}` : ''}`;
  },
  // 人工执行记录
  listExecutions: (id: string) =>
    api.get<unknown, ApiResponse<any[]>>(`/functional-test-cases/${id}/executions`),
  addExecution: (
    id: string,
    data: { result: string; actual?: string; remark?: string; defect_ref?: string; run_label?: string }
  ) =>
    api.post<unknown, ApiResponse<any>>(
      `/functional-test-cases/${id}/executions`,
      data
    ),
};

// ========== AI 测试用例生成 ==========
export const testDesignApi = {
  listSessions: (params?: {
    page?: number;
    page_size?: number;
    project_id?: string;
    status?: string;
  }) =>
    api.get<unknown, PageResponse<any>>('/test-design/sessions', { params }),
  createSession: (data: {
    title?: string | null;
    project_id?: string | null;
    requirement_id?: string | null;
    knowledge_base_id?: string | null;
    mode: 'quick' | 'stepwise';
    /** manual 人工执行 / api 接口自动化（含可执行请求与断言） */
    output_mode?: 'manual' | 'api';
    prompt?: string | null;
    review_dimensions?: Record<string, number>;
  }) => api.post<unknown, ApiResponse<any>>('/test-design/sessions', data),
  getSession: (id: string) =>
    api.get<unknown, ApiResponse<any>>(`/test-design/sessions/${id}`),
  removeSession: (id: string) =>
    api.delete<unknown, ApiResponse<any>>(`/test-design/sessions/${id}`),
  sendMessage: (id: string, message: string) =>
    api.post<unknown, ApiResponse<any>>(`/test-design/sessions/${id}/messages`, {
      message,
    }),
  // 生成测试点会调用大模型：需求长、要点多时可能耗时一两分钟，
  // 远超过全局 30s 超时，因此按请求单独放宽。
  generatePoints: (id: string) =>
    api.post<unknown, ApiResponse<any>>(
      `/test-design/sessions/${id}/generate-points`,
      null,
      { timeout: AI_GENERATION_TIMEOUT_MS }
    ),
  updatePoints: (
    id: string,
    points: Array<{
      id: string;
      module?: string;
      point?: string;
      category?: string;
      priority?: string;
      selected?: boolean;
    }>
  ) =>
    api.put<unknown, ApiResponse<any>>(`/test-design/sessions/${id}/points`, {
      points,
    }),
  // 生成用例同样走大模型，且一次可能产出上百条，超时更长
  generateCases: (id: string, pointIds?: string[], outputMode?: 'manual' | 'api') =>
    api.post<unknown, ApiResponse<any>>(
      `/test-design/sessions/${id}/generate-cases`,
      { point_ids: pointIds || null, output_mode: outputMode || null },
      { timeout: AI_GENERATION_TIMEOUT_MS }
    ),
  review: (id: string, dimensions?: Record<string, number>) =>
    api.post<unknown, ApiResponse<any>>(`/test-design/sessions/${id}/review`, {
      dimensions: dimensions || {},
    }),
  importCases: (id: string, caseIds?: string[], projectId?: string | null) =>
    api.post<unknown, ApiResponse<any>>(
      `/test-design/sessions/${id}/import-cases`,
      { case_ids: caseIds || null, project_id: projectId || null },
      { timeout: 120000 }
    ),
};
