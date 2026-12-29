import type { AssertionDraftRow, ExtractRuleDraftRow } from '../store/types';
import { createAssertionDraftRow, createExtractRuleDraftRow } from './draftMapper';

const SIMPLE_IDENTIFIER_RE = /^[A-Za-z_][A-Za-z0-9_]*$/;

/**
 * 将路径段数组转换为标准 JSONPath 表达式。
 * 例如 `['data', 'items', 0, 'user-name']` -> `$.data.items[0]['user-name']`
 */
export function buildJsonPath(segments: Array<string | number>): string {
  let path = '$';
  for (const seg of segments) {
    if (typeof seg === 'number') {
      path += `[${seg}]`;
    } else if (SIMPLE_IDENTIFIER_RE.test(seg)) {
      path += `.${seg}`;
    } else {
      const escaped = seg.replace(/\\/g, '\\\\').replace(/'/g, "\\'");
      path += `['${escaped}']`;
    }
  }
  return path;
}

/** 根据 JSON 节点路径和值生成默认响应断言行 */
export function buildAssertionFromNode(
  path: string,
  value: unknown
): AssertionDraftRow {
  if (value === null) {
    return createAssertionDraftRow({
      assertion_type: 'json_path',
      expression: path,
      operator: 'type',
      expected_text: 'null',
      priority: 'P1',
    });
  }
  if (typeof value === 'object') {
    return createAssertionDraftRow({
      assertion_type: 'json_path',
      expression: path,
      operator: 'type',
      expected_text: Array.isArray(value) ? 'array' : 'object',
      priority: 'P1',
    });
  }
  return createAssertionDraftRow({
    assertion_type: 'json_path',
    expression: path,
    operator: 'eq',
    expected_text: String(value),
    priority: 'P1',
  });
}

/** 根据 JSONPath 推导合适的变量名并生成提取规则行 */
export function buildExtractRuleFromNode(path: string): ExtractRuleDraftRow {
  const cleaned = path
    .replace(/\[\d+\]/g, '')
    .replace(/\['([^']+)'\]/g, '.$1')
    .replace(/^\$\.?/, '');
  const parts = cleaned.split('.').filter(Boolean);
  const rawName = parts[parts.length - 1] || 'extracted_var';
  const safeName = rawName.replace(/[^A-Za-z0-9_]/g, '_') || 'extracted_var';
  return createExtractRuleDraftRow({
    name: safeName,
    source: 'json_path',
    expression: path,
  });
}
