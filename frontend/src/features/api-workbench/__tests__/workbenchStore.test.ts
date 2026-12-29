import { beforeEach, describe, expect, it } from 'vitest';
import type { TestCase } from '../../../types';
import { useWorkbenchStore } from '../store/useWorkbenchStore';
import {
  draftToExecuteRequest,
  draftToSavePayload,
  isDraftEqual,
  testCaseToDraft,
} from '../utils/draftMapper';

function makeCase(overrides: Partial<TestCase> = {}): TestCase {
  return {
    id: overrides.id ?? 'case-1',
    title: overrides.title ?? '查询用户详情',
    description: '按 ID 获取用户',
    group_path: '用户中心/查询',
    markers: ['smoke'],
    method: 'POST',
    url: '{{baseUrl}}/users/:id',
    headers: {
      'Content-Type': 'application/json',
      Authorization: 'Bearer secret-token',
      'X-Trace': '1',
    },
    params: { verbose: 'true' },
    body: { name: 'Ada' },
    extract_rules: [{ name: 'userId', source: 'json_path', expression: '$.data.id' }],
    assertions: [
      {
        id: 'a1',
        assertion_type: 'status_code',
        expression: null,
        operator: 'eq',
        expected: '200',
        priority: 'P1',
        order: 0,
      },
    ],
    retry_count: 1,
    retry_interval: 2,
    timeout: 60,
    color_tag: null,
    pre_script: 'x = 1',
    post_script: 'y = 2',
    is_active: true,
    sort_order: 0,
    created_at: '2026-12-01T00:00:00Z',
    updated_at: '2026-12-01T00:00:00Z',
    ...overrides,
  };
}

describe('useWorkbenchStore', () => {
  beforeEach(() => {
    localStorage.clear();
    useWorkbenchStore.getState().resetAll();
  });

  it('reuses preview tab on single click and pins on edit or double click', () => {
    const store = useWorkbenchStore.getState();
    store.openCaseTab(makeCase({ id: 'c1', title: '接口一' }), { preview: true });
    expect(useWorkbenchStore.getState().tabs).toHaveLength(1);
    expect(useWorkbenchStore.getState().tabs[0].isPreview).toBe(true);

    // 再次单击另一个接口会复用预览标签
    store.openCaseTab(makeCase({ id: 'c2', title: '接口二' }), { preview: true });
    expect(useWorkbenchStore.getState().tabs).toHaveLength(1);
    expect(useWorkbenchStore.getState().tabs[0].id).toBe('c2');

    // 编辑后自动标脏并固定
    store.updateDraft('c2', { url: 'https://example.com/updated' });
    const tab = useWorkbenchStore.getState().tabs[0];
    expect(tab.isDirty).toBe(true);
    expect(tab.isPreview).toBe(false);

    // 再打开新接口会新增标签而不是覆盖脏标签
    store.openCaseTab(makeCase({ id: 'c3', title: '接口三' }), { preview: true });
    expect(useWorkbenchStore.getState().tabs).toHaveLength(2);
  });

  it('creates draft tab and converts it to case tab on markTabSaved', () => {
    const store = useWorkbenchStore.getState();
    const draftId = store.openNewDraftTab({
      title: '临时调试',
      method: 'POST',
      url: 'https://api.test/orders',
    });
    expect(useWorkbenchStore.getState().activeTabId).toBe(draftId);

    const saved = makeCase({ id: 'saved-99', title: '创建订单' });
    const nextId = store.markTabSaved(draftId, saved);
    expect(nextId).toBe('saved-99');
    expect(useWorkbenchStore.getState().activeTabId).toBe('saved-99');
    expect(useWorkbenchStore.getState().tabs[0].kind).toBe('case');
    expect(useWorkbenchStore.getState().tabs[0].isDirty).toBe(false);
  });

  it('toggles split direction and utility panels cleanly', () => {
    const store = useWorkbenchStore.getState();
    expect(useWorkbenchStore.getState().splitDirection).toBe('horizontal');
    store.toggleSplitDirection();
    expect(useWorkbenchStore.getState().splitDirection).toBe('vertical');

    store.setUtilityPanel('code');
    expect(useWorkbenchStore.getState().utilityPanel).toBe('code');
    store.setUtilityPanel('code');
    expect(useWorkbenchStore.getState().utilityPanel).toBeNull();
  });

  it('closes active tab and falls back to neighbor tab', () => {
    const store = useWorkbenchStore.getState();
    store.openCaseTab(makeCase({ id: 'a' }), { preview: false });
    store.openCaseTab(makeCase({ id: 'b' }), { preview: false });
    store.openCaseTab(makeCase({ id: 'c' }), { preview: false });
    store.setActiveTab('b');
    store.closeTab('b');
    expect(useWorkbenchStore.getState().tabs.map((t) => t.id)).toEqual(['a', 'c']);
    expect(useWorkbenchStore.getState().activeTabId).toBe('c');
  });
});

describe('draftMapper', () => {
  it('round-trips TestCase to draft, save payload, and execute request', async () => {
    const tc = makeCase();
    const draft = testCaseToDraft(tc);

    expect(draft.auth.authType).toBe('bearer');
    expect(draft.auth.authToken).toBe('secret-token');
    expect(draft.headers.some((h) => h.key.toLowerCase() === 'authorization')).toBe(false);
    expect(draft.bodyMode).toBe('raw');
    expect(draft.rawLanguage).toBe('json');
    expect(isDraftEqual(draft, { ...draft })).toBe(true);

    const saved = await draftToSavePayload(draft, 'proj-1');
    expect(saved.headers?.Authorization).toBe('Bearer secret-token');
    expect(saved.headers?.['X-Trace']).toBe('1');
    expect(saved.project_id).toBe('proj-1');
    expect(saved.body).toEqual({ name: 'Ada' });
    expect(saved.assertions?.[0].assertion_type).toBe('status_code');

    draft.pathParams = { id: '42' };
    const exec = draftToExecuteRequest(draft, { baseUrl: 'http://gw' }, 'env-1', 'proj-1');
    expect(exec.hasMultipartFiles).toBe(false);
    expect(exec.request.variables).toEqual({ baseUrl: 'http://gw', id: '42' });
    expect(exec.request.environment_id).toBe('env-1');
  });
});
