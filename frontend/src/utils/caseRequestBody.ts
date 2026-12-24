/**
 * 接口编辑弹窗（Postman 风格）的请求体 / 认证 / cURL 表单转换纯函数。
 *
 * 不依赖 axios 或浏览器 DOM，保证保存（保存到用例）与调试发送（立即执行）
 * 使用完全一致的 payload 组装逻辑，也便于单元测试。
 */
import { formatBodyForForm, parseJsonText } from './json';
import { parseUrlEncodedBody, toCurl, type ParsedCurl } from './tools/curl';

export type CaseBodyMode =
  | 'none'
  | 'form-data'
  | 'x-www-form-urlencoded'
  | 'raw'
  | 'graphql';

export type CaseRawLanguage = 'json' | 'text' | 'javascript' | 'xml' | 'html';

export type CaseAuthType = 'none' | 'bearer' | 'oauth2' | 'api_key' | 'basic';

export interface CaseBodyState {
  bodyMode: CaseBodyMode;
  rawLanguage: CaseRawLanguage;
  /** raw 模式的请求体文本（JSON 原文或纯文本/XML/HTML 等） */
  body: string;
  /** form-data 文本字段 / x-www-form-urlencoded 字段的 JSON 对象文本 */
  formBody: string;
  graphqlQuery: string;
  graphqlVariables: string;
}

export interface CaseAuthState {
  authType: CaseAuthType;
  authToken: string;
  authApiKeyName: string;
  authApiKeyValue: string;
  authApiKeyIn: 'header' | 'query';
  authUsername: string;
  authPassword: string;
}

export const CASE_BODY_MODE_OPTIONS: Array<{ label: string; value: CaseBodyMode }> = [
  { label: 'none', value: 'none' },
  { label: 'form-data', value: 'form-data' },
  { label: 'x-www-form-urlencoded', value: 'x-www-form-urlencoded' },
  { label: 'raw', value: 'raw' },
  { label: 'GraphQL', value: 'graphql' },
];

export const RAW_LANGUAGE_OPTIONS: Array<{ label: string; value: CaseRawLanguage }> = [
  { label: 'JSON', value: 'json' },
  { label: 'Text', value: 'text' },
  { label: 'JavaScript', value: 'javascript' },
  { label: 'XML', value: 'xml' },
  { label: 'HTML', value: 'html' },
];

export const RAW_LANGUAGE_CONTENT_TYPE: Record<CaseRawLanguage, string> = {
  json: 'application/json',
  text: 'text/plain',
  javascript: 'application/javascript',
  xml: 'application/xml',
  html: 'text/html',
};

export interface CaseFileLike {
  field: string;
  filename: string;
  content_type: string;
  size?: number;
  content_base64: string;
  content?: string;
}

export interface BuildCasePayloadInput extends CaseBodyState, CaseAuthState {
  headers?: string;
  params?: string;
  files?: CaseFileLike[];
}

export interface BuiltCasePayload {
  headers: Record<string, string>;
  params: Record<string, unknown>;
  body: unknown;
  graphql_query: string | null;
  files: CaseFileLike[];
}

export type CaseTabKey = 'params' | 'headers' | 'body' | 'auth' | 'scripts' | 'tests';

export type BuildCasePayloadResult =
  | { ok: true; value: BuiltCasePayload }
  | { ok: false; message: string; tabKey: CaseTabKey };

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
}

function safeParseJsonObject(text?: string | null): Record<string, unknown> | null {
  const trimmed = text?.trim();
  if (!trimmed) return {};
  try {
    const parsed = JSON.parse(trimmed);
    return isPlainObject(parsed) ? parsed : null;
  } catch {
    return null;
  }
}

/** 大小写不敏感地读取 Content-Type（返回小写值便于判断）。 */
export function readContentType(headers?: Record<string, unknown> | null): string {
  if (!headers) return '';
  for (const [key, value] of Object.entries(headers)) {
    if (key.toLowerCase() === 'content-type') {
      return String(value ?? '').toLowerCase();
    }
  }
  return '';
}

