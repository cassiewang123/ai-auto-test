/**
 * 接口列表页「最近执行状态」着色的样式契约测试。
 *
 * 需求：调用成功的接口行显示绿色，失败的显示红色，且刷新页面/重启服务后
 * 颜色不消失。颜色不消失的前提是状态来自持久化的 call_history，而不是
 * 前端内存——因此这里同时守住两件事：
 *
 *   1. 样式表里存在 is-passed / is-failed 等状态类对应的配色；
 *   2. 组件把状态拼进 className（否则样式永远命中不了）。
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

const cssPath = resolve(__dirname, '../styles/api-workspace.css');
const pagePath = resolve(__dirname, '../pages/ApiListPage.tsx');

const css = readFileSync(cssPath, 'utf-8');
const page = readFileSync(pagePath, 'utf-8');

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
    expect(page).toContain('api-tree-case${');
    expect(page).toContain('is-${status}');
  });

  it('状态摘要按用例拉取全量，避免刷新后丢色', () => {
    // recentSummary 每条用例只返回一行；上限过小会让执行较早的行刷新后无色
    expect(page).toMatch(/recentSummary\(\{[\s\S]{0,200}limit:\s*500/);
  });
});
