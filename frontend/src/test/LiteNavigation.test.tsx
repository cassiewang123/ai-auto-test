import { describe, expect, it } from 'vitest';
import {
  allNavigationItems,
  findNavigationItemByPath,
  flattenLeafKeys,
  getNavigationItems,
  getOpenKeys,
  resolveAppMode,
  type NavigationItem,
} from '../components/navigation';

const rootKeys = (items: NavigationItem[]) => items.map((item) => item.key);

const findByKey = (items: NavigationItem[], key: string) =>
  items.find((item) => item.key === key);

describe('lite navigation', () => {
  it('defaults to lite mode unless full is explicitly configured', () => {
    expect(resolveAppMode(undefined)).toBe('lite');
    expect(resolveAppMode('lite')).toBe('lite');
    expect(resolveAppMode('unsupported')).toBe('lite');
    expect(resolveAppMode('full')).toBe('full');
    expect(resolveAppMode('FULL')).toBe('full');
  });

  it('keeps only the single-machine core menu in lite mode', () => {
    const liteItems = getNavigationItems('lite');

    expect(rootKeys(liteItems)).toEqual([
      '/dashboard',
      '/jobs',
      'api-test',
      'ui-test',
      'perf-test',
      '/reports',
      '/coverage',
      'requirement-test',
      'tools',
      '/scheduled-tasks',
      '/environments',
      '/variables',
      '/projects',
      '/history',
      '/ai',
    ]);
    expect(flattenLeafKeys(liteItems)).not.toContain('/quality-gates');
    expect(flattenLeafKeys(liteItems)).not.toContain('/defects');
    expect(flattenLeafKeys(liteItems)).not.toContain('/ai-ops');
    expect(rootKeys(liteItems)).not.toContain('knowledge');
    expect(rootKeys(liteItems)).not.toContain('system');
  });

  it('preserves every API, UI and performance child entry in lite mode', () => {
    const liteItems = getNavigationItems('lite');
    const fullItems = getNavigationItems('full');

    for (const groupKey of ['api-test', 'ui-test', 'perf-test']) {
      expect(findByKey(liteItems, groupKey)?.children?.map((item) => item.key))
        .toEqual(findByKey(fullItems, groupKey)?.children?.map((item) => item.key));
    }
  });

  it('keeps the complete existing menu in full mode', () => {
    const fullItems = getNavigationItems('full');

    expect(fullItems).toBe(allNavigationItems);
    expect(rootKeys(fullItems)).toContain('knowledge');
    expect(rootKeys(fullItems)).toContain('system');
    expect(flattenLeafKeys(fullItems)).toEqual([
      '/dashboard',
      '/jobs',
      '/api-workbench',
      '/import',
      '/api-list',
      '/quick-test',
      '/test-cases',
      '/api-case-generation',
      '/api-case-management',
      '/api-assets',
      '/test-plans',
      '/auto-test',
      '/test-data',
      '/mock-service',
      '/contracts',
      '/workflows',
      '/ui-test-cases',
      '/ui-test-suites',
      '/step-library',
      '/ui-elements',
      '/ui-test-records',
      '/ui-test-logs',
      '/perf-tests',
      '/perf-reports',
      '/perf-dashboard',
      '/reports',
      '/coverage',
      '/requirements',
      '/knowledge-bases',
      '/ai-case-generation',
      '/functional-test-cases',
      '/tools/format-compare',
      '/tools/text-convert',
      '/tools/data-log',
      '/tools/server-console',
      '/quality-gates',
      '/defects',
      '/scheduled-tasks',
      '/environments',
      '/variables',
      '/projects',
      '/history',
      '/ai',
      '/ai-ops',
      '/knowledge/defects',
      '/knowledge/rules',
      '/knowledge/interfaces',
      '/users',
      '/roles',
      '/api-tokens',
      '/ci-cd',
      '/notifications',
      '/audit-logs',
    ]);
  });

  it('resolves titles and parent groups from the complete route metadata', () => {
    expect(
      findNavigationItemByPath(allNavigationItems, '/quality-gates')?.label
    ).toBe('质量门禁');
    expect(
      findNavigationItemByPath(allNavigationItems, '/knowledge/interfaces/detail')
        ?.label
    ).toBe('接口知识库');
    expect(
      findNavigationItemByPath(allNavigationItems, '/users')?.label
    ).toBe('用户管理');
    expect(
      findNavigationItemByPath(allNavigationItems, '/tools/format-compare')
        ?.label
    ).toBe('格式化与对比');
    expect(
      findNavigationItemByPath(allNavigationItems, '/tools/text-convert')
        ?.label
    ).toBe('文本与转换');
    expect(
      findNavigationItemByPath(allNavigationItems, '/tools/data-log')?.label
    ).toBe('造数与日志');
    expect(
      findNavigationItemByPath(allNavigationItems, '/tools/server-console')
        ?.label
    ).toBe('服务器连接');
    expect(findNavigationItemByPath(allNavigationItems, '/contracts')?.label).toBe(
      '契约测试'
    );
    expect(findNavigationItemByPath(allNavigationItems, '/workflows')?.label).toBe(
      '工作流'
    );
    expect(getOpenKeys(allNavigationItems, '/contracts')).toEqual(['api-test']);
    expect(getOpenKeys(allNavigationItems, '/import')).toEqual(['api-test']);
    expect(getOpenKeys(allNavigationItems, '/test-data')).toEqual(['api-test']);
    expect(getOpenKeys(allNavigationItems, '/tools/text-convert')).toEqual(['tools']);
    expect(getOpenKeys(allNavigationItems, '/knowledge/rules')).toEqual([
      'knowledge',
    ]);
    expect(findNavigationItemByPath(allNavigationItems, '/missing')).toBeUndefined();
  });

  it('retains stable menu test ids after filtering', () => {
    const liteItems = getNavigationItems('lite');

    expect(findByKey(liteItems, '/dashboard')?.['data-testid']).toBe(
      'menu-dashboard'
    );
    expect(findByKey(liteItems, 'api-test')?.['data-testid']).toBe(
      'menu-api-test'
    );
    expect(
      findByKey(liteItems, 'api-test')?.children?.[0]?.['data-testid']
    ).toBe('menu-api-workbench');
  });
});
