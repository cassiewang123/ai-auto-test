export type JsonExpectedType = 'any' | 'object' | 'array';

export interface JsonValidationResult {
  valid: boolean;
  value?: unknown;
  error?: string;
}

function expectedTypeLabel(expectedType: JsonExpectedType): string {
  if (expectedType === 'object') return 'JSON 对象';
  if (expectedType === 'array') return 'JSON 数组';
  return 'JSON';
}

function matchesExpectedType(value: unknown, expectedType: JsonExpectedType): boolean {
  if (expectedType === 'any') return true;
  if (expectedType === 'array') return Array.isArray(value);
  return Boolean(value) && !Array.isArray(value) && typeof value === 'object';
}

export function validateJsonText(
  text: string | undefined,
  options: {
    allowEmpty?: boolean;
    expectedType?: JsonExpectedType;
  } = {}
): JsonValidationResult {
  const value = text?.trim() ?? '';
  const allowEmpty = options.allowEmpty ?? true;
  const expectedType = options.expectedType ?? 'any';

  if (!value) {
    return allowEmpty
      ? { valid: true, value: undefined }
      : { valid: false, error: '请输入 JSON 内容' };
  }

  try {
    const parsed = JSON.parse(value) as unknown;
    if (!matchesExpectedType(parsed, expectedType)) {
      return {
        valid: false,
        error: `请输入 ${expectedTypeLabel(expectedType)}`,
      };
    }
    return { valid: true, value: parsed };
  } catch (error) {
    const detail = error instanceof Error ? error.message : 'JSON 解析失败';
    return { valid: false, error: `JSON 格式不正确：${detail}` };
  }
}

export function parseJsonText(
  text: string | undefined,
  label: string,
  options: {
    allowEmpty?: boolean;
    expectedType?: JsonExpectedType;
  } = {}
): unknown {
  const result = validateJsonText(text, options);
  if (!result.valid) {
    throw new Error(`${label}${result.error ? `：${result.error}` : ''}`);
  }
  return result.value;
}

export function formatJson(value: unknown, spacing = 2): string {
  return JSON.stringify(value, null, spacing);
}

/**
 * 判断 Headers 文本中的 Content-Type 是否为非 JSON 的文本类类型（如 text/plain、application/xml）。
 * Headers 尚未填好或 JSON 不合法时返回 false（此时不擅自切换模式）。
 */
export function isNonJsonContentType(headersText?: string): boolean {
  const raw = headersText?.trim();
  if (!raw) return false;
  try {
    const parsed = JSON.parse(raw) as unknown;
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return false;
    for (const [key, value] of Object.entries(parsed as Record<string, unknown>)) {
      if (key.toLowerCase() !== 'content-type') continue;
      const contentType = String(value ?? '').toLowerCase();
      return Boolean(
        contentType &&
          !contentType.includes('json') &&
          !contentType.includes('x-www-form-urlencoded') &&
          !contentType.includes('multipart/')
      );
    }
    return false;
  } catch {
    return false;
  }
}

/** 编辑表单回显请求体：字符串原样回显（不加引号），对象/数组格式化 JSON，空值显示为空串。 */
export function formatBodyForForm(body: unknown): string {
  if (body === null || body === undefined) return '';
  if (typeof body === 'string') return body;
  return formatJson(body);
}

export function compactJson(value: unknown): string {
  return JSON.stringify(value);
}

export function jsonFormValidator(
  label: string,
  options: {
    allowEmpty?: boolean;
    expectedType?: JsonExpectedType;
  } = {}
) {
  return async (_: unknown, value: string | undefined): Promise<void> => {
    const result = validateJsonText(value, options);
    if (!result.valid) {
      throw new Error(`${label}${result.error ? `：${result.error}` : ''}`);
    }
  };
}