/** 切换 Body 类型时同步更新 Headers 里的 Content-Type（保留其他 Header 不变）。 */
export function applyBodyModeContentType(
  headersText: string | undefined,
  bodyMode: CaseBodyMode,
  rawLanguage: CaseRawLanguage = 'json'
): string {
  if (bodyMode === 'none') return headersText ?? '';
  const parsed = safeParseJsonObject(headersText);
  if (!parsed) {
    // 用户正在手改 JSON 且暂时不合法时不覆盖其输入
    return headersText ?? '';
  }
  const next: Record<string, string> = {};
  for (const [key, value] of Object.entries(parsed)) {
    if (key.toLowerCase() === 'content-type') continue;
    next[key] = typeof value === 'string' ? value : String(value ?? '');
  }
  if (bodyMode === 'form-data') {
    // 实际发送时由 request_builder 移除该头，交给 httpx 生成带 boundary 的头
    next['Content-Type'] = 'multipart/form-data';
  } else if (bodyMode === 'x-www-form-urlencoded') {
    next['Content-Type'] = 'application/x-www-form-urlencoded';
  } else if (bodyMode === 'raw') {
    next['Content-Type'] = RAW_LANGUAGE_CONTENT_TYPE[rawLanguage];
  } else if (bodyMode === 'graphql') {
    next['Content-Type'] = 'application/json';
  }
  return JSON.stringify(next, null, 2);
}

function bodyToFormJson(body: unknown): string {
  if (isPlainObject(body)) return JSON.stringify(body, null, 2);
  if (typeof body === 'string' && body.trim()) {
    const jsonObj = safeParseJsonObject(body);
    if (jsonObj) return JSON.stringify(jsonObj, null, 2);
    const kv = parseUrlEncodedBody(body);
    if (kv) return JSON.stringify(kv, null, 2);
  }
  return '{}';
}

function bodyToUrlEncodedFormJson(body: unknown): string {
  if (typeof body === 'string' && body.trim() && !body.trim().startsWith('{')) {
    const kv = parseUrlEncodedBody(body);
    if (kv) return JSON.stringify(kv, null, 2);
  }
  return bodyToFormJson(body);
}

export function emptyAuthState(): CaseAuthState {
  return {
    authType: 'none',
    authToken: '',
    authApiKeyName: '',
    authApiKeyValue: '',
    authApiKeyIn: 'header',
    authUsername: '',
    authPassword: '',
  };
}

function decodeBase64Utf8(base64: string): string {
  const binary = atob(base64);
  const bytes = Uint8Array.from(binary, (ch) => ch.charCodeAt(0));
  return new TextDecoder().decode(bytes);
}

function encodeBase64Utf8(text: string): string {
  const bytes = new TextEncoder().encode(text);
  let binary = '';
  bytes.forEach((b) => {
    binary += String.fromCharCode(b);
  });
  return btoa(binary);
}

/** 从已有 Headers 推断认证配置（Bearer / Basic 可直接回填到 Auth 页签）。 */
export function inferAuthStateFromHeaders(
  headers?: Record<string, unknown> | null
): CaseAuthState {
  const state = emptyAuthState();
  if (!headers) return state;
  let authorization: unknown;
  for (const [key, value] of Object.entries(headers)) {
    if (key.toLowerCase() === 'authorization') {
      authorization = value;
      break;
    }
  }
  if (typeof authorization !== 'string') return state;
  const trimmed = authorization.trim();
  if (/^bearer\s+/i.test(trimmed)) {
    state.authType = 'bearer';
    state.authToken = trimmed.replace(/^bearer\s+/i, '').trim();
    return state;
  }
  if (/^basic\s+/i.test(trimmed)) {
    try {
      const decoded = decodeBase64Utf8(trimmed.replace(/^basic\s+/i, '').trim());
      const separator = decoded.indexOf(':');
      state.authType = 'basic';
      state.authUsername = separator === -1 ? decoded : decoded.slice(0, separator);
      state.authPassword = separator === -1 ? '' : decoded.slice(separator + 1);
    } catch {
      return emptyAuthState();
    }
  }
  return state;
}

