import type { TestCase, TestCaseCreate } from '../../../types';
import type { ExecuteRequest } from '../../../services/api';
import {
  applyCaseAuth,
  emptyAuthState,
  inferAuthStateFromHeaders,
  inferCaseBodyState,
  type CaseAuthState,
  type CaseFileLike,
} from '../../../utils/caseRequestBody';
import {
  assertionToFormValue,
  assertionsFromFormValues,
} from '../../../utils/assertions';
import { parseJsonText } from '../../../utils/json';
import type {
  AssertionDraftRow,
  ExtractRuleDraftRow,
  FormDataFieldRow,
  KeyValueDraftRow,
  PreRequestDraft,
  RequestDraft,
  SessionCookieItem,
} from '../store/types';

let draftRowCounter = 0;

export function nextDraftRowId(prefix = 'row'): string {
  draftRowCounter += 1;
  return `${prefix}-${Date.now().toString(36)}-${draftRowCounter}`;
}

export function createKeyValueDraftRow(
  key = '',
  value = '',
  enabled = true,
  description = ''
): KeyValueDraftRow {
  return {
    id: nextDraftRowId('kv'),
    key,
    value,
    enabled,
    description,
  };
}

export function createFormDataFieldRow(
  overrides: Partial<FormDataFieldRow> = {}
): FormDataFieldRow {
  return {
    id: nextDraftRowId('fd'),
    key: '',
    value: '',
    fieldType: 'text',
    enabled: true,
    description: '',
    ...overrides,
  };
}

export function createAssertionDraftRow(
  overrides: Partial<AssertionDraftRow> = {}
): AssertionDraftRow {
  return {
    id: nextDraftRowId('as'),
    assertion_type: 'status_code',
    expression: '',
    operator: 'eq',
    expected_text: '200',
    priority: 'P1',
    ...overrides,
  };
}

export function createExtractRuleDraftRow(
  overrides: Partial<ExtractRuleDraftRow> = {}
): ExtractRuleDraftRow {
  return {
    id: nextDraftRowId('ex'),
    name: '',
    source: 'json_path',
    expression: '$.data',
    ...overrides,
  };
}

function recordToRows(obj?: Record<string, unknown> | null): KeyValueDraftRow[] {
  if (!obj || typeof obj !== 'object') return [];
  return Object.entries(obj).map(([key, value]) => {
    const strValue =
      value === null || value === undefined
        ? ''
        : typeof value === 'string'
          ? value
          : JSON.stringify(value);
    return createKeyValueDraftRow(key, strValue, true);
  });
}

function rowsToRecord(
  rows: KeyValueDraftRow[],
  valueMode: 'string' | 'json' = 'string'
): Record<string, any> {
  const result: Record<string, any> = {};
  for (const row of rows) {
    if (!row.enabled) continue;
    const key = row.key.trim();
    if (!key) continue;
    if (valueMode === 'string') {
      result[key] = row.value;
    } else {
      const trimmed = row.value.trim();
      if (!trimmed) {
        result[key] = '';
      } else {
        try {
          result[key] = JSON.parse(trimmed);
        } catch {
          result[key] = row.value;
        }
      }
    }
  }
  return result;
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
}

function buildFormDataRows(
  body: unknown,
  files: CaseFileLike[] | undefined | null
): FormDataFieldRow[] {
  const rows: FormDataFieldRow[] = [];
  if (isPlainObject(body)) {
    for (const [key, value] of Object.entries(body)) {
      rows.push(
        createFormDataFieldRow({
          key,
          value:
            value === null || value === undefined
              ? ''
              : typeof value === 'string'
                ? value
                : JSON.stringify(value),
          fieldType: 'text',
          enabled: true,
        })
      );
    }
  }
  for (const file of files ?? []) {
    if (!file || typeof file !== 'object') continue;
    rows.push(
      createFormDataFieldRow({
        key: file.field || 'file',
        value: file.filename || '',
        fieldType: 'file',
        enabled: true,
        savedFile: file,
      })
    );
  }
  return rows;
}

