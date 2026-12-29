import { describe, expect, it } from 'vitest';
import {
  buildAssertionFromNode,
  buildExtractRuleFromNode,
  buildJsonPath,
} from '../utils/jsonPathPicker';

describe('jsonPathPicker', () => {
  it('builds valid JSONPath for nested identifiers, arrays, and special keys', () => {
    expect(buildJsonPath(['data', 'items', 0, 'user-name'])).toBe(
      "$.data.items[0]['user-name']"
    );
    expect(buildJsonPath([])).toBe('$');
  });

  it('generates eq assertions for primitives and type assertions for containers', () => {
    const a1 = buildAssertionFromNode('$.code', 0);
    expect(a1.operator).toBe('eq');
    expect(a1.expected_text).toBe('0');

    const a2 = buildAssertionFromNode('$.data.list', [1, 2]);
    expect(a2.operator).toBe('type');
    expect(a2.expected_text).toBe('array');

    const a3 = buildAssertionFromNode('$.error', null);
    expect(a3.operator).toBe('type');
    expect(a3.expected_text).toBe('null');
  });

  it('derives safe variable names from JSONPath', () => {
    const r = buildExtractRuleFromNode("$.data.items[0]['order-id']");
    expect(r.source).toBe('json_path');
    expect(r.name).toBe('order_id');
    expect(r.expression).toBe("$.data.items[0]['order-id']");
  });
});