/** 将 Auth 页签配置合并进 headers / params（UTF-8 安全的 Basic Base64）。 */
export function applyCaseAuth(
  auth: CaseAuthState,
  headers: Record<string, string>,
  params: Record<string, unknown>
): { headers: Record<string, string>; params: Record<string, unknown> } {
  const mergedHeaders = { ...headers };
  const mergedParams = { ...params };
  switch (auth.authType) {
    case 'bearer':
    case 'oauth2':
      if (auth.authToken) {
        mergedHeaders['Authorization'] = `Bearer ${auth.authToken}`;
      }
      break;
    case 'api_key':
      if (auth.authApiKeyName && auth.authApiKeyValue) {
        if (auth.authApiKeyIn === 'query') {
          mergedParams[auth.authApiKeyName] = auth.authApiKeyValue;
        } else {
          mergedHeaders[auth.authApiKeyName] = auth.authApiKeyValue;
        }
      }
      break;
    case 'basic':
      if (auth.authUsername !== undefined && auth.authPassword !== undefined) {
        mergedHeaders['Authorization'] = `Basic ${encodeBase64Utf8(
          `${auth.authUsername}:${auth.authPassword}`
        )}`;
      }
      break;
    default:
      break;
  }
  return { headers: mergedHeaders, params: mergedParams };
}

/** 从已有用例数据推断 Body 类型与各编辑器内容（切换类型时各自内容互不覆盖）。 */
export function inferCaseBodyState(record: {
  body?: unknown;
  headers?: Record<string, unknown> | null;
  files?: unknown[] | null;
  graphql_query?: string | null;
}): CaseBodyState {
  const base: CaseBodyState = {
    bodyMode: 'none',
    rawLanguage: 'json',
    body: '',
    formBody: '{}',
    graphqlQuery: '',
    graphqlVariables: '{}',
  };
  const query = (record.graphql_query || '').trim();
  if (query) {
    return {
      ...base,
      bodyMode: 'graphql',
      graphqlQuery: record.graphql_query || '',
      graphqlVariables: formatBodyForForm(record.body) || '{}',
    };
  }

  const contentType = readContentType(record.headers);
  if ((record.files && record.files.length > 0) || contentType.startsWith('multipart/form-data')) {
    return { ...base, bodyMode: 'form-data', formBody: bodyToFormJson(record.body) };
  }
  if (contentType.includes('x-www-form-urlencoded')) {
    return {
      ...base,
      bodyMode: 'x-www-form-urlencoded',
      formBody: bodyToUrlEncodedFormJson(record.body),
    };
  }

  const { body } = record;
  if (body === null || body === undefined || body === '') {
    return base;
  }

  let rawLanguage: CaseRawLanguage = 'json';
  if (contentType.includes('xml')) rawLanguage = 'xml';
  else if (contentType.includes('javascript')) rawLanguage = 'javascript';
  else if (contentType.includes('html')) rawLanguage = 'html';
  else if (contentType.includes('json')) rawLanguage = 'json';
  else if (typeof body !== 'string') rawLanguage = 'json';
  else if (contentType.startsWith('text/plain')) rawLanguage = 'text';
  else {
    try {
      JSON.parse(body);
      rawLanguage = 'json';
    } catch {
      rawLanguage = 'text';
    }
  }
  return { ...base, bodyMode: 'raw', rawLanguage, body: formatBodyForForm(body) };
}

/** 统计 JSON 对象文本的键数（用于 Params / Headers 页签角标）。 */
export function countJsonObjectEntries(text?: string | null): number {
  const parsed = safeParseJsonObject(text);
  return parsed ? Object.keys(parsed).length : 0;
}