function normalizeExtractSource(source: unknown): 'json_path' | 'regex' | 'header' {
  const text = String(source ?? 'json_path').trim().toLowerCase();
  if (text === 'regex') return 'regex';
  if (text === 'header') return 'header';
  return 'json_path';
}

export function createEmptyDraft(overrides: Partial<RequestDraft> = {}): RequestDraft {
  return {
    title: '新建请求',
    method: 'GET',
    url: '',
    group_path: '',
    description: '',
    markers: [],
    color_tag: null,
    headers: [],
    params: [],
    pathParams: {},
    pageVariables: [],
    bodyMode: 'none',
    rawLanguage: 'json',
    body: '',
    formBody: '{}',
    formFiles: [],
    graphqlQuery: '',
    graphqlVariables: '{}',
    auth: emptyAuthState(),
    preRequests: [],
    preScript: '',
    postScript: '',
    extractRules: [],
    assertions: [],
    timeout: 300,
    retryCount: 0,
    retryInterval: 1,
    ...overrides,
  };
}

export function testCaseToDraft(tc: TestCase): RequestDraft {
  const rawHeaders = (tc.headers && typeof tc.headers === 'object' ? tc.headers : {}) as Record<
    string,
    unknown
  >;
  const auth: CaseAuthState = inferAuthStateFromHeaders(rawHeaders);

  // 若已识别为 Bearer/Basic 认证，把 Authorization 头移到 Auth 面板避免重复展示
  const filteredHeaders: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(rawHeaders)) {
    if (auth.authType !== 'none' && key.toLowerCase() === 'authorization') {
      continue;
    }
    filteredHeaders[key] = value;
  }

  const bodyState = inferCaseBodyState({
    body: tc.body,
    headers: rawHeaders,
    files: tc.files,
    graphql_query: tc.graphql_query,
  });

  const savedFiles = (Array.isArray(tc.files) ? tc.files : []) as CaseFileLike[];
  const formFiles =
    bodyState.bodyMode === 'form-data'
      ? buildFormDataRows(tc.body, savedFiles)
      : buildFormDataRows(null, savedFiles);

  const assertions: AssertionDraftRow[] = (tc.assertions ?? []).map((rule, index) => {
    const formatted = assertionToFormValue(rule, index);
    return createAssertionDraftRow({
      id: rule.id || nextDraftRowId('as'),
      assertion_type: formatted.assertion_type,
      expression: formatted.expression,
      operator: formatted.operator,
      expected_text: formatted.expected_text,
      priority: formatted.priority,
    });
  });

  const extractRules: ExtractRuleDraftRow[] = (tc.extract_rules ?? []).map((rule: any) =>
    createExtractRuleDraftRow({
      name: String(rule?.name ?? ''),
      source: normalizeExtractSource(rule?.source),
      expression: String(rule?.expression ?? ''),
    })
  );

  return {
    title: tc.title || '未命名接口',
    method: (tc.method || 'GET').toUpperCase(),
    url: tc.url || '',
    group_path: tc.group_path || '',
    description: tc.description || '',
    markers: Array.isArray(tc.markers) ? [...tc.markers] : [],
    color_tag: tc.color_tag ?? null,
    headers: recordToRows(filteredHeaders),
    params: recordToRows(tc.params),
    pathParams: {},
    pageVariables: [],
    bodyMode: bodyState.bodyMode,
    rawLanguage: bodyState.rawLanguage,
    body: bodyState.body,
    formBody: bodyState.formBody,
    formFiles,
    graphqlQuery: bodyState.graphqlQuery,
    graphqlVariables: bodyState.graphqlVariables,
    auth,
    preRequests: [],
    preScript: tc.pre_script || '',
    postScript: tc.post_script || '',
    extractRules,
    assertions,
    timeout: typeof tc.timeout === 'number' && tc.timeout > 0 ? tc.timeout : 300,
    retryCount: typeof tc.retry_count === 'number' ? tc.retry_count : 0,
    retryInterval: typeof tc.retry_interval === 'number' ? tc.retry_interval : 1,
  };
}

function readFileAsBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const result = String(reader.result ?? '');
      const commaIndex = result.indexOf(',');
      resolve(commaIndex >= 0 ? result.slice(commaIndex + 1) : result);
    };
    reader.onerror = () => reject(new Error(`读取文件失败：${file.name}`));
    reader.readAsDataURL(file);
  });
}

function normalizeBodyAndHeaders(
  draft: RequestDraft,
  options: { strictJson?: boolean } = {}
): {
  headers: Record<string, string>;
  params: Record<string, any>;
  body: unknown;
  graphql_query: string | undefined;
  textFields: Record<string, string>;
} {
  const baseHeaders: Record<string, string> = {};
  for (const row of draft.headers) {
    if (!row.enabled) continue;
    const key = row.key.trim();
    if (!key) continue;
    baseHeaders[key] = row.value;
  }

  const baseParams = rowsToRecord(draft.params, 'string');
  const textFields: Record<string, string> = {};

  const setContentType = (value: string) => {
    for (const key of Object.keys(baseHeaders)) {
      if (key.toLowerCase() === 'content-type') {
        delete baseHeaders[key];
      }
    }
    baseHeaders['Content-Type'] = value;
  };

  let body: unknown = undefined;
  let graphqlQuery: string | undefined = undefined;

  if (draft.bodyMode === 'form-data') {
    setContentType('multipart/form-data');
    const obj: Record<string, string> = {};
    for (const row of draft.formFiles) {
      if (!row.enabled || row.fieldType !== 'text') continue;
      const key = row.key.trim();
      if (!key) continue;
      obj[key] = row.value;
      textFields[key] = row.value;
    }
    body = Object.keys(obj).length > 0 ? obj : {};
  } else if (draft.bodyMode === 'x-www-form-urlencoded') {
    setContentType('application/x-www-form-urlencoded');
    if (draft.formBody.trim()) {
      const parsed = options.strictJson
        ? parseJsonText(draft.formBody, 'form-urlencoded 参数', { expectedType: 'object' })
        : safeJsonParse(draft.formBody, {});
      body = parsed;
    }
  } else if (draft.bodyMode === 'raw') {
    const contentTypeMap = {
      json: 'application/json',
      text: 'text/plain',
      javascript: 'application/javascript',
      xml: 'application/xml',
      html: 'text/html',
    } as const;
    setContentType(contentTypeMap[draft.rawLanguage]);
    if (draft.rawLanguage === 'json') {
      if (draft.body.trim()) {
        body = options.strictJson
          ? parseJsonText(draft.body, 'Body JSON')
          : safeJsonParse(draft.body, draft.body);
      }
    } else if (draft.body) {
      body = draft.body;
    }
  } else if (draft.bodyMode === 'graphql') {
    setContentType('application/json');
    const query = draft.graphqlQuery.trim();
    if (options.strictJson && !query) {
      throw new Error('请填写 GraphQL Query');
    }
    graphqlQuery = query || undefined;
    body = draft.graphqlVariables.trim()
      ? options.strictJson
        ? parseJsonText(draft.graphqlVariables, 'GraphQL Variables', { expectedType: 'object' })
        : safeJsonParse(draft.graphqlVariables, {})
      : {};
  }

  const applied = applyCaseAuth(draft.auth, baseHeaders, baseParams);
  return {
    headers: applied.headers,
    params: applied.params,
    body,
    graphql_query: graphqlQuery,
    textFields,
  };
}

function safeJsonParse(text: string, fallback: unknown): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return fallback;
  }
}

