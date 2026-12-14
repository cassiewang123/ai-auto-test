/**
 * 接口列表页「最近执行状态」着色与状态筛选的契约测试。
 *
 * 需求：调用成功的接口行显示绿色，失败的显示红色，刷新/重启后颜色不消失，
 * 并能按颜色（执行状态）筛选接口。
 *
 * 颜色不消失的前提是状态来自持久化的 call_history，而不是前端内存——
 * 因此这里同时守住：样式表里有状态配色、组件把状态拼进 className、
 * 筛选逻辑覆盖「未执行」这一分支。
 */
import { describe, expect, it } from 'vitest';

import css from '../styles/api-workspace.css?raw';
import page from '../pages/ApiListPage.tsx?raw';

describe('接口列表状态着色', () => {
  it('成功状态使用绿色底色与色条', () => {
    expect(css).toContain('.api-tree-case.is-passed');
    expect(css).toContain('#f6ffed');
    expect(css).toContain('#52c41a');
  });

  it('失败状态使用红色底色与色条', () => {
    expect(css).toContain('.api-tree-case.is-failed');
    expect(css).toContain('#fff1f0');
    expect(css).toContain('#ff4d4f');
  });

  it('错误与跳过状态也有区分色', () => {
    expect(css).toContain('.api-tree-case.is-error');
    expect(css).toContain('.api-tree-case.is-skipped');
  });

  it('选中态优先于状态底色，保证焦点可见', () => {
    expect(css).toContain('.ant-tree-treenode-selected');
  });

  it('树节点按最近执行状态附加 class', () => {
    expect(page).toContain('is-${status}');
  });

  it('状态摘要按用例拉取全量，避免刷新后丢色', () => {
    expect(page).toMatch(/recentSummary\(\{[\s\S]{0,200}limit:\s*500/);
  });
});

describe('按状态（颜色）筛选', () => {
  it('筛选控件提供全部/通过/失败/错误/跳过/未执行', () => {
    for (const token of ["'passed'", "'failed'", "'error'", "'skipped'", "'none'"]) {
      expect(page).toContain(token);
    }
  });

  it('筛选同时作用于表格与目录树（共用 filtered）', () => {
    expect(page).toContain('statusFilter');
    expect(page).toMatch(/if \(statusFilter\)/);
  });

  it('「未执行」筛选的是没有历史记录的接口', () => {
    expect(page).toMatch(/statusFilter === 'none'/);
    expect(page).toMatch(/if \(status\) return false/);
  });

  it('状态变化会重新筛选（依赖项包含状态来源）', () => {
    expect(page).toMatch(/statusFilter,\s*lastResults,\s*recentResults/);
  });
});

describe('手动颜色标记', () => {
  it('提供五种可选颜色', () => {
    for (const color of ['green', 'red', 'yellow', 'blue', 'gray']) {
      expect(page).toContain(`key: '${color}'`);
    }
  });

  it('手动标记优先于自动着色（互斥类名）', () => {
    // 有手动标记时使用 is-manual-<key>，不再叠加 is-<status>
    expect(page).toMatch(/is-manual-\$\{manual\}/);
    expect(page).toMatch(/const className = manual/);
  });

  it('可通过接口保存标记', () => {
    expect(page).toContain('handleSetColorTag');
    expect(page).toMatch(/testCaseApi\.update\(record\.id, \{ color_tag/);
  });

  it('清除标记后恢复自动着色', () => {
    expect(page).toContain('清除标记（恢复自动着色）');
  });

  it('样式表与组件类名一致，五种颜色都有样式', () => {
    for (const color of ['green', 'red', 'yellow', 'blue', 'gray']) {
      expect(css).toContain(`.api-tree-case.is-manual-${color}`);
    }
  });

  it('支持按手动颜色筛选', () => {
    expect(page).toContain("manual::");
    expect(page).toMatch(/statusFilter\.startsWith\('manual::'\)/);
  });
});