/** 把 params 拼回 URL 的 query 部分（保留 {{var}} 花括号不被转义、保留 #hash）。 */
export function mergeParamsIntoUrl(url: string, paramsText?: string | null): string {
  const rawUrl = url || '';
  const hashIndex = rawUrl.indexOf('#');
  const hash = hashIndex >= 0 ? rawUrl.slice(hashIndex) : '';
  const withoutHash = hashIndex >= 0 ? rawUrl.slice(0, hashIndex) : rawUrl;
  const qIndex = withoutHash.indexOf('?');
  const base = qIndex >= 0 ? withoutHash.slice(0, qIndex) : withoutHash;

  const params = safeParseJsonObject(paramsText);
  if (!params) return rawUrl;
  const pairs: string[] = [];
  for (const [key, value] of Object.entries(params)) {
    if (!key) continue;
    const rawValue =
      typeof value === 'string'
        ? value
        : value === null || value === undefined
          ? ''
          : typeof value === 'object'
            ? JSON.stringify(value)
            : String(value);
    const encode = (s: string) =>
      encodeURIComponent(s).replace(/%7B/gi, '{').replace(/%7D/gi, '}');
    pairs.push(`${encode(key)}=${encode(rawValue)}`);
  }
  if (!pairs.length) return `${base}${hash}`;
  return `${base}?${pairs.join('&')}${hash}`;
}

/** 从 URL 提取 query 参数为对象（不破坏 {{var}} 模板变量）。 */
export function extractUrlParamsObject(url: string): Record<string, string> {
  const rawUrl = url || '';
  const hashIndex = rawUrl.indexOf('#');
  const withoutHash = hashIndex >= 0 ? rawUrl.slice(0, hashIndex) : rawUrl;
  const qIndex = withoutHash.indexOf('?');
  if (qIndex < 0 || qIndex === withoutHash.length - 1) return {};
  const query = withoutHash.slice(qIndex + 1);
  const result: Record<string, string> = {};
  const decode = (s: string) => {
    const normalized = s.replace(/\+/g, ' ');
    try {
      return decodeURIComponent(normalized);
    } catch {
      return normalized;
    }
  };
  for (const pair of query.split('&')) {
    if (!pair) continue;
    const eq = pair.indexOf('=');
    const key = decode(eq === -1 ? pair : pair.slice(0, eq));
    const value = decode(eq === -1 ? '' : pair.slice(eq + 1));
    if (key) result[key] = value;
  }
  return result;
}

/** 去掉 URL 中的 query 部分（保留路径与 #hash），与 Params 页签配合使用。 */
export function stripUrlQuery(url: string): string {
  const hashIndex = url.indexOf('#');
  const hash = hashIndex >= 0 ? url.slice(hashIndex) : '';
  const withoutHash = hashIndex >= 0 ? url.slice(0, hashIndex) : url;
  const qIndex = withoutHash.indexOf('?');
  return `${qIndex >= 0 ? withoutHash.slice(0, qIndex) : withoutHash}${hash}`;
}

/**
 * 组装发送 / 保存共用的请求定义。
 * - headers / params / body / formBody / graphqlVariables 解析失败时返回 tabKey 供弹窗自动跳转。
 * - Auth 合并进 headers / params，保证保存后的用例在批量执行、测试计划中也带同样认证。
 */
