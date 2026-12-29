import { describe, expect, it } from 'vitest';
import type { TestCase } from '../../../types';
import {
  computeStatusCounts,
  normalizeColorTagKey,
  resolveCaseStatus,
} from '../utils/caseStatus';

function makeCase(id: string, color_tag: string | null = null): TestCase {
  return {
    id,
    title: id,
    method: 'GET',
    url: '/api',
    color_tag,
    markers: [],
    headers: {},
    params: {},
    extract_rules: [],
    retry_count: 0,
    retry_interval: 1,
    timeout: 60,
    is_active: true,
    sort_order: 0,
    created_at: '',
    updated_at: '',
  };
}

describe('caseStatus', () => {
  it('prioritizes manual color tags (both color keys and status names) over auto status', () => {
    expect(resolveCaseStatus('green', 'failed')).toBe('passed');
    expect(resolveCaseStatus('red', 'passed')).toBe('failed');
    expect(resolveCaseStatus('blue', 'failed')).toBe('resolved');
    expect(resolveCaseStatus('passed', 'error')).toBe('passed');
    expect(resolveCaseStatus(null, 'failed')).toBe('failed');
    expect(resolveCaseStatus(null, null)).toBe('none');
  });

  it('normalizes legacy status values into color tag keys', () => {
    expect(normalizeColorTagKey('passed')).toBe('green');
    expect(normalizeColorTagKey('blue')).toBe('blue');
    expect(normalizeColorTagKey(null)).toBe('');
  });

  it('computes accurate counts across statuses', () => {
    const cases = [
      makeCase('1', 'green'),
      makeCase('2', null),
      makeCase('3', 'blue'),
      makeCase('4', null),
    ];
    const counts = computeStatusCounts(cases, {
      '2': { status: 'failed', statusCode: 500, duration: 0.2, executedAt: '' },
    });
    expect(counts).toEqual({
      all: 4,
      passed: 1,
      failed: 1,
      error: 0,
      skipped: 0,
      resolved: 1,
      none: 1,
    });
  });
});
