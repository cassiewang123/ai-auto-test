/**
 * 接口资产目录树「刷新页面时不展开」的契约测试。
 *
 * 需求：刷新页面时接口资产树保持折叠，不再一进页面就把全部分组/控制器展开。
 * 做法：去掉接口资产树上的 defaultExpandAll（只影响这棵树，不影响其它页面的目录树）。
 */
import { describe, expect, it } from 'vitest';

import page from '../pages/ApiListPage.tsx?raw';

describe('接口资产目录树刷新时不展开', () => {
  it('接口资产树不使用 defaultExpandAll', () => {
    const start = page.indexOf('className="api-asset-tree"');
    expect(start).toBeGreaterThan(-1);
    const block = page.slice(start, start + 300);
    expect(block).not.toContain('defaultExpandAll');
  });
});
