import { describe, expect, it } from 'vitest';
import { formatBodyForForm, isNonJsonContentType, validateJsonText } from './json';

describe('validateJsonText', () => {
  it('accepts all JSON value types while requiring an object when requested', () => {
    expect(validateJsonText('[1, 2, 3]', { expectedType: 'any' }).valid).toBe(true);
    expect(validateJsonText('[1, 2, 3]', { expectedType: 'object' })).toMatchObject({
      valid: false,
      error: '请输入 JSON 对象',
    });
    expect(validateJsonText('{"id": 1}', { expectedType: 'object' }).value).toEqual({
      id: 1,
    });
  });

  it('reports invalid JSON without throwing from the editor validation path', () => {
    const result = validateJsonText('{"id": }', { allowEmpty: false });

    expect(result.valid).toBe(false);
    expect(result.error).toContain('JSON 格式不正确');
  });
});

describe('isNonJsonContentType / formatBodyForForm', () => {
  it('detects text/plain and xml content types case-insensitively', () => {
    expect(isNonJsonContentType('{"Content-Type": "text/plain"}')).toBe(true);
    expect(isNonJsonContentType('{"content-type": "application/xml; charset=utf-8"}')).toBe(true);
    expect(isNonJsonContentType('{"Content-Type": "application/json"}')).toBe(false);
    expect(isNonJsonContentType('{"Content-Type": "application/x-www-form-urlencoded"}')).toBe(false);
    expect(isNonJsonContentType('{"Content-Type": "text/plain", bad')).toBe(false);
    expect(isNonJsonContentType('')).toBe(false);
  });

  it('keeps raw string body unquoted and formats objects', () => {
    expect(formatBodyForForm('SWGDIMAP_ADMIN')).toBe('SWGDIMAP_ADMIN');
    expect(formatBodyForForm({ name: 'test' })).toBe('{\n  "name": "test"\n}');
    expect(formatBodyForForm(null)).toBe('');
  });
});