export async function draftToSavePayload(
  draft: RequestDraft,
  projectId?: string | null
): Promise<TestCaseCreate & { color_tag?: string | null }> {
  const title = draft.title.trim();
  const url = draft.url.trim();
  if (!title) throw new Error('请填写接口名称');
  if (!url) throw new Error('请填写请求 URL');

  const normalized = normalizeBodyAndHeaders(draft, { strictJson: true });

  const files: CaseFileLike[] = [];
  if (draft.bodyMode === 'form-data') {
    for (const row of draft.formFiles) {
      if (!row.enabled || row.fieldType !== 'file') continue;
      const field = row.key.trim() || 'file';
      if (row.file) {
        const content_base64 = await readFileAsBase64(row.file);
        files.push({
          field,
          filename: row.file.name,
          content_type: row.file.type || 'application/octet-stream',
          size: row.file.size,
          content_base64,
        });
      } else if (row.savedFile) {
        files.push({ ...row.savedFile, field });
      }
    }
  }

  const extractRules = draft.extractRules
    .filter((row) => row.name.trim() && row.expression.trim())
    .map((row) => ({
      name: row.name.trim(),
      source: row.source,
      expression: row.expression.trim(),
    }));

  const assertions = assertionsFromFormValues(draft.assertions);

  return {
    title,
    method: draft.method.toUpperCase(),
    url,
    description: draft.description.trim() || undefined,
    group_path: draft.group_path.trim() || null,
    markers: draft.markers,
    headers: normalized.headers,
    params: normalized.params,
    body: normalized.body ?? null,
    graphql_query: normalized.graphql_query,
    files,
    extract_rules: extractRules,
    assertions,
    project_id: projectId ?? undefined,
    timeout: draft.timeout,
    retry_count: draft.retryCount,
    retry_interval: draft.retryInterval,
    pre_script: draft.preScript || undefined,
    post_script: draft.postScript || undefined,
    color_tag: draft.color_tag,
  };
}

export interface BuiltExecutePayload {
  request: ExecuteRequest;
  hasMultipartFiles: boolean;
  fileList: File[];
  fileFields: string[];
}

export function draftToExecuteRequest(
  draft: RequestDraft,
  extraVariables: Record<string, unknown>,
  envId?: string | null,
  projectId?: string | null,
  cookies?: SessionCookieItem[]
): BuiltExecutePayload {
  const url = draft.url.trim();
  if (!url) {
    throw new Error('请填写请求 URL');
  }

  const normalized = normalizeBodyAndHeaders(draft, { strictJson: true });

  // 本页临时变量覆盖环境变量；Path 参数作为最高优先级临时变量注入
  const pageVars = rowsToRecord(draft.pageVariables ?? [], 'string');
  const pathVars: Record<string, string> = {};
  for (const [key, value] of Object.entries(draft.pathParams)) {
    if (key.trim() && value.trim()) {
      pathVars[key.trim()] = value.trim();
    }
  }

  const variables: Record<string, unknown> = {
    ...extraVariables,
    ...pageVars,
    ...pathVars,
  };

  const fileList: File[] = [];
  const fileFields: string[] = [];
  const savedFiles: CaseFileLike[] = [];
  if (draft.bodyMode === 'form-data') {
    for (const row of draft.formFiles) {
      if (!row.enabled || row.fieldType !== 'file') continue;
      const field = row.key.trim() || 'file';
      if (row.file) {
        fileList.push(row.file);
        fileFields.push(field);
      } else if (row.savedFile) {
        savedFiles.push({ ...row.savedFile, field });
      }
    }
  }

  const preRequests = draft.preRequests
    .filter((item: PreRequestDraft) => item.enabled && item.url.trim())
    .map(({ id: _id, enabled: _enabled, ...rest }) => rest);

  const extractRules = draft.extractRules
    .filter((row) => row.name.trim() && row.expression.trim())
    .map((row) => ({
      name: row.name.trim(),
      source: row.source,
      expression: row.expression.trim(),
    }));

  const assertions = assertionsFromFormValues(draft.assertions);

  const request: ExecuteRequest = {
    method: draft.method.toUpperCase(),
    url,
    headers: normalized.headers,
    params: normalized.params,
    body: normalized.body,
    graphql_query: normalized.graphql_query,
    files: savedFiles.length > 0 ? savedFiles : undefined,
    extract_rules: extractRules,
    assertions,
    variables,
    timeout: draft.timeout,
    pre_requests: preRequests,
    cookies: cookies && cookies.length > 0 ? cookies : undefined,
    pre_script: draft.preScript || undefined,
    post_script: draft.postScript || undefined,
    retry_count: draft.retryCount,
    retry_interval: draft.retryInterval,
    project_id: projectId ?? undefined,
    environment_id: envId ?? undefined,
  };

  return {
    request,
    hasMultipartFiles: fileList.length > 0,
    fileList,
    fileFields,
  };
}