export function buildCaseRequestPayload(input: BuildCasePayloadInput): BuildCasePayloadResult {
  let rawHeaders: unknown;
  try {
    rawHeaders = parseJsonText(input.headers, 'Headers', { expectedType: 'object' });
  } catch (error: any) {
    return { ok: false, message: error.message, tabKey: 'headers' };
  }
  let rawParams: unknown;
  try {
    rawParams = parseJsonText(input.params, 'Query Params', { expectedType: 'object' });
  } catch (error: any) {
    return { ok: false, message: error.message, tabKey: 'params' };
  }

  const headers: Record<string, string> = {};
  for (const [key, value] of Object.entries((rawHeaders as Record<string, unknown>) || {})) {
    if (value === undefined || value === null) continue;
    headers[key] = typeof value === 'string' ? value : String(value);
  }
  const params: Record<string, unknown> = { ...((rawParams as Record<string, unknown>) || {}) };

  // 按当前 Body 模式规范 Content-Type
  const normalizedHeadersText = applyBodyModeContentType(
    JSON.stringify(headers),
    input.bodyMode,
    input.rawLanguage
  );
  const normalizedHeaders = (safeParseJsonObject(normalizedHeadersText) || {}) as Record<
    string,
    string
  >;

  let body: unknown = null;
  let graphqlQuery: string | null = null;
  const files = input.bodyMode === 'form-data' ? input.files || [] : [];

  if (input.bodyMode === 'form-data') {
    try {
      body = input.formBody?.trim()
        ? parseJsonText(input.formBody, 'form-data 字段', { expectedType: 'object' })
        : {};
    } catch (error: any) {
      return { ok: false, message: error.message, tabKey: 'body' };
    }
  } else if (input.bodyMode === 'x-www-form-urlencoded') {
    try {
      const formObj = input.formBody?.trim()
        ? (parseJsonText(input.formBody, 'x-www-form-urlencoded 参数', {
            expectedType: 'object',
          }) as Record<string, unknown>)
        : {};
      body = Object.keys(formObj).length > 0 ? formObj : null;
    } catch (error: any) {
      return { ok: false, message: error.message, tabKey: 'body' };
    }
  } else if (input.bodyMode === 'raw') {
    if (input.rawLanguage === 'json') {
      try {
        body = input.body?.trim()
          ? parseJsonText(input.body, 'Body JSON')
          : null;
      } catch (error: any) {
        return { ok: false, message: error.message, tabKey: 'body' };
      }
    } else {
      body = input.body || null;
    }
  } else if (input.bodyMode === 'graphql') {
    const query = (input.graphqlQuery || '').trim();
    if (!query) {
      return { ok: false, message: '请填写 GraphQL Query', tabKey: 'body' };
    }
    try {
      body = input.graphqlVariables?.trim()
        ? parseJsonText(input.graphqlVariables, 'GraphQL Variables', { expectedType: 'object' })
        : {};
    } catch (error: any) {
      return { ok: false, message: error.message, tabKey: 'body' };
    }
    graphqlQuery = query;
  }

  const applied = applyCaseAuth(input, normalizedHeaders, params);
  return {
    ok: true,
    value: {
      headers: applied.headers,
      params: applied.params,
      body,
      graphql_query: graphqlQuery,
      files,
    },
  };
}

/** 从当前请求配置生成可直接执行的 cURL 文本。 */
export function buildCaseCurlText(
  method: string,
  url: string,
  payload: Pick<BuiltCasePayload, 'headers' | 'params' | 'body'> & {
    graphql_query?: string | null;
  }
): string {
  const body =
    payload.graphql_query != null
      ? { query: payload.graphql_query, variables: payload.body || {} }
      : payload.body;
  return toCurl({
    method,
    url,
    headers: payload.headers,
    params: payload.params,
    body,
  });
}

/** 将 parseCurl 的结果映射为弹窗表单字段（含 URL query 拆入 Params、-u 转 Auth、-d 推断 Body 类型）。 */
export function mapParsedCurlToCaseForm(parsed: ParsedCurl): {
  method: string;
  url: string;
  headers: string;
  params: string;
  bodyState: CaseBodyState;
  authState?: Partial<CaseAuthState>;
} {
  const urlParams = extractUrlParamsObject(parsed.url);
  const cleanUrl = stripUrlQuery(parsed.url);
  const headers: Record<string, string> = { ...(parsed.headers || {}) };
  const body = parsed.body;

  if (body !== undefined && typeof body === 'string' && !readContentType(headers)) {
    if (parseUrlEncodedBody(body)) {
      headers['Content-Type'] = 'application/x-www-form-urlencoded';
    } else if (body.trim().startsWith('<')) {
      headers['Content-Type'] = 'application/xml';
    } else {
      headers['Content-Type'] = 'text/plain';
    }
  }

  const bodyState = inferCaseBodyState({ body, headers, files: [] });
  const authState: Partial<CaseAuthState> = {};
  if (parsed.auth) {
    authState.authType = 'basic';
    authState.authUsername = parsed.auth.username;
    authState.authPassword = parsed.auth.password;
  }

  return {
    method: parsed.method || 'POST',
    url: cleanUrl,
    headers: JSON.stringify(headers, null, 2),
    params: JSON.stringify(urlParams, null, 2),
    bodyState,
    authState: Object.keys(authState).length ? authState : undefined,
  };
}
