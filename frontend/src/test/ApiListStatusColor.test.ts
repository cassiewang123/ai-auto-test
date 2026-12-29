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
    expect(css).toContain('.api-tree-case.is-resolved');
  });

  it('选中态优先于状态底色，保证焦点可见', () => {
    expect(css).toContain('.ant-tree-treenode-selected');
  });

  it('树节点按最近执行状态附加 class', () => {
    expect(page).toContain('is-${status}');
  });

  it('状态摘要分页拉取全量（带 offset 翻页），避免超过单页上限后刷新丢色', () => {
    expect(page).toMatch(/recentSummary\(\{[\s\S]{0,200}limit:\s*pageSize/);
    expect(page).toMatch(/offset:\s*pageIndex\s*\*\s*pageSize/);
    expect(page).toMatch(/for \(let pageIndex = 0;/);
  });
});

describe('按状态（颜色）筛选', () => {
  it('筛选控件支持多选并提供通过/失败/错误/跳过/未执行', () => {
    expect(page).toContain('mode="multiple"');
    expect(page).toContain('useState<string[]>([])');
    for (const token of ["'passed'", "'failed'", "'error'", "'skipped'", "'none'"]) {
      expect(page).toContain(token);
    }
  });

  it('筛选同时作用于表格与目录树（共用 filtered），命中任一已选状态即保留', () => {
    expect(page).toContain('statusFilter');
    expect(page).toMatch(/if \(statusFilter\.length > 0\)/);
    expect(page).toContain('statusFilter.includes(status)');
  });

  it('「未执行」归入 none 状态参与多选匹配', () => {
    expect(page).toMatch(/\|\| 'none'/);
  });

  it('状态变化会重新筛选（依赖项包含状态来源）', () => {
    expect(page).toMatch(/statusFilter,\s*lastResults,\s*recentResults/);
  });
});

describe('手动颜色即状态', () => {
  it('四种颜色分别对应执行状态', () => {
    for (const pair of [
      ["key: 'green'", "status: 'passed'"],
      ["key: 'red'", "status: 'failed'"],
      ["key: 'yellow'", "status: 'error'"],
      ["key: 'gray'", "status: 'skipped'"],
      ["key: 'blue'", "status: 'resolved'"],
    ]) {
      expect(page).toContain(pair[0]);
      expect(page).toContain(pair[1]);
    }
  });

  it('手动颜色覆盖自动状态，筛选与着色共用同一结果', () => {
    expect(page).toContain('function resolveCaseStatus');
    // 筛选和计数都必须经过 resolveCaseStatus
    expect(page).toMatch(/const status = resolveCaseStatus\(/);
    expect(page).toMatch(/resolveCaseStatus\(\s*c\.color_tag/);
  });

  it('不再存在与状态并行的独立"标记"筛选维度', () => {
    // 曾经用 manual:: 前缀把标记和状态分成两套，导致选"失败"出现绿色行
    expect(page).not.toContain("'manual::'");
  });

  it('树节点使用统一的状态类名（颜色即状态）', () => {
    expect(page).toMatch(/const className = `api-tree-case\$\{/);
  });

  it('可通过接口保存颜色', () => {
    expect(page).toContain('handleSetColorTag');
    expect(page).toMatch(/testCaseApi\.update\(record\.id, \{ color_tag/);
  });

  it('蓝色表示已处理，可筛选且新执行后恢复自动状态', () => {
    expect(page).toContain("value: 'resolved'");
    expect(page).toContain('clearLocalResolvedStatus');
    expect(page).toContain("item.color_tag === 'blue'");
  });

  it('清除颜色后恢复按执行结果判定', () => {
    expect(page).toContain('清除颜色（恢复按执行结果）');
  });

  it('四种状态在样式表里都有配色', () => {
    for (const status of ['passed', 'failed', 'error', 'skipped']) {
      expect(css).toContain(`.api-tree-case.is-${status}`);
    }
  });
});