/** 轻量深比较（用于判断草稿是否与快照一致，忽略本地 File 引用与行 id 差异以外的内容） */
export function stripDraftForPersist(draft: RequestDraft): RequestDraft {
  return {
    ...draft,
    formFiles: draft.formFiles.map((row) => ({
      ...row,
      file: undefined,
      savedFile: row.savedFile
        ? {
            ...row.savedFile,
            content_base64: '',
            content: undefined,
          }
        : undefined,
    })),
  };
}

export function isDraftEqual(a: RequestDraft, b: RequestDraft): boolean {
  const clean = (draft: RequestDraft) => ({
    ...draft,
    headers: draft.headers.map(({ key, value, enabled }) => ({ key, value, enabled })),
    params: draft.params.map(({ key, value, enabled }) => ({ key, value, enabled })),
    formFiles: draft.formFiles.map((row) => ({
      key: row.key,
      value: row.value,
      fieldType: row.fieldType,
      enabled: row.enabled,
      fileName: row.file?.name ?? row.savedFile?.filename ?? null,
      fileSize: row.file?.size ?? row.savedFile?.size ?? null,
    })),
    assertions: draft.assertions.map(
      ({ assertion_type, expression, operator, expected_text, priority }) => ({
        assertion_type,
        expression,
        operator,
        expected_text,
        priority,
      })
    ),
    extractRules: draft.extractRules.map(({ name, source, expression }) => ({
      name,
      source,
      expression,
    })),
    preRequests: draft.preRequests.map(
      ({ name, method, url, headers, params, body, extract_rules, enabled }) => ({
        name,
        method,
        url,
        headers,
        params,
        body,
        extract_rules,
        enabled,
      })
    ),
  });
  return JSON.stringify(clean(a)) === JSON.stringify(clean(b));
}

export function buildPreviewRequestFromDraft(
  draft: RequestDraft,
  resolveVariable: (name: string) => string | undefined,
  envBaseUrl?: string
): {
  method: string;
  url: string;
  headers: Record<string, string>;
  params: Record<string, any>;
  body: unknown;
} {
  const normalized = normalizeBodyAndHeaders(draft, { strictJson: false });
  const render = (text: string) =>
    text.replace(/\{\{\s*(\w+)\s*\}\}/g, (match, name: string) => {
      if (draft.pathParams[name] !== undefined && draft.pathParams[name] !== '') {
        return draft.pathParams[name];
      }
      const val = resolveVariable(name);
      return val !== undefined ? val : match;
    });

  let url = render(draft.url.trim());
  if (url && !/^https?:\/\//i.test(url) && envBaseUrl) {
    url = `${envBaseUrl.replace(/\/+$/, '')}/${url.replace(/^\/+/, '')}`;
  }
  // 渲染路径变量 :id / {id}
  url = url.replace(/\/(?::([A-Za-z_]\w*)|\{([A-Za-z_]\w*)\})(?=\/|$|\?|#)/g, (match, c, b) => {
    const name = c || b;
    const val = draft.pathParams[name] || resolveVariable(name);
    return val ? `/${encodeURIComponent(val)}` : match;
  });

  const headers: Record<string, string> = {};
  for (const [k, v] of Object.entries(normalized.headers)) {
    headers[k] = render(String(v));
  }
  const params: Record<string, any> = {};
  for (const [k, v] of Object.entries(normalized.params)) {
    params[k] = typeof v === 'string' ? render(v) : v;
  }

  let body: unknown = normalized.body;
  if (typeof body === 'string') {
    body = render(body);
  } else if (body && typeof body === 'object') {
    try {
      body = JSON.parse(render(JSON.stringify(body)));
    } catch {
      body = render(JSON.stringify(body));
    }
  }
  if (normalized.graphql_query) {
    body = { query: normalized.graphql_query, variables: body ?? {} };
  }

  return {
    method: draft.method.toUpperCase(),
    url,
    headers,
    params,
    body,
  };
}
