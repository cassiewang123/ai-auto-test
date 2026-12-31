import { describe, expect, it } from 'vitest';
import { buildMockUrl } from '../pages/MockServicePage';

describe('buildMockUrl (P2-10)', () => {
  it('builds a publicly reachable backend /api/v1/mock/ URL instead of frontend CRUD path', () => {
    const url = buildMockUrl('/orders/ping');
    expect(url).toBe('http://localhost:3000/api/v1/mock/orders/ping');
    expect(url).not.toContain('/mock-service');
  });

  it('resolves URL from configured env base at build/runtime', () => {
    // 默认（未配置 VITE_API_BASE_URL）走当前源 + 公开 /api/v1/mock 前缀，
    // 由 Vite 代理（AIRETEST_API_TARGET）转发到后端，不再指向前端 5174 上不存在的 /api/v1/mock-service/mock。
    const url = buildMockUrl('api/users');
    expect(url).toMatch(/^http:\/\/localhost:3000\/api\/v1\/mock\/api\/users$/);
  });
});
