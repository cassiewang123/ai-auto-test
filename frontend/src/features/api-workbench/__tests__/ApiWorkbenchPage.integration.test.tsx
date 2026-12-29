import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import ApiWorkbenchPage from '../../../pages/ApiWorkbenchPage';
import { useWorkbenchStore } from '../store/useWorkbenchStore';

const { mockCase, mocks, stableWorkspace } = vi.hoisted(() => ({
  mockCase: {
    id: 'case-101',
    title: '获取订单详情',
    description: '返回订单状态',
    group_path: '订单中心',
    markers: ['smoke'],
    method: 'GET',
    url: '{{baseUrl}}/orders/:id',
    headers: { Accept: 'application/json' },
    params: {},
    body: null,
    extract_rules: [],
    assertions: [],
    retry_count: 0,
    retry_interval: 1,
    timeout: 60,
    is_active: true,
    sort_order: 0,
    created_at: '2026-12-01T00:00:00Z',
    updated_at: '2026-12-01T00:00:00Z',
  },
  mocks: {
    update: vi.fn(),
    run: vi.fn(),
  },
  stableWorkspace: {
    projects: [{ id: 'p1', name: '测试项目' }],
    environments: [
      {
        id: 'env-1',
        name: '测试环境',
        base_url: 'http://api.local',
        variables: { baseUrl: 'http://api.local' },
        is_active: true,
      },
    ],
    selectedProjectId: 'p1',
    selectedEnvironmentId: 'env-1',
    setSelectedProjectId: vi.fn(),
    setSelectedEnvironmentId: vi.fn(),
    loading: false,
  },
}));

vi.mock('../../../contexts/WorkspaceContext', () => ({
  useWorkspace: () => stableWorkspace,
}));

vi.mock('../../../services/api', () => ({
  testCaseApi: {
    list: vi.fn().mockResolvedValue({ data: [mockCase], total: 1 }),
    get: vi.fn().mockResolvedValue({ data: mockCase }),
    create: vi.fn(),
    update: (...args: unknown[]) => mocks.update(...args),
    delete: vi.fn(),
    copy: vi.fn(),
    batchExecute: vi.fn(),
    batchDelete: vi.fn(),
    batchMove: vi.fn(),
    reorder: vi.fn(),
    downloadDoc: vi.fn(),
  },
  apiGroupApi: {
    list: vi.fn().mockResolvedValue({ groups: [{ id: 'g1', name: '订单中心', path: '订单中心' }] }),
    create: vi.fn(),
    update: vi.fn(),
  },
  historyApi: {
    list: vi.fn().mockResolvedValue({ data: [], total: 0 }),
    recentSummary: vi.fn().mockResolvedValue({ data: [] }),
    get: vi.fn(),
  },
  executionApi: {
    run: (...args: unknown[]) => mocks.run(...args),
    runMultipart: vi.fn(),
  },
  globalVariableApi: {
    list: vi.fn().mockResolvedValue({ data: [], total: 0 }),
  },
  dbAssertionApi: {
    list: vi.fn().mockResolvedValue({ data: [] }),
  },
  mockApi: {
    list: vi.fn().mockResolvedValue({ data: [], total: 0 }),
    create: vi.fn(),
    toggle: vi.fn(),
    delete: vi.fn(),
  },
  apiCaseRecordApi: {
    list: vi.fn().mockResolvedValue({ data: [], total: 0 }),
    bulkImport: vi.fn(),
  },
  changeLogApi: {
    getByCaseId: vi.fn().mockResolvedValue({ data: [] }),
  },
  aiApi: {
    recommendAssertions: vi.fn(),
    analyzeFailure: vi.fn(),
    generateTestCases: vi.fn(),
  },
}));

describe('ApiWorkbenchPage integration', () => {
  beforeEach(() => {
    localStorage.clear();
    useWorkbenchStore.getState().resetAll();
    mocks.update.mockReset().mockResolvedValue({ data: mockCase });
    mocks.run.mockReset().mockResolvedValue({
      data: {
        test_case_id: 'case-101',
        status: 'passed',
        duration: 0.08,
        request: { method: 'GET', url: 'http://api.local/orders/42', headers: {}, params: {} },
        response: {
          status_code: 200,
          headers: { 'Content-Type': 'application/json' },
          body: { code: 0, data: { status: 'PAID' } },
          elapsed: 0.08,
          text: '',
        },
        assertion_results: [],
        extracted_variables: [],
        error_message: null,
        executed_at: '2026-12-01T00:00:00Z',
      },
    });
  });

  it('completes end-to-end flow: open -> edit -> send -> pick assertion -> save -> switch subviews -> split', async () => {
    render(
      <MemoryRouter>
        <ApiWorkbenchPage />
      </MemoryRouter>
    );

    // 1. 等待目录树渲染并打开接口
    const item = await screen.findByText('获取订单详情');
    fireEvent.click(item);
    expect(useWorkbenchStore.getState().tabs.length).toBe(1);
    expect(await screen.findByTestId('wb-request-pane')).toBeInTheDocument();

    // 2. 修改 URL 产生脏标记
    fireEvent.change(screen.getByTestId('wb-url-input'), {
      target: { value: '{{baseUrl}}/orders/42' },
    });
    expect(screen.getByTestId('wb-tab-dirty-case-101')).toBeInTheDocument();

    // 3. 发送请求并在 JSON 树一键生成断言
    fireEvent.click(screen.getByTestId('wb-send-btn'));
    expect(await screen.findByTestId('wb-response-status')).toHaveTextContent('200');
    fireEvent.click(screen.getByTestId('wb-pick-assert-$.data.status'));

    // 4. Ctrl+S 保存
    fireEvent.keyDown(window, { key: 's', ctrlKey: true });
    await waitFor(() => expect(mocks.update).toHaveBeenCalledTimes(1));

    // 5. 切换文档 / 用例 / Mock / 变更子视图
    fireEvent.click(screen.getByTestId('wb-subview-doc'));
    expect(await screen.findByTestId('wb-doc-view')).toBeInTheDocument();

    fireEvent.click(screen.getByTestId('wb-subview-cases'));
    expect(await screen.findByTestId('wb-cases-view')).toBeInTheDocument();

    fireEvent.click(screen.getByTestId('wb-subview-mock'));
    expect(await screen.findByTestId('wb-mock-view')).toBeInTheDocument();

    fireEvent.click(screen.getByTestId('wb-subview-history'));
    expect(await screen.findByTestId('wb-history-view')).toBeInTheDocument();

    // 6. 新建临时请求 Tab 并切换分屏方向
    fireEvent.click(screen.getByTestId('wb-new-draft-btn'));
    expect(useWorkbenchStore.getState().tabs).toHaveLength(2);
    expect(useWorkbenchStore.getState().splitDirection).toBe('horizontal');
    fireEvent.click(screen.getByTestId('wb-toggle-split-btn'));
    expect(useWorkbenchStore.getState().splitDirection).toBe('vertical');
  });
});
