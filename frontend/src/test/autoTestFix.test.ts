import { describe, expect, it } from 'vitest';
import { stripMaskedPlaceholders, toFixItem } from '../pages/AutoTestPage';
import type { PlanItem } from '../features/auto-test/types';

function makePlan(overrides: Partial<PlanItem['param_audit']> = {}): PlanItem {
  return {
    case_id: 'c-login',
    title: '登录接口',
    method: 'POST',
    url: '/api/login',
    generated_variables: {},
    path_values: {},
    unresolved_variables: [],
    write_like: true,
    runnable: true,
    param_audit: {
      status: 'mismatch',
      error_count: 1,
      warning_count: 0,
      data_enriched: true,
      issues: [],
      field_diffs: [],
      original_request: {
        method: 'POST',
        params: { token: '****', page: '1' },
        body: {
          username: 'alice',
          password: '****',
          client_token: '****',
          extra: 'bad',
          nested: { api_secret: '****', flag: false },
        },
      },
      corrected_request: {
        method: 'POST',
        params: { token: '****', page: '2' },
        body: {
          username: 'alice',
          password: '****',
          client_token: '****',
          extra: 3,
          nested: { api_secret: '****', flag: true },
        },
      },
      ...overrides,
    },
  };
}

describe('AutoTest masked placeholder protection (P0-02)', () => {
  it('strips masked dict keys and replaces masked list items without emitting ****', () => {
    const res = stripMaskedPlaceholders({
      password: '****',
      nested: { client_token: '****', ok: 1 },
      list: ['keep', '****', { secret: '****', name: 'x' }],
    });
    expect(res.value).toEqual({
      nested: { ok: 1 },
      list: ['keep', null, { name: 'x' }],
    });
    expect(JSON.stringify(res.value)).not.toContain('****');
    expect(res.maskedPaths).toEqual([
      'password',
      'nested.client_token',
      'list.1',
      'list.2.secret',
    ]);
  });

  it('toFixItem omits **** from wire payload and records preserved paths', () => {
    const fix = toFixItem(makePlan());
    expect(fix).not.toBeNull();
    expect(JSON.stringify(fix)).not.toContain('****');
    expect(fix?.params).toEqual({ page: '2' });
    expect(fix?.preserved_param_keys).toEqual(['token']);
    expect(fix?.body).toEqual({
      username: 'alice',
      extra: 3,
      nested: { flag: true },
    });
    expect(fix?.update_body).toBe(true);
    expect(fix?.preserved_body_paths).toEqual([
      'password',
      'client_token',
      'nested.api_secret',
    ]);
  });

  it('toFixItem returns null when only masked fields exist and nothing else changed', () => {
    const plan = makePlan({
      corrected_request: {
        method: 'POST',
        params: { token: '****', page: '1' },
        body: {
          username: 'alice',
          password: '****',
          client_token: '****',
          extra: 'bad',
          nested: { api_secret: '****', flag: false },
        },
      },
    });
    expect(toFixItem(plan)).toBeNull();
  });
});
