import axios, {
  type AxiosError,
  type InternalAxiosRequestConfig,
} from 'axios';

interface ErrorPayload {
  message?: string;
  // FastAPI 校验错误时 detail 是数组（每条含 loc/msg/type）
  detail?: string | Array<{ msg?: string; loc?: Array<string | number> }> | Record<string, unknown>;
}

export function formatDetail(detail: ErrorPayload['detail']): string | null {
  if (!detail) return null;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    // 把 Pydantic 校验错误渲染成可读文本，避免出现 "[object Object]"
    const messages = detail
      .map((item) => {
        if (typeof item === 'string') return item;
        const field = Array.isArray(item?.loc)
          ? item.loc.filter((part) => part !== 'body' && part !== 'query').join('.')
          : '';
        const msg = item?.msg || '';
        return field && msg ? `${field}: ${msg}` : msg;
      })
      .filter(Boolean);
    return messages.length > 0 ? messages.join('；') : null;
  }
  try {
    return JSON.stringify(detail);
  } catch {
    return null;
  }
}

function extractErrorMessage(error: AxiosError<ErrorPayload>): string {
  return (
    error.response?.data?.message ||
    formatDetail(error.response?.data?.detail) ||
    error.message ||
    '请求失败'
  );
}

function isBlobLike(value: unknown): value is Blob {
  if (typeof Blob !== 'undefined' && value instanceof Blob) return true;
  return Object.prototype.toString.call(value) === '[object Blob]';
}

function readBlobAsText(blob: Blob): Promise<string> {
  if (typeof blob.text === 'function') {
    return blob.text();
  }
  if (typeof FileReader !== 'undefined') {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result ?? ''));
      reader.onerror = () => reject(reader.error ?? new Error('读取响应失败'));
      reader.readAsText(blob);
    });
  }
  return Promise.reject(new Error('无法读取 Blob 内容'));
}

async function extractErrorMessageAsync(
  error: AxiosError<ErrorPayload | Blob>
): Promise<string> {
  const data = error.response?.data;
  if (isBlobLike(data)) {
    try {
      const text = await readBlobAsText(data);
      try {
        const parsed = JSON.parse(text) as ErrorPayload;
        const msg = parsed?.message || formatDetail(parsed?.detail);
        if (msg) return msg;
      } catch {
        const trimmed = text.trim();
        if (trimmed && !trimmed.startsWith('<') && trimmed.length <= 300) {
          return trimmed;
        }
      }
    } catch {
      // Fall through to generic message
    }
    return error.message || '请求失败';
  }
  return extractErrorMessage(error as AxiosError<ErrorPayload>);
}

function isRequestCanceled(error: unknown): boolean {
  if (axios.isCancel(error)) return true;
  const err = error as { code?: string; name?: string } | null;
  return (
    err?.code === 'ERR_CANCELED' ||
    err?.name === 'CanceledError' ||
    err?.name === 'AbortError'
  );
}

function attachCommonHeaders(
  config: InternalAxiosRequestConfig
): InternalAxiosRequestConfig {
  const token = localStorage.getItem('access_token');
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  config.headers['X-Request-ID'] =
    crypto.randomUUID?.() || Math.random().toString(36);
  return config;
}

let isHandling401 = false;

export const apiClient = axios.create({
  baseURL: '/api/v1',
  timeout: 30000,
  headers: { 'Content-Type': 'application/json' },
});

apiClient.interceptors.request.use(attachCommonHeaders);
apiClient.interceptors.response.use(
  (response) => response.data,
  async (error: AxiosError<ErrorPayload | Blob>) => {
    if (isRequestCanceled(error)) {
      return Promise.reject(error);
    }
    const status = error.response?.status;
    if (status === 401) {
      localStorage.removeItem('access_token');
      if (!isHandling401 && window.location.pathname !== '/login') {
        isHandling401 = true;
        window.location.href = '/login';
        window.setTimeout(() => {
          isHandling401 = false;
        }, 1000);
      }
      return Promise.reject(new Error('登录已过期，请重新登录'));
    }
    if (status === 403) {
      return Promise.reject(new Error(await extractErrorMessageAsync(error)));
    }
    if (status === 429) {
      return Promise.reject(new Error('请求过于频繁，请稍后重试'));
    }
    return Promise.reject(new Error(await extractErrorMessageAsync(error)));
  }
);

export const authClient = axios.create({
  baseURL: '/api/v1',
  timeout: 30000,
  headers: { 'Content-Type': 'application/json' },
});

authClient.interceptors.request.use(attachCommonHeaders);
authClient.interceptors.response.use(
  (response) => response.data,
  async (error: AxiosError<ErrorPayload | Blob>) => {
    if (isRequestCanceled(error)) {
      return Promise.reject(error);
    }
    return Promise.reject(new Error(await extractErrorMessageAsync(error)));
  }
);
